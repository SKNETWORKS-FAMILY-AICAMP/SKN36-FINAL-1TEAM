"""runs 도메인 라우터 (A1 담당): LangGraph 실행 엔진, 반려·재작업, 승인/재개, 작업 큐

지금은 빈 뼈대다. 이 도메인의 API는 아래 router에 추가한다.
"""

from fastapi import APIRouter

router = APIRouter(prefix="/runs", tags=["runs"])


@router.get("/ping")
async def ping() -> dict[str, str]:
    """라우터가 앱에 등록됐는지 확인하는 임시 API. 실제 API가 생기면 지워도 된다."""
    return {"domain": "runs"}
