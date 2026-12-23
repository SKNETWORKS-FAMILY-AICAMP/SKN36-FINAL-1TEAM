"""12_evidence가 쓰는 순수 함수 — 효능 문장이 정말 그 성분을 말하는지 보고, 아니면 버리지 않고 바로잡거나 표시함 (2026-12-23 사용자 결정)

수집 단계는 이름의 일부만 맞아도 문장을 뽑아 다른 물질의 문장이 섞여 있다.
이름 검사 규칙은 백엔드(evidence_filters.py)의 것을 그대로 불러 쓴다. 두 곳에 따로 적으면 서로 달라지기 때문.
  - 문장에 적힌 물질이 성분 표에 있으면 그 성분의 근거로 옮긴다(TARGETS)
  - 옮길 곳이 없으면 relation에 '이름 확인 필요', 본문이 아니면 '본문 아님', 제목이면 '논문 제목'을 적고 남긴다
옮긴 문장도 자동 추출이며 사람이 검수하지 않았다.
"""

import importlib.util
import re
import sys
from pathlib import Path

_PATH = Path(__file__).resolve().parents[3] / "backend/app/domains/ingredients/evidence_filters.py"
_spec = importlib.util.spec_from_file_location("evidence_filters", _PATH)
filters = importlib.util.module_from_spec(_spec)
sys.modules["evidence_filters"] = filters  # dataclass가 모듈을 이름으로 찾음
_spec.loader.exec_module(filters)

UNSURE, NOT_BODY, TITLE = "이름 확인 필요", "본문 아님", "논문 제목"
LABELS = (UNSURE, NOT_BODY, TITLE)
# 논문 사이트의 설정 글자, 문헌을 어떻게 찾았는지 적은 문장(효능을 말하지 않음)
PAGE = re.compile(r"\bstatus released\b|\bis-in-collection-domain\b", re.I)
# 문장을 읽어 보니 이름은 나와도 효능의 주인을 정할 수 없는 것(2026-12-23 PR #66 재검토):
#   몸속에서 잰 NAD+/NADH 비율, 나이아신아마이드와 세라마이드를 붙인 새 물질
UNCLEAR = re.compile(r"\bNAD\W*/\W*NADH\b|\bniacinamide\W+conjugate|\bNAM\W?Cer\b|\bceramide\W+conjugat|\bcoupling of niacinamide to ceramide", re.I)
# 다른 물질의 이름이 나오지만 읽어 보니 원래 성분 이야기인 문장
KEEP = {
    "NIACINAMIDE": re.compile(r"^As a precursor to nicotinamide adenine dinucleotide", re.I),
    "BETAINE": re.compile(r"key precursor for zwitterionic surfactants like cocamidopropyl", re.I),
}
SEARCH = re.compile(
    r"\b(?:PubMed|MeSH|Medical Subject Headings)\b.*\b(?:search\w*|terms)\b"
    r"|\bsearch (?:strategy|terms?)\b.*\bterms\b",
    re.I,
)


def _rx(pattern):
    return re.compile(pattern, re.IGNORECASE)


