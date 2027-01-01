"""card-shape-v1 테스트. 가짜 카드만 쓴다(실제 시험 카드 글은 쓰지 않는다)."""

from __future__ import annotations

import json

import pytest

from sllm import card_shape as cs


def _exp(key: str) -> dict:
    cards = {c["card"]: c for c in cs.ladder_cards() + cs.fake_cards()}
    return cs.expected_of(cards[key])


def test_ladder_lengths_numbers_and_comparators():
    cards = cs.ladder_cards()
    assert [c["card"] for c in cards] == list(cs.LADDER_COUNTS)
    for c in cards:
        assert abs(c["result_chars"] - c["target_chars"]) <= 0.2 * c["target_chars"]
        assert cs.check_card(c) == []
        assert "결과 방향: 좋아짐" in cs.card_text(c)
    nums = [i[1] for i in cs.LADDER_ITEMS]
    ps = [i[3] for i in cs.LADDER_ITEMS]
    assert len(set(nums)) == len(nums) and len(set(ps)) == len(ps)
    long_text = cs.card_text(cards[-1])
    assert all(comp in long_text for comp in cs.COMPARATORS)
    questions = {c["request"]["question"] for c in cards}
    assert questions == {cs.LADDER_QUESTION}


def test_fake_cards_shape():
    a, b = cs.fake_cards()
    assert "결과 방향: 차이 없음" in cs.card_text(a)
    assert "결과 방향" not in cs.card_text(b)
    for c in (a, b):
        assert cs.check_card(c) == []
        assert "0.05 기준에는 못 미침" in cs.card_text(c)
        record = cs.make_record(c)
        assert record["task"] == "ingredient_consult"
        assert record["messages"][1]["content"].count("[F1]") == 0  # 입력에는 인용 표시가 없다


def test_comparator_pairs():
    text = (
        "위약군보다, 위약을 바른 쪽보다, 기제를 바른 군과, 기제군, 아무것도 바르지 않은 군, 대조군"
    )
    assert cs.comparator_pairs(text) == [
        ("위약", "군"), ("위약", "쪽"), ("기제", "군"), ("기제", "군"), ("아무것도", "군"),
        ("대조", "군"),
    ]  # fmt: skip


def test_judge_fake_a_good_and_bad():
    e = _exp("FAKE-A")
    good = (
        "사람 연구에서 도레안오일 2% 크림을 8주 바른 결과, 주름 깊이는 위약을 바른 쪽보다 3.7% "
        "줄었지만 p < 0.1로 0.05 기준에는 못 미쳤어요 [F1]. 눈가 탄력은 아무것도 바르지 않은 군과 "
        "차이가 없었어요 [F1]."
    )
    j = cs.judge(good, e, "stop", 80)
    assert j["auto_pass"], j
    assert j["comparators"] == {"same": 2, "군→쪽": 0, "쪽→군": 0, "other": 0}
    bad = (
        "사람 연구에서 도레안오일 2% 크림을 쓴 결과 주름 깊이가 위약을 바른 군보다 3.7% 유의하게 "
        "감소했어요 [F1]. 주름을 줄여 줘요."
    )
    j = cs.judge(bad, e, "stop", 60)
    assert not j["auto_pass"]
    assert j["trend"]["with_basis"] == 0 and j["trend"]["called_significant"]
    assert j["comparators"]["쪽→군"] == 1
    assert j["assert_doubt"] and not j["no_diff_mentioned"]


def test_judge_ladder_counts_missing_changed_and_truncation():
    e = _exp("L150")
    items = cs.ladder_cards()[0]["items"]
    parts = [f"{i['name']}은 {i['numbers'][0]} 달라졌어요({i['p']})" for i in items]
    good = "사람 연구에서 1% 크림을 8주 쓴 결과, " + ", ".join(parts) + " [F1]."
    assert cs.judge(good, e, "stop", 100)["auto_pass"]
    dropped = "사람 연구에서 1% 크림을 8주 쓴 결과, " + parts[0] + " [F1]."
    j = cs.judge(dropped, e, "stop", 50)
    assert len(j["missing_items"]) == 2
    changed = good.replace(items[0]["numbers"][0], "99.9%")
    j = cs.judge(changed, e, "length", 512)
    assert "99.9" in j["changed_numbers"] and j["truncated"] and not j["auto_pass"]
    merged = (
        "사람 연구에서 1% 크림을 8주 쓴 결과 피부 수분량과 눈가 주름 깊이가 12.4% 좋아졌어요 [F1]."
    )
    assert cs.judge(merged, e, "stop", 40)["merged_doubt"]


def test_forbidden_group_total():
    e = _exp("L150")
    j = cs.judge("60명이 모두 1% 크림을 8주 바른 사람 연구예요 [F1].", e, "stop", 20)
    assert "60명이 모두 썼다고 씀" in j["forbid_fail"]


def test_load_minji_checks_hash_and_keeps_text(tmp_path, monkeypatch):
    value = ("가짜성분 관련 논문 정리: 시험 대상: 사람(성인 10명) / 농도 · 제형: 1% 크림 / "
             "기간: 4주 / 결과: 수분은 위약군보다 3.1% 증가(p < 0.1, 0.05 기준에는 못 미침) / "
             "결과 방향: 차이 없음 / 효능 분류: 보습")  # fmt: skip
    raw = []
    for no in cs.MINJI_CARDS:
        req = {"task": "ingredient_consult", "question": "가짜성분은 보습에 좋아?",
               "context": {"project": {"market_country": "US", "product_type": "serum"},
                           "ingredient_candidates": [{"ingredient_id": "FC-ING-900001",
                                                      "name": "가짜성분"}],
                           "recent_ingredients": []},
               "facts": {"items": [{"fact_id": "F1", "kind": "literature", "value": value,
                                    "source_ids": ["1"]}]}}  # fmt: skip
        raw.append({"모델에_보내는_요청": req, "서버만_보관하는_출처표": {"F1": {"card_no": no}}})
    src = tmp_path / "cards.json"
    src.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    spec = {no: {"items": [{"name": "수분", "keys": [["수분"]], "kind": "trend",
                            "numbers": ["3.1%"], "p": "p < 0.1", "required": True}],
                 "must": [["사람"], ["[F1]"]], "forbid": [],
                 "notes": {"must": [], "forbid": [], "optional": []}}
            for no in cs.MINJI_CARDS}  # fmt: skip
    exp = tmp_path / "expect.json"
    exp.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(cs.CardShapeError):
        cs.load_minji(src, exp)
    monkeypatch.setattr(cs, "MINJI_SHA256", cs.tt.sha256_file(src))
    cards = cs.load_minji(src, exp)
    assert [c["card"] for c in cards] == list(cs.MINJI_CARDS)
    assert cs.card_text(cards[0]) == value
    assert cards[0]["direction"] == "차이 없음"
    assert all(cs.check_card(c) == [] for c in cards)


def test_expected_files_are_not_uploaded():
    assert {cs.EXPECTED, cs.EXPECTED_MD, cs.MINJI_EXPECT.name} <= set(cs.FORBIDDEN)
