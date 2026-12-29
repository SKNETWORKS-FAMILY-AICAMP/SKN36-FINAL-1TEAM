"""Offline language candidates. The source has no language field; these are never ground truth."""

import re
from collections import Counter

VIETNAMESE = re.compile(r"[ăđơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ]", re.I)
WORDS = {
    "en": "the and is it this my for with very so was but not have you good love",
    "es": "el los las muy es la que mi por una con para pero buena bueno y me",
    "fr": "le les est très je une et pour mon avec pas mais bien produit des ma",
    "de": "ich und ist die der das sehr mit nicht ein eine auf für gut es aber",
    "it": "il è che molto per una con non mi di ma ho prodotto e della ottimo",
    "id_or_ms": "dan yang ini banget sangat saya untuk tidak bagus sudah di nya dengan ga kulit",
    "tl": "ang ng mga ko po sya siya lang naman sa na yung ako maganda",
}
LEXICON = {code: set(words.split()) for code, words in WORDS.items()}


def language_hint(content):
    """Return (candidate or None, basis). Ambiguous or very short Latin text stays None."""
    if not content:
        return None, "empty_text"
    for code, pattern in [("th", r"[ก-๛]"), ("ja", r"[ぁ-ヿ]"), ("ko", r"[가-힣]")]:
        if re.search(pattern, content):
            return code, "script"
    if re.search(r"[一-鿿]", content):
        return None, "han_only_zh_or_ja"
    if VIETNAMESE.search(content):
        return "vi", "vietnamese_diacritics"
    tokens = re.findall(r"[^\W\d_]+", content.casefold())
    if not tokens:
        return None, "no_letters"
    scores = Counter({code: sum(t in words for t in tokens) for code, words in LEXICON.items()})
    (best, top), (_, second) = scores.most_common(2)
    if top >= 2 and top > second:
        return best, "function_words"
    return None, "latin_undetermined"
