import re

from ..common.inventory import unique_sources
from ..common.manifest import counts
from ..common.normalization import POLICY, country, number
from ..common.readers import matrix


def process(run):
    stats, output = counts(), []
    for source, path in unique_sources(
        run, lambda s: s["format"] == ".csv" and "KHISS" in s["relative_path"]
    ):
        arr = matrix(path)
        if not arr:
            continue
        is_country_table = arr[0][0] == "국가별" and "시장규모" in arr[0]
        is_scope_table = arr[0][0] == "화장품종별"
        if not is_country_table and not is_scope_table:
            continue  # production, employment, exports are not market size.
        headers = arr[1] if is_country_table else arr[0]
        data = arr[2:] if is_country_table else arr[1:]
        country_from_title = next(
            (
                country(c)
                for c in ["미국", "일본", "프랑스", "중국", "국내"]
                if path.name.startswith(c)
            ),
            None,
        )
        for line, row in enumerate(data, 3 if is_country_table else 2):
            for index, raw in enumerate(row[1:], 1):
                stats["input"] += 1
                c = country(row[0]) if is_country_table else country_from_title
                if not c:
                    stats["excluded"] += 1
                    run.reject(
                        "market_size",
                        source["source_id"],
                        line,
                        "country_out_of_scope_or_global_total",
                    )
                    continue
                try:
                    year = headers[index]
                    value = number(raw)
                    if not re.fullmatch(r"20\d{2}", year) or value is None or value < 0:
                        raise ValueError("invalid market observation")
                    output.append(
                        {
                            "country": c,
                            "year": int(year),
                            "market_scope": "all_cosmetics" if is_country_table else row[0],
                            "value_native": value,
                            "currency": None,
                            "scale": None,
                            "actual_or_estimate": None,
                            "source_id": source["source_id"],
                            "source_row": line,
                            "source_column": index + 1,
                            "source_url": POLICY["urls"]["market_size"],
                            "collected_at": None,
                            "validation_status": "WARNING_UNIT_RIGHTS_UNVERIFIED",
                        }
                    )
                    stats["clean"] += 1
                except (IndexError, ValueError):
                    stats["review"] += 1
                    run.reject("market_size", source["source_id"], line, "invalid_year_or_value")
    run.table(
        "market_size_staging",
        output,
        keys=["source_id", "source_row", "source_column"],
        status="BLOCKED",
        notes="Reshaped annual observations; currency/scale/rights unresolved, not service-ready",
    )
    run.finish_dataset(
        "market_size",
        stats,
        "BLOCKED",
        "Values preserved; service use waits for the publisher unit and reuse terms",
    )
