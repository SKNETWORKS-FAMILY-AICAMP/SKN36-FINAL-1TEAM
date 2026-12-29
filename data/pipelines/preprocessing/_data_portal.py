"""공공데이터포털(apis.data.go.kr) 공통 부분: 서버 주소와 인증키 읽기

키는 환경변수 DATA_GO_KR_KEY, 없으면 <데이터 폴더>/_keys/data_go_kr.txt에서 읽는다.
API마다 활용신청을 해야 열린다. 신청하지 않은 API는 HTTP 403으로 거부된다.
"""

import os
import urllib.parse

from _common import require

HOST = "apis.data.go.kr"
KEY_VARIABLE, KEY_FILE = "DATA_GO_KR_KEY", os.path.join("_keys", "data_go_kr.txt")
SUCCESS = "00"


def service_key(base_dir: str) -> str:
    """주소용으로 바뀐 키(%2B 등)도 받는다. 요청할 때 다시 바꾸므로 원래 모양으로 돌려놓는다"""
    key = os.environ.get(KEY_VARIABLE, "").strip()
    path = os.path.join(base_dir, KEY_FILE)
    if not key and os.path.isfile(path):
        with open(path, encoding="utf-8-sig") as f:
            key = f.read().strip()
    require(key, f"공공데이터포털 인증키가 없습니다: 환경변수 {KEY_VARIABLE} 또는 {path}")
    return urllib.parse.unquote(key)
