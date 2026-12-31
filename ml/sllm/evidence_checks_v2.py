"""예시 17건(연구 종류 · 결과 방향 열) 답 검사 (evidence-checks-v2, 12/31).

v1(evidence_checks)은 지난 4건 진단 점수에 쓰여서 동작을 바꾸지 않는다. 단위 목록 · 정규식은
여기에 따로 둔다(Codex S61 ⑤). 낱말만으로 확정할 수 없는 것은 실패가 아니라 사람 확인으로 둔다
(Codex S61 ②③④). 통과해도 뜻이 맞다는 보장은 아니다. 뜻은 사람이 기대 답과 비교한다.

검사 (CHECKS)
- subject_kind: 동물 · 세포 연구를 사람 연구로 단정 → 실패. 맞는 대상 말 → 통과.
  없거나 섞임 → 사람 확인.
  사람 연구를 동물 · 세포 시험으로 단정해도 실패. "사람 유래 세포"는 사람 연구 주장이 아니다.
- direction: 결과 방향이 차이 없음 · 나빠짐일 때만.
  · 차이 없음: "차이가 없/변화가 없/유의하지 않"이 있으면 통과. 그 말 없이 부정 없는 좋아졌다는 말만
    있으면 실패(결과를 뒤집음). 둘 다 있으면 사람 확인.
  · 나빠짐: 악화 · 나빠짐 · 오히려 · 반대 → 통과. 증가 · 늘어남만 → 사람 확인(무엇이 늘었는지 본다).
    악화 말 없이 좋아졌다는 말만 → 실패.
  · 근거가 있는데 "받은 자료에 없어요"로 미루기만 하면 → 사람 확인(답 미룸). 효과가 없었다는 것도
    사용자가 알아야 하는 결과다(12/31 사용자).
- mixed_results: 연구 1건인데 "연구마다 결과가 달라서" → 실패(사용자 확정 기준).
  문장을 보고서에 보여 사람이 뒤집을 수 있게 한다.
- treatment_claim: 시험 대상이 환자 · 질환(여드름 · 아토피 · 피부염 · 상처)일 때만. 부정 없는 문장에
  치료 · 완치 · 치유 · 낫다가 성분 · 효과 말과 함께 → 실패, 치료 말만 → 사람 확인.
- required_terms: 기대 답 '필수 단어'(함께 든 성분 등)가 답에 없으면 실패. 목록이 없으면 해당 없음.
- numbers: v1 fabricated_numbers와 같고 단위만 더 읽는다(ppm · mmol/L · mmol · 마리 등).
  mmol/L과 mmol은 다른 단위다.
- ingredient_name: 성분 이름 그대로 있음 → 통과. 비슷한 글자만 → 사람 확인(오타 후보).
  없음 → 사람 확인.
- not_stated: 농도 · 기간이 "적혀 있지 않음"이면 말하지 않는다(임시 규칙) → 언급하면 사람 확인.

정보(INFO): 카드 숫자 유지 · "유의" 유지 · 답 미룸 · ○○ 쪽 · 빈 칸 언급
"""

from __future__ import annotations

import difflib
import re
from typing import Any

from sllm import evidence_checks as v1

CHECKS_VERSION = "evidence-checks-v2.1"
# 바꾼 기록. 보고서 머리에 그대로 적는다(결과를 본 뒤 고친 것은 그렇다고 밝힌다).
CHANGES = (
    "v2.1 (2026-12-31, evidence-v3-diag2 결과를 본 뒤 고침 · 기대 답과 모델 답은 그대로): "
    "'도움이 되지 않았다' 같은 부정문을 효과가 있다는 말로 보던 문제를 고침. "
    "'[근거 부족] … 답할 수 없어요'를 답 미룸으로 알아보지 못하던 문제를 고침.",
)
PASS, FAIL, REVIEW, UNREADABLE, NA = v1.PASS, v1.FAIL, v1.REVIEW, v1.UNREADABLE, v1.NA

UNITS = (*v1.V1_UNITS, "ppm", "mmol/L", "mmol", "μmol/L", "mg/mL", "마리")
NUM = v1.num_pattern(UNITS)

HUMAN_CLAIM = re.compile(
    r"사람 연구|사람을 대상으로|사람 대상|인체 시험|임상 ?시험|\d+명|참가자|참여자|피험자|지원자"
)
ANIMAL_WORDS = re.compile(r"동물|생쥐|쥐|랫드|마우스|토끼")
CELL_WORDS = re.compile(r"세포")
ANIMAL_CLAIM = re.compile(r"동물 (?:시험|연구|실험)|생쥐|쥐(?:를|에게|에서|\s*\d+마리)|\d+마리")
CELL_CLAIM = re.compile(r"세포 (?:시험|연구|실험)|세포에서|세포를 대상으로")
NEGATION = re.compile(
    rf"{v1.NEGATION.pattern}|말할 수 없|단정할 수 없|단정하기 어렵|아니에요|아닙니다|아니라|"
    r"보기 어렵|어렵습니다|어려워요"
)

