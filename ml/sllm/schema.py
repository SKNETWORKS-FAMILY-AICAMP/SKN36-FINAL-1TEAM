"""입력·출력 임시 형식과 검사.

여기 형식은 내부 연결 시험용 임시안이다(CONTRACT). D-19 사실 JSON이 합의되면
`adapt_facts`에서 D-19를 이 형식으로 바꾸거나, 이 형식 자체를 D-19에 맞춰 고친다.
필드 이름(id, subject, text, source 등)도 담당자 합의 전까지 임시다.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from typing import Any

CONTRACT = "temp-0"

QUERY = "query_understanding"
TASKS: dict[str, str] = {
    QUERY: "질문 이해",
    "ingredient_consult": "성분 상담",
    "combination_explain": "조합 설명",
    "experiment_note": "실험 노트",
}
# 질문 이해를 뺀 태스크는 사실 자료가 있어야 답한다.
NEEDS_FACTS = frozenset(TASKS) - {QUERY}

# 질문 이해 결과(data)의 임시 형식
INTENTS = (
    "ingredient_info",
    "combination_check",
    "regulation_check",
    "experiment",
    "other",
)
UNDERSTANDING_KEYS: dict[str, str] = {
    "intent": "str",
    "ingredients": "list[str]",
    "countries": "list[str]",
    "product_type": "str|null",
    "needs_clarification": "list[str]",
}

FACT_KEYS = ("id", "subject", "text", "source")

# 오류 코드
MISSING_FACTS = "missing_facts"
JSON_PARSE = "json_parse"
SCHEMA_VALIDATION = "schema_validation"
EMPTY_OUTPUT = "empty_output"
INCOMPLETE_OUTPUT = "incomplete_output"  # 상한·시간 제한으로 생성이 중단됨
INPUT_TOO_LONG = "input_too_long"
LOAD_FAILED = "load_failed"
GENERATE_FAILED = "generate_failed"
REMOTE_ERROR = "remote_error"


class FactsError(ValueError):
    """사실 자료가 임시 형식에 맞지 않는다."""


def check_task(task: str) -> str:
    if task not in TASKS:
        raise ValueError(f"모르는 태스크입니다: {task!r} (가능: {', '.join(TASKS)})")
    return task


def check_question(question: str) -> str:
    if not isinstance(question, str) or not question.strip():
        raise ValueError("질문은 비어 있지 않은 문자열이어야 합니다")
    return question.strip()


def adapt_facts(raw: dict[str, Any] | None) -> list[dict[str, str]]:
    """사실 자료를 임시 형식의 목록으로 바꾼다.

    임시 형식: {"items": [{"id", "subject", "text", "source"}, ...]}
    D-19가 정해지면 이 함수에서 D-19를 받아 바꾼다. id와 source는 그대로 보존한다.
    """
    if raw is None:
        return []
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        raise FactsError('사실 자료는 {"items": [...]} 모양이어야 합니다')
    items = []
    for i, item in enumerate(raw["items"]):
        if not isinstance(item, dict):
            raise FactsError(f"items[{i}]가 객체가 아닙니다")
        missing = [k for k in FACT_KEYS if k not in item]
        if missing:
            raise FactsError(f"items[{i}]에 {missing}가 없습니다")
        bad = [k for k in FACT_KEYS if not isinstance(item[k], str) or not item[k].strip()]
        if bad:
            raise FactsError(f"items[{i}]의 {bad}는 비어 있지 않은 문자열이어야 합니다")
        items.append({k: item[k] for k in FACT_KEYS})
    ids = [item["id"] for item in items]
    if len(set(ids)) != len(ids):
        raise FactsError("사실 id가 중복됩니다")
    return items


def _is_str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def validate_understanding(obj: Any) -> list[str]:
    """질문 이해 결과의 구조를 검사한다. 문제 목록을 돌려준다(비면 통과).

    구조만 본다. 뽑은 성분·의도가 맞는지는 검사하지 않는다(평가 단계의 일).
    """
    if not isinstance(obj, dict):
        return [f"최상위가 객체가 아닙니다: {type(obj).__name__}"]
    problems = []
    extra = sorted(set(obj) - set(UNDERSTANDING_KEYS))
    missing = sorted(set(UNDERSTANDING_KEYS) - set(obj))
    if extra:
        problems.append(f"허용하지 않는 키: {extra}")
    if missing:
        problems.append(f"빠진 키: {missing}")
    if "intent" in obj and obj["intent"] not in INTENTS:
        problems.append(f"intent 값이 목록에 없습니다: {obj['intent']!r}")
    for key in ("ingredients", "countries", "needs_clarification"):
        if key in obj and not _is_str_list(obj[key]):
            problems.append(f"{key}는 문자열 목록이어야 합니다")
    if "product_type" in obj and not (
        obj["product_type"] is None or isinstance(obj["product_type"], str)
    ):
        problems.append("product_type은 문자열이나 null이어야 합니다")
    return problems


_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


def parse_understanding(text: str) -> tuple[dict | None, str | None, list[str]]:
    """모델 출력에서 질문 이해 JSON을 꺼낸다.

    돌려주는 값: (data, 오류 코드, 문제 목록). 문법 오류와 구조 오류를 구분한다.
    실패하면 data는 None이다.
    """
    body = text.strip()
    fenced = _FENCE.match(body)
    if fenced:
        body = fenced.group(1)
    try:
        obj = json.loads(body)
    except json.JSONDecodeError as exc:
        return None, JSON_PARSE, [str(exc)]
    problems = validate_understanding(obj)
    if problems:
        return None, SCHEMA_VALIDATION, problems
    return obj, None, []


@dataclass
class Result:
    """generate()가 돌려주는 결과. to_dict()로 JSON에 넣는다."""

    task: str
    backend: str
    model: str | None
    revision: str | None  # None = 확인하지 못함
    text: str = ""
    data: dict | None = None
    error: str | None = None
    problems: list[str] = field(default_factory=list)
    finish_reason: str | None = None  # stop / length / time / None
    load_sec: float | None = None  # hf만
    generate_sec: float | None = None  # hf만
    request_sec: float | None = None  # remote만(네트워크·대기 포함, 모델 생성 시간이 아님)
    # 답이 나와도 근거 준수는 검증하지 않았다는 표시(이 단계에서는 항상 False)
    grounding_checked: bool = False
    contract: str = CONTRACT

    @property
    def ok(self) -> bool:
        return self.error is None

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["ok"] = self.ok
        return out
