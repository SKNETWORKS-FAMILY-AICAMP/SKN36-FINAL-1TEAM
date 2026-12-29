import re
from collections import defaultdict
from decimal import Decimal

from ..common.inventory import unique_sources
from ..common.manifest import counts
from ..common.normalization import COUNTRIES, POLICY, convert_trade_units, country, number
from ..common.readers import records
from ..common.validation import deduplicate, months_between

AMOUNT_UNIT, WEIGHT_UNIT = POLICY["customs_csv_amount_unit"], POLICY["customs_csv_weight_unit"]
UNIT_STATUS = "UNIT_CONFIRMED_BY_DATA_OWNER"


def converted(values):
    """USD and kg next to the native figures. The CSV is rounded: ±500 USD and ±50 kg."""
    result = {}
    for flow in ("export", "import"):
        result[f"{flow}_amount_usd"], result[f"{flow}_weight_kg"] = convert_trade_units(
            values[f"{flow}_amount_native"],
            values[f"{flow}_weight_native"],
            AMOUNT_UNIT,
            WEIGHT_UNIT,
        )
    return result


def total_of(series, months):
    """Sum only when every month is present; a partial sum would look like a real decline."""
    if not months or any(m not in series for m in months):
        return None
    return sum((series[m] for m in months), Decimal(0))


def country_summary(code, series):
    last = max(series)
    months = months_between(min(series), last)
    last6, last3 = months[-6:], months[-3:]
    current = total_of(series, last3) if len(last3) == 3 else None
    previous = total_of(series, [str(int(m[:4]) - 1) + m[4:] for m in last3])
    half_year = total_of(series, last6) if len(last6) == 6 else None
    return {
        "country": code,
        "period_end": last,
        "last_six_months": [{"month": m, "export_native": series.get(m)} for m in last6],
        "recent_3m_yoy_pct": (current / previous - 1) * 100
        if current is not None and previous
        else None,
        "last_6m_export_native": half_year,
        "unit": AMOUNT_UNIT,
        "last_6m_export_usd": None
        if half_year is None
        else convert_trade_units(half_year, 0, AMOUNT_UNIT, WEIGHT_UNIT)[0],
        "validation_status": UNIT_STATUS,
    }


def country_summaries(rows):
    """Last six months, year-on-year growth of the last three, and rank among the 14 markets."""
    summaries = []
    for c in COUNTRIES:
        series = {r["month"]: r["export_amount_native"] for r in rows if r["country"] == c["iso2"]}
        if series:
            summaries.append(country_summary(c["iso2"], series))
    ranked = [r for r in summaries if r["last_6m_export_native"] is not None]
    ranked.sort(key=lambda r: r["last_6m_export_native"], reverse=True)
    for position, row in enumerate(ranked, 1):
        row["rank_within_14_countries"] = position
    return summaries


def process(run):
    stats, candidates = counts(), []
    for source, path in unique_sources(
        run, lambda s: s["classification"] == "official_download_candidate"
    ):
        for line, row in enumerate(records(path), 2):
            stats["input"] += 1
            if row.get("HS코드") != POLICY["customs_hs"] or not country(row.get("국가")):
                stats["excluded"] += 1
                run.reject("customs", source["source_id"], line, "scope_or_total_row")
                continue
            try:
                month = row["기간"].replace(".", "-")
                if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
                    raise ValueError("invalid month")
                values = {
                    k: number(row[v])
                    for k, v in {
                        "export_amount_native": "수출 금액",
                        "import_amount_native": "수입 금액",
                        "export_weight_native": "수출 중량",
                        "import_weight_native": "수입 중량",
                    }.items()
                }
                if any(v is None or v < 0 for v in values.values()):
                    raise ValueError("missing/negative")
                candidates.append(
                    {
                        "reporter_country": "KR",
                        "country": country(row["국가"]),
                        "month": month,
                        "hs_code": row["HS코드"],
                        "statistic_scope": "basic_skincare",
                        "product_type": None,
                        **values,
                        "source_amount_unit": AMOUNT_UNIT,
                        "source_weight_unit": WEIGHT_UNIT,
                        **converted(values),
                        "provisional": None,
                        "source_id": source["source_id"],
                        "source_row": line,
                        "source_url": POLICY["urls"]["customs"],
                        "collected_at": None,
                        "validation_status": UNIT_STATUS,
                    }
                )
            except (KeyError, ValueError):
                stats["review"] += 1
                run.reject("customs", source["source_id"], line, "invalid_required_value")
    cleaned, conflicts, stats["duplicates"] = deduplicate(
        candidates, ["country", "month", "hs_code"], ignored=["source_id", "source_row"]
    )
    stats["review"] += len(conflicts)
    for row in conflicts:
        run.reject("customs", row["source_id"], row["source_row"], "conflicting_same_key")
    stats["clean"] = len(cleaned)
    totals = defaultdict(lambda: Decimal(0))
    source_totals = defaultdict(lambda: Decimal(0))
    for row in candidates:
        source_totals[(row["country"], row["month"])] += row["export_amount_native"]
    for row in cleaned:
        for key in [
            ("country", row["country"]),
            ("month", row["month"]),
            ("year", row["month"][:4]),
        ]:
            totals[key] += row["export_amount_native"]
    missing = {}
    if cleaned:
        all_months = months_between(
            min(r["month"] for r in cleaned), max(r["month"] for r in cleaned)
        )
        observed = {(r["country"], r["month"]) for r in cleaned}
        missing = {
            c["iso2"]: [m for m in all_months if (c["iso2"], m) not in observed] for c in COUNTRIES
        }
    aggregates = country_summaries(cleaned)
    stats["aggregate"] = len(aggregates)
    run.table(
        "trade_monthly_staging",
        cleaned,
        keys=["country", "month", "hs_code"],
        notes="Native CSV values kept; USD/kg use the unit decision in config/datasets.json",
    )
    run.table(
        "export_actual_series_staging",
        [
            {
                k: r[k]
                for k in [
                    "country",
                    "month",
                    "export_amount_native",
                    "source_amount_unit",
                    "export_amount_usd",
                    "statistic_scope",
                    "source_id",
                ]
            }
            for r in cleaned
        ],
        keys=["country", "month"],
        notes="No train/validation/test split or predictions.",
    )
    run.table("export_summary_staging", aggregates, keys=["country", "period_end"])
    run.evidence["customs"] = {
        "missing_months": missing,
        "totals_native": [{"dimension": k[0], "key": k[1], "value": v} for k, v in totals.items()],
        "before_country_month": [
            {"country": k[0], "month": k[1], "value": v} for k, v in sorted(source_totals.items())
        ],
        "unit_decision": POLICY["unit_decisions"]["customs"],
        "api_units": "USD/kg; no authenticated replay performed",
    }
    run.finish_dataset(
        "customs",
        stats,
        "WARNING" if cleaned else "BLOCKED",
        "Units confirmed; raw API response not compared yet",
    )
    return cleaned
