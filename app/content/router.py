"""content 도메인 라우터 (A2 담당): 리서치·성분·기획·콘텐츠 에이전트, 외부 데이터 어댑터, RAG

지금은 빈 뼈대다. 이 도메인의 API는 아래 router에 추가한다.
"""

from fastapi import APIRouter

router = APIRouter(prefix="/content", tags=["content"])


@router.get("/ping")
async def ping() -> dict[str, str]:
    """라우터가 앱에 등록됐는지 확인하는 임시 API. 실제 API가 생기면 지워도 된다."""
    return {"domain": "content"}
