"""Keep the owner's unit answers, publisher screens and conversion candidates apart.

Staging values and their NULL units are never rewritten. The evidence file lives outside the
repository; without it nothing is registered and the step stays BLOCKED.
"""

from collections import defaultdict
from decimal import Decimal
from pathlib import Path

from ..common.inventory import unique_sources
from ..common.manifest import json_write
from ..common.normalization import convert_trade_units, number
from ..common.provenance import stable_id
from ..common.quality import load_rows
from ..common.readers import json_data, matrix, records

TOTAL = "합계"
SCREEN_TOTAL = "총계"
COUNTRY_TABLE = "주요국의 화장품 시장규모"
WORLD_TYPE_TABLE = "유형별 화장품 시장규모"
MARKETS_BY_TITLE = {"미국의": "US", "일본의": "JP", "프랑스의": "FR"}
CUSTOMS_COLUMNS = ["수출 중량", "수출 금액", "수입 중량", "수입 금액"]
HALF_TENTH_TON = Decimal("0.05")
MATCH = "PUBLISHER_SCREEN_UNIT_AND_VALUES_MATCH"
CONFLICT = "PUBLISHER_LABEL_CONFLICTS_WITH_OWNER"
MISMATCH = "PUBLISHER_SCREEN_VALUES_DIFFER"
NOT_SEEN = "PUBLISHER_SCREEN_NOT_CHECKED"
TRADE = "trade_monthly_staging"
MARKET = "market_size_staging"


def market_size_checks(rows):
    """Type-table total / country-table value should be about 1,000 if the scales differ."""
    whole, totals, by_scope = {}, {}, defaultdict(dict)
    for row in rows:
        key, value = (row["country"], row["year"]), number(row["value_native"])
        if row["market_scope"] == "all_cosmetics":
            whole[key] = value
        elif row["market_scope"] == TOTAL:
            totals[key] = value
        elif value is not None:
            by_scope[row["country"], row["market_scope"]][row["year"]] = value
    ratios = [
        {
            "country": key[0],
            "year": key[1],
            "ratio": str((totals[key] / whole[key]).quantize(Decimal("0.1"))),
            "equal_after_rounding": abs(totals[key] / 1000 - whole[key]) <= Decimal("0.5"),
        }
        for key in sorted(totals)
        if whole.get(key) and totals[key] is not None
    ]
    scopes = sorted(by_scope)
    identical = [
        {"country": a[0], "scopes": [a[1], b[1]], "values": [str(v) for v in by_scope[a].values()]}
        for i, a in enumerate(scopes)
        for b in scopes[i + 1 :]
        if a[0] == b[0] and len(by_scope[a]) > 1 and by_scope[a] == by_scope[b]
    ]
    return {"type_total_vs_country_table": ratios, "identical_series": identical}


def customs_checks(run, screen):
    """Compare every row read on the customs site with the supplied yearly CSV files."""
    cells, totals = {}, {}
    for _, path in unique_sources(
        run, lambda s: s["classification"] == "official_download_candidate"
    ):
        rows = [r for r in records(path) if set(CUSTOMS_COLUMNS) <= set(r)]
        if {r["HS코드"] for r in rows} - {""} != {screen["hs_code"]}:
            continue  # Another product code has its own total row.
        months = sorted(r["기간"].replace(".", "-") for r in rows if r["HS코드"])
        for row in rows:
            values = [number(row[c]) for c in CUSTOMS_COLUMNS]
            if row["HS코드"] == screen["hs_code"]:
                cells[row["기간"].replace(".", "-"), row["국가"]] = values
            elif row["기간"] == SCREEN_TOTAL and months:
                totals[months[0], months[-1]] = values
    results = []
    for seen in screen["observations"]:
        start, end = seen["period"]
        in_kg = seen["weight_unit"] == "kg"
        compared = equal = 0
        for name, *shown in seen["rows"]:
            supplied = (
                totals.get((start, end))
                if name == SCREEN_TOTAL
                else cells.get((start, name))
                if start == end
                else None
            )
            if supplied is None and name == SCREEN_TOTAL and start == end:
                continue  # The CSV files have no monthly total row.
            compared += 1
            if supplied is None:
                continue
            pairs = zip(map(number, shown), supplied, strict=True)
            equal += all(
                abs(a / 1000 - b) <= HALF_TENTH_TON if in_kg and i % 2 == 0 else a == b
                for i, (a, b) in enumerate(pairs)
            )
        results.append(
            {
                "period": f"{start}~{end}",
                "unit_label": seen["unit_label"],
                "weight_unit": seen["weight_unit"],
                "rows_compared": compared,
                "rows_equal": equal,
            }
        )
    return results


