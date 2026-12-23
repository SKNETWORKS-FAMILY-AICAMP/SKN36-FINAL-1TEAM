"""제조사 추천(TL-09)의 입력·출력 형식."""

from datetime import date
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from backend.app.domains.ingredients.catalog import PRODUCT_TYPES
from backend.app.domains.projects.models import Conditions, PositiveInteger, ProductName

PRODUCT_NAMES = {code: name for name, code in PRODUCT_TYPES.items()}

NEEDS_CHECK = "확인 필요"
MoqStatus = Literal["충족", "미충족", "확인 필요"]
ConfirmedStatus = Literal["확인", "확인 필요"]
DataMode = Literal["sample", "database"]


class Manufacturer(BaseModel):
    """제조사 표(`manufacturers`) 한 행. 전화·이메일은 이용 조건상 받지 않는다."""

    model_config = ConfigDict(extra="forbid")

    manufacturer_id: PositiveInteger
    name: str
    vendor_type: Literal["제조사", "중개·협업", "제조업 아님", "확인 필요"]
    mfds_registered: bool
    cgmp: bool
    public_moq: PositiveInteger | None
    moq_condition: str | None
    formulations: str | None
    official_inquiry_url: Annotated[str, StringConstraints(pattern=r"^https?://\S+$")]
    checked_at: date


class MatchConditions(Conditions):
    @field_validator("product_type")
    @classmethod
    def use_korean_product_name(cls, value: str) -> str:
        name = PRODUCT_NAMES.get(value.casefold(), value)
        if name not in PRODUCT_TYPES:
            raise ValueError(f"제품 유형은 {'·'.join(PRODUCT_TYPES)} 중 하나여야 합니다.")
        return name


class ConditionSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    condition_version: PositiveInteger
    conditions: MatchConditions


class ManufacturerCandidate(BaseModel):
    manufacturer_id: int
    name: str
    moq_status: MoqStatus
    public_moq: int | None
    moq_condition: str | None
    # MOQ 숫자는 없고 소량 생산 안내만 있는 곳. 화면이 moq_condition 문구를 해석하지 않게 따로 준다.
    small_batch_notice: bool
    product_type_status: ConfirmedStatus
    registration_status: ConfirmedStatus
    cgmp_status: ConfirmedStatus
    # 단가와 납기는 비교할 공개 자료가 없다.
    unit_price_status: Literal["확인 필요"] = NEEDS_CHECK
    lead_time_status: Literal["확인 필요"] = NEEDS_CHECK
    reasons: list[str]
    items_to_confirm: list[str]
    official_inquiry_url: str
    checked_at: date


class Recommendation(ConditionSnapshot):
    data_mode: DataMode
    candidates: list[ManufacturerCandidate]


class InquiryRequest(ConditionSnapshot):
    manufacturer_id: PositiveInteger
    product_name: ProductName

    @field_validator("product_name")
    @classmethod
    def keep_on_one_line(cls, value: str) -> str:
        # 메일 제목에 들어가므로 줄바꿈으로 다른 메일 항목이 끼어들지 않게 한다.
        return " ".join(value.split())


class InquiryDraft(BaseModel):
    data_mode: DataMode
    manufacturer_id: int
    condition_version: int
    subject: str
    body: str
    official_inquiry_url: str


class ReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recommended: ConditionSnapshot
    current: ConditionSnapshot

    @model_validator(mode="after")
    def check_versions(self) -> Self:
        if self.current.condition_version < self.recommended.condition_version:
            raise ValueError("현재 조건 버전이 추천을 만든 버전보다 낮습니다.")
        same_version = self.current.condition_version == self.recommended.condition_version
        if same_version and self.current.conditions != self.recommended.conditions:
            raise ValueError("조건 버전이 같은데 조건이 다릅니다.")
        return self


class ChangedItem(BaseModel):
    field: str
    label: str
    before: str
    after: str


class ReviewResult(BaseModel):
    recommended_version: int
    current_version: int
    needs_review: bool
    changed_items: list[ChangedItem] = Field(default_factory=list)
