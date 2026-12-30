"""성분명 인덱스와 모호하지 않은 이름 연결. 제품·규제가 함께 사용한다."""

import collections

from .files import read_csv
from .normalization import norm
from .paths import latest_delivery


def names_index():
    """성분명 → 성분 ID. 동의어 묶음 문자열(mixed)은 쓰지 않는다."""
    delivery = latest_delivery()
    main_names, aliases = collections.defaultdict(set), collections.defaultdict(set)
    for row in read_csv(delivery / "ingredient.csv"):
        if row["name_en"]:
            main_names[norm(row["name_en"])].add(row["ingredient_id"])
    for row in read_csv(delivery / "ingredient_alias.csv"):
        if row["lang"] == "en":
            aliases[norm(row["alias"])].add(row["ingredient_id"])
    return main_names, aliases


def find(names, main_names, aliases):
    """이름이 정확히 같고 후보가 하나일 때만 ID를 준다."""
    for method, table in (("name", main_names), ("alias", aliases)):
        found = set()
        for name in names:
            found |= table.get(norm(name), set())
        if len(found) == 1:
            return found.pop(), method
        if found:
            return "", "ambiguous"
    return "", "unmatched"