def khiss_checks(run, screen):
    """Compare every cell shown on the publisher's table with the supplied CSV of that title."""
    supplied = {
        path.stem.replace("_", " "): matrix(path)
        for _, path in unique_sources(
            run, lambda s: s["format"] == ".csv" and "KHISS" in s["relative_path"]
        )
    }
    results = []
    for table in screen["tables"]:
        rows = supplied.get(table["title"], [])
        by_name = {r[0]: [number(v) for v in r[1:]] for r in rows if r and r[-1].strip().isdigit()}
        shown = {r[0]: [number(v) for v in r[1:]] for r in table["rows"]}
        results.append(
            {
                "table_id": table["table_id"],
                "title": table["title"],
                "url": table["url"],
                "unit_label": table["unit_label"],
                "updated": table["updated"],
                "cells_compared": sum(len(v) for v in shown.values()),
                "cells_equal": sum(
                    a == b
                    for name, values in shown.items()
                    for a, b in zip(values, by_name.get(name, []), strict=False)
                ),
            }
        )
    shown = {t["title"]: t for t in screen["tables"]}
    world = []
    if {COUNTRY_TABLE, WORLD_TYPE_TABLE} <= set(shown):
        pair = [
            next(r for r in shown[t]["rows"] if r[0] == TOTAL)
            for t in (WORLD_TYPE_TABLE, COUNTRY_TABLE)
        ]
        for year, a, b in zip(shown[COUNTRY_TABLE]["years"], pair[0][1:], pair[1][1:], strict=True):
            world.append({"year": year, "type_table": a, "country_table": b})
    return results, world


def converted(row, flow):
    """Owner's reading of the CSV: thousand USD and tonnes. A candidate, not an approved value."""
    amount, weight = convert_trade_units(
        row[f"{flow}_amount_native"], row[f"{flow}_weight_native"], "thousand_USD", "tonne"
    )
    return {f"{flow}_amount_usd_candidate": amount, f"{flow}_weight_kg_candidate": weight}


def trade_candidates(rows, status):
    for row in rows:
        yield {
            **{k: row[k] for k in ["reporter_country", "country", "month", "hs_code"]},
            **converted(row, "export"),
            **converted(row, "import"),
            "source_label": None,
            "owner_interpretation": "천 달러 / 톤",
            "conversion_basis": "금액 ×1,000, 중량 ×1,000. CSV가 반올림된 값이라 "
            "금액은 ±500달러, 중량은 ±50kg까지 다를 수 있음",
            "verification_status": status,
            "api_comparison_status": "BLOCKED_NO_RAW_API_RESPONSE",
            "applied_to_staging": False,
            "service_approval": "PENDING",
            "source_id": row["source_id"],
            "source_row": row["source_row"],
        }


def market_candidates(rows, tables, statuses):
    for row in rows:
        whole = row["market_scope"] == "all_cosmetics"
        table = tables.get("country" if whole else row["country"])
        value = number(row["value_native"])
        yield {
            **{k: row[k] for k in ["country", "year", "market_scope", "value_native"]},
            "source_label": table["unit_label"] if table else None,
            "owner_interpretation": "십억 달러" if whole else "백만 달러",
            "derived_bn_usd_candidate": value if whole else value / 1000,
            "conversion_basis": "담당자 해석대로 원본값을 십억 달러로 읽음"
            if whole
            else "화면 단위(백만 달러)를 1,000으로 나눔",
            "verification_status": statuses["country" if whole else "type", row["country"]],
            "applied_to_staging": False,
            "service_approval": "PENDING",
            **{k: row[k] for k in ["source_id", "source_row", "source_column"]},
        }


def blocked(run, reason):
    run.evidence["unit_confirmations"] = {"status": "BLOCKED", "reason": reason}
    run.statuses["unit_confirmations"] = {"status": "BLOCKED", "reason": reason}


