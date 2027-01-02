"""질문에 맞는 정리 카드만 골라 sLLM에 넘길 근거로 바꾼다.

- 성분을 알면 그 성분의 카드 전체에서, 모르면 검색된 논문의 카드에서 고른다.
- 맞는 카드가 하나도 없으면 빈 근거를 돌려준다.
- 성분과 효능이 질문과 맞아야 한다. 검색된 논문이면 다른 문단에서 나온 카드도 쓴다.
- 철회된 논문의 카드는 가려내지 않는다. 부르는 쪽에서 빼고 넘긴다.
- 사람, 동물, 세포 시험 순서로 고른다.
- 질문의 성분이 2개 이상이면 성분마다 1개만 고른다. 카드가 없는 성분의 자리는 비워 둔다.
- 성분이 하나면 두 번째 카드는 같은 종류의 시험 안에서 다른 논문, 첫 카드와 다른 결과 차례로 고른다.
  효능을 2개 이상 물었으면 첫 카드에 없는 효능의 카드를 먼저 고른다.
- 고른 카드의 결과 항목이 합쳐 8개를 넘으면 sLLM의 답이 잘린다. 카드를 바꾸거나 빼지 않고
  make_requests가 카드마다 요청을 나눈다.
- 성분 번호가 없는 카드는 질문의 성분과 맞출 수 없어 쓰지 않는다.
- 질문에 성분 이름이 없으면 효능만 본다. 성분도 효능도 모르면 맞는지 확인할 수 없어 넘기지 않는다.
- 질문의 효능은 question_effects.py가 찾고, 성분은 sLLM의 질문 이해가 찾는다.
"""

import re
from collections.abc import Collection, Mapping, Sequence
from typing import Any

# sLLM은 카드를 최대 2개까지 읽는다.
MAX_CARDS = 2
# 한 번에 보낸 카드의 결과 항목이 이보다 많으면 sLLM의 답이 잘린다.
MAX_ITEMS = 8
SUBJECTS = ("사람", "동물", "세포")
DIRECTIONS = ("좋아짐", "차이 없음", "나빠짐")
LABELS = (
    ("subject", "시험 대상"),
    ("dose", "농도 · 제형"),
    ("duration", "기간"),
    ("result", "결과"),
    ("direction", "결과 방향"),
    ("effects", "효능 분류"),
)


def count_items(card: Mapping[str, Any]) -> int:
    """카드 결과 글의 항목 수. "A와 B는 차이 없음"은 2개, "항목 3개는"처럼 묶은 말은 1개로 센다."""
    parts = re.split(r", (?![^()]*\))", card["result"])
    return len(parts) + sum(len(re.findall(r"\S[와과] (?=.*[은는] )", part)) for part in parts)


def fits(cards: Sequence[Mapping[str, Any]]) -> bool:
    """한 번에 보내도 답이 잘리지 않는가. 카드 1개는 나눌 수 없어 그대로 보낸다."""
    return len(cards) < 2 or sum(map(count_items, cards)) <= MAX_ITEMS


