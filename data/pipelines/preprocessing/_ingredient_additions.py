"""읽고 고른 판단 표로 성분 효능·근거·별칭 추가분의 행을 만드는 함수(파일을 읽거나 쓰지 않는다)

판단은 이 폴더의 CSV에 있고 여기에는 규칙만 둔다. 모든 판단은 AI 확인이며 사람 검수 전이다.
"""

import json
import re
from collections import Counter, defaultdict
from collections.abc import Iterable

from _common import EVIDENCE_LABELS, REFER, require, table_cols
from _matching import name_key, pg_list
from _paper_library import AI_CHECKED
from _paper_text import sentence_key
from extract_papers import paper_url

SKIN_TESTS = ("사람 피부", "피부 조직·인공피부", "동물에 바름")
TEST_SUBJECTS = (*SKIN_TESTS, "세포", "시험관")  # 근거가 강한 순서. 대표 문장도 이 순서로 고른다
MIN_PAPERS = 3  # 추천에 쓰는 최소 논문 수(13_paper_effects.py와 같은 기준, 2026-12-23 사용자 결정)
# 추천에 쓰려면 있어야 하는 사람·피부조직·동물 논문 수. 1로 올리자는 제안은 사용자 결정 전이라 0
MIN_SKIN_TEST_PAPERS = 0
RECOMMENDED, REFERENCE, BANNED = (
    "추천에 쓸 수 있음",
    "참고만",
    "참고만(한국 사용 금지 성분)",
)
HOME_COUNTRY = "KR"
PROHIBITED = "prohibited"
STATUS_NAMES = {PROHIBITED: "금지", "restricted": "제한", "allowed_list": "허용 목록 한도"}
NO_REGULATION = "규제표에 행 없음(안전하다는 뜻이 아님)"
DECISIONS = ("추천 제외", "확인 필요", "조건부", "추천 가능")
NOT_REVIEWED = "AI 확인(사람 검수 전)"
CELL_ONLY = "사람·피부조직·동물 시험이 없고 세포·시험관 결과뿐"
EFFECT_BASIS = "논문 문장 확인(AI)"
EFFECT_REVIEW = "AI 확인·사람 검수 전"
ALIAS_KIND = "흔한 이름(지정)"  # 이 종류의 이름은 성분 하나만 가리켜야 한다(verify_outputs.py)
ALIAS_METHOD = "AI 확인·검수 전(2026-12-24)"
# 연결 수정제안 중 표시만 하면 되는 것 → 반영됐을 때의 relation 값
UNSURE, NOT_BODY, _ = EVIDENCE_LABELS
MARK_ACTIONS = {"이름 확인 필요로 표시": UNSURE, "본문 아님으로 표시": NOT_BODY}
LOOSE_BREAK = re.compile(r"(?<=[.!?:])\s+")
EMPTY, ONE, MANY, GROUP, ONE_OF_MANY = (
    "빈칸",
    "하나로 연결",
    "여러 성분",
    "후보 묶음",
    "하나만 나옴(여러 뜻인데 표시 없음)",
)

Row = dict[str, str]
PaperSentence = tuple[str, str]  # (논문 번호, 문장 키)


# ── 문장 찾기 ──
def _parts(sentence: str) -> Iterable[str]:
    """문장 안에서 이어진 조각. '문장 끝'은 원문 글자 그대로 남는다"""
    starts = [0, *(m.end() for m in LOOSE_BREAK.finditer(sentence))]
    ends = [*(m.start() for m in LOOSE_BREAK.finditer(sentence)), len(sentence)]
    for index, start in enumerate(starts):
        for end in ends[index:]:
            yield sentence[start:end]


def match_sentences(sentences: list[str], wanted: set[str]) -> dict[str, str]:
    """{문장 키: 원문 문장}. 그대로 없으면 '결과: …'처럼 앞뒤가 붙은 문장의 조각에서 찾는다"""
    found = {key: text for text in sentences if (key := sentence_key(text)) in wanted}
    missing = wanted - found.keys()
    if missing:
        for text in sentences:
            for part in _parts(text):
                key = sentence_key(part)
                if key in missing:
                    found.setdefault(key, part)
    return found


