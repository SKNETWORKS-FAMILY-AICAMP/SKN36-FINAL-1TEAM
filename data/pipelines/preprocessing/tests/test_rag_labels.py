"""_rag_labels 테스트 — 잘못 잡는 예와 놓치는 예를 함께 본다."""

import pytest
from _common import rd
from _rag_labels import (
    CONCENTRATION,
    FULL,
    HEADED,
    NOT_FOUND,
    SPLIT,
    TITLE,
    UNKNOWN,
    ChunkKey,
    IngredientMatcher,
    PaperTraits,
    chunk_subject,
    link_sentence,
    paper_traits,
)
from _rag_settings import INGREDIENT_NAMES
from _rag_text import text_key


def alias(name, ingredient_id, lang="en", kind="INCI"):
    return {"alias": name, "ingredient_id": ingredient_id, "lang": lang, "kind": kind}


def rule(kind, name, ingredient_id=""):
    return {"kind": kind, "name": name, "ingredient_id": ingredient_id}


@pytest.fixture
def matcher():
    aliases = [
        alias("Retinol", "ING1"),
        alias("Retinyl Palmitate", "ING2"),
        alias("α-Arbutin", "ING3"),
        alias("Water", "ING4"),
        alias("EGF", "ING5"),
        alias("BHT", "ING6"),
        alias("나이아신아마이드", "ING7", lang="ko"),
        *(alias("Extract Mix", f"ING1{i}") for i in range(4)),
        alias("Shared Name", "ING8"),
        alias("Shared Name", "ING9"),
    ]
    rules = [rule("generic", "water"), rule("short", "egf"), rule("broad", "vitamin a", "ING1")]
    return IngredientMatcher(aliases, rules, known={"ING9"})


@pytest.mark.parametrize(
    "text, exact, broad",
    [
        ("Retinol and retinol with retinyl palmitate", ["ING1", "ING2"], []),
        ("alpha-arbutin cream", ["ING3"], []),
        ("arbutin cream", [], []),  # 알파가 없으면 같은 성분이라고 하지 않는다
        ("retinols", [], []),
        ("water and BHT", [], []),  # 일반 낱말·너무 짧은 이름
        ("EGF serum", ["ING5"], []),
        ("extract mix", [], []),  # 성분 4개를 가리키는 이름
        ("shared name", ["ING9"], []),  # 근거가 있는 성분을 먼저 쓴다
        ("vitamin A cream", [], ["ING1"]),
        ("vitamin A (retinol)", ["ING1"], []),
    ],
)
def test_ingredient_matcher(matcher, text, exact, broad):
    assert matcher.find(text) == (exact, broad)


@pytest.mark.parametrize("text", ["2% cream", "10 mg/mL", "50 µM", "100 μg/ml", "300 ppm"])
def test_concentration_found(text):
    assert CONCENTRATION.search(text)


@pytest.mark.parametrize("text", ["in 2024", "24 h", "5 mm wide", "group 3", "10 minutes"])
def test_concentration_not_found(text):
    assert not CONCENTRATION.search(text)


def test_paper_traits():
    human = paper_traits("A randomized trial", "Skin was treated with a topical cream.", "")
    assert (human.subjects, human.is_review) == (("사람",), False)
    assert human.skin_words == 2
    assert paper_traits("A systematic review", "", "").is_review
    once = paper_traits("Cream", "", "HaCaT cells")
    assert once.subjects == ()  # 방법에 한 번 나온 것으로는 정하지 않는다
    assert paper_traits("Cream", "", "HaCaT " * 5).subjects == ("세포·시험관",)


@pytest.mark.parametrize(
    "content, section, traits, evidence, expected",
    [
        ("mice", "방법", PaperTraits((), False, 1), {"사람"}, "사람"),
        ("mice", "방법", PaperTraits((), True, 1), set(), "종설"),
        ("mice and HaCaT", "결과", PaperTraits((), False, 1), set(), "동물+세포·시험관"),
        ("Others used mice", "고찰", PaperTraits(("사람",), False, 1), set(), "사람"),
        ("Others used mice", "고찰", PaperTraits((), False, 1), set(), UNKNOWN),
        ("The cream", "결과", PaperTraits(("사람", "동물"), False, 1), set(), UNKNOWN),
    ],
)
def test_chunk_subject(content, section, traits, evidence, expected):
    assert chunk_subject(content, section, traits, evidence)[0] == expected


FIRST = "The cream reduced water loss in dry skin and improved comfort"
SECOND = "in every volunteer who finished the four week study without problems"
CHUNKS = [
    ChunkKey("P-001", "결과", text_key(f"Before. {FIRST}")),
    ChunkKey("P-002", "결과", text_key(f"{SECOND}. After.")),
]


@pytest.mark.parametrize(
    "sentence, link_type, chunk_ids",
    [
        (FIRST, FULL, ["P-001"]),
        (f"{FIRST} {SECOND}", SPLIT, ["P-001", "P-002"]),
        (f"Clinical results {FIRST}", HEADED, ["P-001"]),
        ("A new cream for dry skin", TITLE, []),
        ("Something that the paper never says about another product at all", NOT_FOUND, []),
        ("", NOT_FOUND, []),
    ],
)
def test_link_sentence(sentence, link_type, chunk_ids):
    found = link_sentence(sentence, CHUNKS, text_key("A new cream for dry skin"))
    assert (found[0], [chunk.chunk_id for chunk in found[1]]) == (link_type, chunk_ids)


def test_word_lists_are_valid():
    rules = rd(INGREDIENT_NAMES)
    assert {row["kind"] for row in rules} == {"generic", "lab", "short", "broad"}
    assert all(bool(row["ingredient_id"]) == (row["kind"] == "broad") for row in rules)
    assert len({(row["kind"], row["name"]) for row in rules}) == len(rules)
