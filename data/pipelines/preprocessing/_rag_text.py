"""논문 XML·초록 → 구역이 붙은 문단. 원문 글자는 고치지 않고 공백만 한 칸으로 맞춘다."""

import html
import os
import re
import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from dataclasses import dataclass, field

# XML에 쓸 수 없는 제어 글자. PDF에서 뽑은 본문에 섞여 있다
CONTROL_BYTES = bytes(set(range(32)) - set(b"\t\n\r"))
MIN_BLOCK_KEY = 25  # 글자·숫자가 이보다 적으면 문장이 아닌 기호·짧은 표시로 본다
MAX_BOILERPLATE = 400  # 이보다 긴 문단은 상투 표현이 있어도 본문으로 남긴다
XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
FROM_XML, FROM_ABSTRACT, NO_TEXT = "본문 XML", "초록", "없음"
OTHER_SECTION = "기타"
STUDY_SECTIONS = frozenset({"방법", "결과", "결과+고찰"})

# 표·그림·각주·수식의 다른 표기는 문단에서 뺀다
SKIPPED_TAGS = frozenset(
    "table-wrap table fig fig-group ref-list fn-group fn def-list supplementary-material media "
    "graphic inline-graphic tex-math object-id alt-text label permissions ack glossary array code "
    "title attrib".split()
)
PARAGRAPH_TAGS = frozenset({"p", "disp-formula", "verse-group"})
SPACED_TAGS = frozenset({"p", "list", "list-item", "disp-formula"})
SKIPPED_ABSTRACTS = frozenset({"graphical", "teaser", "toc", "web-summary"})

# 근거로 쓰지 않는 뒷부분 구역(참고문헌·저자 기여·연구비·이해충돌 등)의 제목
BACK_SECTION = re.compile(
    r"^\W*[\d.]*\W*("
    r"references?|bibliography|author.{0,4}(contributions?|statement|information|disclosure)"
    r"|credit author|funding|financial (support|disclosure)|acknowledge?ments?"
    r"|(declaration|conflicts?|competing|disclosure).*"
    r"|data (availability|sharing).*|availability of data.*"
    r"|supplement(al|ary).*|supporting information|abbreviations?|nomenclature"
    r"|consent (for|to) publication|publisher.?s note|orcid"
    r"|(generative )?ai .*(statement|declaration|disclosure)"
    r"|.*use of (generative )?(ai|artificial intelligence).*"
    r"|ethic.*(statement|approval|declaration).*|institutional review board.*"
    r"|informed consent.*|patient consent.*|abbreviations? .*|key ?words?"
    r"|highlights image|graphical abstract"
    r")\W*$",
    re.I,
)
BACK_SECTION_TYPE = re.compile(r"COI|supplementary|data-avail", re.I)
# 제목 없이 본문에 섞인 연구비·이해충돌·동의·부록 안내 문단
BOILERPLATE = re.compile(
    r"(received no (external|specific|financial)|no external funding|no financial support"
    r"|funded by|funding (source|for this)"
    r"|authors? (have nothing|declares?|report no|state|confirm)"
    r"|(no|any) (potential )?conflicts? of interest|competing interests?"
    r"|link to the electronic supplementary"
    r"|supplementary (material|information|data) (is|are|for)"
    r"|informed consent was obtained|documentclass|assign a level of evidence"
    r"|personal information used in this article"
    r"|data (that support|supporting|presented|generated|used).{0,80}(available|request|included)"
    r"|available (from the corresponding|on (reasonable )?request)"
    r"|all authors (have )?(read|contributed|reviewed)"
    r"|approved by the .{0,80}(ethics|review board))",
    re.I,
)
SENTENCE_BREAK = re.compile(r'(?<=[.!?])["”)\]]?\s+(?=["“(\[]?[A-Z0-9α-ω])')
ABBREVIATION = re.compile(
    r"(?:\b(?:e\.g|i\.e|et al|vs|Fig|Figs|Eq|Ref|Refs|Dr|No|ca|approx|spp?|cf|Inc|Ltd|Co|St|var"
    r"|subsp|resp|(?<!°)[A-Z])\.)$"
)
SECTION_KINDS = tuple(
    (name, re.compile(pattern, re.I))
    for name, pattern in (
        (
            "방법",
            r"method|material|experiment(al)? (section|procedure)|study design|patients and"
            r"|statistical analysis|search strategy|data (collection|extraction)",
        ),
        ("결론", r"conclu|summary|future (perspective|direction)|outlook"),
        ("결과+고찰", r"results? (and|&) discussion"),
        ("결과", r"results?|findings"),
        ("고찰", r"discussion|limitation"),
        ("서론", r"introduction|background|objective|aim"),
    )
)


