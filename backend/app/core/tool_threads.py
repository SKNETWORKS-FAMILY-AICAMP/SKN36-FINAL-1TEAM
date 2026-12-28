"""상담 도구 API(TL-02·03·16)가 쓰는 작업 자리.

상담 요청은 기본 자리를 하나 차지한 채 같은 서버의 도구 API를 다시 부른다. 도구 API도 기본 자리를
쓰면 상담이 몰릴 때 서로를 기다리다 시간 초과가 난다. 그래서 도구 API의 자리를 따로 둔다.
"""

import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

TOOL_WORKERS = 8
_pool = ThreadPoolExecutor(TOOL_WORKERS, thread_name_prefix="fitch-tool")


async def run_tool[T](work: Callable[..., T], *args: object) -> T:
    return await asyncio.get_running_loop().run_in_executor(_pool, work, *args)
