import pytest
from _rules_text import NOT_FOUND, NOT_TESTED, clean_source, evidence_note, internal_words


@pytest.mark.parametrize(
    "text, expected",
    [
        ("제6조제6항 (규제원문/a_full.pdf p.5)", "제6조제6항 (p.5)"),
        (
            "A6 (규제원문/a.pdf p.153, 주석 13 p.157) ; 관보 (규제원문/b.pdf)",
            "A6 (p.153, 주석 13 p.157), 관보",
        ),
        ("PMC12608426 (논문/fulltext_xml)", "PMC12608426"),
        (
            "규제표/kr_annex2_restricted.csv ; EU Annex III 98",
            "한국 안전기준 별표 2, EU Annex III 98",
        ),
        ("TDS (https://example.com/a.pdf) · 열람", "TDS (https://example.com/a.pdf) · 열람"),
    ],
)
def test_paths_are_removed_but_pages_and_links_stay(text, expected):
    assert clean_source(text) == expected


@pytest.mark.parametrize(
    "supporting, opposing, has_source, expected",
    [
        (0, 0, False, NOT_FOUND),
        (0, 0, True, NOT_TESTED),
        (4, 1, True, "뒷받침하는 논문 4편, 다른 결과를 낸 논문 1편"),
        (0, 1, False, f"{NOT_FOUND}, 다른 결과를 낸 논문 1편"),
    ],
)
def test_evidence_note_keeps_missing_and_opposing(supporting, opposing, has_source, expected):
    assert evidence_note(supporting, opposing, has_source) == expected


@pytest.mark.parametrize(
    "word",
    [
        "근거 계획: 논문 검색",
        "DB 미적재 참고 파일",
        "rules 테이블",
        "규제원문/a.pdf",
        "참고값(🟡 행)",
    ],
)
def test_internal_words_are_found(word):
    assert internal_words(f"자극 누적 가능 · {word}")


def test_plain_message_passes():
    assert not internal_words(f"정유 + 산: 민감 피부 자극 가능 · {NOT_FOUND}")
