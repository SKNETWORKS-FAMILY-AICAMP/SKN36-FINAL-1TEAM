"""직접 입력한 질문에서 효능과 성분 이름을 찾는다. 모델을 부르지 않는다."""

import logging
import os
import re
from dataclasses import dataclass
from typing import Any

import psycopg

from backend.app.core import database

logger = logging.getLogger(__name__)

# 효능 9가지(근거 카드의 효능 분류와 같은 이름)와 질문에서 그 효능으로 보는 말.
EFFECT_WORDS: dict[str, tuple[str, ...]] = {
    "보습": ("보습", "수분", "건조", "촉촉"),
    "장벽": ("장벽",),
    "진정": ("진정", "붉은기", "홍조"),
    "미백": ("미백", "잡티", "기미", "색소", "피부톤", "피부 톤"),
    "주름": ("주름", "탄력"),
    "피지": ("피지", "유분", "번들"),
    "각질": ("각질",),
    "항산화": ("항산화",),
    "자외선": ("자외선", "선크림", "선케어"),
}
# 성분표에 같은 글자의 이름이 있어도 성분 이름으로 보지 않는 말.
_NOT_NAMES = frozenset(
    word.replace(" ", "") for words in EFFECT_WORDS.values() for word in words
) | {"성분", "효과", "효능", "추천", "피부", "제품", "크림", "세럼", "토너", "화장품"}

# 흔히 쓰지만 성분표의 이름이 아닌 말. 어느 성분인지 되물을 후보(성분표의 대표 이름)를 적는다.
_CERAMIDES = tuple(
    f"세라마이드{kind}"
    for kind in ("엔피", "엔에스", "에이피", "이오피", "이오에스", "엔지", "에이에스", "에이지")
    + ("오피", "이엔피")
)
COMMON_NAMES: dict[str, tuple[str, ...]] = {
    "하이알루론산": ("하이알루로닉애씨드",),
    "세라마이드": _CERAMIDES,
    "비타민c": ("아스코빅애씨드", "3-O-에틸아스코빅애씨드", "아스코빌글루코사이드"),
}
_COMMON_SQL = "SELECT ingredient_id, name_ko FROM ingredient WHERE name_ko = ANY(%(names)s)"

# 질문 안에 글자가 그대로 들어 있는 이름. %(text)s는 공백을 빼고 소문자로 바꾼 질문이다.
_SQL = r"""
WITH names AS (
    SELECT ingredient_id, lower(regexp_replace(name_ko, '\s', '', 'g')) AS key FROM ingredient
    UNION
    SELECT ingredient_id, lower(regexp_replace(name_en, '\s', '', 'g')) FROM ingredient
    UNION
    SELECT ingredient_id, alias_key FROM ingredient_alias
    UNION
    -- 한·영이 섞인 다른 이름은 별칭 표가 아니라 synonym_text에 한 줄씩 있다.
    SELECT ingredient_id, lower(regexp_replace(synonym, '\s', '', 'g'))
    FROM ingredient, unnest(string_to_array(synonym_text, E'\n')) AS synonym
)
SELECT n.key, i.ingredient_id, i.name_ko
FROM names n JOIN ingredient i USING (ingredient_id)
WHERE char_length(n.key) >= 2 AND strpos(%(text)s, n.key) > 0
ORDER BY i.ingredient_id
"""


@dataclass(frozen=True)
class Mention:
    """질문에 적힌 이름 하나. 성분이 여럿이면 어느 것인지 알 수 없다."""

    text: str
    matches: tuple[tuple[str, str], ...]  # (성분 번호, 대표 이름)


def find_effects(message: str) -> tuple[str, ...]:
    return tuple(
        effect for effect, words in EFFECT_WORDS.items() if any(word in message for word in words)
    )


def _spans(message: str, key: str) -> list[tuple[int, int]]:
    """원문에서 key가 있는 자리. 띄어쓰기는 무시하고, 영문은 낱말 중간이면 뺀다."""
    pattern = r"\s*".join(map(re.escape, key))
    if key[0].isascii() and key[0].isalnum():
        pattern = r"(?<![a-z0-9])" + pattern
    if key[-1].isascii() and key[-1].isalnum():
        pattern += r"(?![a-z0-9])"
    return [found.span() for found in re.finditer(pattern, message)]


def find_mentions(conn: psycopg.Connection[Any], message: str) -> list[Mention]:
    """질문에 나온 순서로 돌려준다. 긴 이름 안에 든 짧은 이름은 뺀다."""
    lowered = message.lower()
    rows = conn.execute(_SQL, {"text": re.sub(r"\s", "", lowered)}).fetchall()
    spans: dict[tuple[int, int], dict[str, str]] = {}
    for row in rows:
        if row["key"] in _NOT_NAMES:
            continue
        for span in _spans(lowered, row["key"]):
            spans.setdefault(span, {})[row["ingredient_id"]] = row["name_ko"]
    for word, names in COMMON_NAMES.items():
        # 성분표에 같은 글자의 이름이 있으면 그것을 쓴다.
        if new := [span for span in _spans(lowered, word) if span not in spans]:
            found = conn.execute(_COMMON_SQL, {"names": list(names)}).fetchall()
            if found:
                matches = {row["ingredient_id"]: row["name_ko"] for row in found}
                spans.update(dict.fromkeys(new, matches))

    taken: list[tuple[int, int]] = []
    for start, end in sorted(spans, key=lambda span: (span[0] - span[1], span[0])):
        if all(end <= left or start >= right for left, right in taken):
            taken.append((start, end))
    mentions: dict[tuple[tuple[str, str], ...], Mention] = {}
    for start, end in sorted(taken):
        matches = tuple(sorted(spans[(start, end)].items()))
        mentions.setdefault(matches, Mention(message[start:end], matches))
    return list(mentions.values())


def lookup_mentions(message: str) -> list[Mention] | None:
    """참조 DB에서 찾는다. DB가 없거나 읽지 못하면 None이다(성분이 없는 것과 다르다)."""
    if not os.environ.get(database.URL_NAME):
        return None
    try:
        with database.reference_db() as conn:
            return find_mentions(conn, message)
    except psycopg.Error as exc:
        logger.error("성분 이름을 찾지 못했습니다: %s", type(exc).__name__)
        return None
