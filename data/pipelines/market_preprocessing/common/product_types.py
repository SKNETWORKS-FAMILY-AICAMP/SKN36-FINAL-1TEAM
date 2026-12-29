"""The one product-type rule, shared by products, prices and reviews.

The platform's own L3 category is the anchor and the listing title must agree. Titles come in
many languages, so an English-only rule would silently drop most non-English listings.
The result is a candidate until a person has checked it.
"""

import re
import unicodedata

CATEGORY_TYPES = {
    "serums & essences": "serum",
    "toners": "toner",
    "moisturizers & mists": "cream",
}
CLEANSER_CATEGORIES = {"facial cleansers", "makeup remover"}
ACCEPTED = "title_and_category_agree"
OUT_OF_SCOPE = {"out_of_scope_cleanser", "category_not_in_service_types"}

# Latin terms match at the end of a word so that German compounds (Augenserum) are found.
TITLE_TERMS = {
    "serum": r"(?:serums?|sérums?|sueros?|siero|sieri|ampoules?|ampullen?|ampollas?|ampul)\b|"
    r"美容液|セラム|アンプル|เซรั่ม|เซรัม|แอมพูล|huyết thanh|세럼|앰플",
    "toner": r"(?:toners?|tónicos?|tonicos?|tonique|gesichtswasser|penyegar)\b|化粧水|トナー|"
    r"โทนเนอร์|nước hoa hồng|nước cân bằng|토너",
    "cream": r"(?:creams?|cremes?|crèmes?|cremas?|krim)\b|\bkem\b|クリーム|ครีม|크림",
}
# "Essence" also describes toners, so it only counts when no stronger type word is present.
ESSENCE = r"(?:essences?|esencias?|essenza|essenz)\b|エッセンス|เอสเซนส์|tinh chất|에센스"
CLEANSER = (
    r"cleans(?:er|ing)|(?:face|facial)\s?wash|facewash|limpiador|limpiadora|detergente|"
    r"nettoyant|reinigung|reiniger|洗顔|クレンジング|sữa rửa mặt|tẩy trang|ล้างหน้า|คลีน|"
    r"pembersih|sabun|struccante|démaquillant|클렌|세안"
)
MULTI_ITEM = (
    r"\b(?:sets?|kits?|bundles?|combo|paket|samples?|minis?|gifts?)\b|(?<!リ)セット|เซ็ต|เซต|"
    r"세트|샘플|quà tặng|\bbộ\b"
)
OTHER_FORM = (
    r"\b(?:masks?|mascarillas?|maske|masques?|mists?|sunscreen|sunblock|parfum|perfume|pads?)\b|"
    r"パック|マスク|มาส์ก|กันแดด|日焼け止め|mặt nạ|chống nắng|마스크|미스트"
)
# A person checked a sample: a body toner and a varicose-vein cream were marked wrong, a
# face-and-body serum right. So a body word holds the listing unless the title also names the face.
BODY_AREA = (
    r"\b(?:body|corporal|cuerpo|körper|corps|corpo|badan|tubuh|scalp|underarms?|armpits?|ketiak|"
    r"axilas?|achseln?|kili|varices|varicose)\b|toàn thân|ผิวกาย|รักแร้|ボディ|바디"
)
FACE = r"face|facial|visage|viso|gesicht|rostro|wajah|\bmặt\b|หน้า|顔|얼굴"


def _has(pattern, title):
    return re.search(pattern, title, re.I) is not None


def product_type(title, category):
    """Return (type or None, basis). Only basis ACCEPTED is ready for analysis."""
    name = unicodedata.normalize("NFKC", title or "").casefold()
    kind = (category or "").replace("\\t", "").strip().casefold()
    words = {code for code, pattern in TITLE_TERMS.items() if _has(pattern, name)}
    if not words and _has(ESSENCE, name):
        words = {"serum"}
    if kind in CLEANSER_CATEGORIES:
        if words and not _has(CLEANSER, name):
            return None, "category_title_conflict"
        return None, "out_of_scope_cleanser"
    base = CATEGORY_TYPES.get(kind)
    if base is None:
        return None, "category_not_in_service_types"
    if _has(CLEANSER, name):
        return None, "category_title_conflict"
    if _has(MULTI_ITEM, name):
        return None, "multi_item_listing"
    if _has(OTHER_FORM, name):
        return None, "other_product_form"
    if _has(BODY_AREA, name) and not _has(FACE, name):
        return None, "body_product"
    if words == {base}:
        return base, ACCEPTED
    if base in words:
        return None, "multiple_type_words"
    if words:
        return None, "category_title_conflict"
    if base == "cream":
        return None, "moisturizer_subtype_unresolved"
    return base, "category_only"