# ── 효능과 근거 ──
def evidence_key(row: Row) -> tuple[str, ...]:
    """같은 근거인지 보는 기준. 표시·검수 상태나 문장의 기호·띄어쓰기만 다르면 같은 근거다"""
    columns = ("evidence_type", "ingredient_id", "ingredient_b", "paper_id", "effect_code")
    return (*(row[c] for c in columns), sentence_key(row["sentence"]))


def evidence_rows(
    reviews: list[Row], sentences: dict[PaperSentence, str], ids: dict[str, str]
) -> list[Row]:
    rows = [
        {
            **dict.fromkeys(table_cols("evidence"), ""),
            "evidence_type": "efficacy",
            "ingredient_id": ids[review["inci_name"]],
            "effect_code": review["effect_code"],
            "paper_id": review["paper_id"],
            "sentence": sentences[review["paper_id"], review["sentence_key"]],
            "review_status": AI_CHECKED,
        }
        for review in reviews
    ]
    require(len({evidence_key(r) for r in rows}) == len(rows), "effect_review.csv에 같은 근거")
    return rows


def new_evidence(rows: list[Row], existing: list[Row]) -> list[Row]:
    have = {evidence_key(r) for r in existing}
    added = [r for r in rows if evidence_key(r) not in have]
    return sorted(added, key=lambda r: (r["ingredient_id"], r["effect_code"], r["paper_id"]))


def paper_row(info: Row, has_body: bool) -> Row:
    return {
        **{c: info[c] for c in ("paper_id", "title", "year", "doi", "authors", "license")},
        "has_fulltext": "true" if has_body else "false",
        "url": paper_url(info["paper_id"]),
    }


def prohibited_countries(regulations: list[Row]) -> dict[str, set[str]]:
    found = defaultdict(set)
    for row in regulations:
        if row["status"] == PROHIBITED and row["ingredient_id"]:
            found[row["ingredient_id"]].add(row["jurisdiction_code"])
    return found


def effect_stage(papers: int, skin_test_papers: int, banned: bool) -> str:
    if banned:
        return BANNED
    enough = papers >= MIN_PAPERS and skin_test_papers >= MIN_SKIN_TEST_PAPERS
    return RECOMMENDED if enough else REFERENCE


def _change(effect: str, current: list[str]) -> str:
    if effect in current:
        return "이미 있는 효능의 논문 근거 보강"
    return "다른 효능 추가" if current else "효능이 비어 있던 성분"


def effect_row(
    ingredient: Row, effect: str, reviews: list[Row], sentence: str, banned_in: set[str]
) -> Row:
    """성분·효능 짝 하나. reviews는 근거가 강한 순서로 정렬된 그 짝의 판단"""
    papers = list(dict.fromkeys(r["paper_id"] for r in reviews))
    tests = Counter(r["test_subject"] for r in reviews)
    skin_tests = sum(tests[t] for t in SKIN_TESTS)
    current = pg_list(ingredient["effect_codes"])
    notes = [] if skin_tests else [CELL_ONLY]
    if banned_in:
        notes.append("사용 금지: " + ", ".join(sorted(banned_in)))
    return {
        "성분 ID": ingredient["ingredient_id"],
        "성분(INCI)": ingredient["inci_name"],
        "한글명": ingredient["name_ko"],
        "핵심 성분": "예" if ingredient["is_core"] == "true" else "",
        "효능": effect,
        "단계": effect_stage(len(papers), skin_tests, HOME_COUNTRY in banned_in),
        "논문 수": str(len(papers)),
        "구분": _change(effect, current),
        "지금 효능": ", ".join(current),
        "근거 종류": "논문(AI 확인)",
        **{test: str(tests[test] or "") for test in TEST_SUBJECTS},
        "주의": " / ".join(notes),
        "근거 문장": sentence,
        "논문 번호": "; ".join(papers),
        "확인 방법": NOT_REVIEWED,
    }