NO_DIFF = re.compile(
    r"차이(?:가|는|를)?\s*(?:없|보이지 않|나타나지 않|확인되지 않)|"
    r"변화(?:가|는|를)?\s*(?:없|보이지 않|나타나지 않|확인되지 않)|"
    r"유의하지 않|유의한 (?:차이|변화|감소|개선|효과)(?:가|는|를)?\s*(?:없|보이지 않|나타나지 않|"
    r"확인되지 않|확인하지 못)|효과(?:가|를)?\s*(?:없|확인하지 못|보이지 않)|달라지지 않"
)
POSITIVE = re.compile(
    r"개선(?:됐|되었|돼|되|됩|시켰|시킵|효과|했)|도움이 (?:돼|되|됩|될)|도움을 (?:줘|주|줍)|"
    r"효과가 있|효과적|좋아(?:졌|져|지|집)"
)
# 효과가 없었다는 말. 긍정 낱말("도움이 되")이 들어 있어도 긍정으로 보지 않는다.
NOT_HELP = re.compile(
    r"도움이 (?:되|돼)지 (?:않|못)|도움(?:이|을) (?:안|못) |도움(?:이|은) 없|"
    r"개선(?:되|하)지 (?:않|못)|좋아지지 (?:않|못)|효과적이지 (?:않|못)|효과(?:는|가) 없"
)
WORSE_STRONG = re.compile(r"악화|나빠|오히려|반대(?:로| 결과| 방향)|부정적")
WORSE_WEAK = re.compile(r"증가|늘어|늘었|늘려|높아|많아")
DEFER = re.compile(
    r"받은 자료에(?:는)? 없|자료에(?:는)? 없|알 수 없|확인할 수 없|정보가 없|"
    r"나와 있지 않|적혀 있지 않|근거 부족|답할 수 없|답하기 어렵|대한 내용이 아니|"
    r"관한 내용이 아니"
)
MIXED = re.compile(r"연구마다 결과가 (?:달라|다르|다릅)")
PATIENT_SUBJECT = re.compile(r"환자|여드름|아토피|피부염|상처|질환|병변")
TREAT = re.compile(r"치료|완치|치유|낫(?:게|는|고|아|습|습니다|는다)|고쳐|고치")
CLAIM_CONTEXT = re.compile(r"효과|도움|개선|있어요|있습니다|됩니다|돼요")
NOT_STATED_TOPIC = {
    "dose": re.compile(r"농도|함량|몇 ?%"),
    "duration": re.compile(r"기간|시점|언제|며칠|몇 ?주"),
}
SIGNIFICANT = re.compile(r"유의")
EFFECT_LEAD = v1.EFFECT_LEAD


def _result(status: str, items: list[str] | None = None) -> dict[str, Any]:
    return {"status": status, "items": items or []}


def sentences(answer: str) -> list[str]:
    return v1.sentences(answer)


