"""card_stats: 가짜 카드로만 시험한다(실제 카드 글 없음)."""

from sllm import card_stats as st


def fake_card(no, name, cand, result, direction=None):
    value = (
        f"{name} 관련 논문 정리: 시험 대상: 사람(성인 30명) / 농도 · 제형: {name} 1% 크림 / "
        f"기간: 4주간 하루 2회 / 결과: {result}"
    )
    if direction:
        value += f" / 결과 방향: {direction}"
    value += " / 효능 분류: 보습"
    return {
        "모델에_보내는_요청": {
            "task": "ingredient_consult",
            "question": f"{cand}은 보습에 좋아?",
            "context": {
                "project": {"market_country": "US", "product_type": "크림"},
                "ingredient_candidates": [{"ingredient_id": "FC-ING-990001", "name": cand}],
                "recent_ingredients": [],
            },
            "facts": {
                "items": [
                    {
                        "fact_id": "F1",
                        "kind": "literature",
                        "value": value,
                        "source_ids": ["99990001"],
                    }
                ]
            },
        },
        "서버만_보관하는_출처표": {"F1": {"paper_id": "99990001", "card_no": no}},
    }


CARDS = [
    fake_card(
        "가-1", "가나다오일", "가나다오일", "피부 수분량은 위약군보다 5.1% 증가(p = 0.01)", "좋아짐"
    ),
    fake_card(
        "가-2",
        "라마바워터",
        "라마바워터",
        "피부 붉은기는 기제를 바른 쪽보다 2.0% 감소(p < 0.1, 0.05 기준에는 못 미침), "
        "피부 결은 아무것도 바르지 않은 군과 차이 없음",
    ),
    fake_card(
        "가-3",
        "사아자 추출물",
        "사아자추출물",
        "피부 탄력은 처음보다 3.0% 증가" + "가" * 500,
        "좋아짐",
    ),
]


def test_fields_split():
    f = st.fields(CARDS[0]["모델에_보내는_요청"]["facts"]["items"][0]["value"])
    assert f["머리말"] == "가나다오일 관련 논문 정리"
    assert f["시험 대상"] == "사람(성인 30명)"
    assert f["결과 방향"] == "좋아짐"
    assert f["결과"].startswith("피부 수분량")
    assert f["농도 · 제형"] == "가나다오일 1% 크림"


def test_summary_counts():
    s = st.summarize(st.card_rows(CARDS))
    assert s["cards"] == 3
    assert s["direction"] == {"좋아짐": 2, st.NO_FIELD: 1}
    assert s["no_direction_field_pct"] == 33.3
    assert s["train_v03_no_field_pct"] == 14.2
    assert s["result_chars"]["bins"]["601~"] == 0
    assert s["result_chars"]["bins"]["451~600"] == 1
    assert s["over_450"] == ["가-3"]
    assert s["comparators"] == {
        "위약군": 1,
        "기제를 바른 쪽": 1,
        "아무것도 바르지 않은 군": 1,
        "처음": 1,
    }
    assert s["head_not_candidate"] == ["가-3"]
    assert s["candidate_not_in_form"] == ["가-3"]


def test_summary_has_no_card_text():
    s = st.summarize(st.card_rows(CARDS))
    assert "피부 수분량" not in str(s)


def test_leftover_parens_skip_p_values():
    text = (
        "피부 수분량은 위약군보다 5.1% 증가(p = 0.01), 적색도(a*)는 처음보다 2.0% 감소"
        "(p < 0.1, 0.05 기준에는 못 미침), 평균 주름 깊이(t검정)는 차이 없음"
    )
    assert st.leftover_parens(text) == ["a*", "t검정"]
    rows = st.card_rows(CARDS)
    assert st.summarize(rows)["leftover_parens"] == {}
