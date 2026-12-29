"""대상 14개국과 제품 유형. 값은 config/ 에 있다."""

import json

from .paths import CONFIG


def _load(name):
    return json.loads((CONFIG / name).read_text(encoding="utf-8"))


# Open Beauty Facts 국가 태그 → 국가 코드
COUNTRIES = _load("countries.json")
# 제품 유형 → 분류 태그에서 찾는 글자(정규식)
TYPES = _load("product_types.json")
