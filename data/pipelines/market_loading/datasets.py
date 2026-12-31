"""시장 데이터 7종의 적재 순서와 방법."""

import datetime
import hashlib
import json
from collections import Counter

from . import db, transforms

# 이용 허용 여부는 확인 전이라 비워 둔다. 확인한 사람이 DB 에서 채우면 다시 적재해도 유지된다
UNCHECKED = "이용 조건 확인 필요"
KOSIS = "https://stat.kosis.kr/statHtml_host/statHtml.do?orgId=358&tblId="
# (이름, 제공 기관, 방식, 갱신 주기, 안내 주소, 문서 번호)
SOURCES = {
    "customs_trade": (
        "관세청 품목별 국가별 수출입실적",
        "관세청",
        "file",
        "monthly",
        "https://www.data.go.kr/data/15100475/openapi.do",
        "15100475",
    ),
    "khiss_country_total": (
        "KHISS 주요국의 화장품 시장규모",
        "한국보건산업진흥원",
        "file",
        "yearly",
        f"{KOSIS}DT_358N_DF050",
        "DT_358N_DF050",
    ),
    "khiss_type_us": (
        "KHISS 미국의 유형별 화장품 시장규모",
        "한국보건산업진흥원",
        "file",
        "yearly",
        f"{KOSIS}DT_ICJ003_8",
        "DT_ICJ003_8",
    ),
    "khiss_type_jp": (
        "KHISS 일본의 유형별 화장품 시장규모",
        "한국보건산업진흥원",
        "file",
        "yearly",
        f"{KOSIS}DT_ICJ003_3",
        "DT_ICJ003_3",
    ),
    "khiss_type_fr": (
        "KHISS 프랑스의 유형별 화장품 시장규모",
        "한국보건산업진흥원",
        "file",
        "yearly",
        f"{KOSIS}DT_ICJ003_6",
        "DT_ICJ003_6",
    ),
    "fastmoss_product": (
        "FastMoss 상품",
        "FastMoss",
        "api",
        "monthly",
        "https://developers.fastmoss.com/index",
        None,
    ),
    "fastmoss_review": (
        "FastMoss 리뷰",
        "FastMoss",
        "api",
        "monthly",
        "https://developers.fastmoss.com/index",
        None,
    ),
    "mfds_business": (
        "식약처 화장품 업체",
        "식품의약품안전처",
        "api",
        "monthly",
        "https://www.data.go.kr/data/15020628/openapi.do",
        "15020628",
    ),
    "mfds_cgmp": (
        "식약처 화장품 GMP 적합업소",
        "식품의약품안전처",
        "api",
        "monthly",
        "https://www.data.go.kr/data/15111770/openapi.do",
        "15111770",
    ),
    "manufacturer_survey": ("소량 생산 제조사 조사", "FIT:CH 팀", "manual", "monthly", None, None),
    "manufacturer_review": ("제조사 담당자 확인", "FIT:CH 팀", "manual", "monthly", None, None),
    "marketing_calendar": ("국가별 마케팅 행사", "FIT:CH 팀", "manual", "monthly", None, None),
    "radar_mock": ("피치 레이더 목업", "FIT:CH 팀", "mock", "none", None, None),
}
# 목업은 화면 시연에만 쓴다
PERMISSIONS = {"radar_mock": (True, False, False, "시연용 가상 데이터. 학습과 근거에 쓰지 않음")}
# 이 열만 다르면 같은 값으로 보고 쓰지 않는다
KEEP = ("load_run_id", "source_file_id", "source_locator", "updated_at")


