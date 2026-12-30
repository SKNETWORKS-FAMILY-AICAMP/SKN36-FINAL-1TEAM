# ruff: noqa: E501  (긴 한국어 안내 문구)
"""Google Trends 표와 제품 표를 만든다. 원본은 읽기만 한다.

  python -m data.pipelines.ingredient_preprocessing.processors.trends_products --check   건수만 확인
  python -m data.pipelines.ingredient_preprocessing.processors.trends_products           전처리/ 에 저장

ingredients.py 를 먼저 실행해야 한다.
- Trends 값은 같은 request_id(요청 묶음) 안에서만 비교한다.
- 제품은 14개국의 세럼·토너·크림 중 전성분이 있는 것만. 바디·헤어·손·발 제품은 뺀다.
"""

import collections
import csv
import datetime
import gzip
import json
import re
import sys

from ..common.artifacts import artifact_path
from ..common.files import write_csv
from ..common.ingredient_index import find, names_index
from ..common.normalization import norm
from ..common.paths import ROOT, delivery_folder, latest, relative
from ..common.settings import COUNTRIES, TYPES

CODES = set(COUNTRIES.values())
OTHER_USE = re.compile(r"body|hair|shampoo|hand-|hands|foot|feet|corps|cheveux|mains")
COMMON = {"aqua": "Water", "eau": "Water", "parfum": "Fragrance"}  # 라벨에서 흔히 쓰는 다른 표기


def trends():
    folder = latest(ROOT / "GoogleTrends")
    series, regions = [], []
    for path in sorted(folder.glob("*.json")):
        data = json.loads(path.read_bytes())
        query = data["search_parameters"]
        if path.name.startswith("timeseries_"):
            _, country, language = path.stem.split("_")
            for week in data["interest_over_time"]["timeline_data"]:
                if week.get("partial_data"):
                    continue
                start = datetime.datetime.fromtimestamp(int(week["timestamp"]), datetime.UTC).date()
                for value in week["values"]:
                    series.append(
                        [
                            country,
                            language,
                            value["query"],
                            start.isoformat(),
                            int(value.get("extracted_value", 0)),
                            path.stem,
                            "GOOGLE_TRENDS",
                        ]
                    )
        else:
            for item in data["interest_by_region"]:
                if item["geo"] in CODES:
                    regions.append(
                        [
                            item["geo"],
                            query["q"],
                            int(item.get("extracted_value", 0)),
                            path.stem,
                            "GOOGLE_TRENDS",
                        ]
                    )
    return series, regions


def split_ingredients(text):
    text = re.sub(r"(?i)^\s*(ingredients?|ingrédients|inci)\s*[:：]\s*", "", text)
    parts = re.split(r",(?!\d)|;|•|·|\n|\.\s+(?=[A-Z])", text)
    return [p for p in (" ".join(x.split()).strip(" .*_-:[]") for x in parts) if p]


def plain_name(name):
    """괄호 속 일반명·함량·별표·끝 마침표를 뺀 이름. 예: Butyrospermum Parkii (Shea) Butter"""
    name = re.sub(r"\([^)]*\)|\[[^\]]*\]|\*|\d+([.,]\d+)?\s*%", " ", name)
    return " ".join(name.split()).strip(" .")


def match(raw, main_names, aliases, short_main, short_aliases):
    """표기 그대로 → 괄호를 뺀 이름끼리 → 물·향료·색소의 다른 표기 순서. 하나로 정해질 때만 연결한다."""
    found, how = find([raw], main_names, aliases)
    if found:
        return found, f"exact_{how}"
    plain = plain_name(raw)
    found, how = find([COMMON.get(plain.casefold(), plain)], short_main, short_aliases)
    if found:
        return found, f"cleaned_{how}"
    # "/" 는 고분자 이름에도 쓰여, 물·향료·색소 표기일 때만 나눈다
    if re.match(r"(?i)\s*(aqua|water|eau|parfum|fragrance|ci ?\d|red |blue |yellow )", raw):
        names = plain.split("/") + re.findall(r"\(([^)]*)\)", raw)
        names = [" ".join(n.split()).strip(" .") for n in names]
        found, how = find(
            [COMMON.get(n.casefold(), n) for n in names if n], short_main, short_aliases
        )
        if found:
            return found, f"part_{how}"
    return "", "unmatched"


def shortened(table):
    result = collections.defaultdict(set)
    for name, ids in table.items():  # 저장된 이름은 공백을 없앤 소문자
        result[norm(plain_name(name))] |= ids
    return result