def effect_rows(
    reviews: list[Row],
    sentences: dict[PaperSentence, str],
    ingredients: dict[str, Row],
    banned: dict[str, set[str]],
) -> list[Row]:
    """ingredients는 {INCI: 성분 행}"""
    pairs = defaultdict(list)
    for review in reviews:
        require(review["test_subject"] in TEST_SUBJECTS, ("모르는 시험 종류", review))
        pairs[review["inci_name"], review["effect_code"]].append(review)
    rows = []
    for (inci, effect), group in pairs.items():
        group.sort(key=lambda r: (TEST_SUBJECTS.index(r["test_subject"]), r["paper_id"]))
        ingredient = ingredients[inci]
        sentence = sentences[group[0]["paper_id"], group[0]["sentence_key"]]
        banned_in = banned.get(ingredient["ingredient_id"], set())
        rows.append(effect_row(ingredient, effect, group, sentence, banned_in))
    return sorted(
        rows, key=lambda r: (r["단계"] != RECOMMENDED, -int(r["논문 수"]), r["성분(INCI)"])
    )


# ── 이름 ──
def alias_ids(aliases: Iterable[Row]) -> dict[str, set[str]]:
    """{비교 키: 성분 번호들}"""
    found = defaultdict(set)
    for row in aliases:
        found[row["alias_key"]].add(row["ingredient_id"])
    return found


def alias_rows(names: list[Row], ids: dict[str, str], taken: dict[str, set[str]]) -> list[Row]:
    """이미 같은 성분으로 이어진 이름은 빼고, 다른 성분의 이름과 겹치면 멈춘다"""
    rows, used = [], {}
    for name in names:
        key, ingredient_id = name_key(name["alias"]), ids[name["inci_name"]]
        owners = taken.get(key, set()) | ({used[key]} if key in used else set())
        require(owners <= {ingredient_id}, ("다른 성분도 쓰는 이름", name, owners))
        if owners:
            continue
        used[key] = ingredient_id
        rows.append(
            {
                "ingredient_id": ingredient_id,
                "alias_key": key,
                "alias": name["alias"],
                "lang": "ko" if re.search("[가-힣]", name["alias"]) else "en",
                "kind": ALIAS_KIND,
                "method": ALIAS_METHOD,
            }
        )
    return rows


def group_ids(groups: list[Row], ids: dict[str, str]) -> dict[str, list[str]]:
    """{비교 키: 후보 성분 번호들}. 뜻이 여럿인 이름을 하나로 정하지 않고 후보로 보여 준다"""
    found = defaultdict(list)
    for group in groups:
        found[name_key(group["name"])].append(ids[group["inci_name"]])
    return found


def group_rows(
    groups: list[Row], ingredients: dict[str, Row], names: dict[str, str], taken: dict[str, set]
) -> list[Row]:
    rows, order = [], Counter()
    for group in groups:
        name, ingredient = group["name"], ingredients[group["inci_name"]]
        key = name_key(name)
        order[name] += 1
        rows.append(
            {
                "검색 이름": name,
                "검색 키": key,
                "묶음 종류": group["group_kind"],
                "순서": str(order[name]),
                "후보 성분 ID": ingredient["ingredient_id"],
                "후보 INCI": ingredient["inci_name"],
                "후보 한글명": ingredient["name_ko"],
                "지금 연결된 성분": "; ".join(names[i] for i in sorted(taken.get(key, ()))),
                "안내": group["note"],
                "확인 방법": NOT_REVIEWED,
            }
        )
    return rows


def _found_state(found: set[str]) -> str:
    if not found:
        return EMPTY
    return ONE if len(found) == 1 else MANY


def _match_state(found: set[str], expected: set[str]) -> str:
    if not found:
        return EMPTY
    return "맞음" if found & expected else "확인 필요"


