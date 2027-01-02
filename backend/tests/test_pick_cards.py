"""DB 없이 카드 고르기를 시험한다."""

import pytest

from backend.app.ai.retrieval import pick_cards as p


def card(no: int, paper: str, chunk: int, ingredient: str, *effects: str) -> dict:
    return {
        "card_no": str(no),
        "ingredient_id": ingredient,
        "ingredient_name": f"성분{ingredient}",
        "paper_id": paper,
        "chunk_no": chunk,
        "subject": "사람(20명)",
        "dose": "2% 크림",
        "duration": "4주",
        "result": "주름이 감소함",
        "direction": "좋아짐",
        "effects": list(effects),
    }


PAPERS = [{"paper_id": "P1", "chunk_no": 5}, {"paper_id": "P2", "chunk_no": 7}]
CARDS = [
    card(1, "P2", 7, "A", "주름"),
    card(2, "P1", 9, "A", "주름", "미백"),
    card(3, "P1", 5, "A", "주름"),
    card(4, "P1", 5, "B", "보습"),
    card(5, "P9", 1, "A", "주름"),
]


def numbers(*args, **options) -> list[int]:
    return [int(c["card_no"]) for c in p.pick_cards(PAPERS, CARDS, *args, **options)]


def test_found_chunk_is_first_and_another_paper_is_second() -> None:
    assert numbers({"A"}, {"주름"}, limit=10) == [3, 1, 2, 5]


def test_returns_two_cards_by_default() -> None:
    assert numbers({"A"}, {"주름"}) == [3, 1]


def test_named_ingredient_uses_cards_outside_found_papers() -> None:
    picked = p.pick_cards([], CARDS, {"A"}, {"주름"}, limit=10)
    assert [int(c["card_no"]) for c in picked] == [1, 2, 3, 5]


def test_without_ingredient_only_found_papers_are_used() -> None:
    assert numbers((), {"주름"}, limit=10) == [3, 1, 2]
    assert p.pick_cards([{"paper_id": "P7", "chunk_no": 0}], CARDS, (), {"주름"}) == []


def test_ingredient_and_effect_must_both_match() -> None:
    assert numbers({"B"}, {"주름"}) == []
    assert numbers({"B"}, {"보습"}) == [4]


def test_uses_only_what_the_question_tells() -> None:
    assert numbers((), {"보습"}) == [4]
    assert numbers({"B"}) == [4]
    assert numbers() == []


def pick(*changes: dict) -> list[int]:
    """P1, P2 순서로 검색됐을 때 고른 카드. 카드 번호는 적은 순서다."""
    cards = [{**card(i, "P1", 5, "A", "주름"), **c} for i, c in enumerate(changes, start=1)]
    return [int(c["card_no"]) for c in p.pick_cards(PAPERS, cards, {"A"}, {"주름"})]


def test_human_comes_before_animal_and_cell() -> None:
    cell, animal = {"subject": "세포(HaCaT)"}, {"subject": "동물(쥐)"}
    assert pick(cell, animal, {"paper_id": "P2"}) == [3, 2]
    assert pick(cell, animal) == [2, 1]


@pytest.mark.parametrize("other", ["차이 없음", "나빠짐"])
def test_different_results_are_shown_together(other: str) -> None:
    assert pick({}, {}, {"direction": other}) == [1, 3]
    assert pick({"direction": other}, {"direction": other}, {}) == [1, 3]


def test_second_card_comes_from_another_paper() -> None:
    same, other = {"direction": "차이 없음"}, {"paper_id": "P2"}
    assert pick({}, {}, same, other) == [1, 4]
    assert pick({}, other, other | same) == [1, 3]


def test_human_card_of_same_paper_comes_before_animal_of_another() -> None:
    assert pick({}, {}, {"paper_id": "P2", "subject": "동물(쥐)"}) == [1, 2]


def test_two_asked_effects_get_one_card_each() -> None:
    asked = {"주름", "보습"}
    wrinkle = [card(1, "P1", 5, "A", "주름"), card(2, "P2", 7, "A", "주름")]
    same_paper = card(3, "P1", 5, "A", "보습")
    animal = {**card(4, "P9", 1, "A", "보습"), "subject": "동물(쥐)"}
    for moisture in (same_paper, animal):
        picked = p.pick_cards(PAPERS, [*wrinkle, moisture], {"A"}, asked)
        assert picked == [wrinkle[0], moisture]
    # 한 효능의 카드가 없거나 첫 카드에 두 효능이 다 있으면 원래 차례대로 고른다.
    assert p.pick_cards(PAPERS, wrinkle, {"A"}, asked) == wrinkle
    both = card(5, "P1", 5, "A", "주름", "보습")
    assert p.pick_cards(PAPERS, [both, same_paper, wrinkle[1]], {"A"}, asked) == [
        same_paper,
        wrinkle[1],
    ]


