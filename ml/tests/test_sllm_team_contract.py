"""팀 계약(backend/app/ai/sllm_contract.py, dev PR #27)으로 우리 응답을 검사한다.

팀 요청 → 우리 서버 처리(handle_generate, mock) → 팀 검증기(response_adapter, validate_output).
형식 통과뿐 아니라 프로젝트 국가 JP를 주면 JP를 돌려주고 되묻지 않는지도 본다.

팀 코드(backend 패키지)와 pydantic이 없는 환경에서는 건너뛴다. 통합 완료 판정에서는
FITCH_REQUIRE_TEAM_CONTRACT=1로 실행해 건너뛰지 않고 반드시 통과해야 한다.
"""

from __future__ import annotations

import json
import os

import pytest

if os.environ.get("FITCH_REQUIRE_TEAM_CONTRACT") == "1":
    from backend.app.ai.sllm_client import response_adapter, validate_output
    from backend.app.ai.sllm_contract import GenerateRequest
else:
    client = pytest.importorskip("backend.app.ai.sllm_client")
    contract = pytest.importorskip("backend.app.ai.sllm_contract")
    response_adapter, validate_output = client.response_adapter, client.validate_output
    GenerateRequest = contract.GenerateRequest

from sllm.base_set import BASE_SET  # noqa: E402
from sllm.server import handle_generate  # noqa: E402

CONTEXT = {
    "project": {"market_country": "JP", "product_type": "세럼"},
    "ingredient_candidates": [{"ingredient_id": "sample-centella-asiatica", "name": "병풀추출물"}],
    "recent_ingredients": [],
}
FACTS = {
    "items": [
        {
            "fact_id": "DEMO-04",
            "kind": "efficacy",
            "value": "병풀추출물은 진정 효능 근거가 있다",
            "source_ids": ["SRC-1"],
        }
    ]
}
CASES = [
    ("understand_question", "시카 넣고 싶어요", CONTEXT, None),
    ("understand_question", "시카 넣고 싶어요", None, None),
    ("ingredient_consult", "진정 목적이에요", CONTEXT, FACTS),
    ("combination_explain", "조합 괜찮아?", CONTEXT, FACTS),
    ("experiment_note", "노트 만들어줘", CONTEXT, FACTS),
    ("ingredient_consult", "근거 없음", CONTEXT, None),
]


def roundtrip(task, question, context, facts):
    """팀 요청 모델로 만든 JSON을 우리 서버에 넣고, 응답을 팀 검증기로 검사한다."""
    request = GenerateRequest(task=task, question=question, context=context, facts=facts)
    status, body = handle_generate(json.loads(request.model_dump_json()), "mock")
    assert status == 200, body
    response = response_adapter.validate_json(json.dumps(body))
    validate_output(request, response)
    return response


@pytest.mark.parametrize(("task", "question", "context", "facts"), CASES)
def test_team_request_to_our_response_passes_team_validator(task, question, context, facts):
    assert roundtrip(task, question, context, facts).task == task


def test_project_country_is_returned_without_reasking():
    data = roundtrip("understand_question", "시카 넣고 싶어요", CONTEXT, None).data
    assert data.country == "JP"
    assert data.needs_clarification is False and data.clarifying_question is None


def test_base_set_inputs_fit_team_request_model():
    for _qid, task, question, context, facts in BASE_SET:
        GenerateRequest(task=task, question=question, context=context, facts=facts)
