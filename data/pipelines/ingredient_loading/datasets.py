"""박소희 담당 데이터셋 5종의 적재 순서와 방법."""

import csv
import datetime
import hashlib
import json

from data.pipelines.ingredient_preprocessing.common.folders import latest

from . import db, transforms

csv.field_size_limit(10**8)

# (이름, 제공 기관, 방식, 갱신 주기). 이용 허용 여부는 확인된 것만 true 로 넣는다
SOURCES = {
    "MFDS_INGR": ("식약처 화장품 원료성분", "식품의약품안전처", "api", "monthly"),
    "MFDS_LIMIT": ("식약처 사용제한 원료", "식품의약품안전처", "api", "monthly"),
    "KCIA_DICT": ("대한화장품협회 성분사전", "대한화장품협회", "web", "irregular"),
    "COSING": ("EU CosIng 부속서", "European Commission", "file", "irregular"),
    "UK_LEGIS": ("영국 1223/2009 부속서", "legislation.gov.uk", "file", "irregular"),
    "MX_DOF": ("멕시코 DOF 2010 고시와 2014 개정", "DOF", "file", "irregular"),
    "US_CFR": ("미국 21 CFR", "eCFR", "file", "irregular"),
    "ASEAN_ACD": ("ASEAN 화장품 지침 부속서", "ASEAN", "file", "irregular"),
    "AD_CLAIMS": ("국가별 광고 표현 원문", "국가별 규제 기관", "file", "irregular"),
    "GOOGLE_TRENDS": ("Google Trends", "Google (SerpApi)", "api", "monthly"),
    "OBF": ("Open Beauty Facts", "Open Beauty Facts", "file", "irregular"),
}
OPEN_SOURCES = {"MFDS_INGR", "MFDS_LIMIT"}  # 이용허락범위 제한 없음
TERMS = {
    "KCIA_DICT": "이용 조건 확인 필요",
    "COSING": "이용 조건 확인 필요",
    "GOOGLE_TRENDS": "SerpApi 이용약관 확인 필요",
    "OBF": "ODbL",
}


class Context:
    """한 번의 적재에서 쓰는 데이터 폴더와 원본 번호 캐시."""

    def __init__(self, root):
        self.root = root
        self._files = {}

    def path(self, name):
        """평면 배치(전처리/)를 우선하고, 없으면 가장 최근 날짜의 전달 폴더에서 읽는다."""
        flat = self.root / "전처리" / name
        if flat.is_file():
            return flat
        dated = sorted((self.root / "전처리" / "전달").glob(f"*/{name}"))
        if not dated:
            raise FileNotFoundError(f"전처리 결과가 없습니다: {name}")
        return dated[-1]

    def read(self, name):
        with self.path(name).open(encoding="utf-8-sig", newline="") as handle:
            return list(csv.DictReader(handle))

    def relative(self, name):
        return self.path(name).relative_to(self.root).as_posix()

    def version(self, *names):
        digest = hashlib.sha256()
        for name in names:
            digest.update(db.file_sha256(self.path(name)).encode())
        return digest.hexdigest()

    def file_id(self, cur, source_code, relative_path):
        if (source_code, relative_path) not in self._files:
            name, provider, kind, cycle = SOURCES[source_code]
            allow = True if source_code in OPEN_SOURCES else None
            source_id = db.register_source(
                cur,
                {
                    "source_code": source_code,
                    "name": name,
                    "provider": provider,
                    "source_kind": kind,
                    "update_cycle": cycle,
                    "allow_display": allow,
                    "allow_training": allow,
                    "allow_rag": allow,
                    "terms_note": "이용허락범위 제한 없음" if allow else TERMS.get(source_code),
                },
            )
            self._files[source_code, relative_path] = db.register_file(
                cur, source_id, self.root, relative_path
            )
        return self._files[source_code, relative_path]

    def forget_files(self):
        """트랜잭션이 되돌아가면 캐시한 번호도 버린다."""
        self._files.clear()


def stamp(rows, **values):
    return [{**row, **values} for row in rows]


def load_ingredient(context, cur, run_id):
    master = context.read("ingredient.csv")
    aliases = context.read("ingredient_alias.csv")
    rows, alias_rows = transforms.ingredients(master, aliases)
    merge_rows = transforms.merges(
        context.read("ingredient_id_registry.csv"), master, context.read("ingredient_matches.csv")
    )
    cur.execute(
        "SELECT ingredient_id FROM ingredient WHERE ingredient_id = ANY(%s)",
        ([r["old_ingredient_id"] for r in merge_rows],),
    )
    stale = [r[0] for r in cur.fetchall()]
    if stale:
        # 규제 연결을 새 번호로 옮기는 일은 아직 자동화하지 않았다
        raise ValueError(f"DB 에 남아 있는 성분을 합치려 합니다. 직접 확인하세요: {stale[:5]}")

    master_file = context.file_id(cur, "MFDS_INGR", context.relative("ingredient.csv"))
    alias_file = context.file_id(cur, "KCIA_DICT", context.relative("ingredient_alias.csv"))
    rows = stamp(rows, source_file_id=master_file, load_run_id=run_id)
    for row in alias_rows:
        del row["source_id"]
    alias_rows = stamp(alias_rows, source_file_id=alias_file, load_run_id=run_id)

    keep = ("load_run_id", "source_file_id")
    written = db.upsert(cur, "ingredient", rows, ["ingredient_id"], keep=keep)
    written += db.upsert(
        cur, "ingredient_merge", stamp(merge_rows, load_run_id=run_id), ["old_ingredient_id"]
    )
    db.delete_missing(
        cur, "ingredient_alias", alias_rows, ["ingredient_id", "alias_key"], "ingredient_id"
    )
    written += db.upsert(
        cur, "ingredient_alias", alias_rows, ["ingredient_id", "alias_key"], keep=keep
    )
    return len(master) + len(aliases), written


