"""논문 제목·초록·본문 XML을 (위치, 문장, 인용 표시 여부)로 나눈다.

문장은 태그와 공백만 정리하고 고치지 않는다.
"""

import hashlib
import html
import re
from typing import NamedTuple

from _paper_patterns import SENTENCE_BREAK

KEY_LENGTH = 12
# 본문에서 문장이 아닌 것(표·그림·수식·참고문헌)
NOT_SENTENCES = re.compile(
    r"<(table-wrap|fig|disp-formula|ref-list|supplementary-material|inline-graphic|fn)\b"
    r"[^>]*?(?:/>|>.*?</\1>)",
    re.S,
)
TAG = re.compile(r"<[^>]+>")
MAIN_ABSTRACT = re.compile(
    r"<abstract(?![^>]*(?:graphical|teaser|toc|summary))[^>]*>(.*?)</abstract>", re.S
)
ABSTRACT_HEADING = re.compile(r"<(?:title|label)>.*?</(?:title|label)>", re.S)
BLOCK_END = re.compile(r"</(?:p|title|h4|sec)>")
ABSTRACT_PART = re.compile(
    r"(?=\b(?:Background|Objectives?|Aims?|Methods?|Materials and methods|Results?|Conclusions?|"
    r"Discussion|Introduction|Purpose|Significance)\b\s?:)",
    re.I,
)
BODY = re.compile(r"<body[^>]*>(.*)</body>", re.S)
CITATION = re.compile(r'<xref[^>]*ref-type="bibr"[^>]*>(.*?)</xref>', re.S)
BODY_PART = re.compile(r"<sec\b([^>]*)>|</sec>|<title>(.*?)</title>|<p\b[^>]*>(.*?)</p>", re.S)
SECTION_TYPE = re.compile(r'sec-type="([^"]*)"')
SECTION_KINDS = (
    ("결과", re.compile(r"result")),
    ("고찰", re.compile(r"discussion")),
    ("결론", re.compile(r"conclu|summary")),
    ("방법", re.compile(r"method|material|experiment|procedure|patients and")),
    ("서론", re.compile(r"intro|background")),
)
ABSTRACT_SECTIONS = {
    "서론": "초록(배경)",
    "방법": "초록(방법)",
    "결과": "초록(결과)",
    "결론": "초록(결론)",
}
CITED_MARK = "\u241f"  # 본문에 나오지 않는 글자. 인용 자리를 표시했다가 문장을 나눈 뒤 지운다
PERMISSIONS = re.compile(r"<permissions>.*?</permissions>", re.S)
LICENSES = (
    # 비상업·변경금지·동일조건이 하나라도 있으면 먼저 걸러야 'cc by'로 잘못 읽지 않는다
    ("NC/ND/SA", re.compile(r"by-nc|by-nd|by-sa|noncommercial|non-commercial")),
    ("CC BY", re.compile(r"licenses/by/|cc by|creative commons attribution")),
    ("CC0", re.compile(r"publicdomain/zero")),
)
NO_LICENSE = "표기 없음"


class Sentence(NamedTuple):
    section: str
    text: str
    cited: bool


def clean(text: str) -> str:
    return " ".join(html.unescape(TAG.sub("", text)).split())


def compact(sentence: str) -> str:
    """띄어쓰기·기호 차이를 무시하고 같은 문장인지 비교할 때 쓴다"""
    return re.sub(r"\W+", "", sentence).lower()


def sentence_key(sentence: str) -> str:
    return hashlib.sha256(compact(sentence).encode()).hexdigest()[:KEY_LENGTH]


def section_kind(heading: str) -> str:
    heading = heading.lower()
    return next((kind for kind, words in SECTION_KINDS if words.search(heading)), "기타")


def article_license(xml: str) -> str:
    """본문에 적힌 라이선스. 검색 결과의 라이선스 값과 다를 수 있어 본문으로 다시 확인한다"""
    found = PERMISSIONS.search(xml)
    if not found:
        return NO_LICENSE
    text = found[0].lower()
    return next((name for name, words in LICENSES if words.search(text)), NO_LICENSE)


def _abstract_section(part: str) -> str:
    heading = re.match(r"(\w+)[\w ]*:", part)
    if not heading:
        return "초록"
    if re.match("obj|aim|purp", heading[1], re.I):
        return ABSTRACT_SECTIONS["서론"]
    return ABSTRACT_SECTIONS.get(section_kind(heading[1]), "초록")


def _abstract_sentences(abstract: str) -> list[Sentence]:
    result = []
    for part in ABSTRACT_PART.split(clean(BLOCK_END.sub(" ", abstract))):
        section = _abstract_section(part)
        result += [Sentence(section, s.strip(), False) for s in SENTENCE_BREAK.split(part)]
    return [s for s in result if s.text]


def _body_sentences(xml: str) -> list[Sentence]:
    found = BODY.search(xml)
    if not found:
        return []
    body = NOT_SENTENCES.sub(" ", found[1])
    body = CITATION.sub(lambda m: CITED_MARK + m[1], body)
    result, depth, section = [], 0, "기타"
    for part in BODY_PART.finditer(body):
        attributes, title, paragraph = part.groups()
        if part[0].startswith("<sec"):
            depth += 1
            if depth == 1:
                kind = SECTION_TYPE.search(attributes)
                section = section_kind(kind[1]) if kind else "기타"
        elif part[0] == "</sec>":
            depth -= 1
        elif title is not None and depth == 1 and section == "기타":
            section = section_kind(clean(title))
        elif paragraph is not None:
            for text in SENTENCE_BREAK.split(clean(paragraph)):
                text = text.strip()
                if text:
                    result.append(
                        Sentence(section, text.replace(CITED_MARK, ""), CITED_MARK in text)
                    )
    return result


def article_sentences(title: str, abstract: str, xml: str) -> list[Sentence]:
    """제목 → 초록 → 본문 순서. 본문 XML이 있으면 초록도 XML의 것을 쓴다(구역 제목이 남아 있음)"""
    found = MAIN_ABSTRACT.search(xml)
    if found:
        abstract = ABSTRACT_HEADING.sub(lambda m: f" {m[0]}: ", found[1])
    return [
        Sentence("제목", clean(title), False),
        *_abstract_sentences(abstract or ""),
        *_body_sentences(xml),
    ]
