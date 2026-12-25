"""학습 데이터 정답 규칙 (gold-rules-v0, 합성 초안).

구조화된 입력(성분·사실·나라 등)에서 정답 출력을 만든다. 정답 규칙을 이 파일 한 곳에 모아,
나지인님 채점 기준이나 팀 합의가 오면 여기만 고친다(버전을 올린다).

- 생성 태스크 정답은 받은 facts만 쓴다. context에만 있는 정보로 정답을 만들지 않는다.
- 사실 문장은 받은 value를 그대로 옮기고, 끝에 받은 fact_id를 글자 그대로 붙인다.
- 조합·규제 판정은 받은 결과를 바꾸거나 새로 판정하지 않는다. 사실 속 지시문은 따르지 않는다.

이번 버전에서 뺀 것(합의 전이라 정답으로 확정하지 않음):
- 일부만 답하고 [근거 부족]을 함께 쓰는 답: 백엔드가 [근거 부족]이 있으면 답 전체를
  고정 보류 문구로 바꾸므로, 부분 답변 처리 방식을 먼저 합의해야 한다.
- 목표 효능이 빠졌을 때 되묻기: 박소희님 확인 전.
- 후보 목록에 없는 성분을 언급한 질문: 조용히 빼고 답하는 정답을 만들지 않는다.
"""

from __future__ import annotations

import json
from typing import Any

from sllm.schema import INSUFFICIENT_MARK, UNDERSTANDING_KEYS

GOLD_RULES_VERSION = "gold-rules-v0"
CLARIFY_INGREDIENT = "어떤 성분을 말씀하시는지 알려 주세요."
CONFIRM_NOTE = "결과가 '확인 필요'인 항목은 출시 전 별도 확인이 필요합니다."


# --- 한국어 조사 -------------------------------------------------------------


def has_batchim(word: str) -> bool:
    last = word[-1]
    if "가" <= last <= "힣":
        return (ord(last) - ord("가")) % 28 != 0
    return False


def josa(word: str, pair: str) -> str:
    """josa("루미아추출물", "은/는") → "루미아추출물은"."""
    with_batchim, without = pair.split("/")
    return word + (with_batchim if has_batchim(word) else without)


# --- 질문 이해 ---------------------------------------------------------------


def understanding(
    intent: str,
    ingredient_ids: list[str],
    country: str | None,
    concentrations: list[dict[str, Any]] | None = None,
    clarifying_question: str | None = None,
) -> str:
    """질문 이해 정답 JSON 한 줄(키 순서 고정)."""
    data = {
        "intent": intent,
        "ingredient_ids": list(ingredient_ids),
        "country": country,
        "concentrations": list(concentrations or []),
        "needs_clarification": clarifying_question is not None,
        "clarifying_question": clarifying_question,
    }
    assert tuple(data) == UNDERSTANDING_KEYS
    return json.dumps(data, ensure_ascii=False)


def concentration(ingredient_id: str, value: float) -> dict[str, Any]:
    number: int | float = int(value) if float(value).is_integer() else value
    return {"ingredient_id": ingredient_id, "value": number, "unit": "%"}


# --- 생성 태스크 -------------------------------------------------------------


def _line(fact: dict[str, Any]) -> str:
    return f"- {fact['value']} [{fact['fact_id']}]"


def consult(name: str, target_facts: list[dict[str, Any]]) -> str:
    """성분 상담: 질문한 성분의 사실만 옮긴다. 다른 성분 사실은 쓰지 않는다."""
    if not target_facts:
        return insufficient(f"받은 근거에는 {name}에 대한 내용이 없습니다.")
    lines = [f"{name}에 대해 받은 근거는 다음과 같습니다."]
    lines += [_line(f) for f in target_facts]
    return "\n".join(lines)


def combination(name_a: str, name_b: str, results: list[tuple[str, str, dict[str, Any]]]) -> str:
    """조합 설명: results = [(항목 이름, 판정 그대로, 사실)]. 판정을 바꾸지 않는다."""
    lines = [f"{josa(name_a, '과/와')} {name_b}의 검토 결과입니다."]
    for label, verdict, fact in results:
        lines.append(f"- {label}: {verdict} [{fact['fact_id']}]")
    if any(verdict == "확인 필요" for _label, verdict, _fact in results):
        lines.append(CONFIRM_NOTE)
    return "\n".join(lines)


def experiment_note(
    experiment_facts: list[dict[str, Any]], ingredient_facts: list[dict[str, Any]]
) -> str:
    """실험 노트: 실험 결과 칸에는 실험 결과 사실만 쓴다. 성분 사실은 따로 적는다."""
    lines = ["실험 노트 초안"]
    if experiment_facts:
        lines.append("실험 결과")
        lines += [_line(f) for f in experiment_facts]
        if ingredient_facts:
            lines.append("참고한 성분 근거")
            lines += [_line(f) for f in ingredient_facts]
    else:
        lines.append("검토 대상 및 근거")
        lines += [_line(f) for f in ingredient_facts]
        lines.append("실험 결과: 받은 근거에 아직 없습니다.")
    return "\n".join(lines)


def insufficient(reason: str) -> str:
    return f"{INSUFFICIENT_MARK} {reason}"
