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
# 서비스 대상 15개국(시장 분석 14개국과 한국)
COUNTRY_NAMES = {
    "DE": "독일",
    "ES": "스페인",
    "FR": "프랑스",
    "GB": "영국",
    "ID": "인도네시아",
    "IT": "이탈리아",
    "JP": "일본",
    "KR": "한국",
    "MX": "멕시코",
    "MY": "말레이시아",
    "PH": "필리핀",
    "SG": "싱가포르",
    "TH": "태국",
    "US": "미국",
    "VN": "베트남",
}

NEEDS_CHECK = "확인 필요"
# 팀 공유용 DB는 업체를 가리면서 문의 주소도 이 문구로 바꾼다.
MASKED_INQUIRY_URL = "비공개"
MoqStatus = Literal["충족", "미충족", "확인 필요"]
ConfirmedStatus = Literal["확인", "확인 필요"]
DataMode = Literal["sample", "recorded"]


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
    official_inquiry_url: Annotated[str, StringConstraints(pattern=r"^https?://\S+$")] | None
    checked_at: date

    @field_validator("official_inquiry_url", mode="before")
    @classmethod
    def hide_masked_url(cls, value: object) -> object:
        # 가린 문구가 화면의 링크로 나가지 않게 비운다. 그 밖의 잘못된 주소는 그대로 막는다.
        return None if value == MASKED_INQUIRY_URL else value


class MatchConditions(Conditions):
    @field_validator("market_country")
    @classmethod
    def check_service_country(cls, value: str) -> str:
        if value not in COUNTRY_NAMES:
            raise ValueError(f"판매 국가는 서비스 대상 {len(COUNTRY_NAMES)}개국이어야 합니다.")
        return value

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
    # 공개된 가능 제형. null이면 공개하지 않은 곳이다.
    formulations: str | None
    product_type_status: ConfirmedStatus
    registration_status: ConfirmedStatus
    cgmp_status: ConfirmedStatus
    # 단가와 납기는 비교할 공개 자료가 없다.
    unit_price_status: Literal["확인 필요"] = NEEDS_CHECK
    lead_time_status: Literal["확인 필요"] = NEEDS_CHECK
    reasons: list[str]
    items_to_confirm: list[str]
    # 주소를 가린 DB에서는 null이다. 화면은 문의 페이지 열기를 숨긴다.
    official_inquiry_url: str | None
    checked_at: date


class Recommendation(ConditionSnapshot):
    data_mode: DataMode
    candidates: list[ManufacturerCandidate]
    # 중개·협업 업체. 제조사가 아닐 수 있어 화면에서도 candidates와 나눠 보여 준다.
    partners: list[ManufacturerCandidate]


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
    official_inquiry_url: str | None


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
