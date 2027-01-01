"""dev2 입력 어댑터. 가짜 요청만 쓴다(실제 카드 · 성분 번호 없음)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from sllm import dev2_adapter as da
from sllm.prompts import PROMPT_V5, build_messages
from sllm.schema import SllmError, adapt_facts

CARD = (
    "가짜성분 관련 논문 정리: 시험 대상: 사람(가짜 대상 10명) / 농도 · 제형: 1% 크림 / "
    "기간: 4주 / 결과: 가짜 점수가 개선됨 / 결과 방향: 좋아짐 / 효능 분류: 보습"
)


def consult(**over) -> dict:
    req = {
        "task": "ingredient_consult",
        "question": "가짜성분은 보습에 도움이 돼?",
        "context": {
            "project": {"market_country": "US", "product_type": "serum"},
            "ingredient_candidates": [{"ingredient_id": "FC-ING-900001", "name": "가짜성분"}],
            "recent_ingredients": [],
        },
        "facts": {
            "items": [
                {"fact_id": "F1", "kind": "literature", "value": CARD, "source_ids": ["11112222"]}
            ]
        },
    }
    req.update(over)
    return req


def understand(product: str = "serum", country: str = "US") -> dict:
    return {
        "task": "understand_question",
        "question": "가짜성분 미국에서 써도 돼?",
        "context": {
            "project": {"market_country": country, "product_type": product},
            "ingredient_candidates": [{"ingredient_id": "FC-ING-900001", "name": "가짜성분"}],
            "recent_ingredients": [],
        },
    }


def user_data(messages) -> dict:
    user = messages[1]["content"]
    return json.loads(user.split("<data>\n", 1)[1].rsplit("\n</data>", 1)[0])


def test_consult_matches_training_messages_and_keeps_request() -> None:
    req = consult()
    before = copy.deepcopy(req)
    a = da.adapt_request(req)
    messages = da.to_messages(a)
    want = build_messages(
        "ingredient_consult",
        req["question"],
        facts=adapt_facts(req["facts"]),
        prompt_version=PROMPT_V5,
    )
    assert messages == want
    assert req == before and a.warnings == ()
    # 상담 입력에는 context(제품 유형 · 성분 번호)가 들어가지 않는다
    data = user_data(messages)
    assert set(data) == {"citable_fact_ids", "facts"}
    assert "FC-ING-900001" not in messages[1]["content"]
    assert data["facts"][0]["source_ids"] == ["11112222"]


def test_understand_maps_product_type_and_copies_ids() -> None:
    a = da.adapt_request(understand("serum"))
    data = user_data(da.to_messages(a))
    assert data["project"]["product_type"] == "세럼"
    assert data["ingredient_candidates"][0]["ingredient_id"] == "FC-ING-900001"
    assert a.context["allowed_ids"] == ["FC-ING-900001"]


def test_korean_value_passes_and_no_mapping_option_keeps_code() -> None:
    assert da.adapt_request(understand("크림")).warnings == ()
    a = da.adapt_request(understand("toner"), map_product=False)
    assert user_data(da.to_messages(a))["project"]["product_type"] == "toner"


@pytest.mark.parametrize(
    ("req", "msg"),
    [
        (understand("lotion"), "제품 유형"),
        (understand(country="ZZ"), "국가 코드"),
    ],
)
def test_unknown_codes_stop_by_default(req: dict, msg: str) -> None:
    with pytest.raises(SllmError, match=msg):
        da.adapt_request(req)


def test_unknown_codes_only_warn_in_lenient_mode() -> None:
    a = da.adapt_request(understand("lotion", "ZZ"), lenient=True)
    assert a.context["project"] == {"market_country": "ZZ", "product_type": "lotion"}
    assert any("lotion" in w for w in a.warnings) and any("ZZ" in w for w in a.warnings)


def test_unconfirmed_code_maps_with_warning() -> None:
    a = da.adapt_request(understand("cleanser"))
    assert a.context["project"]["product_type"] == "클렌저"
    assert any("확인하지 못한" in w for w in a.warnings)


@pytest.mark.parametrize(
    ("change", "msg"),
    [
        (lambda r: r["context"]["project"].pop("product_type"), "product_type"),
        (lambda r: r["facts"]["items"].append(dict(r["facts"]["items"][0])), "중복"),
        (lambda r: r.update(facts=[{"fact_id": "F1"}]), "items"),
        (lambda r: r.update(task="summarize"), "태스크"),
    ],
)
def test_shape_errors_stop(change, msg: str) -> None:
    req = consult()
    change(req)
    with pytest.raises(SllmError, match=msg):
        da.adapt_request(req)


def test_extra_keys_question_space_and_missing_facts_warn() -> None:
    req = consult(debug_note="서버용", question="  가짜성분은 보습에 도움이 돼?  ")
    req.pop("facts")
    a = da.adapt_request(req)
    assert a.facts == [] and a.question == "가짜성분은 보습에 도움이 돼?"
    assert len(a.warnings) == 3
    assert "서버용" not in json.dumps(da.to_messages(a), ensure_ascii=False)


def test_product_type_config_checks(tmp_path: Path) -> None:
    types = da.load_product_types()
    assert types.table["serum"] == "세럼" and "cleanser" in types.unconfirmed
    bad = tmp_path / "p.json"
    bad.write_text(json.dumps({"map": {"serum": "앰플"}}), encoding="utf-8")
    with pytest.raises(ValueError, match="학습하지 않은"):
        da.load_product_types(bad)
    bad.write_text(json.dumps({"map": {"serum": "세럼"}, "unconfirmed": ["x"]}), encoding="utf-8")
    with pytest.raises(ValueError, match="unconfirmed"):
        da.load_product_types(bad)