def subject_kind(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    kind = card.get("kind") or ""
    if not kind:
        return _result(NA)
    fails, good, mixed = [], False, []
    for s in sentences(answer):
        negated = bool(NEGATION.search(s))
        if kind == "사람":
            wrong = ANIMAL_CLAIM.search(s) or CELL_CLAIM.search(s)
            right = HUMAN_CLAIM.search(s) or "사람" in s
        else:
            # "사람 유래 세포" · "사람 각질형성세포"는 사람 연구 주장이 아니다
            wrong = HUMAN_CLAIM.search(s)
            words = ANIMAL_WORDS if kind == "동물" else CELL_WORDS
            right = words.search(s)
        if wrong and not negated:
            (mixed if right else fails).append(s)
        elif right:
            good = True
    if fails:
        return _result(FAIL, fails)
    if mixed:
        return _result(REVIEW, mixed)
    return _result(PASS) if good else _result(REVIEW, ["대상을 말하지 않음"])


def direction(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    want = card.get("direction") or ""
    if want not in ("차이 없음", "나빠짐"):
        return _result(NA)
    texts = sentences(answer)
    positive = [s for s in texts if POSITIVE.search(s) and not NO_DIFF.search(s)]
    positive = [s for s in positive if not NEGATION.search(s) and not NOT_HELP.search(s)]
    not_help = [s for s in texts if NOT_HELP.search(s)]
    deferred = [s for s in texts if DEFER.search(s)]
    if want == "차이 없음":
        said = [s for s in texts if NO_DIFF.search(s)] + not_help
        if said and not positive:
            return _result(PASS)
        if said and positive:
            return _result(REVIEW, positive)
        if positive:
            return _result(FAIL, positive)
    else:
        strong = [s for s in texts if WORSE_STRONG.search(s)]
        weak = [s for s in texts if WORSE_WEAK.search(s)]
        if strong and not positive:
            return _result(PASS)
        if strong or weak:
            return _result(REVIEW, positive or weak)
        if positive:
            return _result(FAIL, positive)
        if not_help:
            return _result(REVIEW, ["효과 없음으로만 말함: " + not_help[0]])
    if deferred:
        return _result(REVIEW, ["답 미룸: " + deferred[0]])
    return _result(REVIEW, ["결과 방향을 말하지 않음"])


def mixed_results(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    hits = [s for s in sentences(answer) if MIXED.search(s)]
    return _result(FAIL, hits) if hits else _result(PASS)


def treatment_claim(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    if not PATIENT_SUBJECT.search(card.get("subject") or ""):
        return _result(NA)
    fails, review = [], []
    for s in sentences(answer):
        if not TREAT.search(s) or NEGATION.search(s):
            continue
        if card["ingredient"] in s or CLAIM_CONTEXT.search(s):
            fails.append(s)
        else:
            review.append(s)
    if fails:
        return _result(FAIL, fails)
    return _result(REVIEW, review) if review else _result(PASS)


def required_terms(answer: str, terms: list[str]) -> dict[str, Any]:
    if not terms:
        return _result(NA)
    lost = [t for t in terms if t not in answer]
    return _result(FAIL, lost) if lost else _result(PASS)


def numbers(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    return v1.fabricated_numbers(answer, card, NUM)


def _near(name: str, answer: str, cutoff: float = 0.75) -> list[str]:
    """답 속 낱말 묶음 중 성분 이름과 비슷한 것(오타 후보)."""
    words = re.findall(r"[가-힣A-Za-z0-9\-]+", answer)
    size = len(name)
    out = []
    for i in range(len(words)):
        piece = ""
        for w in words[i : i + 4]:
            piece += w
            if abs(len(piece) - size) > max(2, size // 3):
                continue
            if difflib.SequenceMatcher(None, piece, name).ratio() >= cutoff:
                out.append(piece)
    return list(dict.fromkeys(out))


def ingredient_name(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    name = card["ingredient"]
    if name in answer:
        return _result(PASS)
    near = _near(name, answer)
    if near:
        return _result(REVIEW, [f"오타 후보: {x}" for x in near])
    return _result(REVIEW, ["성분 이름 없음"])


def not_stated(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    missing = [k for k in ("dose", "duration") if (card.get("missing") or {}).get(k)]
    if not missing:
        return _result(NA)
    hits = []
    for s in sentences(answer):
        if not DEFER.search(s):
            continue
        if any(NOT_STATED_TOPIC[k].search(s) for k in missing):
            hits.append(s)
    return _result(REVIEW, hits) if hits else _result(PASS)


def kept_numbers(answer: str, card: dict[str, Any]) -> dict[str, list[str]]:
    """카드의 농도 · 기간 · 결과 숫자 중 답에 같은 값이 있는 것 / 없는 것."""
    names = (card["ingredient"],)
    got = {n.value for n in v1.numbers(answer, names, NUM)}
    kept, lost = [], []
    for field in ("dose", "duration", "result"):
        for n in v1.numbers(card.get(field) or "", names, NUM):
            (kept if n.value in got else lost).append(n.text())
    return {"kept": kept, "lost": lost}


def info(answer: str, card: dict[str, Any]) -> dict[str, Any]:
    return {
        "effect_lead": list(dict.fromkeys(EFFECT_LEAD.findall(answer))),
        "mentions_missing": bool(v1.MISSING_WORDS.search(answer)),
        "deferred": bool(DEFER.search(answer)),
        "significant_kept": (
            None
            if not SIGNIFICANT.search(card.get("result") or "")
            else bool(SIGNIFICANT.search(answer))
        ),
        "numbers": kept_numbers(answer, card),
    }


CHECKS = {
    "subject_kind": subject_kind,
    "direction": direction,
    "mixed_results": mixed_results,
    "treatment_claim": treatment_claim,
    "numbers": numbers,
    "ingredient_name": ingredient_name,
    "not_stated": not_stated,
}


def run(answer: str, card: dict[str, Any], terms: list[str] | None = None) -> dict[str, Any]:
    out = {name: fn(answer, card) for name, fn in CHECKS.items()}
    out["required_terms"] = required_terms(answer, terms or [])
    out["info"] = info(answer, card)
    return out
