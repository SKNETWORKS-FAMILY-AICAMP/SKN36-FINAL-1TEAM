"""_rag_text·_rag_split 테스트 — 만든 XML과 문장으로 본다(원본 논문 없이)."""

import xml.etree.ElementTree as ET

import pytest
from _rag_split import pack_blocks, split_paragraph
from _rag_text import (
    FROM_ABSTRACT,
    FROM_XML,
    Block,
    PaperText,
    index_xml,
    is_boilerplate,
    paragraph_text,
    parse_xml,
    read_abstract,
    read_xml,
    section_kind,
    split_sentences,
    text_key,
)

LONG = "Niacinamide cream reduced transepidermal water loss in dry skin after four weeks."
ARTICLE = f"""<article><front><article-meta>
<abstract><sec><title>Results</title><p>{LONG}</p></sec></abstract>
<abstract abstract-type="graphical"><p>Graphical abstract text that must not be used here.</p>
</abstract></article-meta></front>
<body><sec><title>2. Methods</title>
<p>Volunteers applied the cream <italic>twice</italic> daily for four weeks.</p>
<p>Volunteers applied the cream twice daily for four weeks.</p>
<p>Short.</p>
<table-wrap><p>Table text about hydration values that must be skipped entirely.</p></table-wrap>
<list><list-item><p>First step was washing the face with lukewarm water.</p></list-item></list>
</sec>
<sec><title>Funding</title><p>This paragraph describes a grant and must be skipped.</p></sec>
<sec sec-type="COI-statement"><p>This paragraph describes interests and is skipped.</p></sec>
</body></article>"""


def test_read_xml_keeps_text_and_drops_tables_and_back_sections():
    paper = read_xml(ET.fromstring(ARTICLE))
    assert paper.source == FROM_XML
    assert [block.text for block in paper.blocks] == [
        LONG,
        "Volunteers applied the cream twice daily for four weeks.",
        "First step was washing the face with lukewarm water.",
    ]
    assert [block.section for block in paper.blocks] == ["초록", "방법", "방법"]
    assert paper.dropped_sections == ["Funding", "COI-statement"]
    assert (paper.duplicates, paper.too_short) == (1, 1)


def test_listed_abstract_is_used_only_when_xml_has_none():
    listed = "Listed abstract about panthenol cream and skin hydration."
    body_only = (
        "<article><body><sec><title>Results</title><p>" + LONG + "</p></sec></body></article>"
    )
    assert [b.text for b in read_xml(ET.fromstring(body_only), listed).blocks] == [listed, LONG]
    texts = [block.text for block in read_xml(ET.fromstring(ARTICLE), listed).blocks]
    assert texts == [block.text for block in read_xml(ET.fromstring(ARTICLE)).blocks]


def test_parse_xml_ignores_control_characters(tmp_path):
    path = tmp_path / "DOI1.xml"
    path.write_text(f"<article><body><p>\x12{LONG}</p></body></article>", encoding="utf-8")
    assert [block.text for block in read_xml(parse_xml(str(path))).blocks] == [LONG]


def test_paragraph_text_uses_one_form_of_formula():
    xml = "<p>Value <alternatives><math>x = 1</math><tex-math>x=1</tex-math></alternatives> end</p>"
    assert paragraph_text(ET.fromstring(xml)) == "Value x = 1 end"


def test_read_abstract_splits_headed_html():
    paper = read_abstract(f"<h4>Methods</h4>{LONG}<h4>Conclusion</h4><b>{LONG}</b> It was safe.")
    assert paper.source == FROM_ABSTRACT
    assert [block.title for block in paper.blocks] == ["Methods", "Conclusion"]
    assert paper.blocks[1].text == f"{LONG} It was safe."
    assert read_abstract("").blocks == []


@pytest.mark.parametrize(
    "titles, kind",
    [
        (["3. Results and Discussion"], "결과+고찰"),
        (["Results"], "결과"),
        (["4. Discussion", "Results in mice"], "고찰"),
        (["Materials"], "방법"),
        (["Cosmetic use"], "기타"),
        ([], "기타"),
    ],
)
def test_section_kind(titles, kind):
    assert section_kind(titles) == kind


def test_boilerplate_keeps_study_details_in_methods():
    ethics = "The study was approved by the local ethics committee."
    animals = "Female mice were housed at 23 °C."
    assert is_boilerplate(ethics, "방법")
    assert not is_boilerplate(f"{animals} {ethics}", "방법")  # 시험 내용이 함께 있으면 남긴다
    assert is_boilerplate(f"{animals} {ethics}", "기타")
    assert not is_boilerplate("Funding agencies favour topical retinoids.", "서론")
    assert not is_boilerplate(f"{ethics} " + "Skin was measured. " * 30, "기타")  # 긴 문단


def test_add_records_what_was_dropped():
    paper = PaperText()
    paper.add([], "This research received no external funding.")
    paper.add([], LONG)
    paper.add([], LONG.upper())
    assert (paper.boilerplate, paper.duplicates, len(paper.blocks)) == (1, 1, 1)


def test_text_key_ignores_spacing_case_and_symbols():
    assert text_key("Skin-Care&nbsp;1 %") == text_key("skin care 1")
    assert text_key("α-arbutin") != text_key("arbutin")
    assert text_key(None) == ""


@pytest.mark.parametrize(
    "text, count",
    [
        ("Skin improved. Water loss fell.", 2),
        ("As shown in Fig. 2 skin improved.", 1),
        ("Kim et al. Reported this result.", 1),
        ("The dose was 0.5 mg.", 1),
        ("Mice lived at 23 °C. Water was free.", 2),
        ("It worked (p < 0.05). [12] Then it stopped.", 2),
    ],
)
def test_split_sentences(text, count):
    sentences = split_sentences(text)
    assert len(sentences) == count
    assert "".join(sentences) == text


def test_split_paragraph_loses_nothing_and_never_cuts_a_sentence():
    sentence = "Skin hydration improved after use. "
    text = (sentence * 20).strip()
    parts = split_paragraph(text, 200)
    assert " ".join(parts) == text
    assert all(part.endswith(".") and len(part) <= 210 for part in parts)
    unbroken = "word " * 100
    assert split_paragraph(unbroken, 200) == [unbroken.strip()]


def test_pack_blocks_joins_only_same_section():
    blocks = [Block("방법", "A", "a" * 40), Block("방법", "A", "b" * 40), Block("결과", "B", "c")]
    assert [block.text for block in pack_blocks(blocks, 100)] == ["a" * 40 + "\n" + "b" * 40, "c"]
    assert len(pack_blocks(blocks, 80)) == 3  # 줄바꿈까지 넣으면 81자라 묶지 않는다


def test_index_xml_prefers_first_folder(tmp_path):
    for folder in ("first", "second"):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "PMC1.xml").write_text("<a/>")
    (tmp_path / "second" / "PMC2.xml").write_text("<a/>")
    (tmp_path / "second" / "note.txt").write_text("x")
    found = index_xml([str(tmp_path / "first"), str(tmp_path / "second")])
    assert sorted(found) == ["PMC1", "PMC2"]
    assert "first" in found["PMC1"]
