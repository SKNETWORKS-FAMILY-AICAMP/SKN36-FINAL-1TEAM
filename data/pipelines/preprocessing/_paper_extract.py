"""논문 한 편에서 성분의 효능 문장과 두 성분의 조합 문장 후보를 뽑는다.

규칙으로 모은 후보일 뿐이라 틀린 연결이 섞인다.
근거로 쓰는 문장은 읽고 evidence_collected.csv에 적은 것만이다.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from _paper_patterns import (
    ABBREVIATION_AFTER_NAME,
    ANIMAL,
    BETTER_THAN_ALONE,
    CARRIER,
    CELL,
    CHANGE_VERB,
    COMBINED_USE,
    COMPARED_WITH,
    COSMETIC_TOPIC,
    EFFECT_WORDS,
    HARM,
    HARM_NEGATED_BEFORE,
    HEDGED,
    HUMAN,
    MEASURED_AFTER,
    MEASURED_BEFORE,
    NO_DIFFERENCE,
    NOT_A_FORMULA,
    OFF_TOPICS,
    ORAL,
    OTHER_ABBREVIATION,
    OTHER_FIELD,
    OWN_STUDY,
    PAST_RESULT,
    PERCENT,
    PRODUCT_CONTAINING,
    SKIN_WORD,
    STUDY_AIM,
    SYNERGY_WORD,
    TOPICAL,
    WITH_OTHER,
)
from _paper_text import Sentence, article_license, article_sentences, clean

UNKNOWN, NO_CHANGE, BETTER, WORSE = "확인 필요", "차이 없음", "좋아짐", "나빠짐"
DIRECT, BACKGROUND, AIM, REVIEW = (
    "직접 결과",
    "배경·인용",
    "목적·방법",
    "종설(다른 연구 정리)",
)
SYNERGY, SYNERGY_UNSURE, HARMFUL, TESTED_TOGETHER, MENTIONED = (
    "시너지",
    "시너지 확인 필요",
    "주의·나쁜 결과",
    "함께 시험한 결과",
    "함께 언급만",
)
RELEVANT, OUT_OF_TOPIC, ORAL_PRODUCT = "바르는 화장품 관련", "주제 밖", "먹는 제품"

SENTENCE_LENGTHS = range(30, 601)  # 너무 짧은 조각과 표가 붙은 긴 글을 뺀다
METHOD_TEXT_LENGTH = 20_000
MIN_TOPIC_WORDS = 2  # 초록에 한 번만 나온 말로 주제를 정하지 않는다
MAX_CLAIM_INGREDIENTS = 4  # 성분이 많이 나열된 문장은 두 성분의 관계로 보지 않는다
MAX_TESTED_INGREDIENTS = 6
MAX_FORMULA_RESULTS = 3
FORMULA_RESULT_SECTIONS = ("초록", "초록(결과)", "초록(결론)")
NAME_BEFORE, NAME_AFTER = 110, 60  # 성분 이름 앞뒤로 비교 대상인지 볼 글자 수
MEASURED_WINDOW = (60, 45)
MIN_ABBREVIATION_CAPITALS = 2

HYPHENS = str.maketrans(
    {"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u00ad": None}
)
WORD_BREAK = re.compile(r"[^a-z0-9α-ω]+")
SPACES = re.compile(r"[\s\-]+")
FIRST_ABSTRACT = re.compile(r"<abstract.*?</abstract>", re.S)
REVIEW_TITLE = re.compile(r"\breview\b|\boverview\b|perspectives?\b|meta-analysis", re.I)
REVIEW_XML = re.compile(r'article-type="(?:review-article|systematic-review)"')
XML_HEAD_LENGTH = 3000
SKIN_TITLE = re.compile(r"\bskin|cosmetic|topical", re.I)
CITED_WORDS = re.compile(
    r"\bet al\b|previous(?:ly)? (?:stud|report|shown|demonstrat)|"
    r"ha(?:s|ve) been (?:shown|reported|demonstrated)|is known|are known|well[- ]known|"
    r"is widely|are widely|commonly used|reported that",
    re.I,
)
RESULT_WORDS = re.compile(
    r"\b(?:show|demonstrat|reveal|exhibit|reduc|improv|increas|decreas|inhibit|enhanc|suppress|"
    r"attenuat|promot|restor|alleviat|protect|achiev|upregulat|downregulat|outperform)"
    r"\w*(?:ed|n)\b|\bresults\b|significant",
    re.I,
)
COMPARED_AFTER = re.compile(
    r"\)?[^.;,]{0,25}(?:positive control|as (?:a )?(?:standard|reference|control))"
)
EQUIVALENT_AFTER = re.compile(r" equivalent")
HARM_MODEL_AFTER = re.compile(r"\w*\s+(?:dermatitis )?(?:model|score was (?:reduc|low))")
HARM_WINDOW = (60, 25)
TOPICAL_WORD = re.compile("topical", re.I)
FORMULA = re.compile(
    r"combin(?:ation|ed|ing)|\bblend|\bmixture|co-(?:deliver|load|encapsul|admin|treat)|"
    r"\+(?!\s?\d)|\bplus\b",
    re.I,
)
RELIEVED = re.compile("improv|reduc|decreas", re.I)
NAME_NOT_AFTER = (
    r"(?<![A-Za-z0-9])(?<!poly-)(?<!poly\()(?<!poly )(?<!poly-l-)(?<!co-)(?<!acetyl)(?<!-O-)"
)
NAME_NOT_BEFORE = (
    r"(?![A-Za-z0-9])(?!-co-)(?! bacteri)(?!-producing)(?! dehydrogenase)(?! receptor)(?!-coated)"
    r"(?! precursor)(?! synthase)(?! peroxidase)(?! reductase)(?! transferase)(?!-S-)"
)

Spans = list[tuple[int, int]]


def plain(text: str) -> str:
    """줄표 종류를 맞춘다. 검색에만 쓰고 저장하는 문장은 원문 그대로 둔다"""
    return text.translate(HYPHENS)


@dataclass
class IngredientRules:
    """paper_ingredient_rules.csv를 규칙별로 모은 것"""

    reference: set[str] = field(default_factory=set)
    reference_in_abstract: set[str] = field(default_factory=set)
    not_abbreviation: set[str] = field(default_factory=set)
    same_family: list[tuple[str, str]] = field(default_factory=list)
    required: dict[str, re.Pattern[str]] = field(default_factory=dict)
    forbidden: dict[str, re.Pattern[str]] = field(default_factory=dict)

    @classmethod
    def from_rows(cls, rows: list[dict]) -> "IngredientRules":
        rules = cls()
        for row in rows:
            name, value = row["inci_name"], row["value"]
            match row["rule"]:
                case "대조 물질":
                    rules.reference.add(name)
                case "대조 물질(초록 포함)":
                    rules.reference_in_abstract.add(name)
                case "약어 아님":
                    rules.not_abbreviation.add(name)
                case "같은 계열":
                    rules.same_family.append((name, value))
                case "문장에 있어야 함":
                    rules.required[name] = re.compile(value)
                case "문장에 없어야 함":
                    rules.forbidden[name] = re.compile(value)
                case other:
                    raise ValueError(f"모르는 규칙: {other}")
        return rules

    def is_same_material(self, a: str, b: str) -> bool:
        a, b = a.upper(), b.upper()
        return a.split()[:2] == b.split()[:2] or any(
            (x in a and y in b) or (y in a and x in b) for x, y in self.same_family
        )

    def is_wrong_link(self, inci: str, sentence: str) -> bool:
        """이름이 비슷한 다른 물질의 문장인가"""
        required, forbidden = self.required.get(inci), self.forbidden.get(inci)
        return bool(
            (required and not required.search(sentence))
            or (forbidden and forbidden.search(sentence))
        )


class IngredientMatcher:
    """문장에서 성분 이름과 그 논문에서 정한 약어를 찾는다"""

    def __init__(self, terms: dict[str, str], rules: IngredientRules) -> None:
        self.rules = rules
        self.inci_of = {SPACES.sub(" ", term): inci for term, inci in terms.items()}
        # 긴 이름부터 찾아야 'ascorbyl glucoside'가 짧은 이름으로 잘리지 않는다
        names = "|".join(
            re.escape(t).replace(r"\ ", r"[\s\-]+") for t in sorted(terms, key=len, reverse=True)
        )
        self.names = re.compile(f"{NAME_NOT_AFTER}({names}){NAME_NOT_BEFORE}", re.I)
        self.first_words = {WORD_BREAK.split(t.lower().strip("+"))[0] for t in terms}

    def _may_contain(self, text: str) -> bool:
        """긴 정규식을 돌리기 전에 첫 단어로 거른다(전체 문장의 대부분이 여기서 끝난다)"""
        return not self.first_words.isdisjoint(WORD_BREAK.split(text.lower()))

    def _inci(self, name: str) -> str:
        return self.inci_of[SPACES.sub(" ", name.lower())]

    def names_in(self, text: str) -> list[tuple[str, tuple[int, int]]]:
        """[(INCI, 자리)]"""
        if not self._may_contain(text):
            return []
        return [(self._inci(m[1]), m.span()) for m in self.names.finditer(text)]

    def is_abbreviation(self, word: str) -> bool:
        return (
            sum(c.isupper() for c in word) >= MIN_ABBREVIATION_CAPITALS
            and word not in self.rules.not_abbreviation
            and not OTHER_ABBREVIATION.match(word)
        )


class PaperFinder:
    """논문 한 편에서만 쓰는 찾기. 약어 뜻이 논문마다 다르다. 문장마다 이름을 한 번만 찾는다"""

    def __init__(self, matcher: IngredientMatcher, texts: list[str]) -> None:
        self.matcher = matcher
        self._names = {text: matcher.names_in(text) for text in texts}
        self.abbreviations = self._abbreviations()
        self.pattern = None
        if self.abbreviations:
            by_length = sorted(self.abbreviations, key=len, reverse=True)
            words = "|".join(re.escape(w) for w in by_length)
            self.pattern = re.compile(
                rf"(?<![A-Za-z0-9α-ω\-])({words})(?![A-Za-z0-9α-ω])(?!-(?:[A-Z]|co-))"
            )

    def _abbreviations(self) -> dict[str, str]:
        """'이름 (약어)'로 정의된 약어. 한 약어가 성분 둘을 가리키면 쓰지 않는다"""
        meanings: dict[str, set[str]] = defaultdict(set)
        for text, names in self._names.items():
            for inci, (_, end) in names:
                short = ABBREVIATION_AFTER_NAME.match(text, end)
                if short and self.matcher.is_abbreviation(short[1]):
                    meanings[short[1]].add(inci)
        return {short: next(iter(incis)) for short, incis in meanings.items() if len(incis) == 1}

    def find(self, text: str) -> dict[str, Spans]:
        """{INCI: 나온 자리들}"""
        found: dict[str, Spans] = defaultdict(list)
        if self.pattern:
            for match in self.pattern.finditer(text):
                found[self.abbreviations[match[1]]].append(match.span())
        names = self._names.get(text)
        for inci, span in self.matcher.names_in(text) if names is None else names:
            found[inci].append(span)
        return dict(found)


def topic(title: str, abstract: str) -> str:
    for name, words in OFF_TOPICS.items():
        if words.search(title):
            return name
    text = f"{title} {abstract}"
    if OTHER_FIELD.search(title) and not SKIN_TITLE.search(title):
        return OUT_OF_TOPIC
    if not SKIN_WORD.search(text):
        return OUT_OF_TOPIC
    if len(ORAL.findall(abstract)) >= MIN_TOPIC_WORDS and not TOPICAL.search(text):
        return ORAL_PRODUCT
    if COSMETIC_TOPIC.search(title):
        return RELEVANT
    counts = {name: len(words.findall(abstract)) for name, words in OFF_TOPICS.items()}
    main = max(counts, key=counts.__getitem__)
    cosmetic = len(COSMETIC_TOPIC.findall(abstract))
    if counts[main] >= max(MIN_TOPIC_WORDS, cosmetic):
        return main
    if cosmetic >= MIN_TOPIC_WORDS:
        return RELEVANT
    return UNKNOWN if cosmetic else OUT_OF_TOPIC


def origin(sentence: Sentence, text: str, is_review: bool, about_ingredient: bool) -> str:
    """그 논문이 직접 얻은 결과인지, 다른 연구를 옮긴 말인지"""
    section = sentence.section
    if is_review:
        return REVIEW
    if section in ("서론", "초록(배경)"):
        return BACKGROUND
    if section in ("방법", "초록(방법)") or STUDY_AIM.search(text):
        return AIM
    if sentence.cited or CITED_WORDS.search(text):
        return BACKGROUND
    if section in ("결과", "결론", "초록(결과)", "초록(결론)"):
        return DIRECT
    if section == "초록" and CHANGE_VERB.search(text):
        return DIRECT if RESULT_WORDS.search(text) else UNKNOWN
    if section == "고찰":
        own_result = about_ingredient and PAST_RESULT.search(text) and not HEDGED.search(text)
        return DIRECT if OWN_STUDY.search(text) or own_result else UNKNOWN
    return "제목" if section == "제목" else UNKNOWN


def test_subject(text: str, paper_subjects: str) -> tuple[str, str]:
    """(시험 대상, 어디서 알았는지). 문장에 없으면 논문 전체의 대상을 쓰고 그렇게 적는다"""
    found = subjects(text, text, text)
    if found:
        return found, "문장"
    return (paper_subjects, "논문 전체") if paper_subjects else (UNKNOWN, "")


def subjects(human_text: str, animal_text: str, cell_text: str) -> str:
    checks = (("사람", HUMAN, human_text), ("동물", ANIMAL, animal_text))
    checks += (("세포·시험관", CELL, cell_text),)
    return "·".join(name for name, words, text in checks if words.search(text))


def harm_words(text: str) -> list[str]:
    """나쁜 결과를 말하는 단어. '자극을 줄였다'처럼 앞에서 부정한 말은 뺀다"""
    before, after = HARM_WINDOW
    return [
        m[0]
        for m in HARM.finditer(text)
        if not HARM_NEGATED_BEFORE.search(text[max(0, m.start() - before) : m.start()])
        and not HARM_MODEL_AFTER.match(text[m.end() : m.end() + after])
    ]


def direction(text: str) -> str:
    if NO_DIFFERENCE.search(text):
        return NO_CHANGE
    return BETTER if CHANGE_VERB.search(text) else UNKNOWN


def effects_in(text: str) -> list[str]:
    return [effect for effect, words in EFFECT_WORDS.items() if words.search(text)]


def percents(text: str) -> str:
    return " | ".join(dict.fromkeys(PERCENT.findall(text)))


@dataclass
class Paper:
    """문장을 판단할 때 필요한 논문 전체의 정보"""

    paper_id: str
    sentences: list[Sentence]
    finder: PaperFinder
    is_review: bool
    subjects: str
    in_title: set[str]
    in_abstract: set[str]  # 제목 포함

    @property
    def rules(self) -> IngredientRules:
        return self.finder.matcher.rules


def _is_compared(text: str, spans: Spans) -> bool:
    """이름이 나온 자리마다 모두 비교 대상으로 쓰였는가"""
    return all(
        COMPARED_WITH.search(text[max(0, start - NAME_BEFORE) : start])
        or COMPARED_AFTER.match(text[end : end + NAME_AFTER])
        or EQUIVALENT_AFTER.match(text[end:])
        for start, end in spans
    )


def _is_measured(text: str, spans: Spans) -> bool:
    before, after = MEASURED_WINDOW
    return all(
        MEASURED_BEFORE.search(text[max(0, start - before) : start])
        or MEASURED_AFTER.match(text[end : end + after])
        for start, end in spans
    )


def _may_be_reference(paper: Paper, inci: str, spans: Spans, change_at: int | None) -> bool:
    name, rules = inci.upper(), paper.rules
    if name not in rules.reference or inci in paper.in_title:
        return False
    is_subject = (
        inci in paper.in_abstract
        and name not in rules.reference_in_abstract
        and change_at is not None
        and spans[0][0] < change_at
    )
    return not is_subject


def cautions(paper: Paper, text: str, found: dict[str, Spans], inci: str, where: str) -> list[str]:
    """그 성분의 효능 근거로 쓰기 전에 확인할 점"""
    spans, change = found[inci], CHANGE_VERB.search(text)
    alone = len(found) == 1
    checks = (
        ("비교 대상", _is_compared(text, spans)),
        ("섞은 제품", PRODUCT_CONTAINING.search(text)),
        ("성분 여러 개", not alone),
        ("결과 표현 없음", not change),
        ("몸속 물질 측정", _is_measured(text, spans)),
        ("제목·초록에 없는 성분", inci not in paper.in_abstract),
        ("다른 물질과 함께", alone and WITH_OTHER.search(text)),
        ("일반 설명일 수 있음", where == DIRECT and not PAST_RESULT.search(text)),
        ("먹는 시험", ORAL.search(text) and not TOPICAL_WORD.search(text)),
        ("운반체·제형 재료", CARRIER.search(text)),
        (
            "비교 물질일 수 있음",
            _may_be_reference(paper, inci, spans, change.start() if change else None),
        ),
    )
    return [name for name, hit in checks if hit]


def relation(
    paper: Paper, text: str, found: dict[str, Spans], effects: list[str], where: str
) -> str:
    """두 성분을 함께 말한 문장의 종류. 확실하지 않으면 '함께 언급만'"""
    if not COMBINED_USE.search(text):
        return MENTIONED
    no_difference = NO_DIFFERENCE.search(text)
    if len(found) <= MAX_CLAIM_INGREDIENTS:
        better = BETTER_THAN_ALONE.search(text)
        if better and where == DIRECT and not no_difference and not HEDGED.search(text):
            return SYNERGY
        if better and SYNERGY_WORD.search(text):
            return SYNERGY_UNSURE
        if where != AIM and not no_difference and harm_words(text):
            return HARMFUL
    tested = effects and where == DIRECT and CHANGE_VERB.search(text) and PAST_RESULT.search(text)
    if len(found) <= MAX_TESTED_INGREDIENTS and tested and paper.in_abstract & found.keys():
        return TESTED_TOGETHER
    return MENTIONED


def _pairs(paper: Paper, incis: list[str]) -> list[tuple[str, str]]:
    return [p for p in combinations(incis, 2) if not paper.rules.is_same_material(*p)]


def _sentence_rows(paper: Paper) -> tuple[list[dict], list[dict]]:
    """문장 하나에 성분과 효능이 함께 있는 경우"""
    efficacy, combos, seen = [], [], set()
    for sentence in paper.sentences:
        if len(sentence.text) not in SENTENCE_LENGTHS or sentence.text in seen:
            continue
        text = plain(sentence.text)
        found = paper.finder.find(text)
        if not found:
            continue
        seen.add(sentence.text)
        effects = effects_in(text)
        where = origin(sentence, text, paper.is_review, bool(paper.in_title & found.keys()))
        subject, subject_from = test_subject(text, paper.subjects)
        base = {
            "paper_id": paper.paper_id,
            "section": sentence.section,
            "origin": where,
            "test": subject,
            "test_from": subject_from,
            "conc": percents(sentence.text),
            "sentence": sentence.text,
            "effects": "|".join(effects),
            "direction": direction(text),
        }
        if effects:
            efficacy += [
                {**base, "inci": i, "note": " · ".join(cautions(paper, text, found, i, where))}
                for i in found
            ]
        if len(found) > 1:
            kind = relation(paper, text, found, effects, where)
            result = WORSE if kind == HARMFUL else base["direction"]
            row = {**base, "relation": kind, "direction": result, "formula": ""}
            combos += [{**row, "inci_a": a, "inci_b": b} for a, b in _pairs(paper, list(found))]
    return efficacy, combos


def _formula(paper: Paper) -> tuple[str, list[str]] | None:
    """제목·초록에서 처음 나오는 배합 문장과 그 성분"""
    for sentence in paper.sentences:
        if sentence.section != "제목" and not sentence.section.startswith("초록"):
            continue
        text = plain(sentence.text)
        found = paper.finder.find(text)
        if not 2 <= len(found) <= MAX_TESTED_INGREDIENTS or NOT_A_FORMULA.search(text):
            continue
        if PRODUCT_CONTAINING.search(text) or FORMULA.search(text):
            return sentence.text, list(found)
    return None


def _is_formula_result(paper: Paper, sentence: Sentence, text: str) -> bool:
    return bool(
        len(sentence.text) in SENTENCE_LENGTHS
        and (CHANGE_VERB.search(text) or NO_DIFFERENCE.search(text))
        and PAST_RESULT.search(text)
        and not STUDY_AIM.search(text)
        and len(paper.finder.find(text)) <= 1
    )


def _formula_rows(paper: Paper) -> list[dict]:
    """배합은 앞 문장에, 결과는 뒤 문장에 나뉘어 적힌 경우(예: '이 세럼은 보습을 높였다')"""
    formula = None if paper.is_review else _formula(paper)
    if not formula:
        return []
    formula_text, incis = formula
    pairs, rows, count = _pairs(paper, incis), [], 0
    for sentence in paper.sentences:
        if count >= MAX_FORMULA_RESULTS:
            break
        if sentence.section not in FORMULA_RESULT_SECTIONS or sentence.text == formula_text:
            continue
        text = plain(sentence.text)
        effects = effects_in(text)
        if not effects or not _is_formula_result(paper, sentence, text):
            continue
        count += 1
        subject, subject_from = test_subject(text, paper.subjects)
        worse = harm_words(text) and not RELIEVED.search(text)
        row = {
            "paper_id": paper.paper_id,
            "section": sentence.section,
            "origin": DIRECT,
            "test": subject,
            "test_from": subject_from,
            "conc": percents(formula_text),
            "sentence": sentence.text,
            "effects": "|".join(effects),
            "direction": WORSE if worse else direction(text),
            "relation": HARMFUL if worse and not NO_DIFFERENCE.search(text) else TESTED_TOGETHER,
            "formula": formula_text,
        }
        rows += [{**row, "inci_a": a, "inci_b": b} for a, b in pairs]
    return rows


def is_review(paper: dict, title: str, xml: str) -> bool:
    return bool(
        "review" in (paper["pub_types"] or "").lower()
        or REVIEW_TITLE.search(title)
        or REVIEW_XML.search(xml[:XML_HEAD_LENGTH])
    )


def extract(paper: dict, xml: str, matcher: IngredientMatcher) -> dict:
    """논문 정보 한 줄과 효능·조합 후보 문장"""
    title, abstract = clean(paper["title"]), clean(paper["abstract"] or "")
    if not abstract and (found := FIRST_ABSTRACT.search(xml)):
        abstract = clean(found[0])
    sentences = article_sentences(paper["title"], paper["abstract"], xml)
    methods = " ".join(s.text for s in sentences if s.section == "방법") if xml else ""
    finder = PaperFinder(matcher, [plain(s.text) for s in sentences])
    review = is_review(paper, title, xml)
    context = Paper(
        paper_id=paper["paper_id"],
        sentences=sentences,
        finder=finder,
        is_review=review,
        subjects=subjects(abstract, abstract, f"{abstract} {methods[:METHOD_TEXT_LENGTH]}"),
        in_title=set(finder.find(plain(title))),
        in_abstract=set(finder.find(plain(f"{title} . {abstract}"))),
    )
    efficacy, combos = _sentence_rows(context)
    return {
        "paper_id": paper["paper_id"],
        "has_body": bool(xml),
        "body_license": article_license(xml) if xml else "",
        "topic": topic(title, abstract),
        "is_review": review,
        "efficacy": efficacy,
        "combos": combos + _formula_rows(context),
    }


def relation_counts(results: list[dict]) -> Counter:
    return Counter(row["relation"] for result in results for row in result["combos"])
