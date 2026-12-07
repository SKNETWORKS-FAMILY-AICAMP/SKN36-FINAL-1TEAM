"""platform 도메인 라우터 (C 담당): SSE, Redis Streams, publish_event, auth, 비용 집계, llm_client

지금은 빈 뼈대다. 이 도메인의 API는 아래 router에 추가한다.
"""

from fastapi import APIRouter

router = APIRouter(prefix="/platform", tags=["platform"])


@router.get("/ping")
async def ping() -> dict[str, str]:
    """라우터가 앱에 등록됐는지 확인하는 임시 API. 실제 API가 생기면 지워도 된다."""
    return {"domain": "platform"}
