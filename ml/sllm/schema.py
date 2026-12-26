"""입력·출력 임시 형식과 검사 (CONTRACT = temp-2).

temp-2: dev 6c27ea3(PR #27)의 팀 계약 backend/app/ai/sllm_contract.py에 맞췄다
(context.project.market_country·product_type, 국가 코드 대문자 2글자, 함량 0~100%,
사실 value 문자열).

성공 응답은 6키 {"task", "text", "data", "model", "mode", "latency_ms"}로 고정한다.
context·concentrations·intent 목록·오류 표현 등 회신에 정해지지 않은 부분은 임시안이며,
나지인님 스키마·D-19가 정해지면 adapt_context / adapt_facts 와 이 파일만 고친다.

검사는 "형식"만 본다. 인용한 fact_id가 받은 사실에 있는지는 보지만, 그 사실을
왜곡 없이 설명했는지(근거 충실도)는 보지 않는다. status=ok는 근거 검증 통과가 아니다.
"""

from __future__ import annotations

import math
import re
from typing import Any

CONTRACT = "temp-2"

UNDERSTAND = "understand_question"
TASKS: dict[str, str] = {
    UNDERSTAND: "질문 이해",
    "ingredient_consult": "성분 상담",
    "combination_explain": "조합 설명",
    "experiment_note": "실험 노트",
}
GENERATIVE = frozenset(TASKS) - {UNDERSTAND}
MODES = ("mock", "base", "finetuned")
RESPONSE_KEYS = ("task", "text", "data", "model", "mode", "latency_ms")

# --- 임시 목록 (합의 전) ---------------------------------------------------
INTENTS = (
    "ingredient_info",
    "combination_check",
    "regulation_check",
    "experiment_note",
    "other",
)
UNITS = ("%",)
CONCENTRATION_RANGE = (0, 100)  # 팀 계약: 0 이상 100 이하(%)
COUNTRY_CODE = re.compile(r"[A-Z]{2}")  # 팀 계약: US, JP 같은 대문자 2글자
CONTEXT_KEYS = ("project", "ingredient_candidates", "recent_ingredients")
PROJECT_KEYS = ("market_country", "product_type")
UNDERSTANDING_KEYS = (
    "intent",
    "ingredient_ids",
    "country",
    "concentrations",
    "needs_clarification",
    "clarifying_question",
)
OK, INSUFFICIENT = "ok", "insufficient_evidence"
INSUFFICIENT_MARK = "[근거 부족]"
INSUFFICIENT_TEXT = "제공된 근거가 없어 답할 수 없습니다. 확인이 필요합니다."

# --- 오류 코드 → HTTP 상태 -------------------------------------------------
HTTP_STATUS: dict[str, int] = {
    "invalid_request": 422,
    "input_too_long": 422,
    "json_parse": 502,
    "schema_validation": 502,
    "citation_missing": 502,
    "unknown_citation": 502,
    "empty_output": 502,
    "incomplete_output": 502,
    "load_failed": 502,
    "generate_failed": 502,
    "remote_error": 502,
    "citation_format": 502,
    "timeout": 504,
    "unauthorized": 401,
    "busy": 503,
}


class SllmError(Exception):
    """실패. code는 HTTP_STATUS의 키다. message에 질문·사실·키·내부 예외 내용을 넣지 않는다.

    run에는 실행 기록(원시 생성문·종료 사유 등)이 붙을 수 있다. 응답으로 내보내지 않는다.
    """

    def __init__(self, code: str, message: str = "", problems: list[str] | None = None):
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code
        self.message = message
        self.problems = problems or []
        self.run: Any = None

    @property
    def http_status(self) -> int:
        return HTTP_STATUS.get(self.code, 500)

    def to_body(self) -> dict[str, Any]:
        return {"error": {"code": self.code, "message": self.message}}


def invalid(message: str) -> SllmError:
    return SllmError("invalid_request", message)


# --- 입력 -----------------------------------------------------------------


def check_task(task: Any) -> str:
    if not isinstance(task, str) or task not in TASKS:
        raise invalid(f"모르는 태스크입니다 (가능: {', '.join(TASKS)})")
    return task


