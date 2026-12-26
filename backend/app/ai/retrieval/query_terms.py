"""번역기 없이 쓰는 임시 영어 검색어: 질문 속 영문·숫자 + 성분 영문 이름 + 효능 낱말

영어 번역보다 많이 부정확하다. LLM 번역을 붙이면 번역을 쓰고, 번역이 실패했을 때만 이것을 쓴다.
"""

import csv
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path

TERMS_FILE = Path(__file__).with_name("query_terms.csv")


@lru_cache(maxsize=1)
def read_terms() -> dict[str, str]:
    with TERMS_FILE.open(encoding="utf-8-sig", newline="") as file:
        return {row["korean"]: row["english"] for row in csv.DictReader(file)}


def keyword_query(korean: str, ingredient_names: Sequence[str] = ()) -> str:
    ascii_words = "".join(c if c.isascii() else " " for c in korean).split()
    matched = [english for word, english in read_terms().items() if word in korean]
    return " ".join([*ascii_words, *ingredient_names, *matched])
