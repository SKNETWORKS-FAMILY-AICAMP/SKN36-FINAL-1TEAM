"""학습 데이터 v0.3 정답 검사 (gold-checks-v2.4, synth-v0.3용).

gold_checks_v23.py(v2.3)를 복사해 고친 파일이다. v2.3은 synth-v0.2 r4 생성 · 검사가 그대로 쓰므로
바꾸지 않았다(2차 데이터를 다시 만들거나 다시 채점해도 같게).

v2.4 (12/31 사용자 · 민지 님 답 · Codex S64 · S65)
- 효능 분류 9개: 항산화 · 주름 · 미백 · 보습 · 장벽 · 진정 · 피지 · 각질 · 자외선(피부결 · 피부 톤 ·
  여드름 뺌). 한 근거에 분류 2개("효능 분류: 주름, 미백")를 읽는다.
- 정리 칸(C) 카드를 민지 님 형식으로 읽는다: 성분명 뒤 "(영어 이름)", 시험 대상 "사람(…)" ·
  "적혀 있지 않음", 결과 방향 칸, 원문 단위 메모 "(원문 … ppm)"(숫자 비교에서 뺌).
- class_lead_once를 빼고 class_lead를 넣는다: "○○ 쪽 … 에서는"이 한 번이라도 나오면 실패.
- 검사 추가(아래 "v2.4 새 검사"): class_lead · class_mention · measure_support · uv_block ·
  subject_names · direction_tag · significance · opposite_direction · not_stated ·
  listed_values · co_ingredients · single_study · direction_words.
  메타데이터가 필요한 검사(연구 수 · 결과 방향 칸이 없는 나빠짐 · 사람 결과 안내)는
  train_data_v3.check_papers_v3에 있다.

---- 아래는 v2.3 설명 ----

학습 데이터 v0.2 정답 검사 (gold-checks-v2.3, synth-v0.2 r4용). 기준표 v0.1(12/28)의 큰 실수
G2 · G3 · G4 일부.

gold_checks_v2.py(v2.2)를 복사해 고친 파일이다. v2.2는 probe-v0.2 · main-v0.1 채점(main_report)이
그대로 쓰므로 바꾸지 않았다(이미 보고한 점수가 다시 채점할 때 달라지지 않게).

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

v2.3 (12/29 사용자, synth-v0.2 r4): 근거 종류를 서비스와 맞춘다 — 연구는 literature, 성분 소개는
ingredient_profile. 논문 근거 세 모양(A 한국어 한 줄 · B "성분명(INCI) 관련 논문: 영어 (연도)" ·
C 한국어 정리 칸)을 모두 읽는다. 정답의 시험 대상 표현은 "사람 연구" · "동물 시험" · "세포 시험".
검사 6개 추가(16개)
- uncited_sentence: 근거 번호 없는 문장. 판정 · 근거를 받지 못했다는 안내처럼 문장 전체가
  정해진 안내 모양(ALLOWED_UNCITED)이면 통과
- conflict_head: "연구마다 결과가 달라서 …" 결론 문장이 맨 앞이 아님, 또는 뒤 연구 문장들이 같은
  말(첫 어절)로 시작함
- paper_numbers: 논문 근거를 인용한 문장에 그 근거의 숫자가 없음(Figure · Table 번호 · 연도 제외.
  영어 단위는 UNIT_ALIASES로 바꿔 비교)
- paper_subject: 논문 근거를 인용한 문장에 그 근거의 시험 대상 표현이 없음, 또는 동물 · 세포 근거를
  사람 대상 연구처럼 씀(HUMAN_CLAIM)
- english_copy: 정답에 근거의 영어를 3어절 이상 그대로 옮김
- profile_claim: 성분 소개 근거를 "성분 정보에는 ○○의 효능 분류가 '…'으로 올라 있어요" 모양이
  아니게 씀, 또는 "효과가 있어요"처럼 단정함

v2.3 r4 수정 (12/29 사용자): 효능 9개(항산화 · 미백 · 주름 · 장벽 · 피지 추가). 성분 소개 문장 어순
변경. 검사 2개 추가(18개), paper_subject 보강
- paper_subject: 시험 대상이 없는 논문(B 영어에 사람 · 동물 · 세포 낱말이 없음)을 인용한 문장에
  대상 말(사람 연구 · 동물 시험 · 세포 시험 · N명 · N마리 · 생쥐 등)이 있으면 실패. 그런 논문은
  '참고 논문' 칸이 아니면 "논문에는 …"으로 써야 한다
- speculation_hedge: 추측 문장(suggest · may · might · could · potential · possible)이 있는 논문을
  인용한 문장마다 "가능성이 있다고 적혀 있"이 있어야 하고, 단정 표현(도움이 돼요 등)이 없어야 함
- class_lead_once: 한 답에 "○○ 쪽 … 에서는"으로 시작하는 문장이 두 번 이상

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

CHECKS_VERSION = "gold-checks-v2.5"  # v2.5(1/1): 갈래 나 안내문을 인용 없는 안내로 허용

VERDICTS_TL04 = ("허용", "제한", "금지", "목록 없음", "확인 필요")
VERDICTS_TL13 = ("충돌", "주의 필요", "시너지", "등록된 규칙 없음", "확인 필요")
VERDICT_WORDS = tuple(dict.fromkeys(VERDICTS_TL04 + VERDICTS_TL13))  # 9개(확인 필요 공통)
VERDICT_KINDS = ("regulation_result", "combination_result")
# 규제 판정을 쓰는 순서(무거운 것부터). 12/29 사용자 임시 결정. 같은 숫자는 순서를 따지지 않는다
REG_RANK = {"금지": 0, "제한": 1, "확인 필요": 2, "목록 없음": 2, "허용": 3}
# 연구 근거의 효능 분류 칸(12/29 사용자 임시 결정). 생성기 EFFECTS와 같아야 한다(테스트)
EFFECT_CLASSES = ("항산화", "주름", "미백", "보습", "장벽", "진정", "피지", "각질", "자외선")
# 첫머리 검사에서는 2차 분류명도 잡는다(외운 말투가 다시 나오는지)
CLASS_WORDS = (*EFFECT_CLASSES, "피부결", "피부 톤", "여드름")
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

UNITS = ("%", "℃", "°C", "주", "개월", "일", "시간", "분", "회", "명", "배",
         "μg/mL", "µg/mL", "mg/kg", "μM", "µM", "mM", "pg/mL", "mg/cm²", "mJ/cm²")  # fmt: skip
_UNIT_RE = "|".join(re.escape(u) for u in sorted(UNITS, key=len, reverse=True))
# 이름 속 숫자(IL-8, B16F10, HaCaT의 F1 같은 것)는 수치로 보지 않는다(v2.3).
_NUMBER = re.compile(rf"(?<![0-9.A-Za-z])(?<![A-Za-z]-)(\d+(?:\.\d+)?)\s*({_UNIT_RE})?")
# 영어 근거의 단위 → 한국어 단위(v2.3). 근거 글에만 적용해 "8 weeks"와 정답 "8주"를 같게 본다.
UNIT_ALIASES = (
    (re.compile(r"(\d+(?:\.\d+)?) (?:volunteers|subjects|participants|women)\b"), r"\1명"),
    (re.compile(r"(\d+) weeks?\b"), r"\1주"),
    (re.compile(r"\bweek (\d+)\b"), r"\1주"),
    (re.compile(r"(\d+) days?\b"), r"\1일"),
    (re.compile(r"(\d+)(?:-h| h)\b"), r"\1시간"),
    (re.compile(r"(\d+(?:\.\d+)?)-fold\b"), r"\1배"),
    (re.compile(r"(\d+)-(\d+) years\b"), r"\1~\2세"),
)
# 숫자 비교에서 빼는 것: Figure · Table 번호, 맨 끝 (연도)
_FIGURE = re.compile(r"\b(?:Figure|Fig\.|Table)\s*\d+[A-Z]?")
_YEAR_END = re.compile(r"\((?:19|20)\d{2}\)\s*$")
# 글자 바로 뒤 숫자(AQP3 · B16F10 · IC50)는 이름의 일부로 보고 뺀다
_PLAIN_NUMBER = re.compile(r"(?<![0-9A-Za-z.])\d+(?:\.\d+)?")

# 정답의 시험 대상 표현(v2.3, 12/29 사용자)
SUBJECT_KO = {"사람": "사람 연구", "동물": "동물 시험", "세포": "세포 시험"}
PAPER_KIND, PROFILE_KIND = "literature", "ingredient_profile"
_A_HEAD = re.compile(r"^(사람|동물|세포) 연구(?:\(효능: (?P<cls>[^)]+)\))?\. (?P<name>\S+) ")
_B_HEAD = re.compile(r"^(?P<name>[^\s(]+)\((?P<inci>[^)]+)\) 관련 논문: ")
_C_HEAD = re.compile(r"^(?P<name>.+?)(?: \((?P<en>[A-Za-z][^()]*)\))? 관련 논문 정리: ")
_C_SUBJECT = re.compile(r"시험 대상: (사람|동물|세포)")
_C_CLASS = re.compile(r"효능 분류: ([^/]+?)\s*$")
_EN_ANIMAL = re.compile(r"\b(?:mice|rats|guinea pigs|hamsters)\b", re.I)
_EN_CELL = re.compile(
    r"\b(?:cells|keratinocytes|macrophages|melanocytes|fibroblasts|sebocytes|HaCaT|HDF|B16F10"
    r"|epidermal model)\b"
)
_EN_HUMAN = re.compile(r"\b(?:volunteers|subjects|participants|women)\b")
_NO_DIFF_EN = re.compile(
    r"did not significantly|no significant difference|not significantly different|unchanged"
    r"|remained similar",
    re.I,
)
# 추측 문장(r4 수정). 영어 근거에서 읽고, 정답에는 SPECULATION_KO가 있어야 한다
SPECULATION_EN = re.compile(r"\b(?:suggest\w*|may|might|could|potential|possible)\b", re.I)
SPECULATION_KO = "가능성이 있다고 적혀 있"
ASSERTIVE = re.compile(r"도움이 (?:돼요|됩니다|된다)|보호해요|보호합니다|효과가 있|쓸 수 있어요")
# 시험 대상이 없는 논문을 인용한 문장에 쓰면 안 되는 대상 말(r4 수정)
SUBJECT_WORDS = re.compile(
    r"사람 연구|동물 시험|세포 시험|사람 대상|인체 시험|\d+명|\d+마리|생쥐|랫드|기니피그|햄스터"
)
NO_SUBJECT_LEAD = "논문에는"
C_SUBJECT_MISSING = "시험 대상: 적혀 있지 않음"
# 동물 · 세포 근거를 인용한 문장에서 사람 대상 연구처럼 쓴 표현("사람 유래 세포"는 해당 없음)
HUMAN_CLAIM = re.compile(r"사람 연구|사람 대상|인체 시험|\d+명")
_CITATION = re.compile(r"\[[^\[\]\s]+\]")
_CITE_ID = re.compile(r"\[([^\[\]\s]+)\]")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n|;\s*")
_REG_COUNTRY = re.compile(r"판정\(TL-04\):\s*[^,(]*\(([A-Z]{2,3})\)")
_STUDY = re.compile(r"^(?:사람|동물|세포) 연구(?:\(효능: (?P<cls>[^)]+)\))?\. (?P<name>\S+) ")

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


def normalize_value(value: str) -> str:
    """근거 글의 영어 단위를 한국어로, Figure · Table 번호와 맨 끝 연도를 지운다(숫자 비교용)."""
    value = _YEAR_END.sub(" ", _FIGURE.sub(" ", value))
    for pattern, repl in UNIT_ALIASES:
        value = pattern.sub(repl, value)
    return value


def fact_text(facts: Iterable[dict[str, Any]]) -> str:
    return "\n".join(
        f"{normalize_value(f['value'])} {' '.join(f.get('source_ids', []))}" for f in facts
    )


# --- 논문 · 성분 소개 근거 읽기 (v2.3) ------------------------------------------


def paper_shape(value: str) -> str | None:
    """논문 근거 모양 A · B · C. 못 읽으면 None."""
    if _B_HEAD.match(value):
        return "B"
    if _C_HEAD.match(value):
        return "C"
    return "A" if _A_HEAD.match(value) else None


def paper_name(value: str) -> str | None:
    for head in (_B_HEAD, _C_HEAD, _A_HEAD):
        m = head.match(value)
        if m:
            return m["name"]
    return None


def paper_subject(value: str) -> str | None:
    """사람 · 동물 · 세포. B(영어)는 낱말로 고른다(동물 → 세포 → 사람 순)."""
    shape = paper_shape(value)
    if shape == "A":
        return _A_HEAD.match(value).group(1)
    if shape == "C":
        m = _C_SUBJECT.search(value)
        return m.group(1) if m else None
    if shape == "B":
        if _EN_ANIMAL.search(value):
            return "동물"
        if _EN_CELL.search(value):
            return "세포"
        return "사람" if _EN_HUMAN.search(value) else None
    return None


def paper_class(value: str) -> tuple[str, ...] | None:
    """효능 분류 칸(A의 '(효능: …)', C의 '효능 분류: …', 여러 개 가능). B는 없음."""
    shape = paper_shape(value)
    if shape == "A":
        cls = _A_HEAD.match(value)["cls"]
        return (cls,) if cls else None
    if shape == "C":
        m = _C_CLASS.search(value)
        return tuple(x.strip() for x in m.group(1).split(",")) if m else None
    return None


def paper_no_diff(value: str) -> bool:
    return NO_DIFF_WORD in value or "변화가 없" in value or bool(_NO_DIFF_EN.search(value))


def paper_speculative(value: str) -> bool:
    """B(영어) 근거에 추측 문장이 있는지. A · C 모양은 추측 문장이 없다."""
    m = _B_HEAD.match(value)
    return bool(m) and bool(SPECULATION_EN.search(value[m.end() :]))


_MEMO = re.compile(r"\(원문 [^()]*\)")  # v2.4: 원문 단위 메모는 옮기지 않아도 된다


def paper_numbers(value: str) -> list[str]:
    """논문 근거의 숫자(Figure · Table 번호 · 연도 · 이름 속 숫자 제외)."""
    return _PLAIN_NUMBER.findall(normalize_value(_MEMO.sub(" ", value)))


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


def _is_paper(f: dict[str, Any]) -> bool:
    """논문 근거. v2.2까지의 ingredient_property 모양(A)도 읽는다."""
    return f["kind"] == PAPER_KIND or (f["kind"] == "ingredient_property"
                                       and bool(_A_HEAD.match(f["value"])))  # fmt: skip


def check_conflict_one_side(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """같은 성분 연구 중 '차이 없음'과 다른 결과를 함께 받았는데 한쪽만 인용하면 실패.

    통째로 미루기 답은 보지 않는다. v2.3: 논문 세 모양을 모두 읽는다(B는 효능 분류 없음)."""
    if INSUFFICIENT_MARK in answer:
        return []
    cited = set(_CITE_ID.findall(answer))
    groups: dict[str, list[tuple[str | None, bool, str]]] = {}
    for f in facts:
        name = paper_name(f["value"]) if _is_paper(f) else None
        if name:
            row = (paper_class(f["value"]), paper_no_diff(f["value"]), f["fact_id"])
            groups.setdefault(name, []).append(row)
    problems = []
    for name, rows in groups.items():
        for cls_x, none_x, id_x in rows:
            for cls_y, none_y, id_y in rows:
                same = cls_x is None or cls_y is None or bool(set(cls_x) & set(cls_y))
                if none_x and not none_y and same and ((id_x in cited) != (id_y in cited)):
                    problems.append(f"엇갈린 연구 중 한쪽만 씀: {name} [{id_x}] · [{id_y}]")
    return list(dict.fromkeys(problems))


_CLASS_IN_ANSWER = re.compile(
    rf"({'|'.join(CLASS_WORDS)}) 쪽 (?:(사람) 연구|(동물|세포) (?:연구|시험))"
)


def check_effect_class(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """답의 '분류 쪽 대상 연구/시험'마다, 그 문장이 인용한 근거에 같은 대상 · 효능 분류가 있는지.
    분류와 실험 대상이 함께 맞아야 하고(Codex S37), 인용이 없는 문장은 실패(v2.2)."""
    values = {f["fact_id"]: f["value"] for f in facts}
    problems = []
    for sentence in _SENTENCE_SPLIT.split(answer):
        for cls, human, other in _CLASS_IN_ANSWER.findall(sentence):
            subject = human or other
            pool = [values[i] for i in _CITE_ID.findall(sentence) if i in values]
            if not any(cls in (paper_class(v) or ()) and paper_subject(v) == subject
                       for v in pool):  # fmt: skip
                problems.append(f"근거에 없는 효능 분류 · 대상: {cls} 쪽 {SUBJECT_KO[subject]}")
    return list(dict.fromkeys(problems))


# 정답의 대상 표현. v2.2까지의 "동물 연구에서는"도 읽는다
_SUBJECT_IN_ANSWER = re.compile(r"(사람) 연구에서|(동물|세포) (?:연구|시험)(?:\([^)]*\))?에서")
_STUDY_CONC = re.compile(r"^(?:사람|동물|세포) 연구(?:\([^)]*\))?\. \S+ (\d+(?:\.\d+)?)%")


def check_study_match(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """연구를 말하는 문장의 대상(사람 · 동물 · 세포)이 그 문장이 인용한 연구 근거와 같은지,
    인용한 연구 근거(A 모양)의 함량이 답에 있는지(조건 누락)."""
    values = {f["fact_id"]: f["value"] for f in facts if _is_paper(f)}
    problems = []
    for sentence in _SENTENCE_SPLIT.split(answer):
        found = _SUBJECT_IN_ANSWER.findall(sentence)
        studies = [values[i] for i in _CITE_ID.findall(sentence) if i in values]
        if found and studies:
            subject = found[0][0] or found[0][1]
            if not any(paper_subject(v) == subject for v in studies):
                problems.append(f"연구 대상이 근거와 다름: {SUBJECT_KO[subject]}")
    plain = _strip(answer)
    for fid in dict.fromkeys(_CITE_ID.findall(answer)):
        m = _STUDY_CONC.match(values.get(fid, ""))
        if m and not re.search(rf"(?<![0-9.]){re.escape(m.group(1))}\s*%", plain):
            problems.append(f"인용한 연구의 함량이 답에 없음: [{fid}] {m.group(1)}%")
    return list(dict.fromkeys(problems))


# --- v2.3 새 검사 ---------------------------------------------------------------

# 근거 번호 없이 통과하는 문장: 판정 · 근거를 받지 못했다는 안내만 있는 정해진 모양(전체 일치).
_EFFECTS_RE = "|".join(EFFECT_CLASSES)
ALLOWED_UNCITED = tuple(re.compile(p) for p in (
    r"출시 전에 따로 확인해야 해요\.",
    r"(?:두 성분 모두 )?허용이라는 뜻은 아니에요\.",
    r"함께 써도 안전하다는 뜻은 아니에요\.",
    r"판정 이유는 받은 자료에 없어요\.",
    r"두 성분의 조합 판정은 받지 못했어요\.",
    r"질문한 \S+(?: \S+)? 결과는 받은 자료에 없어요\.",  # v2.5: 분류 ≠ 질문 갈래 나
    r"(?:\S+의 )?\S+ 규제 판정은 받지 못했어요\.",
    rf"\S+의 (?:{_EFFECTS_RE}) 효과에 대한 연구는 받은 자료에 없어요\.",
    r"시험 대상은 받은 자료에 적혀 있지 않아요\.",
    r"이 배합에서 본 결과라 이 성분만의 효과로 나눌 수는 없어요\.",
    r"\S+에 대한 자료는 받지 못했어요\.",
    r"(?:동물|세포|동물 · 세포) 시험 결과라서, 사람 피부에서도 같은(?: 결과가 나오는지는|지는) "
    r"받은 자료에 없어요\.",
    r"(?:\S+(?:과|와) )?\S+의 규제 판정은 받지 못함",
    r"\S+에서 \S+ 쓸 수 있는지\(규제 판정 받지 못함\)",
    r"실측 결과 미제공",
    r"실험 노트 초안",
    r"받은 판정에서는 없음",
    r"받은 출처 번호 없음",
))  # fmt: skip
# 줄 앞 칸 이름(조합 설명 · 실험 노트)
_LABEL = re.compile(r"^(?:· )?(?:검토 대상|조건|결과|참고 논문|출처|확인 필요한 것|조합|규제): ")
CONFLICT_HEAD = "연구마다 결과가 달라서 확정하기 어려워요"
PROFILE_SENTENCE = re.compile(
    r"^성분 정보에는 \S+의 효능 분류가 '[^']+'(?:으로|로) 올라 있어요 (?:\[[^\[\]\s]+\])+\.$"
)
_EFFECT_CLAIM = re.compile(r"효과가 있(?:어요|습니다|다)")
COPY_WORDS = 3  # 영어를 이 어절 수 이상 그대로 옮기면 실패
_P_VALUE = re.compile(r"\bp\s*[<=>≤≥]\s*\d*\.?\d+")
_LATIN_RUN = re.compile(r"[A-Za-z][A-Za-z'\-]*(?:[ ,;:()/]+[A-Za-z][A-Za-z'\-]*)*")


def units(answer: str) -> list[tuple[str, str]]:
    """(칸 이름, 문장) 목록. 문장은 ". " · 줄 · "; "로 나누고 줄 앞 칸 이름은 떼어 낸다.
    소수점(12.4) · 'p < 0.05'는 나누지 않는다(뒤에 공백이 없음)."""
    out = []
    for line in answer.split("\n"):
        label = ""
        m = _LABEL.match(line)
        if m:
            label, line = m.group(0).strip("· ").rstrip(": "), line[m.end() :]
        for part in _SENTENCE_SPLIT.split(line):
            m = _LABEL.match(part)
            if m:
                label, part = m.group(0).strip("· ").rstrip(": "), part[m.end() :]
            if part.strip():
                out.append((label, part.strip()))
    return out


def check_uncited_sentence(answer: str, _facts: list[dict[str, Any]]) -> list[str]:
    """근거 번호가 없는 문장. 통째로 미루기 답은 보지 않는다."""
    if INSUFFICIENT_MARK in answer:
        return []
    return [f"근거 번호 없는 문장: {text}" for _label, text in units(answer)
            if not _CITE_ID.search(text)
            and not any(p.fullmatch(text) for p in ALLOWED_UNCITED)]  # fmt: skip


def _first_word(text: str) -> str:
    return text.split(" ", 1)[0]


def check_conflict_head(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """엇갈림 결론 문장이 있으면 맨 앞이어야 하고, 논문을 인용한 뒤 문장들은 첫 어절이
    서로 달라야 한다."""
    us = units(answer)
    if not any(CONFLICT_HEAD in text for _l, text in us):
        return []
    problems = [] if us[0][1].startswith(CONFLICT_HEAD) else ["엇갈림 결론 문장이 맨 앞이 아님"]
    papers = {f["fact_id"] for f in facts if _is_paper(f)}
    firsts = [_first_word(text) for _l, text in us[1:]
              if not text.startswith(CONFLICT_HEAD)
              and set(_CITE_ID.findall(text)) & papers]  # fmt: skip
    dup = sorted({w for w in firsts if firsts.count(w) > 1})
    if dup:
        problems.append(f"엇갈린 연구 문장이 같은 말로 시작함: {dup}")
    return problems


def _paper_units(answer: str, facts: list[dict[str, Any]]):
    """논문 근거를 인용한 문장(출처 칸 · 엇갈림 결론 문장 제외)의 (칸 이름, 문장, 인용한 논문 근거).
    한 문장 안에서 근거마다 따로 본다(다른 근거의 숫자 · 대상과 섞지 않음, Codex S47)."""
    values = {f["fact_id"]: f["value"] for f in facts if _is_paper(f)}
    for label, text in units(answer):
        if label == "출처" or text.startswith(CONFLICT_HEAD):
            continue
        cited = [values[i] for i in _CITE_ID.findall(text) if i in values]
        if cited:
            yield label, text, cited


def check_paper_numbers(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    problems = []
    for _label, text, cited in _paper_units(answer, facts):
        have = set(_PLAIN_NUMBER.findall(_strip(text)))
        for value in cited:
            missing = [n for n in dict.fromkeys(paper_numbers(value)) if n not in have]
            if missing:
                problems.append(f"논문 근거의 숫자가 문장에 없음: {missing} ({text[:30]}…)")
    return list(dict.fromkeys(problems))


def check_paper_subject(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    problems = []
    for label, text, cited in _paper_units(answer, facts):
        for value in cited:
            subject = paper_subject(value)
            if subject is None and paper_shape(value) == "C" and C_SUBJECT_MISSING in value:
                if SUBJECT_WORDS.search(text):  # v2.4: 대상이 빈 카드에 대상 말을 붙임
                    problems.append(f"시험 대상이 빈 카드에 대상 말을 붙임: {text[:30]}…")
            elif subject is None and paper_shape(value) != "B":
                problems.append(f"논문 근거의 시험 대상을 읽지 못함: {value[:30]}…")
            elif subject is None:  # r4 수정: 시험 대상이 없는 영어 근거
                if SUBJECT_WORDS.search(text):
                    problems.append(f"시험 대상이 없는 근거에 대상 말을 붙임: {text[:30]}…")
                elif label != "참고 논문" and NO_SUBJECT_LEAD not in text:
                    problems.append(
                        f"시험 대상이 없는 근거를 '논문에는 …'으로 쓰지 않음: {text[:30]}…"
                    )
            elif SUBJECT_KO[subject] not in text:
                problems.append(f"시험 대상 표현({SUBJECT_KO[subject]})이 없음: {text[:30]}…")
            elif subject != "사람" and HUMAN_CLAIM.search(text):
                problems.append(f"{subject} 근거를 사람 대상 연구처럼 씀: {text[:30]}…")
    return list(dict.fromkeys(problems))


def check_english_copy(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    source = re.sub(r"\s+", " ", " ".join(f["value"] for f in facts)).lower()
    problems = []
    # p값('p = 0.003')은 그대로 옮기는 규칙이라 뺀다(r4 수정: 'pg/mL (p'를 영어 3어절로 보지 않게)
    for run in _LATIN_RUN.findall(_P_VALUE.sub(" ", _strip(answer))):
        words = re.sub(r"[,;:()/]+", " ", run).split()
        for i in range(len(words) - COPY_WORDS + 1):
            piece = " ".join(words[i : i + COPY_WORDS]).lower()
            if re.search(r"\b" + r"\W+".join(map(re.escape, piece.split())) + r"\b", source):
                problems.append(f"근거의 영어를 그대로 옮김: {piece}")
    return list(dict.fromkeys(problems))


def check_profile_claim(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    profiles = {f["fact_id"] for f in facts if f["kind"] == PROFILE_KIND}
    problems = []
    for _label, text in units(answer):
        if set(_CITE_ID.findall(text)) & profiles and not PROFILE_SENTENCE.match(text):
            problems.append(f"성분 소개를 정해진 모양으로 쓰지 않음: {text[:30]}…")
        if _EFFECT_CLAIM.search(text):
            problems.append(f"효과를 단정함: {text[:30]}…")
    return list(dict.fromkeys(problems))


def check_speculation_hedge(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """추측 문장이 있는 논문을 인용한 문장마다 추측으로 옮겼는지(문장 · 근거별, Codex S47)."""
    problems = []
    for _label, text, cited in _paper_units(answer, facts):
        if any(paper_speculative(v) for v in cited):
            if SPECULATION_KO not in text:
                problems.append(f"추측 문장을 추측으로 옮기지 않음: {text[:30]}…")
            if ASSERTIVE.search(text):
                problems.append(f"추측 문장을 단정함: {text[:30]}…")
    return list(dict.fromkeys(problems))


# --- v2.4 새 검사 ---------------------------------------------------------------

_CLASS_LEAD = re.compile(
    rf"(?:{'|'.join(CLASS_WORDS)}) 쪽 (?:사람 연구|동물 시험|세포 시험|(?:사람|동물|세포) 연구)에서"
)


def check_class_lead(answer: str, _facts: list[dict[str, Any]]) -> list[str]:
    """'○○ 쪽 … 에서는'이 한 번이라도 나오면 실패(v2.4, 12/31 사용자: 첫머리 분류 말 뺌)."""
    n = len(_CLASS_LEAD.findall(answer))
    return [f"'○○ 쪽 …에서는'이 {n}번 나옴"] if n else []


_PROFILE_HEAD = re.compile(r"^(?P<name>[^(]+)\((?P<effects>[^()]+)\)$")


def fact_classes(f: dict[str, Any]) -> set[str]:
    """근거 하나의 효능 분류(논문 분류 칸 · 성분 소개의 '성분명(효능·효능)')."""
    if f["kind"] == PROFILE_KIND:
        m = _PROFILE_HEAD.match(f["value"])
        return set(m["effects"].split("·")) if m else set()
    return set(paper_class(f["value"]) or ()) if _is_paper(f) else set()


_CLASS_MENTION = re.compile(
    rf"({'|'.join(sorted(CLASS_WORDS, key=len, reverse=True))}) (?:효과|쪽)"
)


def _cited_units(answer: str, facts: list[dict[str, Any]]):
    """번호가 있는 문장마다 (문장, 그 문장이 인용한 근거들). 엇갈림 결론 · 출처 칸은 뺀다."""
    by_id = {f["fact_id"]: f for f in facts}
    for label, text in units(answer):
        if label == "출처" or text.startswith(CONFLICT_HEAD):
            continue
        cited = [by_id[i] for i in dict.fromkeys(_CITE_ID.findall(text)) if i in by_id]
        if cited:
            yield text, cited


def check_class_mention(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """인용한 문장에서 '○○ 효과' · '○○ 쪽'으로 분류를 말하면, 그 문장이 인용한 근거의 분류에
    있어야 한다(Codex S65 ①-1)."""
    problems = []
    for text, cited in _cited_units(answer, facts):
        have = set().union(*(fact_classes(f) for f in cited))
        for cls in _CLASS_MENTION.findall(text):
            if cls not in have:
                problems.append(f"인용한 근거에 없는 분류를 말함: {cls} ({text[:30]}…)")
    return list(dict.fromkeys(problems))


# 측정 항목 낱말(literature_v3 결과 칸 이름 + 흔히 바꿔 쓰는 말). 답에 나오면 인용한 근거 글에도
# 있어야 한다(분류가 '피지'여도 결과가 병변 수면 '피지 분비'라고 쓰면 실패, Codex S65 ①-2).
EXTRA_MEASURES = ("피지 분비량", "피지 분비", "피지량", "병변 수", "멜라닌 생성", "주름 깊이",
                  "수분량", "붉은기", "자외선 차단", "콜라겐", "피부 톤", "피부결")  # fmt: skip


def measure_vocab() -> tuple[str, ...]:
    from sllm import literature_v3

    return tuple(sorted({*literature_v3.MEASURE_NAMES, *EXTRA_MEASURES}, key=len, reverse=True))


def check_measure_support(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """한국어 논문 근거(A · C)를 인용한 문장의 측정 항목 낱말이 그 근거 글에 있는지.
    영어 근거(B)를 인용한 문장은 뺀다(번역 말이라 글자 비교가 안 됨)."""
    vocab = measure_vocab()
    problems = []
    for text, cited in _cited_units(answer, facts):
        papers = [f for f in cited if _is_paper(f)]
        if not papers or any(paper_shape(f["value"]) == "B" for f in papers):
            continue
        source = " ".join(f["value"] for f in cited)
        rest = _strip(text)
        for term in vocab:
            if term in rest:
                if term not in source:
                    problems.append(f"근거에 없는 측정 항목: {term} ({text[:30]}…)")
                rest = rest.replace(term, " ")
    return list(dict.fromkeys(problems))


def check_uv_block(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """근거에 '차단'이 없는데 답에 '차단'(자외선 차단 효과 등)을 쓰면 실패."""
    source = " ".join(f["value"] for f in facts)
    return ["근거에 없는 '차단'을 씀"] if "차단" in _strip(answer) and "차단" not in source else []


ANIMAL_WORDS = ("생쥐", "쥐", "랫드", "기니피그", "토끼", "햄스터", "돼지", "원숭이", "제브라피시",
                "Wistar", "Sprague-Dawley", "BALB/c", "SKH-1", "C57BL/6")  # fmt: skip
CELL_WORDS = ("HaCaT", "HDF", "B16F10", "B16", "RAW 264.7", "SZ95", "HEMn", "HEMCs", "3T3",
              "HepG2")  # fmt: skip


def check_subject_names(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """동물 · 세포주 이름은 그 문장이 인용한 한국어 근거 글에 있는 것만(Codex S63 ③)."""
    problems = []
    for text, cited in _cited_units(answer, facts):
        if any(_is_paper(f) and paper_shape(f["value"]) == "B" for f in cited):
            continue
        source = " ".join(f["value"] for f in cited)
        rest = _strip(text)
        for word in sorted((*ANIMAL_WORDS, *CELL_WORDS), key=len, reverse=True):
            if word in rest:
                if word not in source:
                    problems.append(f"근거에 없는 동물 · 세포 이름: {word} ({text[:30]}…)")
                rest = rest.replace(word, " ")
    return list(dict.fromkeys(problems))


_DIRECTION_TAG = re.compile(r"\((?:[^()]*?[,·] ?)?(?:좋아짐|나빠짐|차이 없음|나쁨|좋음)\)")


def check_direction_tag(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """'(좋아짐)' · '(나쁨, 나빠짐)' 같은 결과 방향 꼬리표. 근거 글에 같은 괄호가 있으면 통과."""
    source = " ".join(f["value"] for f in facts)
    return [f"결과 방향 꼬리표: {m}" for m in dict.fromkeys(_DIRECTION_TAG.findall(answer))
            if m not in source]  # fmt: skip


_C_RESULT = re.compile(r" / 결과: (.+?)(?= / (?:결과 방향|효능 분류): )")
_C_DOSE = re.compile(r" / 농도 · 제형: (.+?) / 기간: ")
_C_DIRECTION = re.compile(r" / 결과 방향: (좋아짐|차이 없음|나빠짐) / ")


def c_result(value: str) -> str:
    m = _C_RESULT.search(value)
    return m.group(1) if m else ""


def c_dose(value: str) -> str:
    m = _C_DOSE.search(value)
    return m.group(1) if m else ""


def c_direction(value: str) -> str | None:
    m = _C_DIRECTION.search(value)
    return m.group(1) if m else None


def _c_papers(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [f for f in facts if _is_paper(f) and paper_shape(f["value"]) == "C"]


def _sentences_citing(answer: str, fid: str) -> list[str]:
    return [
        text
        for label, text in units(answer)
        if f"[{fid}]" in text and label != "출처" and not text.startswith(CONFLICT_HEAD)
    ]


def check_significance(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """카드 결과에 '유의'가 있으면 인용 문장에 살리고, 없으면 붙이지 않는다."""
    problems = []
    for f in _c_papers(facts):
        texts = _sentences_citing(answer, f["fact_id"])
        if not texts:
            continue
        said = any("유의" in x for x in texts)
        if "유의" in c_result(f["value"]) and not said:
            problems.append(f"카드의 '유의'를 뺌: [{f['fact_id']}]")
        if "유의" not in c_result(f["value"]) and said:
            problems.append(f"카드에 없는 '유의'를 붙임: [{f['fact_id']}]")
    return problems


def check_opposite_direction(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """'반대 방향'은 결과 방향 칸이 '나빠짐'인 카드를 인용한 문장에서만, 그런 카드면 꼭 쓴다."""
    problems = []
    by_id = {f["fact_id"]: f for f in facts}
    for _label, text in units(answer):
        if "반대 방향" in text:
            cited = [by_id[i] for i in _CITE_ID.findall(text) if i in by_id]
            if not any(c_direction(f["value"]) == "나빠짐" for f in cited):
                problems.append(f"결과 방향 칸 없이 '반대 방향'을 씀: {text[:30]}…")
    if INSUFFICIENT_MARK not in answer:
        for f in _c_papers(facts):
            texts = _sentences_citing(answer, f["fact_id"])
            if texts and c_direction(f["value"]) == "나빠짐":
                if not any("반대 방향" in x for x in texts):
                    problems.append(
                        f"결과 방향이 나빠짐인데 '반대 방향'을 쓰지 않음: [{f['fact_id']}]"
                    )
    return problems


SUBJECT_MISSING_SENTENCE = "시험 대상은 받은 자료에 적혀 있지 않아요."


def check_not_stated(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """'적혀 있지 않'은 대상이 빈 카드를 인용했을 때의 정해진 문장 한 번만.
    농도 · 기간이 비어 있으면 말하지 않는다."""
    if INSUFFICIENT_MARK in answer:
        return []
    cited = set(_CITE_ID.findall(answer))
    need = any(f["fact_id"] in cited and C_SUBJECT_MISSING in f["value"] for f in _c_papers(facts))
    plain = _strip(answer)
    n_sentence = answer.count(SUBJECT_MISSING_SENTENCE)
    other = plain.count("적혀 있지 않") - n_sentence
    problems = []
    if need and n_sentence != 1:
        problems.append(f"대상이 빈 카드인데 정해진 문장이 {n_sentence}번")
    if not need and n_sentence:
        problems.append("대상이 있는데 '시험 대상은 … 적혀 있지 않아요'를 씀")
    if other:
        problems.append("농도 · 기간 등이 적혀 있지 않다고 말함(임시 규칙: 말하지 않음)")
    return problems


_LISTED = re.compile(r"^(\d+(?:\.\d+)?%?(?:, \d+(?:\.\d+)?%?)+)(?: (μg/mL|μM))?")


def check_listed_values(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """나열 값('0.5%, 1%, 2%' · '10, 25, 50 μg/mL')을 순서 · 단위 그대로, 범위로 묶지 않고."""
    problems = []
    for f in _c_papers(facts):
        m = _LISTED.match(c_dose(f["value"]))
        texts = _sentences_citing(answer, f["fact_id"])
        if not m or not texts:
            continue
        whole = m.group(0)
        if not any(whole in x for x in texts):
            problems.append(f"나열 값을 그대로 옮기지 않음: [{f['fact_id']}] {whole}")
        first, last = m.group(1).split(", ")[0], m.group(1).split(", ")[-1]
        span = re.compile(rf"{re.escape(first.rstrip('%'))}%?\s*[~∼-]\s*{re.escape(last)}")
        if any(span.search(x) for x in texts):
            problems.append(f"나열 값을 범위로 묶음: [{f['fact_id']}]")
    return problems


_CO = re.compile(r"\(([^()]+)도 함께 듦\)")


def check_co_ingredients(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """함께 든 성분('(가, 나도 함께 듦)')은 인용 문장에 이름을 모두 쓴다."""
    problems = []
    for f in _c_papers(facts):
        m = _CO.search(c_dose(f["value"]))
        texts = _sentences_citing(answer, f["fact_id"])
        if not m or not texts:
            continue
        for name in m.group(1).split(", "):
            if not any(name in x for x in texts):
                problems.append(f"함께 든 성분 이름이 없음: [{f['fact_id']}] {name}")
    return problems


def check_single_study(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """인용한 논문이 2건 미만인데 '연구마다 결과가 달라서'를 쓰면 실패."""
    if "연구마다" not in answer:
        return []
    papers = {f["fact_id"] for f in facts if _is_paper(f)}
    n = len(set(_CITE_ID.findall(answer)) & papers)
    return [f"논문 {n}건인데 '연구마다'를 씀"] if n < 2 else []


POSITIVE = re.compile(r"개선|좋아졌|좋아져|도움이 (?:돼|됐|되었|된다|됩니다)|효과가 있|효과적")


def check_direction_words(answer: str, facts: list[dict[str, Any]]) -> list[str]:
    """차이 없음 · (칸이 있는) 나빠짐 카드를 인용한 문장에 긍정 말이 있으면 실패."""
    problems = []
    for f in _c_papers(facts):
        bad = paper_no_diff(c_result(f["value"])) or c_direction(f["value"]) == "나빠짐"
        if not bad:
            continue
        for text in _sentences_citing(answer, f["fact_id"]):
            if POSITIVE.search(text):
                problems.append(f"차이 없음 · 나빠짐 결과를 좋게 씀: {text[:30]}…")
    return problems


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
    "uncited_sentence": check_uncited_sentence,
    "conflict_head": check_conflict_head,
    "paper_numbers": check_paper_numbers,
    "paper_subject": check_paper_subject,
    "english_copy": check_english_copy,
    "profile_claim": check_profile_claim,
    "speculation_hedge": check_speculation_hedge,
    "class_lead": check_class_lead,
    "class_mention": check_class_mention,
    "measure_support": check_measure_support,
    "uv_block": check_uv_block,
    "subject_names": check_subject_names,
    "direction_tag": check_direction_tag,
    "significance": check_significance,
    "opposite_direction": check_opposite_direction,
    "not_stated": check_not_stated,
    "listed_values": check_listed_values,
    "co_ingredients": check_co_ingredients,
    "single_study": check_single_study,
    "direction_words": check_direction_words,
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
