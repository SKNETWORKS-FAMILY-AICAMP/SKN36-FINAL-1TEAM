"""적재 전 검사. 새 파일이 이상하면 DB 를 바꾸기 전에 멈춘다.

1. 파일이나 필요한 열이 없다
2. 전체나 관할별 규제 건수가 지난번보다 5% 넘게 줄었다 (확인했다면 --accept-decrease 로 넘긴다)
3. DB 에 있던 관할의 규제가 0건이다
4. DB 의 성분 번호가 사라지거나 다른 번호로 바뀌었다
"""

import csv
from collections import Counter

from data.pipelines.ingredient_preprocessing.common.normalization import norm

from . import transforms

MAX_DECREASE = 0.05

REQUIRED_COLUMNS = {
    "ingredient.csv": "ingredient_id name_ko name_en cas_no cas_source kcia_code "
    "mfds_regl_code origin_note match_status",
    "ingredient_alias.csv": "ingredient_id alias lang source_id",
    "ingredient_id_registry.csv": "ingredient_id key",
    "ingredient_matches.csv": "match_method name_ko name_en ingredient_id",
    "regulation.csv": "ingredient_id original_region source_id reference type judgement "
    "substance_name cas_no max_concentration product_scope conditions as_of match_method "
    "review_status source_file",
    "ad_rule.csv": "approve country_codes category judgement summary_ko quote_original "
    "quote_found note source_file",
    "trend.csv": "request_id keyword week_start language country_code value",
    "trend_region.csv": "request_id country_code keyword value",
    "product.csv": "product_id barcode name brand all_types countries last_modified",
    "product_ingredient.csv": "product_id position raw_name ingredient_id match_method",
}


def missing_inputs(context, files):
    problems = []
    for name in files:
        try:
            path = context.path(name)
        except FileNotFoundError:
            problems.append(f"{name}: 파일이 없습니다")
            continue
        with path.open(encoding="utf-8-sig", newline="") as handle:
            header = next(csv.reader(handle), [])
        absent = [c for c in REQUIRED_COLUMNS[name].split() if c not in header]
        if absent:
            problems.append(f"{name}: 열이 없습니다: {', '.join(absent)}")
    return problems


def decreased(label, new, old):
    """old 가 0 이면 처음 적재다."""
    if old and new < old * (1 - MAX_DECREASE):
        return [f"{label}: {old:,}건에서 {new:,}건으로 줄었습니다"]
    return []


def lost_jurisdictions(new, old):
    return [f"규제: {code} 관할이 0건입니다" for code in sorted(set(old) - set(new))]


def shrunk_jurisdictions(new, old):
    """전체 건수에 묻히는 한 관할의 감소를 찾는다. 0건은 lost_jurisdictions 가 본다."""
    count = Counter(new)
    return [
        problem
        for code in sorted(old)
        if count[code]
        for problem in decreased(f"{code} 규제", count[code], old[code])
    ]


def changed_ids(master, existing):
    """existing 은 DB 의 (성분 번호, 국문명). 사라진 번호와 이름이 옮겨 간 번호를 찾는다."""
    current = {r["ingredient_id"] for r in master}
    by_name = {}
    for row in master:
        by_name.setdefault(norm(row["name_ko"]), set()).add(row["ingredient_id"])
    gone = sorted(i for i, _ in existing if i not in current)
    moved = sorted((i, name) for i, name in existing if i not in by_name.get(norm(name), {i}))
    problems = []
    if gone:
        problems.append(f"성분 번호 {len(gone):,}개가 사라졌습니다: {', '.join(gone[:5])}")
    if moved:
        sample = ", ".join(f"{name}({i})" for i, name in moved[:5])
        problems.append(f"성분 {len(moved):,}개의 번호가 바뀌었습니다: {sample}")
    return problems


def one(cur, query, *params):
    cur.execute(query, params)
    row = cur.fetchone()
    return (row[0] or 0) if row else 0


def last_input_count(cur, code):
    return one(
        cur,
        "SELECT input_count FROM pipeline_run WHERE dataset_code = %s AND stage = 'load' "
        "AND status = 'success' ORDER BY pipeline_run_id DESC LIMIT 1",
        code,
    )


def run_checks(context, cur, datasets):
    """(멈춰야 하는 문제, 건수 감소). datasets 는 {이름: 입력 파일 목록}. DB 는 읽기만 한다."""
    blocking = missing_inputs(context, [n for files in datasets.values() for n in files])
    if blocking:
        return blocking, []
    decreases = []
    if "ingredient" in datasets:
        master = context.read("ingredient.csv")
        _, aliases = transforms.ingredients(master, context.read("ingredient_alias.csv"))
        cur.execute("SELECT ingredient_id, name_ko FROM ingredient")
        existing = cur.fetchall()
        blocking += changed_ids(master, existing)
        decreases += decreased("성분", len(master), len(existing))
        old = one(cur, "SELECT count(*) FROM ingredient_alias")
        decreases += decreased("성분 별칭", len(aliases), old)
    if "regulation" in datasets:
        rows = transforms.regulations(context.read("regulation.csv"))
        cur.execute(
            "SELECT jurisdiction_code, count(*) FROM ingredient_regulation "
            "WHERE is_current GROUP BY 1"
        )
        old = dict(cur.fetchall())
        codes = [r["jurisdiction_code"] for r in rows]
        blocking += lost_jurisdictions(codes, old)
        decreases += shrunk_jurisdictions(codes, old)
        decreases += decreased("규제", len(rows), sum(old.values()))
    if "ad_rule" in datasets:
        rows = transforms.ad_rules(context.read("ad_rule.csv"))
        old = one(cur, "SELECT count(*) FROM ad_expression_rule")
        decreases += decreased("광고 표현", len(rows), old)
    # 검색 관심도와 참고 제품은 DB 에 쌓이므로 지난번에 읽은 건수와 비교한다
    for code, label in (("trend", "검색 관심도"), ("reference_product", "참고 제품")):
        if code in datasets:
            new = sum(len(context.read(name)) for name in datasets[code])
            decreases += decreased(label, new, last_input_count(cur, code))
    return blocking, decreases