def test_card_without_ingredient_number_is_not_used() -> None:
    assert p.pick_cards(PAPERS, [card(9, "P1", 5, "", "주름")], (), {"주름"}) == []


def test_rejects_wrong_limit() -> None:
    with pytest.raises(ValueError):
        numbers({"A"}, limit=0)


def test_facts_and_sources_share_numbers() -> None:
    facts, sources = p.to_facts([CARDS[1], CARDS[0]])
    assert [item["fact_id"] for item in facts["items"]] == ["F1", "F2"]
    assert facts["items"][0] == {
        "fact_id": "F1",
        "kind": "literature",
        "value": "성분A 관련 논문 정리: 시험 대상: 사람(20명) / 농도 · 제형: 2% 크림 / 기간: 4주"
        " / 결과: 주름이 감소함 / 결과 방향: 좋아짐 / 효능 분류: 주름, 미백",
        "source_ids": ["P1"],
    }
    assert sources["F1"] == {"paper_id": "P1", "chunk_no": 9, "ingredient_id": "A", "card_no": "2"}


def test_no_card_means_empty_facts() -> None:
    assert p.to_facts([]) == ({"items": []}, {})


def test_two_ingredients_get_one_card_each() -> None:
    a1, a2 = card(1, "P1", 5, "A", "주름"), card(2, "P2", 7, "A", "주름")
    b = {**card(3, "P9", 1, "B", "주름"), "subject": "세포(HaCaT)"}
    picked = p.pick_cards(PAPERS, [a1, a2, b], {"A", "B"}, {"주름"})
    assert [c["card_no"] for c in picked] == ["1", "3"]
    # B의 카드가 없으면 그 자리를 A의 두 번째 카드로 채우지 않는다
    assert p.pick_cards(PAPERS, [a1, a2], ["A", "B"], {"주름"}) == [a1]


def test_card_numbers_are_ordered_as_numbers() -> None:
    cards = [{**card(0, "P1", 5, "A", "주름"), "card_no": no} for no in ("P1-10", "P1-9")]
    assert [c["card_no"] for c in p.pick_cards(PAPERS, cards, {"A"}, {"주름"})] == ["P1-9", "P1-10"]


def test_mixed_result_has_no_direction() -> None:
    made = {**CARDS[0], "result": "짧은 글", "direction": "일부 좋아짐"}
    text = p.card_text(made)
    assert "결과: 짧은 글 / 효능 분류" in text and "결과 방향" not in text


def test_request_has_the_shape_the_model_learned() -> None:
    ingredient = {"ingredient_id": "A", "name": "성분A", "score": 1}
    request, sources = p.to_request(
        " 성분A는 주름에 효과가 있어? ", [CARDS[0]], [ingredient], "US", "serum"
    )
    facts, expected_sources = p.to_facts([CARDS[0]])
    assert request == {
        "task": "ingredient_consult",
        "question": "성분A는 주름에 효과가 있어?",
        "context": {
            "project": {"market_country": "US", "product_type": "serum"},
            "ingredient_candidates": [{"ingredient_id": "A", "name": "성분A"}],
            "recent_ingredients": [],
        },
        "facts": facts,
    }
    assert sources == expected_sources and "card_no" not in str(request)


def test_question_must_not_be_empty() -> None:
    with pytest.raises(ValueError, match="질문이"):
        p.to_request(" ", [CARDS[0]], [], "US", "serum")


def many(no: int, paper: str, ingredient: str, items: int, **changes: str) -> dict:
    """결과 항목이 items개인 카드."""
    result = ", ".join(f"주름 {i}은 위약군보다 유의하게 감소(p = 0.01)" for i in range(items))
    return {**card(no, paper, 5, ingredient, "주름"), "result": result, **changes}


@pytest.mark.parametrize(
    ("result", "count"),
    [
        ("주름이 감소함", 1),
        ("수분은 위약군과 차이 없음", 1),
        ("황색도 b*와 피부색 각도 ITA는 기제를 바른 군과 차이 없음", 2),
        ("깊이, 길이와 개수는 위약군과 차이 없음", 3),
        ("깊이는 감소(p < 0.05, 4주), 수분은 위약군과 비교했을 때 분석 방법에 따라 갈림", 2),
        ("깊이는 처음보다 5% 감소했고 위약군보다 유의하게 감소, 길이 항목 3개는 감소", 2),
    ],
)
def test_counts_result_items(result: str, count: int) -> None:
    assert p.count_items({"result": result}) == count


A, B = {"ingredient_id": "A", "name": "성분A"}, {"ingredient_id": "B", "name": "레티놀"}
ASK = "주름에 좋아?"


def made(cards: list[dict], *ingredients: dict, effects: tuple = ("주름",)) -> list[dict]:
    return p.make_requests(ASK, PAPERS, cards, ingredients, effects, "US", "serum")