def pick_cards(
    papers: Sequence[Mapping[str, Any]],
    cards: Sequence[Mapping[str, Any]],
    ingredient_ids: Collection[str] = (),
    effects: Collection[str] = (),
    limit: int = MAX_CARDS,
) -> list[Mapping[str, Any]]:
    """질문에 맞는 카드를 고른다. 같은 종류의 시험이면 검색 순서, 검색된 조각 순서로 앞선다."""
    if limit < 1:
        raise ValueError("limit은 1 이상이어야 합니다")
    if isinstance(effects, str):
        # 글자로 받으면 한 글자씩 비교해, 카드가 있어도 없다고 나온다.
        raise ValueError('효능은 목록으로 넣어야 합니다. 예: ["보습"]')
    if not ingredient_ids and not effects:
        return []
    found = {paper["paper_id"]: (order, paper["chunk_no"]) for order, paper in enumerate(papers)}
    matched = [
        card
        for card in cards
        if card["ingredient_id"]
        and (
            card["ingredient_id"] in ingredient_ids if ingredient_ids else card["paper_id"] in found
        )
        and (not effects or set(card["effects"]) & set(effects))
    ]

    def kind(card: Mapping[str, Any]) -> int:
        return next((i for i, s in enumerate(SUBJECTS) if card["subject"].startswith(s)), 9)

    def rank(card: Mapping[str, Any]) -> tuple[int, int, bool, str, int]:
        order, chunk_no = found.get(card["paper_id"], (len(papers), None))
        paper, _, number = card["card_no"].rpartition("-")
        return kind(card), order, card["chunk_no"] != chunk_no, paper, int(number)

    ranked = sorted(matched, key=rank)
    if len(set(ingredient_ids)) > 1:
        best: dict[str, Mapping[str, Any]] = {}
        for card in ranked:
            best.setdefault(card["ingredient_id"], card)
        return list(best.values())[:limit]
    if not ranked:
        return []
    first, *rest = ranked
    if rest:
        # 물어본 효능 중 첫 카드에 없는 것을 먼저 채운다.
        # 그다음 사람 시험, 다른 논문, 첫 카드와 다른 결과 차례로 고른다.
        # 나빠진 결과도 효과 없던 쪽으로 본다.
        missing = set(effects) - set(first["effects"])
        second = min(
            rest,
            key=lambda card: (
                not missing & set(card["effects"]),
                kind(card),
                card["paper_id"] == first["paper_id"],
                (card["direction"] == "좋아짐") == (first["direction"] == "좋아짐"),
            ),
        )
        rest.remove(second)
        rest.insert(0, second)
    return [first, *rest][:limit]


def card_text(card: Mapping[str, Any]) -> str:
    """sLLM이 배운 카드 글 모양으로 쓴다.

    결과(result)는 이미 모델에 맞춰 줄인 글이다. 여러 결과가 섞였으면 결과 방향을 뺀다.
    """
    values = {**card, "effects": ", ".join(card["effects"])}
    parts = " / ".join(
        f"{label}: {values[key]}"
        for key, label in LABELS
        if key != "direction" or card["direction"] in DIRECTIONS
    )
    return f"{card['ingredient_name']} 관련 논문 정리: {parts}"


def to_facts(
    cards: Sequence[Mapping[str, Any]], start: int = 1
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, dict[str, Any]]]:
    """(sLLM에 보낼 근거, 서버가 가질 출처표)를 만든다. F 번호는 start부터 붙인다."""
    items, sources = [], {}
    for number, card in enumerate(cards, start=start):
        fact_id = f"F{number}"
        items.append(
            {
                "fact_id": fact_id,
                "kind": "literature",
                "value": card_text(card),
                "source_ids": [card["paper_id"]],
            }
        )
        sources[fact_id] = {
            key: card[key] for key in ("paper_id", "chunk_no", "ingredient_id", "card_no")
        }
    return {"items": items}, sources


def to_request(
    question: str,
    cards: Sequence[Mapping[str, Any]],
    ingredients: Sequence[Mapping[str, str]],
    market_country: str,
    product_type: str,
    recent_ingredients: Sequence[Mapping[str, str]] = (),
    start: int = 1,
) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    """(sLLM에 그대로 보낼 요청, 서버가 가질 출처표)를 만든다.

    요청은 고치거나 다시 조립하지 않고 넘긴다. 모델이 배운 글과 띄어쓰기까지 같아야 한다.
    성분은 {"ingredient_id", "name"}으로 받는다. 카드가 없으면 근거를 빈 목록으로 넘긴다.
    sLLM 호출 함수는 빈 목록을 받으면 모델을 부르지 않고 정해진 안내 문장을 돌려준다.
    답변과 같이 저장할 카드 글은 요청의 facts에 있다.
    """
    if not fits(cards):
        raise ValueError("결과 항목이 8개를 넘어 답이 잘립니다. make_requests로 나눠 보내세요")
    if not question.strip():
        raise ValueError("질문이 비어 있습니다")

    def names(found: Sequence[Mapping[str, str]]) -> list[dict[str, str]]:
        return [{"ingredient_id": i["ingredient_id"], "name": i["name"]} for i in found]

    facts, sources = to_facts(cards, start)
    request = {
        "task": "ingredient_consult",
        "question": question.strip(),
        "context": {
            "project": {"market_country": market_country, "product_type": product_type},
            "ingredient_candidates": names(ingredients),
            "recent_ingredients": names(recent_ingredients),
        },
        "facts": facts,
    }
    return request, sources


