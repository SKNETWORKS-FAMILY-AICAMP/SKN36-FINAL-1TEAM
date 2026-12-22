from datetime import date, datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

PositiveInteger = Annotated[int, Field(strict=True, gt=0)]
ProductName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
ProductType = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Country = Annotated[
    str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{2}$")
]


class Conditions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    market_country: Country
    product_type: ProductType
    quantity: PositiveInteger | None = None
    budget: PositiveInteger | None = None
    volume_ml: PositiveInteger | None = None
    launch_date: date | None = None


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_name: ProductName
    conditions: Conditions


class ConditionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    condition_version: PositiveInteger
    conditions: Conditions


class Project(BaseModel):
    project_id: UUID
    product_name: str
    created_at: datetime
    condition_version: PositiveInteger
    conditions: Conditions