def check_question(question: Any) -> str:
    if not isinstance(question, str) or not question.strip():
        raise invalid("question은 비어 있지 않은 문자열이어야 합니다")
    return question.strip()


def _nonempty_str(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def adapt_facts(raw: Any) -> list[dict[str, Any]]:
    """{"items": [{"fact_id", "kind", "value", "source_ids": [...]}]} → 사실 목록.

    D-19 확정 전 임시 형식(팀 계약 Fact). value는 문자열.
    fact_id·source_ids는 그대로 보존한다.
    """
    if raw is None:
        return []
    if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
        raise invalid('facts는 {"items": [...]} 모양이어야 합니다')
    items = []
    for i, item in enumerate(raw["items"]):
        if not isinstance(item, dict):
            raise invalid(f"facts.items[{i}]가 객체가 아닙니다")
        if not _nonempty_str(item.get("fact_id")) or not _nonempty_str(item.get("kind")):
            raise invalid(f"facts.items[{i}]의 fact_id·kind는 비어 있지 않은 문자열이어야 합니다")
        if re.search(r"[\s\[\]]", item["fact_id"]):
            raise invalid(f"facts.items[{i}]의 fact_id에 공백·대괄호를 쓸 수 없습니다")
        if not isinstance(item.get("value"), str):
            raise invalid(f"facts.items[{i}]의 value는 문자열이어야 합니다")
        sources = item.get("source_ids")
        if not isinstance(sources, list) or not all(_nonempty_str(s) for s in sources):
            raise invalid(f"facts.items[{i}]의 source_ids는 문자열 목록이어야 합니다")
        items.append(
            {
                "fact_id": item["fact_id"],
                "kind": item["kind"],
                "value": item["value"],
                "source_ids": list(sources),
            }
        )
    ids = [item["fact_id"] for item in items]
    if len(set(ids)) != len(ids):
        raise invalid("fact_id가 중복됩니다")
    return items


def _ingredients(raw: Any, where: str) -> list[dict[str, str]]:
    if not isinstance(raw, list):
        raise invalid(f"context.{where}는 목록이어야 합니다")
    out = []
    for i, item in enumerate(raw):
        if not (
            isinstance(item, dict)
            and _nonempty_str(item.get("ingredient_id"))
            and _nonempty_str(item.get("name"))
        ):
            raise invalid(f"context.{where}[{i}]는 ingredient_id·name 문자열이 필요합니다")
        out.append({"ingredient_id": item["ingredient_id"], "name": item["name"]})
    return out


def adapt_context(raw: Any) -> dict[str, Any]:
    """context (팀 계약 InferenceContext). null이면 빈 context로 본다.

    객체로 오면 아래 키가 모두 있어야 한다(팀 계약과 같음):
    {"project": {"market_country", "product_type", ...},      # 현재 프로젝트 조건
     "ingredient_candidates": [{"ingredient_id", "name"}],   # TL-02 후보
     "recent_ingredients": [{"ingredient_id", "name"}]}      # 직전 대화에서 참조한 성분
    고를 수 있는 성분 ID = 후보 ∪ 직전 대화 참조 성분(명시적으로 전달된 것만).
    """
    if raw is None:
        return {
            "project": {},
            "ingredient_candidates": [],
            "recent_ingredients": [],
            "allowed_ids": [],
        }
    if not isinstance(raw, dict):
        raise invalid("context는 객체여야 합니다")
    missing = [k for k in CONTEXT_KEYS if k not in raw]
    if missing:
        raise invalid(f"context에 빠진 키: {missing}")
    project = raw["project"]
    if not isinstance(project, dict):
        raise invalid("context.project는 객체여야 합니다")
    for key in PROJECT_KEYS:
        if not _nonempty_str(project.get(key)):
            raise invalid(f"context.project.{key}는 비어 있지 않은 문자열이어야 합니다")
    candidates = _ingredients(raw["ingredient_candidates"], "ingredient_candidates")
    recent = _ingredients(raw["recent_ingredients"], "recent_ingredients")
    allowed = [c["ingredient_id"] for c in candidates + recent]
    return {
        "project": project,
        "ingredient_candidates": candidates,
        "recent_ingredients": recent,
        "allowed_ids": list(dict.fromkeys(allowed)),
    }


# --- 질문 이해 출력 검사 ---------------------------------------------------


def _str_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


# 문제 종류. 형식(FORMAT)만 서버가 1회 복구할 수 있다(sllm.generate). 값(VALUE)과
# 내용(CONTENT)은 고치면 의미가 바뀌므로 복구하지 않는다.
# - FORMAT: 팀 계약 QuestionData가 거르는 모양 문제(최상위 타입, 추가·빠진 키, 칸의 타입)
# - VALUE: 타입은 맞지만 값이 허용 범위 밖(intent 목록, 국가 코드 모양, 함량 범위·단위)
# - CONTENT: 받은 입력과 맞는지(후보 밖 ID, 중복, 함량 성분, 되묻기 일관성). 백엔드도 다시 본다
FORMAT, VALUE, CONTENT = "format", "value", "content"


def validate_understanding(obj: Any, allowed_ids: list[str]) -> list[str]:
    """구조 검사. 문제 목록을 돌려준다(비면 통과). 맞는 성분을 뽑았는지는 보지 않는다."""
    return [msg for _, _, msg in understanding_problems(obj, allowed_ids)]


def understanding_problems(obj: Any, allowed_ids: list[str]) -> list[tuple[str, str | None, str]]:
    """(종류, 칸 이름, 문제) 목록. 칸 이름은 최상위·키 집합 문제면 None이다."""
    if not isinstance(obj, dict):
        return [(FORMAT, None, f"최상위가 객체가 아닙니다: {type(obj).__name__}")]
    problems: list[tuple[str, str | None, str]] = []
    extra = sorted(set(obj) - set(UNDERSTANDING_KEYS))
    missing = sorted(set(UNDERSTANDING_KEYS) - set(obj))
    if extra:
        problems.append((FORMAT, None, f"허용하지 않는 키: {extra}"))
    if missing:
        problems.append((FORMAT, None, f"빠진 키: {missing}"))
    if "intent" in obj and obj["intent"] not in INTENTS:
        kind = VALUE if isinstance(obj["intent"], str) else FORMAT
        problems.append((kind, "intent", "intent 값이 목록에 없습니다"))

    ids = obj.get("ingredient_ids")
    if "ingredient_ids" in obj:
        if not _str_list(ids):
            problems.append((FORMAT, "ingredient_ids", "ingredient_ids는 문자열 목록이어야 합니다"))
            ids = None
        else:
            outside = [i for i in ids if i not in allowed_ids]
            if outside:
                problems.append(
                    (CONTENT, "ingredient_ids", f"전달된 후보에 없는 성분 ID: {outside}")
                )
            if len(set(ids)) != len(ids):
                problems.append((CONTENT, "ingredient_ids", "ingredient_ids가 중복됩니다"))

    country = obj.get("country")
    if "country" in obj and not (
        country is None or (isinstance(country, str) and COUNTRY_CODE.fullmatch(country))
    ):
        kind = VALUE if isinstance(country, str) else FORMAT
        problems.append(
            (kind, "country", "country는 대문자 2글자 국가 코드(US, JP 등)나 null이어야 합니다")
        )

    concs = obj.get("concentrations")
    if "concentrations" in obj:
        if not isinstance(concs, list):
            problems.append((FORMAT, "concentrations", "concentrations는 목록이어야 합니다"))
        else:
            for i, c in enumerate(concs):
                problems += [
                    (kind, "concentrations", msg) for kind, msg in _check_concentration(i, c, ids)
                ]

    needs = obj.get("needs_clarification")
    if "needs_clarification" in obj and not isinstance(needs, bool):
        problems.append(
            (FORMAT, "needs_clarification", "needs_clarification은 true/false여야 합니다")
        )
    question = obj.get("clarifying_question")
    if "clarifying_question" in obj:
        if question is not None and not isinstance(question, str):
            problems.append(
                (
                    FORMAT,
                    "clarifying_question",
                    "clarifying_question은 문자열이나 null이어야 합니다",
                )
            )
        elif needs is True and not _nonempty_str(question):
            problems.append(
                (
                    CONTENT,
                    "clarifying_question",
                    "needs_clarification이 true면 clarifying_question이 있어야 합니다",
                )
            )
        elif needs is False and question is not None:
            problems.append(
                (
                    CONTENT,
                    "clarifying_question",
                    "needs_clarification이 false면 clarifying_question은 null이어야 합니다",
                )
            )
    return problems


def _check_concentration(i: int, c: Any, ids: list[str] | None) -> list[tuple[str, str]]:
    if not isinstance(c, dict) or set(c) != {"ingredient_id", "value", "unit"}:
        return [(FORMAT, f"concentrations[{i}]는 ingredient_id·value·unit 키만 가져야 합니다")]
    problems = []
    if not isinstance(c["ingredient_id"], str):
        problems.append((FORMAT, f"concentrations[{i}].ingredient_id는 문자열이어야 합니다"))
    elif ids is not None and c["ingredient_id"] not in ids:
        problems.append((CONTENT, f"concentrations[{i}]의 성분이 ingredient_ids에 없습니다"))
    value = c["value"]
    if isinstance(value, bool) or not isinstance(value, int | float):
        problems.append((FORMAT, f"concentrations[{i}].value는 유한한 숫자여야 합니다"))
    elif not math.isfinite(value):
        problems.append((VALUE, f"concentrations[{i}].value는 유한한 숫자여야 합니다"))
    elif not CONCENTRATION_RANGE[0] <= value <= CONCENTRATION_RANGE[1]:
        problems.append((VALUE, f"concentrations[{i}].value는 0~100(%) 사이여야 합니다"))
    if c["unit"] not in UNITS:
        kind = VALUE if isinstance(c["unit"], str) else FORMAT
        problems.append((kind, f"concentrations[{i}].unit은 {list(UNITS)} 중 하나여야 합니다"))
    return problems


# --- 생성 태스크 인용 검사 ---------------------------------------------------

_CITATION = re.compile(r"\[([^\[\]\s]+)\]")


def parse_citations(text: str, fact_ids: list[str]) -> tuple[dict[str, Any], str | None, list]:
    """본문의 [fact_id] 표시에서 used_fact_ids와 status를 만든다.

    돌려주는 값: (data, 오류 코드, 문제 목록).
    - [근거 부족] 표시가 있으면 status=insufficient_evidence
    - 받은 사실에 없는 id를 인용하면 unknown_citation
    - 근거 부족 표시도 인용도 없으면 citation_missing (근거 부족으로 바꾸지 않는다)
    - 올바른 인용과 [근거 부족]을 뺀 뒤에도 [ 나 ]가 남으면 citation_format (고치지 않는다)
    인용 id가 맞아도 설명이 사실과 맞는지는 검사하지 않는다.
    """
    cited = list(dict.fromkeys(_CITATION.findall(text)))
    unknown = [c for c in cited if c not in fact_ids]
    if unknown:
        return {}, "unknown_citation", [f"받은 사실에 없는 인용: {unknown}"]
    rest = _CITATION.sub("", text.replace(INSUFFICIENT_MARK, ""))
    if "[" in rest or "]" in rest:
        return {}, "citation_format", ["인용 표시 밖에 대괄호가 남아 있습니다"]
    if INSUFFICIENT_MARK in text:
        return {"status": INSUFFICIENT, "used_fact_ids": cited}, None, []
    if not cited:
        return {}, "citation_missing", ["근거 표시([fact_id])가 없습니다"]
    return {"status": OK, "used_fact_ids": cited}, None, []


def response(
    task: str, text: str | None, data: dict, model: str, mode: str, latency_ms: int
) -> dict[str, Any]:
    if mode not in MODES:
        raise ValueError(f"모르는 mode: {mode}")
    return {
        "task": task,
        "text": text,
        "data": data,
        "model": model,
        "mode": mode,
        "latency_ms": latency_ms,
    }