def with_particle(word: str, closed: str, opened: str) -> str:
    """받침이 있으면 closed, 없으면 opened를 붙인다.

    영어와 숫자는 글자를 읽는 소리로 본다(비타민C는, PDRN은). 기호로 끝나면 closed를 붙인다.
    """
    last = word[-1].upper()
    if "가" <= last <= "힣":
        no_final = (ord(last) - ord("가")) % 28 == 0
    else:
        # L, M, N, R과 0, 1, 3, 6, 7, 8은 받침이 있는 소리로 끝난다
        no_final = last in "ABCDEFGHIJKOPQSTUVWXYZ2459"
    return word + (opened if no_final else closed)


def ask_one(name: str, effects: Collection[str]) -> str:
    """성분 하나만 묻는 질문. sLLM이 배운 "성분 + 효능" 모양으로 쓴다."""
    words = [
        f"피부 {effect}" if effect in ("장벽", "진정") else effect for effect in sorted(effects)
    ]
    if not words:
        return f"{with_particle(name, '은', '는')} 어떤 효과가 있어?"
    listed = " ".join([*(with_particle(word, "과", "와") for word in words[:-1]), words[-1]])
    return f"{with_particle(name, '은', '는')} {listed}에 효과가 있어?"


def make_requests(
    question: str,
    papers: Sequence[Mapping[str, Any]],
    cards: Sequence[Mapping[str, Any]],
    ingredients: Sequence[Mapping[str, str]],
    effects: Collection[str],
    market_country: str,
    product_type: str,
    recent_ingredients: Sequence[Mapping[str, str]] = (),
) -> list[dict[str, dict[str, Any]]]:
    """카드를 골라 sLLM에 보낼 요청 목록을 만든다. 하나마다 {"request", "sources"}가 있다.

    - 대개 1개다. 성분이 2개이거나, 카드 2개의 결과 항목이 합쳐 8개를 넘으면 2개다.
    - request는 고치지 않고 sLLM 호출 함수에 넘긴다. 2개면 동시에 부르고 답을 차례대로 이어 붙인다.
    - sources는 F 번호로 찾는 출처표다. F 번호는 요청이 나뉘어도 겹치지 않는다.
    - 성분이 2개면 질문도 성분마다 만든다. 한 성분만 카드가 없으면 그 요청의 근거만 빈 목록이다.
    - 카드가 하나도 없으면 근거가 빈 요청 1개를 돌려준다.
    """
    asked = list({i["ingredient_id"]: i for i in ingredients}.values())
    if not asked:
        raise ValueError("성분을 먼저 골라야 합니다. 효능만 묻는 질문은 그대로 보내지 않습니다")
    if len(asked) > MAX_CARDS:
        raise ValueError(f"성분은 한 번에 {MAX_CARDS}개까지 물을 수 있습니다")
    if not all((i.get("name") or "").strip() for i in asked):
        raise ValueError("성분 이름이 비어 있습니다")
    picked = pick_cards(papers, cards, {i["ingredient_id"] for i in asked}, effects)
    # (질문, 카드, 성분) 묶음
    parts: list[tuple[str, list[Mapping[str, Any]], list[Mapping[str, str]]]] = []
    if len(asked) > 1 and picked:
        for one in asked:
            mine = [card for card in picked if card["ingredient_id"] == one["ingredient_id"]]
            parts.append((ask_one(one["name"], effects), mine, [one]))
    elif fits(picked):
        parts.append((question, picked, asked))
    else:
        parts.extend((question, [card], asked) for card in picked)
    made, start = [], 1
    for text, group, names in parts:
        request, sources = to_request(
            text, group, names, market_country, product_type, recent_ingredients, start
        )
        made.append({"request": request, "sources": sources})
        start += len(group)
    return made
