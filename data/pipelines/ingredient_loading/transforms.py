"""전처리 CSV 를 통합 ERD v5 의 표 행으로 바꾼다. DB 에 접속하지 않는다.

규칙의 근거는 docs/architecture/integrated-erd/09-postgresql-tables.md 이고,
행 수의 기준은 06-dataset-validation.md 이다.
"""

import datetime
import hashlib
import re

from data.pipelines.ingredient_preprocessing.common.normalization import norm

JURISDICTION = {
    "EU": "EU",
    "유럽": "EU",
    "ASEAN": "ASEAN",
    "아세안": "ASEAN",
    "일본": "JP",
    "JP": "JP",
    "미국": "US",
    "US": "US",
    "GB": "GB",
    "MX": "MX",
}
AD_BLOCS = {
    frozenset("VN ID TH MY SG PH".split()): "ASEAN",
    frozenset("FR DE IT ES".split()): "EU",
}
JUDGEMENT = {"사용 불가": "prohibited", "주의": "caution", "사용 가능 예시": "allowed_example"}
# moisturizer 를 크림으로 볼지는 팀 합의 전이라 유형을 비워 둔다
TREND_TYPES = {"serum": "serum", "toner": "toner"}


def split_list(value):
    return [part.strip() for part in value.split("|") if part.strip()] or None


def blank(value):
    return value if value != "" else None


def md5(*parts):
    return hashlib.md5("\x1f".join(parts).encode("utf-8")).hexdigest()


def ingredients(master, aliases):
    """(성분 행, 별칭 행). 별칭은 (성분, 비교값)마다 하나이고 대표 이름과 같은 것은 뺀다."""
    synonyms, alias_rows, seen = {}, [], set()
    names = {r["ingredient_id"]: {norm(r["name_ko"]), norm(r["name_en"])} for r in master}
    for alias in aliases:
        ingredient_id = alias["ingredient_id"]
        if alias["lang"] == "mixed":
            synonyms.setdefault(ingredient_id, []).append(alias["alias"])
            continue
        key = norm(alias["alias"])
        if not key or key in names[ingredient_id] or (ingredient_id, key) in seen:
            continue
        seen.add((ingredient_id, key))
        alias_rows.append(
            {
                "ingredient_id": ingredient_id,
                "alias": alias["alias"],
                "alias_key": key,
                "lang": alias["lang"],
                "source_id": alias["source_id"],
            }
        )
    rows = [
        {
            "ingredient_id": r["ingredient_id"],
            "name_ko": r["name_ko"],
            "name_en": blank(r["name_en"]),
            "cas_nos": split_list(r["cas_no"]),
            "cas_source": blank(r["cas_source"]),
            "kcia_codes": split_list(r["kcia_code"]),
            "mfds_regl_codes": split_list(r["mfds_regl_code"]),
            "description_ko": blank(r["origin_note"]),
            "synonym_text": "\n".join(synonyms.get(r["ingredient_id"], [])) or None,
            "is_restricted_only": r["match_status"] == "unmatched",
        }
        for r in master
    ]
    return rows, alias_rows


def merges(registry, master, matches):
    """등록부에만 남은 옛 번호를 사람이 승인한 새 번호에 잇는다."""
    current = {r["ingredient_id"] for r in master}
    approved = {
        f"limit:{norm(r['name_ko'])}|{norm(r['name_en'])}": r
        for r in matches
        if r["match_method"] == "cas_approved"
    }
    rows = []
    for entry in registry:
        if entry["ingredient_id"] in current:
            continue
        match = approved.get(entry["key"])
        if match is None:
            raise ValueError(f"합친 근거를 찾지 못한 옛 번호: {entry['ingredient_id']}")
        rows.append(
            {
                "old_ingredient_id": entry["ingredient_id"],
                "ingredient_id": match["ingredient_id"],
                "merge_basis": "cas_approved",
            }
        )
    return rows


