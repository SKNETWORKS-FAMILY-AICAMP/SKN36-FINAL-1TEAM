"""ingredients.effect_basis(JSONB)를 효능별 연구 근거 등급(EffectEvidence)으로 바꾼다.

등급과 논문 수는 data/pipelines/preprocessing/13_paper_effects.py가 계산한다. 여기서는 옮기기만
하고, 값이 없거나 모르는 값이면 추정하지 않고 None·unknown으로 둔다.
"""

from collections.abc import Iterable, Mapping
from typing import Any, cast, get_args

from backend.app.ai.agents.lab import EffectEvidence, EvidenceGrade

# '근거'에 적힌 말의 앞부분 → 공식 자료 이름. 여기에 없는 말(논문 문장 자동 추출 등)은
# 공식 자료로 보지 않는다.
OFFICIAL_SOURCES = {"CosIng": "CosIng", "식약처 기능성 고시": "식약처 고시"}
# '검수' 값 중 사람 검수 전인 것
UNREVIEWED = frozenset({"자동 매핑", "자동 추출·검수 전"})


def read_count(item: Mapping[str, Any], key: str) -> int | None:
    value = item.get(key)
    return value if isinstance(value, int) and value >= 0 else None


def difference(whole: int | None, part: int | None) -> int | None:
    if whole is None or part is None or part > whole:
        return None
    return whole - part


def official_sources(basis: Iterable[str]) -> tuple[str, ...]:
    names = (
        name
        for text in basis
        for prefix, name in OFFICIAL_SOURCES.items()
        if text.startswith(prefix)
    )
    return tuple(dict.fromkeys(names))


def to_effect_evidence(effect: str, item: Mapping[str, Any]) -> EffectEvidence:
    grade = item.get("등급")
    papers = read_count(item, "논문 수")
    # 직접 결과를 낸 논문. 사람 논문을 포함한다.
    direct = read_count(item, "직접 논문 수")
    human = read_count(item, "사람 논문 수")
    return EffectEvidence(
        effect=effect,
        grade=cast(EvidenceGrade, grade) if grade in get_args(EvidenceGrade) else None,
        paper_count=papers,
        human_paper_count=human,
        nonhuman_paper_count=difference(direct, human),
        other_paper_count=difference(papers, direct),
        no_effect_paper_count=read_count(item, "효과 없음 논문 수"),
        official_sources=official_sources(item.get("근거") or ()),
        review_status="unreviewed" if item.get("검수") in UNREVIEWED else "unknown",
    )


def build_effect_evidence(
    effects: Iterable[str], basis: Mapping[str, Any] | None
) -> tuple[EffectEvidence, ...]:
    """추천에 쓰는 효능(effect_codes)마다 하나씩, 같은 순서로 만든다.

    effect_basis의 '_참고' 아래 효능은 추천에 쓰지 않으므로 넣지 않는다.
    """
    basis = basis or {}
    return tuple(to_effect_evidence(effect, basis.get(effect) or {}) for effect in effects)
