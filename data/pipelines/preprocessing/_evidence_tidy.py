"""근거 문장 정리와 성분별 판정 (26_evidence_tidy·27_evidence_labels가 쓰는 순수 함수).

- 문장 앞에 붙은 초록 머리말과 뒤에 붙은 다음 절 번호를 뗀다. 문장 속 글자는 바꾸지 않는다.
- 같은 논문에서 빈칸·문장 부호만 다른 문장은 한 행만 남긴다.
  숫자가 하나라도 다르면 다른 문장이다.
- 효능만 다른 행에 같은 문장이 다른 부호로 적혀 있으면 먼저 나온 표기로 맞춘다(행은 빼지 않는다).
- evidence_row_labels.csv: 한 문장에 성분이 여럿일 때 성분마다 다른 판정(정리 뒤 문장으로 찾음)
행을 빼거나 값을 바꾸는 표는 evidence_fixes.csv와 형식이 같아
_evidence_reading.apply_fixes를 그대로 쓴다.
"""

import re
from collections import defaultdict
from functools import cache

from _common import require
from _evidence_reading import is_target

Row = dict[str, str]
SAME = ("evidence_type", "ingredient_id", "ingredient_b", "effect_code", "conc_pct", "paper_id")
SPELLING_SCOPE = ("evidence_type", "ingredient_id", "paper_id")
LABEL_FIELDS = (
    "finding_type",
    "result_direction",
    "test_subject",
    "test_route",
    "problems",
    "note",
)
TITLES = (
    r"(?:Background|Introduction|Objectives?|Aims?|Purpose|Methods?|Results|Findings|Discussion"
    r"|Conclusions?)(?: and [Aa]ims?)?"
)
ABSTRACT = r"(?:ABSTRACT|Abstract)\s*(?=[A-Z])"
# 문장에 바로 이어 붙은 머리말만 뗀다. 'Results: …'처럼 쌍점으로 나뉜 것은 읽는 데 문제가 없어 둔다
HEADING = re.compile(rf"{ABSTRACT}|{TITLES}\s+(?=[A-Z])")
ANY_HEADING = re.compile(rf"{ABSTRACT}|{TITLES}\s*:?\s+(?=[A-Z\d])")
# 다음 절 번호: '… activity. 2.2.' 'Fig. 4.'처럼 줄임말 뒤의 번호는 그대로 둔다
SECTION_NUMBER = re.compile(
    r"(?<=[.!?\])])(?<!Fig\.)(?<!Figs\.)(?<!No\.)(?<!al\.)(?<!vs\.)(?<!Ref\.)(?<!Eq\.)(?<!ca\.)"
    r"\s+\d{1,2}(?:\.\d{1,2}){0,3}\.$"
)


def strip_heading(sentence: str, heading: re.Pattern[str]) -> str:
    while found := heading.match(sentence):
        sentence = sentence[found.end() :]
    return sentence


def tidy(sentence: str) -> str:
    """이어 붙은 머리말(여러 개여도)과 끝의 절 번호를 뗀 문장"""
    return SECTION_NUMBER.sub("", strip_heading(sentence, HEADING))


@cache  # 글자만 보고 정하는 값이라 여러 호출이 함께 써도 된다
def compare_key(sentence: str) -> tuple[str, tuple[str, ...]]:
    """(글자·숫자만 이은 것, 숫자와 부등호 목록). 둘 다 같아야 같은 문장"""
    text = tidy(strip_heading(sentence, ANY_HEADING))
    numbers = tuple(re.findall(r"[<>≤≥]|\d+(?:[.,]\d+)?", text))
    return "".join(c.lower() for c in text if c.isalnum()), numbers


def same_row(row: Row) -> tuple[str, ...]:
    return tuple(row[c] for c in SAME)


def drop_repeats(rows: list[Row]) -> tuple[list[Row], list[Row]]:
    """(남은 행, 뺀 행). 먼저 나온 행을 남기되, 표시(relation)가 빈 행이 있으면 그 행을 남긴다"""
    best: dict[tuple, int] = {}
    for i, row in enumerate(rows):
        key = same_row(row), compare_key(row["sentence"])
        first = best.setdefault(key, i)
        if rows[first]["relation"] and not row["relation"]:
            best[key] = i
    keep = set(best.values())
    kept = [r for i, r in enumerate(rows) if i in keep]
    return kept, [r for i, r in enumerate(rows) if i not in keep]


def unify_spelling(rows: list[Row]) -> list[Row]:
    """같은 논문·성분에서 부호만 다른 문장을 먼저 나온 표기로 맞춘다(문장 번호가 하나가 됨)"""
    first: dict[tuple, str] = {}
    unified = []
    for row in rows:
        key = tuple(row[c] for c in SPELLING_SCOPE), compare_key(row["sentence"])
        unified.append({**row, "sentence": first.setdefault(key, row["sentence"])})
    return unified


class RowLabels:
    """evidence_row_labels.csv: 문장 판정(evidence_reading.csv) 위에 성분별 판정을 덮어쓴다"""

    def __init__(self, fixes: list[Row], inci_of: dict[str, str]) -> None:
        self.inci_of = inci_of
        self.unused = {id(fix): fix for fix in fixes}
        self.by_target: dict[tuple[str, str], list[Row]] = defaultdict(list)
        for fix in fixes:
            known = fix["field"] in LABEL_FIELDS and fix["reason"]
            require(known, ("없는 판정 칸이거나 이유 없음", fix))
            self.by_target[fix["paper_id"], fix["evidence_type"]].append(fix)

    def apply(self, label: Row, row: Row) -> Row:
        out = dict(label)
        for fix in self.by_target.get((row["paper_id"], row["evidence_type"]), []):
            if is_target(row, fix, self.inci_of):
                self.unused.pop(id(fix), None)
                out[fix["field"]] = fix["new_value"]
        return out

    def check_used(self) -> None:
        left = list(self.unused.values())
        require(not left, ("evidence_row_labels.csv가 근거와 이어지지 않음", left[:3], len(left)))
