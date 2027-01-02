"""② 성분 추천. 후보는 코드가 논문 카드에서 고른다. 모델을 부르지 않는다.

순위는 근거 논문 수이며 효능이 더 강하다는 뜻이 아니다.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

MAX_CANDIDATES = 3
# 후보가 되려면 이런 결과의 카드가 하나는 있어야 한다.
POSITIVE = frozenset({"좋아짐", "일부 좋아짐"})
SOURCES_PER_CANDIDATE = 2


@dataclass(frozen=True)
class Candidate:
    ingredient_id: str
    name: str
    papers: int  # 좋아졌다고 한 논문 수
    human_papers: int  # 그중 사람 대상
    other_papers: int  # 차이 없음·엇갈림·나빠짐을 말한 논문 수
    cards: tuple[dict[str, Any], ...]  # 출처로 보여 줄 카드

    @property
    def reason(self) -> str:
        text = f"좋아졌다는 논문 {self.papers}편(사람 대상 {self.human_papers}편)"
        if self.other_papers:
            text += f", 결과가 다른 논문 {self.other_papers}편"
        return text


def pick_additions(
    cards: Sequence[dict[str, Any]], excluded: Collection[str], limit: int = MAX_CANDIDATES
) -> list[Candidate]:
    """목표 효능 카드에서 실험대·탈락 성분을 뺀 후보."""
    by_ingredient: dict[str, list[dict[str, Any]]] = {}
    for card in cards:
        if card["ingredient_id"] and card["ingredient_id"] not in excluded:
            by_ingredient.setdefault(card["ingredient_id"], []).append(card)

    found = []
    for ingredient_id, mine in by_ingredient.items():
        good = [card for card in mine if card["direction"] in POSITIVE]
        if not good:
            continue
        human = [card for card in good if card["subject"].startswith("사람")]
        papers = {card["paper_id"] for card in good}
        shown = {card["paper_id"]: card for card in (*good, *human)}
        ordered = sorted(shown.values(), key=lambda c: (c not in human, c["paper_id"]))
        found.append(
            Candidate(
                ingredient_id=ingredient_id,
                name=good[0]["ingredient_name"],
                papers=len(papers),
                human_papers=len({card["paper_id"] for card in human}),
                other_papers=len(
                    {c["paper_id"] for c in mine if c["direction"] not in POSITIVE} - papers
                ),
                cards=tuple(ordered[:SOURCES_PER_CANDIDATE]),
            )
        )
    found.sort(key=lambda c: (-c.papers, -c.human_papers, c.name, c.ingredient_id))
    return found[:limit]