def asked(requests: list[dict]) -> list[tuple]:
    """요청마다 (질문, 후보 성분, F 번호)."""
    return [
        (
            r["request"]["question"],
            [i["name"] for i in r["request"]["context"]["ingredient_candidates"]],
            [f["fact_id"] for f in r["request"]["facts"]["items"]],
        )
        for r in requests
    ]


def test_long_cards_are_not_replaced_but_asked_separately() -> None:
    first, second = many(1, "P1", "A", 6), many(2, "P2", "A", 3, direction="차이 없음")
    cards = [first, second, many(3, "P9", "A", 1)]
    assert p.pick_cards(PAPERS, cards, {"A"}, {"주름"}) == [first, second]
    requests = made(cards, A)
    assert asked(requests) == [(ASK, ["성분A"], ["F1"]), (ASK, ["성분A"], ["F2"])]
    assert [list(r["sources"]) for r in requests] == [["F1"], ["F2"]]
    assert [s["card_no"] for r in requests for s in r["sources"].values()] == ["1", "2"]
    with pytest.raises(ValueError, match="8개를 넘어"):
        p.to_request(ASK, [first, second], [A], "US", "serum")


def test_cards_within_eight_are_asked_together() -> None:
    requests = made([many(1, "P1", "A", 4), many(2, "P2", "A", 4)], A)
    assert asked(requests) == [(ASK, ["성분A"], ["F1", "F2"])]


def test_two_ingredients_are_asked_one_by_one_in_question_order() -> None:
    cards = [card(1, "P1", 5, "A", "주름"), card(2, "P2", 7, "B", "주름")]
    requests = made(cards, B, A, B)
    assert asked(requests) == [
        ("레티놀은 주름에 효과가 있어?", ["레티놀"], ["F1"]),
        ("성분A는 주름에 효과가 있어?", ["성분A"], ["F2"]),
    ]
    assert requests[0]["sources"]["F1"]["ingredient_id"] == "B"


def test_missing_card_gives_empty_facts_instead_of_an_error() -> None:
    a = card(1, "P1", 5, "A", "주름")
    assert made([], A)[0]["request"]["facts"] == {"items": []}
    assert asked(made([], A)) == asked(made([], A, A)) == [(ASK, ["성분A"], [])]
    assert asked(made([], A, B)) == [(ASK, ["성분A", "레티놀"], [])]
    # 카드가 없는 성분을 말없이 빼지 않는다. F 번호는 이어진다
    assert [fact_ids for *_, fact_ids in asked(made([a], B, A))] == [[], ["F1"]]


def test_ingredient_must_be_chosen_first() -> None:
    with pytest.raises(ValueError, match="먼저 골라야"):
        made([card(1, "P1", 5, "A", "주름")])
    with pytest.raises(ValueError, match="2개까지"):
        made([], A, B, {"ingredient_id": "C", "name": "성분C"})


def test_effects_written_as_one_word_are_rejected() -> None:
    # 글자로 받으면 한 글자씩 비교해, 카드가 있어도 근거가 없다고 나온다
    cards = [card(1, "P1", 5, "A", "주름")]
    with pytest.raises(ValueError, match="효능은 목록"):
        made(cards, A, effects="주름")
    with pytest.raises(ValueError, match="효능은 목록"):
        p.pick_cards(PAPERS, cards, {"A"}, "주름")


@pytest.mark.parametrize("blank", [{"name": ""}, {"name": " "}, {"name": None}, {}])
def test_ingredient_name_must_not_be_empty(blank: dict) -> None:
    cards = [card(1, "P1", 5, "A", "주름"), card(2, "P2", 7, "B", "주름")]
    nameless = {"ingredient_id": "A", **blank}
    for ingredients in ([nameless], [nameless, B], [B, nameless]):
        with pytest.raises(ValueError, match="성분 이름이 비어"):
            made(cards, *ingredients)


@pytest.mark.parametrize(
    ("name", "effects", "question"),
    [
        ("바쿠치올", ["주름"], "바쿠치올은 주름에 효과가 있어?"),
        ("초유", ["장벽"], "초유는 피부 장벽에 효과가 있어?"),
        ("초유", ["주름", "보습", "피지"], "초유는 보습과 주름과 피지에 효과가 있어?"),
        ("초유", ["진정"], "초유는 피부 진정에 효과가 있어?"),
        ("초유", ["피지", "항산화"], "초유는 피지와 항산화에 효과가 있어?"),
        ("초유", [], "초유는 어떤 효과가 있어?"),
        ("비타민C", ["미백"], "비타민C는 미백에 효과가 있어?"),
        ("PDRN", ["주름"], "PDRN은 주름에 효과가 있어?"),
        ("헥사펩타이드-9", ["주름"], "헥사펩타이드-9는 주름에 효과가 있어?"),
        ("헥사펩타이드-8", ["주름"], "헥사펩타이드-8은 주름에 효과가 있어?"),
    ],
)
def test_question_for_one_ingredient(name: str, effects: list[str], question: str) -> None:
    assert p.ask_one(name, effects) == question