def process(run, evidence_path=None):
    if not evidence_path:
        return blocked(run, "No traceable owner reply or unit evidence supplied")
    evidence = json_data(Path(evidence_path))
    reply = evidence["owner_reply"]
    if not reply.get("received_on") or not reply.get("answers"):
        return blocked(run, "Owner reply has no date or text")
    checks = {
        "owner_reply": reply,
        "previous_record": evidence.get("previous_record"),
        "customs_api_raw_response": "RECEIVED"
        if evidence["customs_api_document"].get("raw_response")
        else "NOT_RECEIVED",
        "khiss_publisher_correction": "RECEIVED"
        if evidence["khiss_screen"].get("publisher_correction")
        else "NOT_RECEIVED",
    }
    register = []

    def add(dataset, scope, answer, label, status, url, question):
        register.append(
            {
                "confirmation_id": stable_id(dataset, scope),
                "dataset": dataset,
                "scope": scope,
                "owner_reply_status": "WRITTEN_REPLY_RECEIVED",
                "owner_answer": answer,
                "source_label": label,
                "official_basis_status": status,
                "source_url": url,
                "open_question": question,
                "recorded_on": reply["received_on"],
                "applied_to_staging": False,
                "service_approval": "PENDING",
            }
        )

    if TRADE in run.tables:
        screen = evidence["customs_screen"]
        seen = checks["customs_screen"] = customs_checks(run, screen)
        equal = all(s["rows_equal"] == s["rows_compared"] for s in seen)
        labelled = all("천 달러" in s["unit_label"] for s in seen) and any(
            "톤" in s["unit_label"] for s in seen
        )
        compared = sum(s["rows_compared"] for s in seen)
        status = NOT_SEEN if not compared else MATCH if equal and labelled else MISMATCH
        for scope, key, label in [
            ("amount", "customs_amount", "천 달러"),
            ("weight", "customs_weight", "톤(TON)"),
        ]:
            add(
                TRADE,
                scope,
                reply["answers"][key],
                label if labelled else None,
                status,
                screen["url"],
                "공식 API 원응답과 같은 국가·월·품목으로 대조",
            )
        run.table(
            "trade_unit_candidates",
            list(trade_candidates(load_rows(run.output, TRADE), status)),
            keys=["reporter_country", "country", "month", "hs_code"],
            notes="Conversion candidates only; staging values and NULL units are unchanged",
        )
    if MARKET in run.tables:
        rows = load_rows(run.output, MARKET)
        checks |= market_size_checks(rows)
        tables, world = khiss_checks(run, evidence["khiss_screen"])
        checks |= {"khiss_screen": tables, "world_totals": world}
        by_market = {}
        for table in tables:
            if table["title"] == COUNTRY_TABLE:
                by_market["country"] = table
            for prefix, code in MARKETS_BY_TITLE.items():
                if table["title"].startswith(prefix):
                    by_market[code] = table

        def status_of(table, owner_label):
            if not table:
                return NOT_SEEN
            if table["cells_equal"] != table["cells_compared"]:
                return MISMATCH
            return MATCH if table["unit_label"].replace(" ", "") == owner_label else CONFLICT

        statuses = defaultdict(lambda: NOT_SEEN)
        whole = by_market.get("country")
        for row in rows:
            statuses["country", row["country"]] = status_of(whole, "십억달러")
            statuses["type", row["country"]] = status_of(by_market.get(row["country"]), "백만달러")
        add(
            MARKET,
            "all_cosmetics",
            reply["answers"]["khiss_country_table"],
            whole and whole["unit_label"],
            status_of(whole, "십억달러"),
            whole and whole["url"],
            "화면 단위 표기가 맞는지 발행기관(한국보건산업진흥원) 확인",
        )
        for code in sorted(MARKETS_BY_TITLE.values()):
            table = by_market.get(code)
            add(
                MARKET,
                f"by_type_{code}",
                reply["answers"]["khiss_type_tables"],
                table and table["unit_label"],
                status_of(table, "백만달러"),
                table and table["url"],
                "제3자(Euromonitor) 자료 이용 조건",
            )
        run.table(
            "market_size_unit_candidates",
            list(market_candidates(rows, by_market, statuses)),
            keys=["source_id", "source_row", "source_column"],
            notes="Publisher label, owner reading and derived value kept apart; not approved",
        )
    run.table(
        "unit_confirmation_register",
        register,
        keys=["confirmation_id"],
        notes="Owner reply, publisher evidence and service approval are separate states",
    )
    json_write(run.output / "unit_evidence_ledger.json", evidence)
    run.evidence["unit_confirmations"] = checks
    run.statuses["unit_confirmations"] = {
        "status": "WARNING",
        "details": "Reply received; candidates kept outside staging; approval pending",
    }
