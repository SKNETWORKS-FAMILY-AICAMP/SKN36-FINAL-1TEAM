"""조각에 붙이는 표시: 성분, 시험 대상, 농도, 근거 문장. 모두 규칙이며 사람 검수 전."""

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

from _rag_text import text_key

MAX_NAME_WORDS = 8
MAX_SAME_NAME = 3  # 한 이름이 이보다 많은 성분을 가리키면 쓰지 않는다
MIN_SINGLE_WORD = 4
REGULATION_NAME = "규제 원문 표기"
UNKNOWN = "확인 필요"
REVIEW_PAPER = "종설"
# 이 구역은 남의 연구를 인용하거나 해석하는 글이 많아 조각 안 낱말로 시험 대상을 정하지 않는다
CITING_SECTIONS = frozenset({"서론", "고찰", "기타", "결론"})
MIN_METHOD_MENTIONS = 5
GREEK_LETTERS = {"α": " alpha ", "β": " beta ", "γ": " gamma "}

SUBJECTS = tuple(
    (name, re.compile(pattern, re.I))
    for name, pattern in (
        (
            "사람",
            r"\b(volunteers?|participants?|patients?|healthy (?:subjects?|women|men|adults)"
            r"|(?:female|male|human) subjects?|randomi[sz]ed|clinical (?:trial|study|efficacy)"
            r"|split-face|double-blind|women aged|subjects (?:were|with|aged|applied))\b",
        ),
        (
            "동물",
            r"\b(mice|mouse|murine|rats?|rabbits?|zebrafish|guinea pigs?|C\. elegans|piglets?"
            r"|hamsters?)\b",
        ),
        (
            "세포·시험관",
            r"\b(in vitro|HaCaT|fibroblasts?|keratinocytes?|cell (?:viability|lines?|culture)"
            r"|cultured|melanocytes?|B16|DPPH|ABTS|IC50|Franz|ex vivo"
            r"|reconstructed (?:human )?(?:epidermis|skin)|RAW ?264)\b",
        ),
    )
)
REVIEW = re.compile(
    r"\b(systematic review|meta-analysis|narrative review|scoping review|this review"
    r"|we review(ed)?|review of|a review|literature review|comprehensive review"
    r"|this article reviews?)\b",
    re.I,
)
CONCENTRATION = re.compile(
    r"(?<![\d.])\d+(?:\.\d+)?\s?"
    r"(?:%|(?:mg|µg|μg|ug|ng|g)/(?:mL|ml|L|g|kg|cm)|mM\b|[µμ]M\b|nM\b|ppm\b|IU\b)"
)
SKIN_TOPIC = re.compile(
    r"skin|dermat|cutaneous|epiderm|dermis|dermal|topical|cosmet|keratinocyte|melan|acne|wrinkl"
    r"|stratum corneum|sebum|moisturi|photoag|psoria|eczema|wound|rosacea|hair|scalp|\bfacial"
    r"|sunscreen|melasma|lotion|serum formulation",
    re.I,
)