def regulations(records):
    """국가별로 펼쳐진 행을 관할 단위 조항으로 묶는다. 성분에 연결되지 않은 조항은 뺀다."""
    rows = {}
    for r in records:
        if not r["ingredient_id"]:
            continue
        jurisdiction = JURISDICTION[r["original_region"]]
        key = md5(
            jurisdiction,
            *(
                r[name]
                for name in (
                    "ingredient_id",
                    "source_id",
                    "reference",
                    "type",
                    "judgement",
                    "substance_name",
                    "cas_no",
                    "max_concentration",
                    "product_scope",
                    "conditions",
                    "as_of",
                )
            ),
        )
        rows.setdefault(
            key,
            {
                "content_key": key,
                "ingredient_id": r["ingredient_id"],
                "jurisdiction_code": jurisdiction,
                "list_type": r["type"],
                "needs_verification": r["judgement"] == "확인 필요",
                "substance_name": r["substance_name"],
                "cas_text": blank(r["cas_no"]),
                "max_concentration": blank(r["max_concentration"]),
                "product_scope": blank(r["product_scope"]),
                "conditions": blank(r["conditions"]),
                "reference": blank(r["reference"]),
                "match_method": r["match_method"],
                "source_as_of": blank(r["as_of"]),
                "review_status": r["review_status"],
                "is_current": True,
                "source_id": r["source_id"],
                "source_file": r["source_file"],
            },
        )
    return list(rows.values())


def ad_jurisdiction(country_codes):
    codes = frozenset(country_codes.split("|"))
    if len(codes) == 1:
        return next(iter(codes))
    return AD_BLOCS[codes]


def ad_rules(records):
    """사람이 approve=Y 로 승인한 규칙만."""
    rows = []
    for r in records:
        if r["approve"] != "Y":
            continue
        page = re.fullmatch(r"이미지 (\d+)쪽", r["quote_found"])
        rows.append(
            {
                "jurisdiction_code": ad_jurisdiction(r["country_codes"]),
                "category": r["category"],
                "judgement": JUDGEMENT[r["judgement"]],
                "summary_ko": r["summary_ko"],
                "quote_original": r["quote_original"],
                "source_page": int(page[1]) if page else None,
                "note": blank(r["note"]),
                "source_file": r["source_file"],
            }
        )
    return rows


def trends(weekly, by_region, region_period):
    """주별 제품 검색어와 국가별 고민 검색어. region_period 는 (조회 시작일, 종료일)."""
    rows = []
    # 현지어 검색어의 유형은 같은 요청 안의 순서(serum, toner, moisturizer)로 알 수 있다
    order = {}
    for r in weekly:
        terms = order.setdefault(r["request_id"], [])
        if r["keyword"] not in terms:
            terms.append(r["keyword"])
    positions = ["serum", "toner", "moisturizer"]
    for r in weekly:
        start = datetime.date.fromisoformat(r["week_start"])
        if r["language"] == "en":
            kind = r["keyword"]
        else:
            kind = positions[order[r["request_id"]].index(r["keyword"])]
        rows.append(
            {
                "request_key": r["request_id"],
                "country_code": r["country_code"],
                "keyword": r["keyword"],
                "keyword_lang": r["language"],
                "keyword_kind": "product",
                "product_type_code": TREND_TYPES.get(kind),
                "period_start": start,
                "period_end": start + datetime.timedelta(days=6),
                "value": int(r["value"]),
            }
        )
    for r in by_region:
        rows.append(
            {
                "request_key": r["request_id"],
                "country_code": r["country_code"],
                "keyword": r["keyword"],
                "keyword_lang": "en",
                "keyword_kind": "concern",
                "product_type_code": None,
                "period_start": region_period[0],
                "period_end": region_period[1],
                "value": int(r["value"]),
            }
        )
    return rows


def reference_products(products, product_ingredients):
    """(제품 행, 전성분 행). 열쇠는 바코드다."""
    barcodes = {r["product_id"]: r["barcode"] for r in products}
    rows = [
        {
            "barcode": r["barcode"],
            "name": blank(r["name"]),
            "brand": blank(r["brand"]),
            "product_type_codes": split_list(r["all_types"]),
            "country_codes": split_list(r["countries"]),
            "source_modified_on": blank(r["last_modified"]),
        }
        for r in products
    ]
    ingredient_rows = [
        {
            "barcode": barcodes[r["product_id"]],
            "position": int(r["position"]),
            "raw_name": r["raw_name"],
            "ingredient_id": blank(r["ingredient_id"]),
            "match_method": r["match_method"],
        }
        for r in product_ingredients
    ]
    return rows, ingredient_rows
