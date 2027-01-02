"""dev2 요청 → 학습한 모델 입력(prompt-v5 메시지). 학습 · 모델은 바꾸지 않는다(1/1).

dev2 요청 모양(데이터 담당 예시 2건 기준, D-19 확정 전 임시):
  {"task", "question",
   "context": {"project": {"market_country", "product_type"},
               "ingredient_candidates": [{"ingredient_id", "name"}], "recent_ingredients": [...]},
   "facts": {"items": [{"fact_id", "kind", "value", "source_ids"}]}}

- 모양 검사는 schema.adapt_context · adapt_facts를 그대로 쓴다(팀 계약 temp-3과 같은 모양).
  필수 키 빠짐 · 타입 틀림 · fact_id 중복은 schema.SllmError(invalid_request)로 멈춘다.
- 제품 유형 코드(serum 등)는 trial_configs/dev2_product_types.json 한 곳의 표로 학습한 한국어로
  바꾼다. 표에 없는 제품 유형 · 학습하지 않은 국가 코드도 기본으로 멈춘다(Codex S66).
  lenient=True(진단 전용)일 때만 원래 값을 그대로 넘기고 warnings에 남긴다.
- dev2 DB에서 확인하지 못한 코드(unconfirmed, 지금은 cleanser)는 바꾸되 warnings에 남긴다.
- 모르는 최상위 키 · 질문 앞뒤 공백은 warnings에 남긴다(모델에 넘기지 않음 · 공백만 지움).
- 경고 · 오류 메시지에는 요청에서 받은 값을 넣지 않는다(칸 경로 · 개수만). 로그로 나가기 때문이다.
- 생성 태스크에서 facts 키가 없거나 null이면 invalid_request다. {"items": []}는 근거 없음이다.
- kind가 학습 데이터의 6종(vocab.FACT_KINDS) 밖이면 멈추지 않고 warnings에 남긴 뒤 그대로 넘긴다.
- 성분 상담 · 조합 · 노트의 prompt-v5 입력에는 context가 들어가지 않는다(facts만).
  제품 유형 · 성분 번호가 모델에 닿는 곳은 질문 이해뿐이다.
- 서버만 보관하는 출처표(F번호 → paper_id · chunk_no)는 요청에 넣지 않는다. 부르는 쪽이 보관한다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sllm import vocab
from sllm.prompts import PROMPT_V5, build_messages, uses_as_of_date
from sllm.schema import (
    CONTEXT_KEYS,
    UNDERSTAND,
    adapt_context,
    adapt_facts,
    check_as_of_date,
    check_question,
    check_task,
    invalid,
)

PRODUCT_TYPES_CONFIG = Path(__file__).parent / "trial_configs" / "dev2_product_types.json"
REQUEST_KEYS = ("task", "question", "context", "facts")
OPTIONAL_KEYS = ("as_of_date",)


@dataclass(frozen=True)
class ProductTypes:
    """{dev2 코드: 학습한 한국어}와 dev2 DB에서 확인하지 못한 코드."""

    table: dict[str, str]
    unconfirmed: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Adapted:
    """어댑터를 거친 요청. context는 schema.adapt_context 결과(allowed_ids 포함)다."""

    task: str
    question: str
    context: dict[str, Any] | None
    facts: list[dict[str, Any]]
    as_of_date: str | None
    warnings: tuple[str, ...]


def load_product_types(path: Path = PRODUCT_TYPES_CONFIG) -> ProductTypes:
    """한국어가 학습한 제품 유형이 아니거나 미확인 코드가 표에 없으면 멈춘다."""
    cfg = json.loads(path.read_text(encoding="utf-8"))
    table = cfg["map"]
    if not isinstance(table, dict) or not table:
        raise ValueError("제품 유형 표(map)가 비어 있습니다")
    bad = sorted(set(table.values()) - set(vocab.PRODUCT_TYPES))
    if bad:
        raise ValueError(f"학습하지 않은 제품 유형으로 바꾸게 되어 있습니다: {bad}")
    unconfirmed = frozenset(cfg.get("unconfirmed") or ())
    if unconfirmed - set(table):
        raise ValueError("unconfirmed에 표(map)에 없는 코드가 있습니다")
    return ProductTypes(dict(table), unconfirmed)


def _check_project(
    project: dict[str, Any],
    types: ProductTypes,
    warnings: list[str],
    *,
    map_product: bool,
    lenient: bool,
) -> dict[str, Any]:
    out = dict(project)
    code = project["product_type"]
    if code in types.table:
        if code in types.unconfirmed:
            warnings.append(f"제품 유형 {code!r}는 dev2 DB에서 확인하지 못한 코드")
        if map_product:
            out["product_type"] = types.table[code]
    elif code not in vocab.PRODUCT_TYPES:
        if not lenient:
            raise invalid("context.project.product_type이 모르는 제품 유형 코드입니다")
        warnings.append("모르는 제품 유형 코드: 바꾸지 않고 넘김(진단 옵션)")
    country = project["market_country"]
    if country not in vocab.COUNTRIES:
        if not lenient:
            raise invalid("context.project.market_country가 학습하지 않은 국가 코드입니다")
        warnings.append("모르는 국가 코드: 바꾸지 않고 넘김(진단 옵션)")
    return out


def adapt_request(
    req: Any,
    types: ProductTypes | None = None,
    *,
    map_product: bool = True,
    lenient: bool = False,
) -> Adapted:
    """dev2 요청 하나를 검사하고 학습한 입력 값으로 바꾼다. 요청 객체는 바꾸지 않는다.

    map_product=False · lenient=True는 진단 전용이다(서비스 경로는 기본값).
    """
    if not isinstance(req, dict):
        raise invalid("요청은 객체여야 합니다")
    warnings: list[str] = []
    extra = sorted(set(req) - set(REQUEST_KEYS) - set(OPTIONAL_KEYS))
    if extra:
        warnings.append(f"모르는 최상위 키 {len(extra)}개: 모델에 넘기지 않음")
    task = check_task(req.get("task"))
    question = check_question(req.get("question"))
    if question != req["question"]:
        warnings.append("질문 앞뒤 공백을 지움")
    context = None
    if req.get("context") is not None or task == UNDERSTAND:
        if req.get("context") is None:
            warnings.append("질문 이해 요청에 context가 없어 빈 context로 봄")
        context = adapt_context(req.get("context"))
        if context["project"]:
            types = load_product_types() if types is None else types
            project = _check_project(
                context["project"], types, warnings, map_product=map_product, lenient=lenient
            )
            context = {**context, "project": project}
    if task != UNDERSTAND and req.get("facts") is None:
        # 빈 목록({"items": []})은 근거 없음이지만, 키가 없거나 null이면 입력 계약 오류다
        raise invalid('생성 태스크에는 facts({"items": [...]})가 필요합니다')
    facts = adapt_facts(req.get("facts"))
    unknown = sum(f["kind"] not in vocab.FACT_KINDS for f in facts)
    if unknown:
        warnings.append(f"facts.items의 학습하지 않은 kind {unknown}건: 그대로 넘김")
    if task == UNDERSTAND and facts:
        warnings.append("질문 이해에는 facts를 넘기지 않음")
    return Adapted(
        task=task,
        question=question,
        context=context,
        facts=facts,
        as_of_date=check_as_of_date(req.get("as_of_date")),
        warnings=tuple(warnings),
    )


def to_messages(adapted: Adapted, prompt_version: str = PROMPT_V5) -> list[dict[str, str]]:
    """학습 때와 같은 build_messages로 메시지를 만든다."""
    context = None
    if adapted.context is not None:
        context = {k: adapted.context[k] for k in CONTEXT_KEYS}
    as_of = adapted.as_of_date if uses_as_of_date(adapted.task, prompt_version) else None
    return build_messages(
        adapted.task,
        adapted.question,
        context=context,
        facts=adapted.facts,
        prompt_version=prompt_version,
        as_of_date=as_of,
    )