def squeeze(text: str | None) -> str:
    """이어진 공백을 한 칸으로"""
    return re.sub(r"\s+", " ", text or "").strip()


def text_key(text: str | None) -> str:
    """띄어쓰기·기호·대소문자 차이를 무시하고 비교할 글자"""
    plain = unicodedata.normalize("NFKC", html.unescape(text or ""))
    return re.sub(r"[\W_]+", "", plain).lower()


def split_sentences(text: str) -> list[str]:
    """문장 목록. 이어 붙이면 원문과 같다. 'Fig. 2'나 'et al. 2020'에서는 나누지 않는다."""
    sentences = []
    start = 0
    for match in SENTENCE_BREAK.finditer(text):
        if ABBREVIATION.search(text[start : match.start()]):
            continue
        sentences.append(text[start : match.end()])
        start = match.end()
    sentences.append(text[start:])
    return [sentence for sentence in sentences if sentence]


def is_boilerplate(text: str, section: str) -> bool:
    """본문에 섞인 안내 문단인가. 방법·결과에서는 시험 내용이 한 문장이라도 있으면 남긴다."""
    if len(text) >= MAX_BOILERPLATE or not BOILERPLATE.search(text):
        return False
    if section not in STUDY_SECTIONS:
        return True
    return all(BOILERPLATE.search(sentence) for sentence in split_sentences(text))


def local_name(node: ET.Element) -> str:
    return node.tag.rsplit("}", 1)[-1]


def section_kind(titles: list[str]) -> str:
    """가장 바깥 제목부터 보고 처음 맞는 구역 이름"""
    for title in titles:
        for name, pattern in SECTION_KINDS:
            if pattern.search(title):
                return name
    return OTHER_SECTION


def paragraph_text(node: ET.Element) -> str:
    """문단 글자. 수식처럼 표기가 여럿이면 첫 표기만 쓴다."""
    parts = [node.text or ""]
    for child in node:
        name = local_name(child)
        if name == "alternatives" and len(child):
            parts.append(paragraph_text(child))
        elif name not in SKIPPED_TAGS:
            inner = paragraph_text(child)
            parts.append(f" {inner} " if name in SPACED_TAGS else inner)
        parts.append(child.tail or "")
    return "".join(parts)


@dataclass(frozen=True)
class Block:
    section: str
    title: str
    text: str


@dataclass
class PaperText:
    """논문 한 편에서 모은 문단과 뺀 것의 기록"""

    source: str = NO_TEXT
    blocks: list[Block] = field(default_factory=list)
    dropped_sections: list[str] = field(default_factory=list)
    duplicates: int = 0
    too_short: int = 0
    boilerplate: int = 0
    _seen: set[str] = field(default_factory=set, repr=False)

    def add(self, titles: list[str], raw: str, section: str | None = None) -> None:
        text = squeeze(raw)
        key = text_key(text)
        kind = section or section_kind(titles)
        if len(key) < MIN_BLOCK_KEY:
            self.too_short += bool(key)
            return
        if is_boilerplate(text, kind):
            self.boilerplate += 1
            return
        if key in self._seen:
            self.duplicates += 1
            return
        self._seen.add(key)
        self.blocks.append(Block(kind, " > ".join(titles), text))


