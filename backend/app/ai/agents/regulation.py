"""③ 규제 점검. 판정은 규칙 코드가 한다. 지금은 조회 없이 모두 '확인 필요'다."""

from backend.app.ai.schemas import Regulation


def check(ingredient_id: str, country: str | None) -> Regulation:
    return Regulation(decision="확인 필요", reasons=["모의 결과: 규제를 조회하지 않았어요."])


def check_ad_text(text: str, country: str | None) -> str:
    return "모의 결과: 광고 표현은 아직 검사하지 않았어요."