class Context:
    """전처리 실행 결과 폴더(datasets/, mock_datasets/, inventory.json)."""

    def __init__(self, root):
        self.root = root
        records = json.loads((root / "inventory.json").read_text(encoding="utf-8"))
        self.inventory = {r["source_id"]: r for r in records}

    def read(self, name):
        with (self.root / name).open(encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def version(self, *names):
        digest = hashlib.sha256()
        for name in names:
            digest.update(db.file_sha256(self.root / name).encode())
        return digest.hexdigest()


def register_source(cur, code):
    name, provider, kind, cycle, url, document = SOURCES[code]
    display, training, rag, note = PERMISSIONS.get(code, (None, None, None, UNCHECKED))
    return db.register_source(
        cur,
        {
            "source_code": code,
            "name": name,
            "provider": provider,
            "source_kind": kind,
            "reference_url": url,
            "document_ref": document,
            "update_cycle": cycle,
            "allow_display": display,
            "allow_training": training,
            "allow_rag": rag,
            "terms_note": note,
        },
    )


def source_key(file):
    """source_id 는 경로로 만들어 내용이 바뀌어도 같으므로, 해시를 붙여 버전을 구분한다."""
    return f"{file['source_id']}@{file['sha256'][:12]}"


def stamp(context, cur, run_id, code, rows):
    """원본 파일을 등록하고 각 행에 원본 번호와 적재 실행 번호를 붙인다.

    원본은 여러 폴더에 흩어져 있어 다시 읽지 않고, 전처리가 남긴 해시를 쓴다.
    """
    data_source_id = register_source(cur, code)
    cur.execute(
        "SELECT sha256, source_file_id FROM source_file WHERE data_source_id = %s",
        (data_source_id,),
    )
    known = dict(cur.fetchall())
    file_ids = {}
    for source_id in sorted({r["source_id"] for r in rows}):
        file = context.inventory[source_id]
        if file["sha256"] not in known:
            cur.execute(
                "INSERT INTO source_file (data_source_id, source_key, sha256, storage_uri) "
                "VALUES (%s, %s, %s, %s) RETURNING source_file_id",
                (data_source_id, source_key(file), file["sha256"], file["relative_path"]),
            )
            known[file["sha256"]] = cur.fetchone()[0]
        file_ids[source_id] = known[file["sha256"]]
    return [
        {
            **{k: v for k, v in row.items() if k != "source_id"},
            "source_file_id": file_ids[row["source_id"]],
            "load_run_id": run_id,
        }
        for row in rows
    ]


def upsert(cur, table, rows, key, *, fill=()):
    """새 행과 값이 바뀐 행만 쓰고, 바뀐 시각을 남긴다."""
    now = datetime.datetime.now(datetime.UTC)
    rows = [{**row, "updated_at": now} for row in rows]
    return db.upsert(cur, table, rows, key, keep=KEEP, fill=fill)


def replace(row, old, **new):
    """부모를 찾는 데 쓴 열을 번호로 바꾼다."""
    return {**{k: v for k, v in row.items() if k != old}, **new}


def load_customs(context, cur, run_id):
    records = context.read("datasets/trade_monthly_staging.jsonl")
    rows = stamp(context, cur, run_id, "customs_trade", transforms.trade(records))
    key = ["reporter_country_code", "partner_country_code", "hs_code", "trade_month"]
    cur.execute(
        "SELECT reporter_country_code, partner_country_code, hs_code, trade_month::text "
        "FROM trade_monthly WHERE source_unit = 'usd_kg'"
    )
    rows = transforms.skip_rounded(rows, set(cur.fetchall()))
    return len(records), upsert(cur, "trade_monthly", rows, key)


def load_market_size(context, cur, run_id):
    records = context.read("datasets/market_size_staging.jsonl")
    rows = transforms.market_sizes(
        records, context.read("datasets/market_size_unit_candidates.jsonl")
    )
    stamped = []
    for code in sorted({r["_source_code"] for r in rows}):
        part = [r for r in rows if r["_source_code"] == code]
        data_source_id = register_source(cur, code)
        for row in stamp(context, cur, run_id, code, part):
            stamped.append(replace(row, "_source_code", data_source_id=data_source_id))
    key = ["data_source_id", "country_code", "stat_year", "category_label"]
    return len(records), upsert(cur, "market_size_yearly", stamped, key)


def product_ids(cur):
    cur.execute("SELECT external_product_id, product_id FROM product")
    return dict(cur.fetchall())


def load_products(context, cur, run_id):
    records = context.read("datasets/product_master_staging.jsonl")
    monthly = context.read("datasets/fastmoss_products_staging.jsonl")
    rows = stamp(context, cur, run_id, "fastmoss_product", transforms.products(records))
    cur.execute(
        "SELECT platform, external_product_id, product_type_code FROM product "
        "WHERE type_status = 'human_verified'"
    )
    rows = transforms.keep_verified_types(rows, {r[:2]: r[2] for r in cur.fetchall()})
    known = ("shop_external_id", "shop_name", "platform_category", "launch_date")
    written = upsert(cur, "product", rows, ["platform", "external_product_id"], fill=known)

    ids = product_ids(cur)
    rows = stamp(context, cur, run_id, "fastmoss_product", transforms.product_months(monthly))
    rows = [replace(r, "_product", product_id=ids[r["_product"]]) for r in rows]
    cur.execute(
        "SELECT product_id, observed_month::text, currency, price_low, price_high, "
        "price_variant_count FROM product_monthly WHERE price_low IS NOT NULL"
    )
    rows = transforms.keep_known_prices(rows, {r[:2]: r[2:] for r in cur.fetchall()})
    written += upsert(cur, "product_monthly", rows, ["product_id", "observed_month"])
    return len(records) + len(monthly), written


def load_reviews(context, cur, run_id):
    records = context.read("datasets/consumer_review_metadata.jsonl")
    rows = transforms.reviews(records, context.read("datasets/product_master_staging.jsonl"))
    rows = stamp(context, cur, run_id, "fastmoss_review", rows)
    ids = product_ids(cur)
    rows = [replace(r, "_product", product_id=ids[r["_product"]]) for r in rows]
    written = upsert(cur, "product_review", rows, ["review_key"])
    # 사용 판정이 취소된 리뷰는 남기지 않는다
    usable = {r["review_key"] for r in rows}
    withdrawn = [r["review_key"] for r in records if r["review_key"] not in usable]
    cur.execute("DELETE FROM product_review WHERE review_key = ANY(%s)", (withdrawn,))
    return len(records), written + Counter(deleted=cur.rowcount)


def load_manufacturers(context, cur, run_id):
    names = ("sites", "certifications", "certification_links", "manual_evidence", "reviews")
    sites, certs, links, evidence, reviewed = (
        context.read(f"datasets/manufacturer_{name}_staging.jsonl") for name in names
    )
    rows = stamp(context, cur, run_id, "mfds_business", transforms.manufacturers(sites))
    written = upsert(cur, "manufacturer", rows, ["business_number"])
    cur.execute("SELECT business_number, manufacturer_id FROM manufacturer")
    companies = dict(cur.fetchall())

    rows = stamp(context, cur, run_id, "mfds_business", transforms.manufacturer_sites(sites))
    rows = [
        replace(r, "_business_number", manufacturer_id=companies[r["_business_number"]])
        for r in rows
    ]
    key = ["registration_no", "address_sigungu"]
    written += upsert(cur, "manufacturer_site", rows, key)
    cur.execute(
        "SELECT registration_no, address_sigungu, manufacturer_site_id FROM manufacturer_site"
    )
    site_ids = {r[:2]: r[2] for r in cur.fetchall()}

    rows = stamp(context, cur, run_id, "mfds_cgmp", transforms.certifications(certs, links, sites))
    rows = [
        replace(
            r,
            "_site",
            manufacturer_id=companies.get(r["business_number"]),
            manufacturer_site_id=site_ids[r["_site"]] if r["_site"] else None,
        )
        for r in rows
    ]
    key = ["cert_type", "business_number", "address_sigungu"]
    written += upsert(cur, "manufacturer_certification", rows, key)

    rows = stamp(
        context, cur, run_id, "manufacturer_survey", transforms.offers(evidence, [])
    ) + stamp(context, cur, run_id, "manufacturer_review", transforms.offers([], reviewed))
    for row in rows:
        number = row["business_number"] if transforms.linkable(row) else None
        row["manufacturer_id"] = companies.get(number)
    key = ["listed_company_name", "checked_on"]
    # 가능 유형은 사람이 DB 에 채우므로 다시 적재해도 지우지 않는다
    written += upsert(cur, "manufacturer_offer", rows, key, fill=("product_type_codes",))
    return len(sites) + len(certs) + len(evidence) + len(reviewed), written


def load_calendar(context, cur, run_id):
    records = context.read("datasets/marketing_event_occurrences.jsonl")
    rows = stamp(context, cur, run_id, "marketing_calendar", transforms.marketing_events(records))
    key = ["event_key", "country_code", "platform", "event_year", "occurrence_no"]
    return len(records), upsert(cur, "marketing_event", rows, key)


def load_radar(context, cur, run_id):
    markets, scenarios, weeks = (
        context.read(f"mock_datasets/radar_mock_{name}.jsonl")
        for name in ("markets", "scenarios", "weeks")
    )
    scenario_rows, week_rows = transforms.radar(markets, scenarios, weeks)
    scenario_rows = stamp(context, cur, run_id, "radar_mock", scenario_rows)
    # 목업은 새 파일을 받으면 통째로 바꾼다
    cur.execute("DELETE FROM mock.radar_week")
    cur.execute("DELETE FROM mock.radar_scenario")
    key = ["country_code", "product_type_code", "scenario_code"]
    written = db.upsert(cur, "mock.radar_scenario", scenario_rows, key)
    cur.execute(
        "SELECT country_code, product_type_code, scenario_code, radar_scenario_id "
        "FROM mock.radar_scenario"
    )
    ids = {r[:3]: r[3] for r in cur.fetchall()}
    week_rows = [replace(r, "_scenario", radar_scenario_id=ids[r["_scenario"]]) for r in week_rows]
    written += db.upsert(cur, "mock.radar_week", week_rows, ["radar_scenario_id", "week_no"])
    return len(scenarios) + len(weeks), written


# 순서가 있다: 리뷰는 상품이 먼저 있어야 한다
DATASETS = {
    "customs": (load_customs, ("datasets/trade_monthly_staging.jsonl",)),
    "market_size": (
        load_market_size,
        ("datasets/market_size_staging.jsonl", "datasets/market_size_unit_candidates.jsonl"),
    ),
    "fastmoss_products": (
        load_products,
        ("datasets/product_master_staging.jsonl", "datasets/fastmoss_products_staging.jsonl"),
    ),
    "fastmoss_reviews": (
        load_reviews,
        ("datasets/consumer_review_metadata.jsonl", "datasets/product_master_staging.jsonl"),
    ),
    "manufacturers": (
        load_manufacturers,
        (
            "datasets/manufacturer_sites_staging.jsonl",
            "datasets/manufacturer_certifications_staging.jsonl",
            "datasets/manufacturer_certification_links_staging.jsonl",
            "datasets/manufacturer_manual_evidence_staging.jsonl",
            "datasets/manufacturer_reviews_staging.jsonl",
        ),
    ),
    "marketing_calendar": (load_calendar, ("datasets/marketing_event_occurrences.jsonl",)),
    "radar_mock": (
        load_radar,
        (
            "mock_datasets/radar_mock_markets.jsonl",
            "mock_datasets/radar_mock_scenarios.jsonl",
            "mock_datasets/radar_mock_weeks.jsonl",
        ),
    ),
}