def search_rows(
    queries: list[Row],
    before: dict[str, set[str]],
    added: dict[str, set[str]],
    groups: dict[str, list[str]],
    names: dict[str, str],
) -> list[Row]:
    """검색어마다 추가 전후에 이어지는 성분. 기대 성분이 적힌 검색어는 맞게 이어졌는지도 적는다"""

    def join(ids: Iterable[str]) -> str:
        return "; ".join(names[i] for i in sorted(ids))

    ids = {name: ingredient_id for ingredient_id, name in names.items()}
    rows = []
    for query in queries:
        key = name_key(query["query"])
        old, group = before.get(key, set()), set(groups.get(key, ()))
        new = group or old | added.get(key, set())
        old_state = ONE_OF_MANY if len(group) > 1 and len(old) == 1 else _found_state(old)
        row = {
            "검색어": query["query"],
            "전 상태": old_state,
            "전 연결 성분": join(old),
            "후 상태": GROUP if group else _found_state(new),
            "후 연결 성분": join(new),
        }
        if query["expected_inci"]:
            wanted = [n.strip().upper() for n in query["expected_inci"].split(";")]
            expected = {ids[n] for n in wanted if n in ids}
            row["기대 성분"] = query["expected_inci"]
            row["전 판정"] = _match_state(old, expected)
            row["후 판정"] = _match_state(new, expected)
        rows.append(row)
    return rows


# ── 추천 판정·근거 없음·연결 수정 ──
def regulation_summary(rows: list[Row]) -> str:
    parts = []
    for row in rows:
        limit = row["leave_on_max_pct"] or row["max_conc_pct"]
        status = STATUS_NAMES.get(row["status"], row["status"])
        parts.append(f"{row['jurisdiction_code']} {status}" + (f" {limit}%" if limit else ""))
    return " / ".join(dict.fromkeys(parts)) or NO_REGULATION


def recommendation_rows(
    reviews: list[Row], ingredients: dict[str, Row], regulations: list[Row]
) -> list[Row]:
    by_ingredient = defaultdict(list)
    for row in regulations:
        by_ingredient[row["ingredient_id"]].append(row)
    rows = []
    for review in sorted(reviews, key=lambda r: DECISIONS.index(r["decision"])):
        ingredient = ingredients[review["inci_name"]]
        rows.append(
            {
                "성분 ID": ingredient["ingredient_id"],
                "성분(INCI)": ingredient["inci_name"],
                "한글명": ingredient["name_ko"],
                "어디서 봄": review["review_scope"],
                "지금 효능": ", ".join(pg_list(ingredient["effect_codes"])),
                "판정": review["decision"],
                "이유": review["reason"],
                "나라별 규제(regulations.csv)": regulation_summary(
                    by_ingredient[ingredient["ingredient_id"]]
                ),
                "근거": review["basis"],
                "확인 방법": NOT_REVIEWED,
            }
        )
    return rows


def official_functions(cosing: Iterable[Row]) -> dict[str, str]:
    """{INCI: CosIng 기능}. 두 파일의 이름 열이 다르고 이름이 빈 행이 있다"""
    found = {}
    for row in cosing:
        name = row.get("inci_cosing") or row.get("inci")
        if name:
            found[name.upper()] = row["functions"]
    return found