def modified_date(value):
    """OBF의 Unix 초 또는 ISO 날짜를 UTC 날짜로 바꾼다. 잘못된 값은 거절한다."""
    value = "" if value is None else str(value).strip()
    if not value:
        return ""
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", value):
        try:
            return datetime.datetime.fromtimestamp(float(value), datetime.UTC).date().isoformat()
        except (ValueError, OverflowError, OSError) as error:
            raise ValueError("유효하지 않은 OBF 수정 시각") from error
    try:
        parsed = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(datetime.UTC)
        return parsed.date().isoformat()
    except ValueError as error:
        raise ValueError("유효하지 않은 OBF 수정 날짜") from error


def products(main_names, aliases):
    csv.field_size_limit(10**9)
    items, links, skipped, seen = [], [], [], set()
    dump = ROOT / "OpenBeautyFacts" / "en.openbeautyfacts.org.products.csv.gz"
    cache = {}
    short_main, short_aliases = shortened(main_names), shortened(aliases)
    with gzip.open(dump, "rt", encoding="utf-8", errors="replace", newline="") as file:
        for row in csv.DictReader(file, delimiter="\t", quoting=csv.QUOTE_NONE):
            tags = set((row.get("countries_tags") or "").split(","))
            countries = sorted(code for name, code in COUNTRIES.items() if "en:" + name in tags)
            category = (row.get("categories_tags") or "").lower()
            kinds = [kind for kind, pattern in TYPES.items() if re.search(pattern, category)]
            if not countries or not kinds:
                continue
            code, name = (
                (row.get("code") or "").strip(),
                " ".join((row.get("product_name") or "").split()),
            )
            text = (row.get("ingredients_text") or "").strip()
            if OTHER_USE.search(category):
                skipped.append([code, name, "바디·헤어·손발 제품"])
            elif not text:
                skipped.append([code, name, "전성분 없음"])
            elif not code or code in seen:
                skipped.append([code, name, "바코드 없음 또는 중복"])
            else:
                parts = split_ingredients(text)
                matched = 0
                for position, raw in enumerate(parts, 1):
                    if raw not in cache:
                        cache[raw] = match(raw, main_names, aliases, short_main, short_aliases)
                    ident, how = cache[raw]
                    matched += bool(ident)
                    links.append([f"OBF-{code}", position, raw, ident, how])
                seen.add(code)
                items.append(
                    [
                        f"OBF-{code}",
                        code,
                        name,
                        " ".join((row.get("brands_en") or row.get("brands_tags") or "").split()),
                        kinds[0],
                        "|".join(kinds),
                        "|".join(countries),
                        len(parts),
                        matched,
                        row.get("url", ""),
                        modified_date(
                            row.get("last_modified_datetime") or row.get("last_modified_t")
                        ),
                        "OBF",
                        "auto",
                    ]
                )
    return items, links, skipped


def main(*, check=False):
    main_names, aliases = names_index()
    series, regions = trends()
    items, links, skipped = products(main_names, aliases)
    matched = sum(bool(link[3]) for link in links)
    print(f"Trends: 주간 {len(series):,}행, 국가별 관심도 {len(regions):,}행")
    print(
        f"제품 {len(items):,}개: "
        + " / ".join(
            f"{k} {v:,}" for k, v in collections.Counter(r[4] for r in items).most_common()
        )
    )
    print(
        f"  성분 {len(links):,}행 중 연결 {matched:,} ({100 * matched / max(1, len(links)):.1f}%)"
    )
    print(
        "  제외: "
        + " / ".join(
            f"{k} {v:,}" for k, v in collections.Counter(r[2] for r in skipped).most_common()
        )
    )
    if check:
        return
    delivery = delivery_folder()
    delivery.mkdir(parents=True, exist_ok=True)
    write_csv(
        delivery / "trend.csv",
        ["country_code", "language", "keyword", "week_start", "value", "request_id", "source_id"],
        series,
    )
    write_csv(
        delivery / "trend_region.csv",
        ["country_code", "keyword", "value", "request_id", "source_id"],
        regions,
    )
    write_csv(
        delivery / "product.csv",
        [
            "product_id",
            "barcode",
            "name",
            "brand",
            "product_type",
            "all_types",
            "countries",
            "ingredient_count",
            "matched_count",
            "url",
            "last_modified",
            "source_id",
            "review_status",
        ],
        items,
    )
    write_csv(
        delivery / "product_ingredient.csv",
        ["product_id", "position", "raw_name", "ingredient_id", "match_method"],
        links,
    )
    write_csv(artifact_path("product_exclusions.csv"), ["barcode", "name", "reason"], skipped)
    unmatched = collections.Counter(link[2].upper() for link in links if not link[3])
    write_csv(
        artifact_path("product_unmatched_ingredients.csv"),
        ["raw_name", "count"],
        unmatched.most_common(),
    )
    print(
        f"저장: {relative(delivery)}/ (trend, trend_region, product, product_ingredient), "
        "전처리/product_exclusions.csv, product_unmatched_ingredients.csv"
    )


if __name__ == "__main__":
    main(check="--check" in sys.argv)