def load_regulation(context, cur, run_id):
    records = context.read("regulation.csv")
    rows = []
    for row in transforms.regulations(records):
        source_id, path = row.pop("source_id"), row.pop("source_file")
        rows.append(
            {
                **row,
                "source_file_id": context.file_id(cur, source_id, path),
                "load_run_id": run_id,
            }
        )
    written = db.upsert(
        cur, "ingredient_regulation", rows, ["content_key"], keep=("load_run_id", "source_file_id")
    )
    # 사라진 조항은 지우지 않고 현재 목록에서만 뺀다
    cur.execute(
        "UPDATE ingredient_regulation SET is_current = false "
        "WHERE is_current AND NOT content_key = ANY(%s)",
        ([r["content_key"] for r in rows],),
    )
    return len(records), written + cur.rowcount


def load_ad_rule(context, cur, run_id):
    records = context.read("ad_rule.csv")
    rows = []
    for row in transforms.ad_rules(records):
        path = row.pop("source_file")
        rows.append(
            {
                **row,
                "source_file_id": context.file_id(cur, "AD_CLAIMS", path),
                "load_run_id": run_id,
            }
        )
    key = ["jurisdiction_code", "quote_original"]
    written = db.upsert(
        cur, "ad_expression_rule", rows, key, keep=("load_run_id", "source_file_id")
    )
    # 승인이 취소된 규칙은 화면에 남으면 안 된다
    cur.execute(
        "DELETE FROM ad_expression_rule WHERE NOT (jurisdiction_code || chr(31) || quote_original)"
        " = ANY(%s)",
        ([f"{r['jurisdiction_code']}\x1f{r['quote_original']}" for r in rows],),
    )
    return len(records), written + cur.rowcount


def trend_folder(context):
    return latest(context.root / "GoogleTrends")


def load_trend(context, cur, run_id):
    weekly, by_region = context.read("trend.csv"), context.read("trend_region.csv")
    folder = trend_folder(context)
    sample = folder / f"{by_region[0]['request_id']}.json"
    period = json.loads(sample.read_text(encoding="utf-8"))["search_parameters"]["date"].split()
    period = tuple(datetime.date.fromisoformat(day) for day in period)
    rows = []
    for row in transforms.trends(weekly, by_region, period):
        path = (folder / f"{row['request_key']}.json").relative_to(context.root).as_posix()
        rows.append(
            {
                **row,
                "source_file_id": context.file_id(cur, "GOOGLE_TRENDS", path),
                "load_run_id": run_id,
            }
        )
    # 값은 요청 묶음 안에서만 비교할 수 있어 묶음 단위로 교체한다
    cur.execute(
        "DELETE FROM search_interest WHERE request_key = ANY(%s)",
        (sorted({r["request_key"] for r in rows}),),
    )
    written = db.upsert(
        cur, "search_interest", rows, ["request_key", "country_code", "keyword", "period_start"]
    )
    return len(weekly) + len(by_region), written


def load_reference_product(context, cur, run_id):
    products = context.read("product.csv")
    ingredients = context.read("product_ingredient.csv")
    rows, ingredient_rows = transforms.reference_products(products, ingredients)
    file_id = context.file_id(cur, "OBF", context.relative("product.csv"))
    rows = stamp(rows, source_file_id=file_id, load_run_id=run_id)
    written = db.upsert(
        cur, "reference_product", rows, ["barcode"], keep=("load_run_id", "source_file_id")
    )
    db.delete_missing(
        cur, "reference_product_ingredient", ingredient_rows, ["barcode", "position"], "barcode"
    )
    written += db.upsert(
        cur, "reference_product_ingredient", ingredient_rows, ["barcode", "position"], keep=()
    )
    return len(products) + len(ingredients), written


# 순서가 있다: 성분이 먼저 있어야 규제·전성분이 참조할 수 있다
DATASETS = {
    "ingredient": (
        load_ingredient,
        (
            "ingredient.csv",
            "ingredient_alias.csv",
            "ingredient_id_registry.csv",
            "ingredient_matches.csv",
        ),
    ),
    "regulation": (load_regulation, ("regulation.csv",)),
    "ad_rule": (load_ad_rule, ("ad_rule.csv",)),
    "trend": (load_trend, ("trend.csv", "trend_region.csv")),
    "reference_product": (load_reference_product, ("product.csv", "product_ingredient.csv")),
}