def not_found_row(search: Row, ingredient: Row, functions: dict[str, str]) -> Row:
    basis = json.loads(ingredient["effect_basis"] or "{}")
    official = "; ".join(
        f"{effect}: {', '.join(value['근거'])}"
        for effect, value in basis.items()
        if effect != REFER
    )
    conclusion = "논문 근거 없음 · 공식 기능 자료 있음"
    if not official:
        conclusion = "논문 근거 없음 · 공식 자료로도 효능을 정할 수 없음"
        broad = functions.get(ingredient["inci_name"])
        official = f"CosIng {broad} (너무 넓은 말이라 우리 효능으로 바꿀 수 없음)" if broad else ""
    return {
        "성분 ID": ingredient["ingredient_id"],
        "성분(INCI)": ingredient["inci_name"],
        "한글명": ingredient["name_ko"],
        "지금 효능": ", ".join(pg_list(ingredient["effect_codes"])),
        "결론": conclusion,
        "공식 기능 자료": official,
        "검색어": search["search_terms"],
        "제목·초록 검색 수": search["abstract_hits"],
        "본문 전체 검색 수": search["body_hits"],
        "검색 조건": (
            "Europe PMC, 2023~2026, CC BY·CC0, 피부·화장품 낱말 포함"
            "(제목·초록 검색에는 효능 낱말도 포함)"
        ),
        "채택하지 않은 까닭": search["reason"],
        "검색일": search["searched_on"],
        "확인 방법": NOT_REVIEWED,
    }


def link_rows(
    reviews: list[Row], evidence: list[Row], ingredients: dict[str, Row], ids: dict[str, str]
) -> tuple[list[Row], int, int]:
    """(연결 수정제안, 이미 표시된 행 수, 근거표에서 찾지 못한 판단 수)

    줄 번호는 지금 근거표의 파일 줄(머리글이 1)이다.
    """
    names = {r["ingredient_id"]: r["inci_name"] for r in ingredients.values()}
    lines = defaultdict(list)
    for line, row in enumerate(evidence, start=2):
        pair = (names[row["ingredient_id"]], names.get(row["ingredient_b"], ""))
        source = (row["paper_id"], row["evidence_type"], row["effect_code"])
        lines[(*source, *pair, sentence_key(row["sentence"]))].append((line, row))
    key_columns = "paper_id evidence_type effect_code inci_name inci_name_b sentence_key".split()
    rows, marked, unmatched = [], 0, 0
    for review in reviews:
        matched = lines.get(tuple(review[c] for c in key_columns), [])
        unmatched += not matched
        targets = [t for t in review["inci_to"].split(";") if t]
        for line, row in matched:
            if row["relation"] and row["relation"] == MARK_ACTIONS.get(review["action"]):
                marked += 1
                continue
            now = ingredients[names[row[review["column"]]]]
            rows.append(
                {
                    "evidence_행번호": str(line),
                    "고칠 칸": review["column"],
                    **{c: row[c] for c in ("paper_id", "evidence_type", "effect_code")},
                    "지금 relation": row["relation"],
                    "지금 성분 ID": now["ingredient_id"],
                    "지금 INCI": now["inci_name"],
                    "지금 성분명": now["name_ko"],
                    "제안": review["action"],
                    "제안 성분 ID": ";".join(ids[t] for t in targets),
                    "제안 INCI": review["inci_to"],
                    "이유": review["reason"],
                    "확신": review["confidence"],
                    "문장": row["sentence"],
                    "확인 방법": NOT_REVIEWED,
                }
            )
    rows.sort(key=lambda r: (r["지금 INCI"], r["제안"], int(r["evidence_행번호"])))
    return rows, marked, unmatched


# ── 정리 파일에 붙이기 ──
def add_effect(ingredient: Row, addition: Row) -> None:
    """추천 단계는 effect_codes에도, 참고 단계는 effect_basis의 '_참고'에만 적는다"""
    effect = addition["효능"]
    codes = pg_list(ingredient["effect_codes"])
    basis = json.loads(ingredient["effect_basis"] or "{}")
    detail = {
        "근거": [EFFECT_BASIS],
        "논문 수": int(addition["논문 수"]),
        "검수": EFFECT_REVIEW,
    }
    if addition["단계"] != RECOMMENDED:
        basis.setdefault(REFER, {}).setdefault(effect, detail)
    elif effect not in codes:
        codes.append(effect)
        basis[effect] = detail
        ingredient["effect_codes"] = "{" + ",".join(f'"{code}"' for code in codes) + "}"
    ingredient["effect_basis"] = json.dumps(basis, ensure_ascii=False)
