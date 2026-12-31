"""공공데이터포털 호출: 시간 제한, 제한된 재시도, 호출 수 제한, 오류 응답 구분.

주소에 인증키가 들어 있으므로 오류와 기록에는 주소를 남기지 않는다.
"""

import http.client
import re
import time
import urllib.error
import urllib.parse
import urllib.request

# 포털 안내의 오류 코드 가운데 잠시 뒤 다시 부르면 풀리는 것
RETRYABLE_CODES = {"01", "04", "05", "23"}
MAX_WAIT = 60


class CollectError(RuntimeError):
    """수집을 끝내지 못했다. 다음 실행에서 이어받을 수 있다."""


class NeedsPerson(CollectError):
    """인증키, 활용신청, 응답 형식처럼 다시 불러도 풀리지 않는 문제."""


class Client:
    def __init__(self, key, *, max_calls, timeout=60, attempts=4, pause=0.1, opener=None):
        if not key:
            raise NeedsPerson("DATA_GO_KR_SERVICE_KEY 가 없습니다")
        self._key = urllib.parse.unquote(key)  # 인코딩된 키를 넣어도 두 번 바뀌지 않게 한다
        self.max_calls, self.timeout = max_calls, timeout
        self.attempts, self.pause = attempts, pause
        self.calls = 0
        self._open = opener or urllib.request.urlopen

    def get(self, url, params, check):
        """원본 바이트를 돌려준다. check(bytes) 는 정상 응답인지 보고 아니면 예외를 낸다."""
        query = urllib.parse.urlencode({"serviceKey": self._key, **params})
        reason = ""
        for attempt in range(1, self.attempts + 1):
            if self.calls >= self.max_calls:
                raise NeedsPerson(f"호출 한도 {self.max_calls}회에 도달했습니다")
            self.calls += 1
            wait = 2**attempt
            try:
                with self._open(f"{url}?{query}", timeout=self.timeout) as response:
                    raw = response.read()
                gateway_error(raw)
                check(raw)
                time.sleep(self.pause)
                return raw
            except urllib.error.HTTPError as error:
                gateway_error(error.read() or b"")
                reason = f"HTTP {error.code}"
                if error.code != 429 and error.code < 500:
                    raise NeedsPerson(f"요청이 거부됐습니다: {reason}") from None
                after = error.headers.get("Retry-After", "") if error.headers else ""
                if after.isdigit():
                    wait = int(after)
            except NeedsPerson:
                raise
            except CollectError as error:
                reason = str(error)
            except (OSError, http.client.HTTPException) as error:  # 시간 초과, 연결 끊김
                reason = type(error).__name__
            if attempt < self.attempts:
                time.sleep(min(wait, MAX_WAIT))
        raise CollectError(f"{self.attempts}번 시도했지만 받지 못했습니다: {reason}")


def gateway_error(raw):
    """포털은 JSON 을 요청해도 오류를 XML 로 준다. 상태 코드가 200 일 때도 있다."""
    if b"returnReasonCode" not in raw:
        return
    text = raw.decode("utf-8", "replace")
    code = re.search(r"<returnReasonCode>\s*(\d+)", text)
    name = re.search(r"<returnAuthMsg>\s*(\w+)", text)
    code = code[1].zfill(2) if code else "??"
    message = f"포털 오류 {code} {name[1] if name else ''}".strip()
    raise (CollectError if code in RETRYABLE_CODES else NeedsPerson)(message)
