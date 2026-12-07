"""Redis 연결. 라우터는 Depends(get_redis)로 클라이언트를 받는다."""

from redis.asyncio import Redis

from app.core.config import get_settings

# 클라이언트는 여기서 만들어지지만, 실제 접속은 첫 명령 때 일어난다.
redis_client: Redis = Redis.from_url(get_settings().redis_url, decode_responses=True)


async def get_redis() -> Redis:
    return redis_client
