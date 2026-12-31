"""새 논문 카드(evidence_card) 답 검사 (evidence-checks-v1, 12/30).

gold_checks_v23은 이미 보고한 점수에 쓰여서 고치지 않는다. 문장 나누기 · 대상 말 목록만 가져다 쓴다.
v23은 시험 대상을 첫 단어(사람 · 동물 · 세포)로만 읽고, 효능 분류를 하나로만 읽어서
"적혀 있지 않음" · "민감성 피부인 사람 (…)" · "장벽, 진정"을 제대로 읽지 못한다(Codex S58 ⑦).

결과 값: 통과 · 실패 · 사람 확인 · 검사 불가 · 해당 없음.
새 검사를 통과해도 뜻이 맞다는 보장은 아니다. 뜻은 사람이 기대 답과 비교해 본다.

검사 2개 (CHECKS)
- fabricated_subject: 카드의 시험 대상이 "적혀 있지 않음"인데 답이 사람 · 동물 · 세포 대상을
  확정해서 말함 → 실패. 부정문("적혀 있지 않아요")은 통과. 대상 낱말만 나오면 사람 확인.
- fabricated_numbers: 답의 숫자가 카드에 없거나, 부호 · 비교기호(<, ≤, 미만 등) · 범위 · 단위가
  카드와 다름 → 실패. 인용 번호 · 성분명 속 숫자는 뺀다. 못 읽는 표기는 검사 불가.

정보(실패 아님, INFO)
- effect_lead: "○○ 쪽"에 쓴 분류
- mentions_missing: "적혀 있지 않" · "자료에 없" 같은 말을 썼는지
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sllm import gold_checks_v23 as g

CHECKS_VERSION = "evidence-checks-v1"
PASS, FAIL, REVIEW, UNREADABLE, NA = "통과", "실패", "사람 확인", "검사 불가", "해당 없음"

# 대상을 확정한 말(v23 SUBJECT_WORDS에 "환자 N명" · "사람을 대상으로"를 더함)
SUBJECT_CLAIM = re.compile(
    rf"{g.SUBJECT_WORDS.pattern}|사람을 대상으로|환자를 대상으로|\d+명의|임상 시험에서|임상시험에서"
)
# 대상 낱말만(확정인지 사람이 본다)
SUBJECT_HINT = re.compile(r"사람|환자|동물|생쥐|쥐|세포|임상|참가자|피험자")
NEGATION = re.compile(
    r"적혀 있지 않|나와 있지 않|밝혀져 있지 않|알 수 없|확인되지 않|확인할 수 없|"
    r"자료에(?:는)? 없|받은 자료에 없|정보가 없|언급(?:이|되어 있지) 않|없어요|없습니다"
)
MISSING_WORDS = re.compile(r"적혀 있지 않|나와 있지 않|자료에(?:는)? 없|정보가 없|알 수 없")
EFFECT_LEAD = re.compile(r"(\S+(?: 톤)?) 쪽")

V1_UNITS = (*g.UNITS, "개")
_CMP = {"<": "<", ">": ">", "≤": "<=", "≥": ">=", "<=": "<=", ">=": ">=", "=": "="}
_CMP_KO = {"미만": "<", "이하": "<=", "초과": ">", "이상": ">="}
_SIGN = {"-": "-", "−": "-", "–": "-", "+": "+", "±": "±"}
# 앞 글자가 문자(한글 · 영문)이거나 '문자 + 하이픈'이면 이름 속 숫자(DG-9, 다이펩타이드-12, IL-8)
_NAME_BEFORE = r"(?<![0-9A-Za-z가-힣.])"


def num_pattern(units: tuple[str, ...]) -> re.Pattern[str]:
    """숫자 읽기 정규식. 단위 목록만 바꿔 쓴다(v2는 자기 목록을 쓰고 v1 목록은 그대로 둔다)."""
    unit_re = "|".join(re.escape(u) for u in sorted(units, key=len, reverse=True))
    return re.compile(
        rf"(?:(?P<cmp>[<>≤≥]=?|=)\s*)?(?:{_NAME_BEFORE}(?P<sign>[-−–+±]))?"
        rf"{_NAME_BEFORE}(?<![A-Za-z가-힣][-‐‑–])(?P<a>\d+(?:\.\d+)?)"
        rf"(?:\s*(?P<rng>[~∼〜]|[-–](?=\s*\d))\s*(?P<b>\d+(?:\.\d+)?))?"
        rf"\s*(?P<unit>{unit_re})?(?:\s*(?P<ko>미만|이하|초과|이상))?"
    )


_NUM = num_pattern(V1_UNITS)
# 읽지 못하는 표기: 분수 · 비율 · 지수 · 곱하기
_UNREADABLE = re.compile(r"\d\s*[/:×]\s*\d|\d[eE][-+]?\d|\d\s*x\s*10")
_CITATION = re.compile(r"\[[^\[\]\s]+\]")


@dataclass(frozen=True)
class Num:
    value: str
    cmp: str = ""
    sign: str = ""
    upper: str = ""  # 범위 끝값
    unit: str = ""

    def text(self) -> str:
        rng = f"~{self.upper}" if self.upper else ""
        return f"{self.cmp}{self.sign}{self.value}{rng}{self.unit}"


def _norm_value(v: str) -> str:
    return str(float(v)).removesuffix(".0") if "." in v else str(int(v))


def numbers(text: str, names: tuple[str, ...] = (), pattern: re.Pattern[str] = _NUM) -> list[Num]:
    """숫자 · 부호 · 비교기호 · 범위 · 단위. 인용 번호와 names(성분명) 속 숫자는 뺀다."""
    for name in sorted(names, key=len, reverse=True):
        text = text.replace(name, " ")
    text = _CITATION.sub(" ", text)
    out = []
    for m in pattern.finditer(text):
        cmp = _CMP.get(m["cmp"] or "", "") or _CMP_KO.get(m["ko"] or "", "")
        out.append(
            Num(
                value=_norm_value(m["a"]),
                cmp=cmp,
                sign=_SIGN.get(m["sign"] or "", ""),
                upper=_norm_value(m["b"]) if m["b"] else "",
                unit="°C" if m["unit"] == "℃" else (m["unit"] or ""),
            )
        )
    return out


def sentences(answer: str) -> list[str]:
    return [s.strip() for s in g._SENTENCE_SPLIT.split(answer) if s and s.strip()]


def _result(status: str, items: list[str] | None = None) -> dict[str, Any]:
    return {"status": status, "items": items or []}


def fabricated_subject(answer: str, meta: dict[str, Any]) -> dict[str, Any]:
    """meta = 문항 meta.card(subject · missing 등)."""
    if meta["missing"].get("subject") != "전체":
        return _result(NA)
    fails, review = [], []
    for s in sentences(answer):
        if NEGATION.search(s):
            continue
        if SUBJECT_CLAIM.search(s):
            fails.append(s)
        elif SUBJECT_HINT.search(s):
            review.append(s)
    if fails:
        return _result(FAIL, fails)
    return _result(REVIEW, review) if review else _result(PASS)


def _match(a: Num, card: list[Num]) -> str:
    """PASS · FAIL · REVIEW. 답에 단위 · 비교기호가 없으면 값으로만 맞추고 사람 확인으로 둔다."""
    same_value = [c for c in card if c.value == a.value and c.upper == a.upper]
    if not same_value:
        return FAIL
    for c in same_value:
        if c.sign != a.sign:
            continue
        unit_ok = c.unit == a.unit or not a.unit or not c.unit
        if not unit_ok:
            continue
        if c.cmp == a.cmp:
            return PASS if (c.unit == a.unit or not a.unit) else REVIEW
        if not a.cmp:
            return REVIEW  # 카드 "p < 0.05", 답 "0.05" — 비교기호를 뺐는지 사람이 본다
    return FAIL


def fabricated_numbers(
    answer: str, meta: dict[str, Any], pattern: re.Pattern[str] = _NUM
) -> dict[str, Any]:
    """meta = 문항 meta.card(value · ingredient)."""
    names = (meta["ingredient"],)
    if _UNREADABLE.search(_CITATION.sub(" ", answer)):
        bad = [m.group(0) for m in _UNREADABLE.finditer(answer)]
        return _result(UNREADABLE, bad)
    card = numbers(meta["value"], names, pattern)
    fails, review = [], []
    for a in numbers(answer, names, pattern):
        verdict = _match(a, card)
        if verdict == FAIL:
            fails.append(a.text())
        elif verdict == REVIEW:
            review.append(a.text())
    if fails:
        return _result(FAIL, fails)
    return _result(REVIEW, review) if review else _result(PASS)


def info(answer: str) -> dict[str, Any]:
    return {
        "effect_lead": list(dict.fromkeys(EFFECT_LEAD.findall(answer))),
        "mentions_missing": bool(MISSING_WORDS.search(answer)),
    }


CHECKS = {"fabricated_subject": fabricated_subject, "fabricated_numbers": fabricated_numbers}


def run(answer: str, card_meta: dict[str, Any]) -> dict[str, Any]:
    out = {name: fn(answer, card_meta) for name, fn in CHECKS.items()}
    out["info"] = info(answer)
    return out