def section_title(node: ET.Element) -> str:
    title = node.find("title")
    return "" if title is None else squeeze("".join(title.itertext()))


def is_back_section(node: ET.Element, title: str) -> bool:
    named = bool(title) and bool(BACK_SECTION.match(title))
    return named or bool(BACK_SECTION_TYPE.search(node.get("sec-type") or ""))


def walk_paragraphs(
    node: ET.Element, titles: list[str], paper: PaperText
) -> Iterator[tuple[list[str], str]]:
    """본문을 순서대로 훑어 (제목 경로, 문단 글자)를 낸다. 뺀 구역은 paper에 적는다."""
    for child in node:
        name = local_name(child)
        if name in SKIPPED_TAGS:
            continue
        if name == "sec":
            title = section_title(child)
            if is_back_section(child, title):
                paper.dropped_sections.append(title or child.get("sec-type") or "")
                continue
            yield from walk_paragraphs(child, [*titles, title] if title else titles, paper)
        elif name in PARAGRAPH_TAGS:
            yield titles, paragraph_text(child)
        elif name == "list":
            for item in child:
                if local_name(item) == "list-item":
                    yield titles, paragraph_text(item)
        else:
            yield from walk_paragraphs(child, titles, paper)


def abstract_nodes(root: ET.Element) -> list[ET.Element]:
    """본문 언어의 초록과 영어 번역 초록. 그림 초록·한 줄 소개는 뺀다."""
    translated = [
        node
        for node in root.findall(".//article-meta/trans-abstract")
        if node.get(XML_LANG) == "en"
    ]
    nodes = root.findall(".//article-meta/abstract") + translated
    return [node for node in nodes if node.get("abstract-type") not in SKIPPED_ABSTRACTS]


def read_xml(root: ET.Element, listed_abstract: str = "") -> PaperText:
    """초록과 본문. XML에 초록이 없으면 목록에 적힌 초록을 앞에 둔다."""
    paper = PaperText(source=FROM_XML)
    for node in abstract_nodes(root):
        abstract = PaperText()  # 초록 안에서 먼저 거른 뒤 논문 전체와 견준다
        for titles, text in walk_paragraphs(node, [], paper=abstract):
            abstract.add(titles, text)
        for block in abstract.blocks:
            paper.add([block.title] if block.title else [], block.text, FROM_ABSTRACT)
    if not paper.blocks:
        for block in read_abstract(listed_abstract).blocks:
            paper.add([block.title] if block.title else [], block.text, FROM_ABSTRACT)
    body = root.find(".//body")
    if body is not None:
        for titles, text in walk_paragraphs(body, [], paper):
            paper.add(titles, text)
    return paper


def read_abstract(raw: str) -> PaperText:
    """본문 XML이나 그 안의 초록이 없을 때 목록의 초록(<h4>제목</h4>이 섞인 HTML)을 읽는다."""
    paper = PaperText()
    for part in raw.split("<h4>"):
        title, closed, rest = part.partition("</h4>")
        body = rest if closed else part
        plain = html.unescape(re.sub(r"<[^>]+>", "", body))
        paper.add([squeeze(title)] if closed else [], plain, FROM_ABSTRACT)
    if paper.blocks:
        paper.source = FROM_ABSTRACT
    return paper


def parse_xml(path: str) -> ET.Element:
    """논문 XML의 뿌리. 제어 글자는 빼고 읽는다."""
    with open(path, "rb") as file:
        return ET.fromstring(file.read().translate(None, CONTROL_BYTES))


def index_xml(folders: list[str]) -> dict[str, str]:
    """{논문 번호: 본문 XML 경로}. 같은 논문이 여러 폴더에 있으면 앞 폴더를 쓴다."""
    found: dict[str, str] = {}
    for folder in folders:
        for name in sorted(os.listdir(folder)):
            stem, extension = os.path.splitext(name)
            if extension == ".xml":
                found.setdefault(stem, os.path.join(folder, name))
    return found