# 문장에 있는 이름 → 성분 표의 INCI. 문장을 읽고 실제로 나온 물질만 둠
# 넣지 않는 것: ATP(몸속에서 잰 양), PLGA(약을 담는 재료라 효능은 안에 든 성분의 것) → '이름 확인 필요'로 남김
TARGETS = {
    "GLABRIDIN": _rx(r"\bglabridin"),
    "GLYCYRRHIZA GLABRA (LICORICE) ROOT EXTRACT": _rx(
        r"\bl(?:ic|iqu)orice\W+(?:root\W+)?extract|\bglycyrrhiza\W+glabra\W+(?:L\W+)?(?:root\W+)?extract"
    ),
    "GLYCYRRHIZIC ACID": _rx(r"\bglycyrrhizi(?:c\W+acid|n)\b"),
    "ALPHA-ARBUTIN": _rx(r"(?:α|\balpha)\W*arbutin"),
    "ARBUTIN": _rx(r"\barbutin"),
    "LACTOBIONIC ACID": _rx(r"\blactobionic"),
    "ZINC PCA": _rx(r"\bzinc\W?PCA\b|\bzinc\W+pyrrolidone"),
    "ZINC GLUCONATE": _rx(r"\bzinc\W+gluconate"),
    "ARTEMISIA ANNUA EXTRACT": _rx(r"\b(?:artemisia|A\.)\W+annua"),
    "ARTEMISIA ARGYI LEAF EXTRACT": _rx(r"\b(?:artemisia|A\.)\W+argyi"),
    "ARTEMISIA PRINCEPS EXTRACT": _rx(r"\b(?:artemisia|A\.)\W+princeps"),
    "ACETYL HEXAPEPTIDE-8": _rx(r"\bacetyl\W+hexapeptide\W?[83]\b|\bargireline"),
    "ACETYL HEXAPEPTIDE-1": _rx(r"\bacetyl\W+hexapeptide\W?1\b"),
    "PALMITOYL PENTAPEPTIDE-4": _rx(r"\bpalmitoyl\W+pentapeptide\W?4"),
    "COPPER TRIPEPTIDE-1": _rx(r"\bcopper\W+tripeptide|\bGHK\W?Cu\b"),
    "POLYLACTIC ACID": _rx(r"\bpoly\W*(?:[dl]\W*){0,2}lactic\W+acid(?!\W*co\b)|\bPLLA\b"),
    "RETINYL PROPIONATE": _rx(r"\bretin(?:ol|yl)\W+propionate"),
    "NICOTINAMIDE MONONUCLEOTIDE": _rx(r"\bnicotinamide\W+mononucleotide|\bNMN\b"),
    "NICOTINAMIDE ADENINE DINUCLEOTIDE": _rx(r"\bnicotinamide\W+adenine\W+dinucleotide(?!\W*phos)"),
    "HYDROXYETHYL UREA": _rx(r"\bhydroxyethyl\W+urea"),
    "3-O-ETHYL ASCORBIC ACID": _rx(r"\b3\W+O\W+ethyl\W+(?:l\W+)?ascorbic"),
    "TETRAHEXYLDECYL ASCORBATE": _rx(r"\btetrahexyldecyl\W+ascorbate"),
    "KOJIC DIPALMITATE": _rx(r"\bkojic\W+(?:acid\W+)?dipalmitate"),
}
# 백엔드 규칙에 없지만 되살린 문장을 읽다가 같은 문제를 찾은 성분:
#   (이름, 옮길 곳). 옮길 곳의 이름을 지우면 그 성분의 이름이 남지 않을 때만 옮김
ALSO = {
    "NIACINAMIDE": (
        _rx(r"\bniacinamide|\bnicotinamide|\bvitamin\W?B\W?3|\bNAM\b|\bNIA\b"),
        ("NICOTINAMIDE MONONUCLEOTIDE", "NICOTINAMIDE ADENINE DINUCLEOTIDE"),
    ),
    "UREA": (_rx(r"\burea\b"), ("HYDROXYETHYL UREA",)),
    "ASCORBIC ACID": (
        _rx(r"ascorb|\bvitamin\W?C\b|\bAA\b|\bVC\b"),
        ("3-O-ETHYL ASCORBIC ACID", "TETRAHEXYLDECYL ASCORBATE"),
    ),
    "KOJIC ACID": (_rx(r"\bkojic"), ("KOJIC DIPALMITATE",)),
}


def trim_page(sentence):
    """문장 뒤에 붙은 논문 사이트의 설정 글자를 떼어 냄(앞의 문장은 그대로)"""
    found = PAGE.search(sentence)
    return sentence[: found.start()].strip() if found else sentence


def _named(sentence, inci, among=TARGETS):
    found, text = [], sentence
    for name, rx in TARGETS.items():
        if name in among and name != inci and rx.search(text):
            found.append(name)
            text = rx.sub(" ", text)  # '알파-알부틴'을 '알부틴'으로 한 번 더 세지 않게
    return found, text


def resolve(inci, sentence, title=""):
    """(근거로 넣을 INCI들, relation 표시). 그 성분의 문장이면 ([inci], '')"""
    if filters.NOT_PROSE.search(sentence) or PAGE.search(sentence) or SEARCH.search(sentence):
        return [inci], NOT_BODY
    if title and re.sub(r"\W", "", sentence.lower()) == re.sub(r"\W", "", title.lower()):
        mark = TITLE
    else:
        mark = ""
    if inci in KEEP and KEEP[inci].search(sentence):
        return [inci], mark
    if UNCLEAR.search(sentence):
        return [inci], UNSURE
    if inci in ALSO:
        name, among = ALSO[inci]
        found, rest = _named(sentence, inci, among)
        if found and not name.search(rest):
            return found, mark
    if filters.is_usable(inci, sentence):
        return [inci], mark
    if filters.METHOD_ONLY.search(sentence):
        return [inci], NOT_BODY
    found, _ = _named(sentence, inci)
    return (found, mark) if found else ([inci], UNSURE)
