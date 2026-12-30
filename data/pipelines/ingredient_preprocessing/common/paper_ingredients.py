"""논문 검색어 표기와 성분명·영문 동의어를 대조한다."""

import collections
import re

from .files import read_csv
from .paths import latest_delivery


def slug(name):
    return re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-")[:60].upper()


def index():
    main, aliases = collections.defaultdict(set), collections.defaultdict(set)
    folder = latest_delivery()
    for row in read_csv(folder / "ingredient.csv"):
        if row["name_en"]:
            main[slug(row["name_en"])].add(row["ingredient_id"])
    for row in read_csv(folder / "ingredient_alias.csv"):
        if row["lang"] == "en" and row["alias"]:
            aliases[slug(row["alias"])].add(row["ingredient_id"])
    return main, aliases


def resolve(name, main, aliases):
    """본명이 여러 원료에 있으면 동의어로 우회하지 않는다."""
    found = main.get(slug(name)) or aliases.get(slug(name), set())
    return next(iter(found)) if len(found) == 1 else ""
