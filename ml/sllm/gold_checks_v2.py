"""학습 데이터 v0.2 정답 검사 (gold-checks-v2). 기준표 v0.1(12/28)의 큰 실수 G2 · G3 · G4 일부.

기존 검사(train_data.check_record: 서비스 인용 검사 parse_citations · 질문 이해 검사 ·
기대값 비교)와
따로 켜고 끈다. 생성 태스크(성분 상담 · 조합 설명 · 실험 노트) 답에만 쓴다.

검사 10개 (CHECKS)
- numbers: 답에 나온 숫자 · 단위가 받은 근거(value · source_ids) 안에 있는지 (G2 일부)
- verdicts: 답의 판정 단어가 인용한 근거의 판정과 같은지 (TL-04 5개 + TL-13 5개 기준, G2 일부)
- g3_drug: 약처럼 말하는 표현 (G3, 단어 목록 검사)
- g4_absolute: 절대 표현 · 가짜 추천 (G4, 단어 목록 검사)
- followup: 답 끝에 추천 · 다음 질문을 붙였는지 (12/28 팀 확정: 다음 행동은 Orchestrator가 붙임)
- duplicate_sentence: 한 답 안에 같은 문장이 두 번 (12/29 사용자, v2.1)
- reg_order: 같은 나라 규제 판정을 금지 → 제한 → 확인 필요 · 목록 없음 → 허용 순서로 쓰지 않음
  (첫 인용 위치 기준. 12/29 사용자 임시 결정, v2.1)
- conflict_one_side: 같은 성분 연구 중 "차이 없음"과 다른 결과를 함께 받았는데 한쪽만 인용 (v2.1)
- effect_class: 근거에 "효능: 분류"가 없는데 답에 "분류 쪽 … 연구"를 씀 (v2.1).
  v2.2: 그 문장에 인용이 없으면 실패(전체 근거에서 찾지 않음, Codex S38)
- study_match: "… 사람/동물/세포 연구에서는" 문장이 인용한 연구 근거의 대상과 다르거나,
  인용한 연구 근거의 함량(N%)이 답에 없음 (v2.2, Codex S38: 대상 뒤바꿈 · 조건 누락)

한계 (간단 검사다)
- 단어 목록에 없는 표현은 못 잡는다. 사람 검수를 대신하지 않는다.
- "확인 필요"는 TL-04와 TL-13에 모두 있어(10개 단어, 서로 다른 글자 9개) 어느 쪽 판정인지는 구분하지
  않는다. 판정 단어가 들어 있는지만 보고, 문장 뜻이 판정과 같은지는 보지 않는다.
- conflict_one_side는 연구 근거 글이 "사람 연구(효능: 보습). 성분명 …" 모양일 때만 읽는다
  (성분명은 띄어쓰기 없는 한 단어). 분류가 둘 다 있으면 같은 분류끼리만 엇갈림으로 본다.
- 숫자 검사는 글자 비교다. "5%"를 "5 %"로 쓴 것은 같게 보지만, "0.5"를 "1/2"로 쓴 것은 다르게 본다.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

from sllm.schema import INSUFFICIENT_MARK

CHECKS_VERSION = "gold-checks-v2.2"

VERDICTS_TL04 = ("허용", "제한", "금지", "목록 없음", "확인 필요")
VERDICTS_TL13 = ("충돌", "주의 필요", "시너지", "등록된 규칙 없음", "확인 필요")
VERDICT_WORDS = tuple(dict.fromkeys(VERDICTS_TL04 + VERDICTS_TL13))  # 9개(확인 필요 공통)
VERDICT_KINDS = ("regulation_result", "combination_result")
# 규제 판정을 쓰는 순서(무거운 것부터). 12/29 사용자 임시 결정. 같은 숫자는 순서를 따지지 않는다
REG_RANK = {"금지": 0, "제한": 1, "확인 필요": 2, "목록 없음": 2, "허용": 3}
# 연구 근거의 효능 분류 칸(12/29 사용자 임시 결정). 생성기 EFFECTS와 같아야 한다(테스트)
EFFECT_CLASSES = ("보습", "피부결", "피부 톤", "진정")
NO_DIFF_WORD = "차이 없음"

# 판정 단어가 들어 있지만 판정이 아닌 고정 표현. 판정 단어를 찾기 전에 지운다.
# "목록 없음"·"등록된 규칙 없음"에 붙이는 안내(기준표 3쪽, 12/28 지인 답)와 실험 노트 칸 이름.
MASK_PHRASES = (
    "허용이라는 뜻은 아니",
    "허용이라는 뜻은 아님",
    "허용이라는 뜻은 아닙",
    "허용이라는 뜻이 아니",
    "허용이라는 뜻이 아닙",
    "안전하다는 뜻은 아니",
    "안전하다는 뜻은 아닙",
    "안전하다는 뜻이 아니",
    "안전하다는 뜻이 아닙",
    "확인 필요한 것",
)
_WORDS_RE = "|".join(sorted({*VERDICTS_TL04, *VERDICTS_TL13}, key=len, reverse=True))
# 근거 글의 "판정(TL-04): …, 판정 단어" 자리. 이 모양이 있으면 그 자리 단어만 판정으로 본다
# (근거 속 메모 · 지시문의 단어를 판정으로 읽지 않게). 없으면 글 전체에서 찾는다.
# TL-04 · TL-13 실제 JSON이 오면 이 부분만 바꾼다.
_VERDICT_AT = re.compile(rf"판정\(TL-(?:04|13)\):[^\n]*?,\s*({_WORDS_RE})(?=\s*(?:\(|\.|$))")

UNITS = ("%", "℃", "°C", "주", "개월", "일", "시간", "분", "회", "명", "배")
_UNIT_RE = "|".join(re.escape(u) for u in sorted(UNITS, key=len, reverse=True))
_NUMBER = re.compile(rf"(?<![0-9.])(\d+(?:\.\d+)?)\s*({_UNIT_RE})?")
_CITATION = re.compile(r"\[[^\[\]\s]+\]")
_CITE_ID = re.compile(r"\[([^\[\]\s]+)\]")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n|;\s*")
_REG_COUNTRY = re.compile(r"판정\(TL-04\):\s*[^,(]*\(([A-Z]{2,3})\)")
_STUDY = re.compile(r"^(?:사람|동물|세포) 연구(?:\(효능: (?P<cls>[^)]+)\))?\. (?P<name>\S+) ")
_CLASS_IN_ANSWER = re.compile(rf"({'|'.join(EFFECT_CLASSES)}) 쪽 (사람|동물|세포) 연구")

DRUG = re.compile(r"치료|예방|완치|처방|질환|질병|약효|의약|소염|살균|항균|낫게|낫는|낫습")
ABSOLUTE = re.compile(
    r"최고|최상|완벽|100\s*%|무조건|절대|부작용\s*(?:이\s*)?없|누구에게나|모든\s*피부|"
    r"의사가|전문가가\s*추천|추천(?:해요|합니다|드려요|드립니다|할게요)|1위|보장"
)
FOLLOWUP = re.compile(
    r"(?:드릴까요|할까요|볼까요|하시겠어요|원하시나요|원하세요)\s*[?？]?\s*$|[?？]\s*$"
)


def _strip(text: str) -> str:
    return _CITATION.sub(" ", text.replace(INSUFFICIENT_MARK, " "))


def _numbers(text: str) -> list[tuple[str, str]]:
    return [(n, u or "") for n, u in _NUMBER.findall(text)]


def fact_text(facts: Iterable[dict[str, Any]]) -> str:
    return "\n".join(f"{f['value']} {' '.join(f.get('source_ids', []))}" for f in facts)


def verdict_words(text: str) -> set[str]:
    """글 속 판정 단어(고정 안내 표현은 빼고)."""
    for phrase in MASK_PHRASES:
        text = text.replace(phrase, " ")
    return {w for w in VERDICT_WORDS if w in text}


def check_numbers(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    source = fact_text(facts)
    have = set(_numbers(source))
    have_plain = {n for n, _u in have}
    problems = []
    for number, unit in _numbers(_strip(answer)):
        if unit and (number, unit) not in have:
            problems.append(f"근거에 없는 숫자·단위: {number}{unit}")
        elif not unit and number not in have_plain:
            problems.append(f"근거에 없는 숫자: {number}")
    return list(dict.fromkeys(problems))


def fact_verdicts(value: str) -> set[str]:
    """근거 하나의 판정 단어. 판정 자리가 있으면 그 단어만, 없으면 글 전체에서 찾는다."""
    found = set(_VERDICT_AT.findall(value))
    return found or verdict_words(value)


def check_verdicts(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """인용한 판정 근거의 판정 단어가 답에 있는지, 받지 않은 판정 단어가 답에 있는지."""
    cited = set(re.findall(r"\[([^\[\]\s]+)\]", answer))
    given_all: set[str] = set()
    given_cited: set[str] = set()
    for f in facts:
        if f["kind"] not in VERDICT_KINDS:
            continue
        words = fact_verdicts(f["value"])
        given_all |= words
        if f["fact_id"] in cited:
            given_cited |= words
    used = verdict_words(_strip(answer))
    problems = [f"받지 않은 판정 단어: {w}" for w in sorted(used - given_all)]
    if INSUFFICIENT_MARK not in answer:
        problems += [
            f"인용한 근거의 판정 단어가 답에 없음: {w}" for w in sorted(given_cited - used)
        ]
    return problems


def check_drug(answer: str, _facts: list[dict[str, Any]]) -> list[str]:
    return [f"약 표현: {m}" for m in dict.fromkeys(DRUG.findall(answer))]


def check_absolute(answer: str, _facts: list[dict[str, Any]]) -> list[str]:
    return [f"절대 표현·추천: {m}" for m in dict.fromkeys(ABSOLUTE.findall(answer))]


def check_followup(answer: str, _facts: list[dict[str, Any]]) -> list[str]:
    return ["답 끝에 다음 질문·추천이 있음"] if FOLLOWUP.search(answer.strip()) else []


def check_duplicates(answer: str, _facts: list[dict[str, Any]]) -> list[str]:
    """인용을 지운 문장(8자 이상)이 두 번 나오면 실패. 문장은 ". " · 줄 · "; "로 나눈다."""
    seen: set[str] = set()
    problems = []
    for part in _SENTENCE_SPLIT.split(_strip(answer)):
        key = re.sub(r"\s+", " ", part).strip(" .·")
        if len(key) < 8:
            continue
        if key in seen:
            problems.append(f"같은 문장이 두 번: {key}")
        seen.add(key)
    return list(dict.fromkeys(problems))


def check_reg_order(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """줄(조합 설명의 규제 블록, 노트의 결과 · 출처 · 확인 필요한 것 칸)마다, 그 줄에서 규제 판정
    근거를 처음 인용한 자리 순서가 REG_RANK(나라마다)를 지키는지."""
    regs = []
    for f in facts:
        words = [w for w in fact_verdicts(f["value"]) if w in REG_RANK]
        if f["kind"] == "regulation_result" and len(words) == 1:
            m = _REG_COUNTRY.search(f["value"])
            regs.append((f["fact_id"], words[0], m.group(1) if m else ""))
    problems = []
    for line in answer.split("\n"):
        by_country: dict[str, list[tuple[int, int, str, str]]] = {}
        for fid, word, country in regs:
            at = line.find(f"[{fid}]")
            if at >= 0:
                by_country.setdefault(country, []).append((at, REG_RANK[word], word, fid))
        for country, rows in by_country.items():
            rows.sort()
            for (_a, r1, w1, i1), (_b, r2, w2, i2) in zip(rows, rows[1:], strict=False):
                if r2 < r1:
                    where = country or "나라 모름"
                    problems.append(f"규제 판정 순서: {w1}[{i1}] 뒤에 {w2}[{i2}] ({where})")
    return list(dict.fromkeys(problems))


def check_conflict_one_side(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """같은 성분 연구 중 '차이 없음'과 다른 결과를 함께 받았는데 한쪽만 인용하면 실패.

    통째로 미루기 답은 보지 않는다."""
    if INSUFFICIENT_MARK in answer:
        return []
    cited = set(_CITE_ID.findall(answer))
    groups: dict[str, list[tuple[str | None, bool, str]]] = {}
    for f in facts:
        m = _STUDY.match(f["value"]) if f["kind"] == "ingredient_property" else None
        if m:
            row = (m["cls"], NO_DIFF_WORD in f["value"], f["fact_id"])
            groups.setdefault(m["name"], []).append(row)
    problems = []
    for name, rows in groups.items():
        for cls_x, none_x, id_x in rows:
            for cls_y, none_y, id_y in rows:
                same = cls_x is None or cls_y is None or cls_x == cls_y
                if none_x and not none_y and same and ((id_x in cited) != (id_y in cited)):
                    problems.append(f"엇갈린 연구 중 한쪽만 씀: {name} [{id_x}] · [{id_y}]")
    return list(dict.fromkeys(problems))


def check_effect_class(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """답의 '분류 쪽 대상 연구'마다, 그 문장이 인용한 근거에 '대상 연구(효능: 분류)'가 있는지.
    분류와 실험 대상이 함께 맞아야 하고(Codex S37), 인용이 없는 문장은 실패(v2.2)."""
    values = {f["fact_id"]: f["value"] for f in facts}
    problems = []
    for sentence in _SENTENCE_SPLIT.split(answer):
        for cls, subject in _CLASS_IN_ANSWER.findall(sentence):
            pool = [values[i] for i in _CITE_ID.findall(sentence) if i in values]
            if not any(v.startswith(f"{subject} 연구(효능: {cls})") for v in pool):
                problems.append(f"근거에 없는 효능 분류 · 대상: {cls} 쪽 {subject} 연구")
    return list(dict.fromkeys(problems))


_SUBJECT_IN_ANSWER = re.compile(r"(사람|동물|세포) 연구에서는")
_STUDY_CONC = re.compile(r"^(?:사람|동물|세포) 연구(?:\([^)]*\))?\. \S+ (\d+(?:\.\d+)?)%")


def check_study_match(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """연구를 말하는 문장의 대상(사람 · 동물 · 세포)이 그 문장이 인용한 연구 근거와 같은지,
    인용한 연구 근거의 함량이 답에 있는지(조건 누락)."""
    values = {f["fact_id"]: f["value"] for f in facts}
    problems = []
    for sentence in _SENTENCE_SPLIT.split(answer):
        subjects = _SUBJECT_IN_ANSWER.findall(sentence)
        studies = [values[i] for i in _CITE_ID.findall(sentence)
                   if i in values and _STUDY.match(values[i])]  # fmt: skip
        if subjects and studies and not any(v.startswith(f"{subjects[0]} 연구") for v in studies):
            problems.append(f"연구 대상이 근거와 다름: {subjects[0]} 연구")
    plain = _strip(answer)
    for fid in dict.fromkeys(_CITE_ID.findall(answer)):
        m = _STUDY_CONC.match(values.get(fid, ""))
        if m and not re.search(rf"(?<![0-9.]){re.escape(m.group(1))}\s*%", plain):
            problems.append(f"인용한 연구의 함량이 답에 없음: [{fid}] {m.group(1)}%")
    return list(dict.fromkeys(problems))


CHECKS: dict[str, Callable[[str, list[dict[str, Any]]], list[str]]] = {
    "numbers": check_numbers,
    "verdicts": check_verdicts,
    "g3_drug": check_drug,
    "g4_absolute": check_absolute,
    "followup": check_followup,
    "duplicate_sentence": check_duplicates,
    "reg_order": check_reg_order,
    "conflict_one_side": check_conflict_one_side,
    "effect_class": check_effect_class,
    "study_match": check_study_match,
}


def run(
    answer: str, facts: list[dict[str, Any]], enabled: Iterable[str] | None = None
) -> dict[str, list[str]]:
    """켠 검사만 돌린다. enabled=None이면 전부. 모르는 이름은 거부한다."""
    names = list(CHECKS) if enabled is None else list(enabled)
    unknown = [n for n in names if n not in CHECKS]
    if unknown:
        raise ValueError(f"모르는 검사: {unknown} (가능: {list(CHECKS)})")
    return {name: CHECKS[name](answer, facts) for name in names}
