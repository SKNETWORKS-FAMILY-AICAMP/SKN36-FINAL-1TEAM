"""성분의 논문 정리 카드를 읽는다."""

from collections.abc import Collection
from typing import Any


def load_cards(ingredient_ids: Collection[str]) -> list[dict[str, Any]]:
    """paper_card 칸 이름 그대로인 목록. 표가 아직 없어 빈 목록이다.

    표를 읽을 때 철회 논문의 카드는 빼야 한다.
    """
    return []