def words_of(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKC", text).lower()
    for letter, name in GREEK_LETTERS.items():
        plain = plain.replace(letter, name)
    return re.findall(r"[a-z0-9]+", plain)


class IngredientMatcher:
    """영문 성분 이름이 낱말 단위로 똑같이 나올 때만 찾는다.

    rules: rag_ingredient_names.csv 행. kind는 generic(일반 낱말), short(짧아도 쓰는 이름),
    lab(실험 시약·몸속 물질), broad(정확히 같은 성분이라고 말할 수 없는 넓은 이름).
    """

    def __init__(self, aliases: Iterable[dict], rules: Iterable[dict], known: set[str]) -> None:
        kinds: dict[str, set[tuple[str, ...]]] = defaultdict(set)
        self.broad: dict[tuple[str, ...], str] = {}
        for rule in rules:
            name = tuple(rule["name"].split())
            kinds[rule["kind"]].add(name)
            if rule["kind"] == "broad":
                self.broad[name] = rule["ingredient_id"]
        blocked = kinds["generic"] | kinds["lab"]
        candidates: dict[tuple[str, ...], set[str]] = defaultdict(set)
        for alias in aliases:
            if alias["lang"] != "en" or alias["kind"] == REGULATION_NAME:
                continue
            name = tuple(words_of(alias["alias"]))
            if not 0 < len(name) <= MAX_NAME_WORDS or name in blocked:
                continue
            too_short = len(name) == 1 and len(name[0]) < MIN_SINGLE_WORD
            if too_short and name not in kinds["short"]:
                continue
            candidates[name].add(alias["ingredient_id"])
        # 이름 하나에 성분이 여럿이면 근거·효능이 있는 성분을 먼저 쓴다
        preferred = {name: (ids & known or ids) for name, ids in candidates.items()}
        self.exact = {n: ids for n, ids in preferred.items() if len(ids) <= MAX_SAME_NAME}
        # 첫 낱말로 볼 길이를 미리 좁혀, 이름이 시작될 수 없는 낱말은 바로 넘긴다
        sizes: dict[str, set[int]] = defaultdict(set)
        for name in (*self.exact, *self.broad):
            sizes[name[0]].add(len(name))
        self._sizes = {word: sorted(found, reverse=True) for word, found in sizes.items()}

    def find(self, text: str) -> tuple[list[str], list[str]]:
        """(똑같은 이름의 성분: 많이 나온 순, 넓은 이름으로만 나온 성분)"""
        words = words_of(text)
        exact: Counter[str] = Counter()
        broad: dict[str, None] = {}
        start = 0
        while start < len(words):
            size = self._match_size(words, start)
            if size:
                name = tuple(words[start : start + size])
                exact.update(self.exact.get(name, ()))
                if name in self.broad:
                    broad[self.broad[name]] = None
            start += size or 1
        ranked = sorted(exact, key=lambda i: (-exact[i], i))
        return ranked, [i for i in broad if i not in exact]

    def _match_size(self, words: list[str], start: int) -> int:
        """start에서 시작하는 가장 긴 이름의 낱말 수. 없으면 0"""
        for size in self._sizes.get(words[start], ()):
            name = tuple(words[start : start + size])
            if name in self.exact or name in self.broad:
                return size
        return 0


@dataclass(frozen=True)
class PaperTraits:
    subjects: tuple[str, ...]
    is_review: bool
    skin_words: int


def paper_traits(title: str, abstract: str, methods: str) -> PaperTraits:
    """제목·초록으로 시험 대상을 정하고, 거기 없으면 방법에 여러 번 나온 대상을 쓴다."""
    head = f"{title} {abstract}"
    subjects = tuple(name for name, pattern in SUBJECTS if pattern.search(head))
    if not subjects:
        subjects = tuple(
            name
            for name, pattern in SUBJECTS
            if len(pattern.findall(methods)) >= MIN_METHOD_MENTIONS
        )
    return PaperTraits(subjects, bool(REVIEW.search(head)), len(SKIN_TOPIC.findall(head)))


def chunk_subject(
    content: str, section: str, traits: PaperTraits, evidence_subjects: set[str]
) -> tuple[str, str]:
    """(시험 대상, 정한 근거). 정할 수 없으면 '확인 필요'"""
    if len(evidence_subjects) == 1:
        return next(iter(evidence_subjects)), "근거 문장 표"
    if traits.is_review:
        return REVIEW_PAPER, "제목·초록"
    only_subject = traits.subjects[0] if len(traits.subjects) == 1 else UNKNOWN
    if section in CITING_SECTIONS:
        return only_subject, "논문 전체(이 조각은 인용·해석일 수 있음)"
    found = [name for name, pattern in SUBJECTS if pattern.search(content)]
    if found:
        return "+".join(found), "조각 안 낱말"
    return (only_subject, "논문 전체") if only_subject != UNKNOWN else (UNKNOWN, "")


# ── 근거 문장 ↔ 조각 ──
FULL, TITLE, HEADED = "문장 전체", "제목(papers.title)", "소제목이 붙은 문장(본문 일치)"
SPLIT, NOT_FOUND = "두 문단에 걸친 문장(일부 일치)", "못 찾음"
MIN_PARTIAL_KEY = 40
MIN_PARTIAL_PIECE = 30
TITLE_SLACK = 1.3
MAX_OTHER_CHUNKS = 3
MAX_LEADING_WORDS = 14
MAX_TRAILING_WORDS = 3


@dataclass(frozen=True)
class ChunkKey:
    chunk_id: str
    section: str
    key: str


def is_title(sentence_key: str, title_key: str) -> bool:
    if not sentence_key or not title_key:
        return False
    contains_title = title_key in sentence_key
    return sentence_key in title_key or (
        contains_title and len(sentence_key) < len(title_key) * TITLE_SLACK
    )


def find_without_heading(sentence: str, chunks: list[ChunkKey]) -> ChunkKey | None:
    """문장 앞뒤에 소제목 낱말이 붙어 뽑힌 경우: 낱말을 몇 개 떼면 통째로 들어맞는 조각"""
    words = sentence.split()
    for leading in range(min(MAX_LEADING_WORDS, len(words) // 2 + 1)):
        heading = text_key(" ".join(words[:leading]))
        if len(heading) >= MIN_PARTIAL_PIECE and any(heading in chunk.key for chunk in chunks):
            break  # 떼어 낸 앞부분이 본문에 있으면 소제목이 아니라 앞 문단의 글이다
        for trailing in range(MAX_TRAILING_WORDS):
            key = text_key(" ".join(words[leading : len(words) - trailing]))
            if len(key) < MIN_PARTIAL_KEY:
                continue
            for chunk in chunks:
                if key in chunk.key:
                    return chunk
    return None


def link_sentence(
    sentence: str, chunks: list[ChunkKey], title_key: str
) -> tuple[str, list[ChunkKey]]:
    """(연결 종류, 맞는 조각들). 첫 조각이 대표다."""
    key = text_key(sentence)
    if not key:
        return NOT_FOUND, []
    whole = [chunk for chunk in chunks if key in chunk.key]
    if whole:
        return FULL, whole
    if is_title(key, title_key):
        return TITLE, []
    if len(key) <= MIN_PARTIAL_KEY:
        return NOT_FOUND, []
    size = max(MIN_PARTIAL_PIECE, len(key) // 3)
    pieces = (key[:size], key[-size:], key[size : 2 * size])
    partial = [chunk for chunk in chunks if any(piece in chunk.key for piece in pieces)]
    if not partial:
        return NOT_FOUND, []
    headed = find_without_heading(sentence, chunks)
    return (HEADED, [headed]) if headed else (SPLIT, partial)
