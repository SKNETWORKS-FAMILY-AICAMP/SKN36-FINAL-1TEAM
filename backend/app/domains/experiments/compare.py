"""A/B 실험 비교(TL-14). 성분 차이와 긍정 응답률을 코드로 계산한다.

평가 수치의 차이일 뿐이다. 어떤 성분 때문인지, 통계적으로 의미가 있는지는 판단하지 않는다.
"""

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

Count = Annotated[int, Field(strict=True, ge=0)]


class BenchItem(BaseModel):
    ingredient_id: str
    concentration_percent: float | None = None


class Snapshot(BaseModel):
    """노트의 snapshot. 계산에 쓰지 않는 값(condition_version 등)은 버린다."""

    bench: list[BenchItem]
    bench_ph: float | None = None
    conditions: dict | None = None

    @field_validator("bench")
    @classmethod
    def unique_ingredients(cls, bench: list[BenchItem]) -> list[BenchItem]:
        if len({item.ingredient_id for item in bench}) != len(bench):
            raise ValueError("실험대에 같은 성분이 두 번 있습니다.")
        return bench


class CompareRequest(BaseModel):
    snapshot_a: Snapshot
    snapshot_b: Snapshot
    eval_total_a: Count
    positive_a: Count
    eval_total_b: Count
    positive_b: Count

    @model_validator(mode="after")
    def positive_within_total(self) -> Self:
        if self.positive_a > self.eval_total_a or self.positive_b > self.eval_total_b:
            raise ValueError("긍정 평가 수는 전체 평가 수보다 클 수 없습니다.")
        return self


class ChangedAmount(BaseModel):
    """양쪽에 다 있지만 함량이 다른 성분. None은 함량 미정이다."""

    ingredient_id: str
    a_percent: float | None
    b_percent: float | None


class Comparison(BaseModel):
    only_a: list[str]
    only_b: list[str]
    changed: list[ChangedAmount]
    ph_a: float | None
    ph_b: float | None
    a_rate_pct: float | None
    b_rate_pct: float | None
    difference_pp: float | None  # B - A
    comparable: bool
    reason: Literal["no_evaluation"] | None
    higher: Literal["a", "b", "tie"] | None
    warnings: list[str]


def _rate(positive: int, total: int) -> Decimal | None:
    if total == 0:
        return None
    return (Decimal(positive) * 100 / total).quantize(Decimal("0.01"), ROUND_HALF_UP)


def _number(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def compare(request: CompareRequest) -> Comparison:
    a = {item.ingredient_id: item.concentration_percent for item in request.snapshot_a.bench}
    b = {item.ingredient_id: item.concentration_percent for item in request.snapshot_b.bench}
    a_rate = _rate(request.positive_a, request.eval_total_a)
    b_rate = _rate(request.positive_b, request.eval_total_b)
    # 화면에 보이는 두 응답률의 차이와 맞도록, 반올림한 값끼리 뺀다.
    difference = None if a_rate is None or b_rate is None else b_rate - a_rate

    higher = None
    if difference is not None:
        higher = "b" if difference > 0 else "a" if difference < 0 else "tie"

    warnings = []
    if request.snapshot_a.conditions != request.snapshot_b.conditions:
        warnings.append("두 실험의 개발 조건이 달라요. 성분 차이만으로 비교하기 어려워요.")

    return Comparison(
        only_a=[key for key in a if key not in b],
        only_b=[key for key in b if key not in a],
        changed=[
            ChangedAmount(ingredient_id=key, a_percent=a[key], b_percent=b[key])
            for key in a
            if key in b and a[key] != b[key]
        ],
        ph_a=request.snapshot_a.bench_ph,
        ph_b=request.snapshot_b.bench_ph,
        a_rate_pct=_number(a_rate),
        b_rate_pct=_number(b_rate),
        difference_pp=_number(difference),
        comparable=difference is not None,
        reason=None if difference is not None else "no_evaluation",
        higher=higher,
        warnings=warnings,
    )
