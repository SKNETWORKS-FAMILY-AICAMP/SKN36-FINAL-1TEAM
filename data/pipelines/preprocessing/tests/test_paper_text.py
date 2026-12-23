"""_paper_text.py: 논문을 문장으로 나누고 라이선스를 읽는 규칙(데이터·네트워크 없이)"""

import pytest
from _paper_text import article_license, article_sentences, section_kind, sentence_key

XML = """<article>
<abstract><title>Results</title><p>CO<sub>2</sub> fell (p &lt; 0.05).</p></abstract>
<body><sec sec-type="intro"><title>Introduction</title>
<p>It is known <xref ref-type="bibr" rid="b1">1</xref>. We tested A.</p></sec>
<sec><title>3. Results</title><p>See Fig. 2 for details. Hydration rose.</p>
<table-wrap><p>Table text.</p></table-wrap></sec></body></article>"""


def test_sections_and_citations():
    sentences = article_sentences("A study", "", XML)
    assert [(s.section, s.text) for s in sentences] == [
        ("제목", "A study"),
        ("초록(결과)", "Results : CO2 fell (p < 0.05)."),
        ("서론", "It is known 1."),
        ("서론", "We tested A."),
        ("결과", "See Fig. 2 for details."),  # 'Fig.' 뒤에서 나누지 않음
        ("결과", "Hydration rose."),  # 표 글자는 빠짐
    ]
    assert [s.cited for s in sentences] == [False, False, True, False, False, False]


def test_without_body_uses_given_abstract():
    sentences = article_sentences("T", "<h4>Methods</h4>: We mixed oils. Water was added.", "")
    assert [s.section for s in sentences[1:]] == ["초록(방법)", "초록(방법)"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("http://creativecommons.org/licenses/by/4.0/", "CC BY"),
        (
            "http://creativecommons.org/licenses/by-nc/4.0/ CC BY",
            "NC/ND/SA",
        ),  # CC BY로 잘못 읽지 않음
        ("https://creativecommons.org/publicdomain/zero/1.0/", "CC0"),
        ("All rights reserved", "표기 없음"),
    ],
)
def test_article_license(text, expected):
    assert article_license(f"<permissions>{text}</permissions>") == expected


def test_license_outside_permissions_is_not_used():
    assert article_license("<p>licenses/by/4.0</p>") == "표기 없음"


def test_section_kind():
    assert section_kind("2. Materials and Methods") == "방법"
    assert section_kind("Funding") == "기타"


def test_sentence_key_ignores_spacing_but_not_words():
    assert sentence_key("A  cream, 2%.") == sentence_key("A cream 2 %")
    assert sentence_key("A cream") != sentence_key("B cream")
