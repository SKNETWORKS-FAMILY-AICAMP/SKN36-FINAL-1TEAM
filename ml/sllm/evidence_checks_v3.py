"""근거 카드 답 보강 검사 (evidence-checks-v3.0, 2027-01-01).

main-v0.3 diag3 답을 사람이 읽고 찾은 실패를 자동 검사가 놓쳐서 더한다. v2.1(evidence_checks_v2)은
지난 진단 점수에 쓰여서 동작을 바꾸지 않고, 여기서는 v2.1 결과에 새 검사만 붙인다. 결과를 본 뒤
만든 검사라 같은 답에서 잡히는 것은 당연하다(보강 검사 점수를 독립 평가처럼 쓰지 않는다).
낱말 규칙이라 통과해도 뜻이 맞다는 보장은 아니다.

새 검사 (NEW_CHECKS)
- group_total: 시험 대상 칸이 '두 군 합계' 인원인데 답이 그 인원이 모두 성분을 쓴 것처럼 씀
  ("48명이 … 쓴 결과"). 같은 문장에 합계 · 두 군 · 나눈 말이 있으면 괜찮다.
- result_numbers: 카드 결과 칸의 숫자(p값 제외)가 답에 없음.
- cite_in_paren: 인용 번호가 괄호 안에 들어감("… [F1])").
- repeated_phrase: 같은 말(공백 · 인용 번호를 뺀 15글자 이상)이 두 번 나옴(문장 깨짐 후보).
- absent_together: 카드에 '함께'가 없는데 답이 "함께 바른 · 처리한"처럼 같이 썼다고 함.
- nonhuman_note: 동물 · 세포 연구인데 "사람 피부에서도 같은 결과가 나오는지는 …" 문장이 없음.
- card_typo: 카드 낱말과 길이가 같고 한 글자만 다른 낱말(끝 글자 제외. 조사 바뀜은 오타가 아님).
"""

from __future__ import annotations

import re
from typing import Any

from sllm import evidence_checks as v1
from sllm import evidence_checks_v2 as v2

CHECKS_VERSION = "evidence-checks-v3.0"
BASE_VERSION = v2.CHECKS_VERSION
PASS, FAIL, NA = v2.PASS, v2.FAIL, v2.NA

PEOPLE = re.compile(r"(\d+)명")
GROUP_OK = re.compile(r"합계|두 군|나누|나눠|나눈|각각")
P_VALUE = re.compile(r"p\s*(?:[<>=≤≥]|&lt;)\s*0?\.\d+", re.IGNORECASE)
CITE = re.compile(r"\[F\d+\]")
CITE_IN_PAREN = re.compile(r"\([^()]*\[F\d+\][^()]*\)")
TOGETHER = re.compile(r"함께\s*(?:바르|발라|바른|처리|사용|쓴|써|넣)")
HUMAN_NOTE = re.compile(r"사람 피부에서도 같은 결과|사람에게서도 같은 결과|사람 피부에서는 확인")
WORD = re.compile(r"[가-힣A-Za-z0-9\-]+")
REPEAT_LEN = 15


def _result(status: str, items: list[str] | None = None) -> dict[str, Any]:
    return {"status": status, "items": items or []}


def group_total(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    subject = card.get("subject") or ""
    m = PEOPLE.search(subject)
    if "합계" not in subject or not m:
        return _result(NA)
    hits = [s for s in v2.sentences(answer) if f"{m[1]}명" in s and not GROUP_OK.search(s)]
    return _result(FAIL, hits) if hits else _result(PASS)


def result_numbers(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    names = (card["ingredient"],)
    want = v1.numbers(P_VALUE.sub(" ", card.get("result") or ""), names, v2.NUM)
    if not want:
        return _result(NA)
    got = {n.value for n in v1.numbers(answer, names, v2.NUM)}
    lost = [n.text() for n in want if n.value not in got]
    return _result(FAIL, lost) if lost else _result(PASS)


def cite_in_paren(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    hits = CITE_IN_PAREN.findall(answer)
    return _result(FAIL, hits) if hits else _result(PASS)


def repeated_phrase(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    text = re.sub(r"\s+", "", CITE.sub("", answer))
    for i in range(len(text) - REPEAT_LEN + 1):
        piece = text[i : i + REPEAT_LEN]
        if text.find(piece, i + REPEAT_LEN) != -1:
            return _result(FAIL, [piece])
    return _result(PASS)


def absent_together(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    if "함께" in (card.get("value") or ""):
        return _result(NA)
    hits = [s for s in v2.sentences(answer) if TOGETHER.search(s)]
    return _result(FAIL, hits) if hits else _result(PASS)


def nonhuman_note(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    if card.get("kind") not in ("동물", "세포"):
        return _result(NA)
    if v2.DEFER.search(answer) and not CITE.search(answer):
        return _result(NA)  # 답을 미룬 것은 v2.1 direction · 답 미룸에서 본다
    return (
        _result(PASS) if HUMAN_NOTE.search(answer) else _result(FAIL, ["사람 결과 없음 문장 없음"])
    )


def _one_off(a: str, b: str) -> int | None:
    """길이가 같고 한 글자만 다르면 그 위치."""
    if len(a) != len(b):
        return None
    diff = [i for i, (x, y) in enumerate(zip(a, b, strict=True)) if x != y]
    return diff[0] if len(diff) == 1 else None


def card_typo(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    source = f"{card['ingredient']} {card.get('value') or ''}"
    card_words = set(WORD.findall(source))
    hits = []
    for w in dict.fromkeys(WORD.findall(answer)):
        if len(w) < 4 or w in card_words:
            continue
        for c in card_words:
            pos = _one_off(w, c)
            if pos is not None and pos < len(w) - 1:
                hits.append(f"{w} (카드: {c})")
                break
    return _result(FAIL, hits) if hits else _result(PASS)


NEW_CHECKS = {
    "group_total": group_total,
    "result_numbers": result_numbers,
    "cite_in_paren": cite_in_paren,
    "repeated_phrase": repeated_phrase,
    "absent_together": absent_together,
    "nonhuman_note": nonhuman_note,
    "card_typo": card_typo,
}
NEW_NAMES = {
    "group_total": "두 군 합계 인원",
    "result_numbers": "결과 숫자 빠짐",
    "cite_in_paren": "괄호 안 인용",
    "repeated_phrase": "같은 말 반복",
    "absent_together": "카드에 없는 '함께'",
    "nonhuman_note": "사람 결과 없음 문장 빠짐",
    "card_typo": "카드 낱말 오타",
}


def run_new(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    return {name: fn(answer, card) for name, fn in NEW_CHECKS.items()}


def failed_new(answer: str, card: dict[str, Any]) -> list[str]:
    """실패한 새 검사의 이름(한국어)."""
    out = run_new(answer, card)
    return [NEW_NAMES[k] for k, v in out.items() if v["status"] == FAIL]
