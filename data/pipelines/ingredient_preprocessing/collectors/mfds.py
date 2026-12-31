"""식약처 API 3종을 전부 받아 원본 JSON 그대로 저장한다.

저장: <원천 폴더>/<수집일>/page_0001.json ...  기록: 수집기록.csv
중간에 끊기면 다시 실행한다. 이미 받은 페이지는 건너뛴다.
"""

import datetime
import json
import math
import time
import urllib.parse
import urllib.request

from ..common.files import env, record
from ..common.paths import INCOMPLETE, ROOT

BASE = "https://apis.data.go.kr/1471000/"
ROWS = 100
APIS = [
    ("식약처_원료성분", "CsmtcsIngdCpntInfoService01/getCsmtcsIngdCpntInfoService01"),
    ("식약처_사용제한원료", "CsmtcsUseRstrcInfoService/getCsmtcsUseRstrcInfoService"),
    # 지난 수집의 나라별 표에 해당할 수 있는 두 번째 기능
    ("식약처_사용제한원료_나라별", "CsmtcsUseRstrcInfoService/getCsmtcsUseRstrcNatnInfoService"),
    ("식약처_규제정보", "CsmtcsReglMaterialInfoService/getCsmtcsReglMaterialInfoService"),
]


def fetch_page(path, key, page):
    """(원본 바이트, body)를 돌려준다. 실패하면 3번까지 다시 시도한다."""
    query = urllib.parse.urlencode(
        {"serviceKey": key, "pageNo": page, "numOfRows": ROWS, "type": "json"}
    )
    reason = ""
    for attempt in range(1, 4):
        try:
            with urllib.request.urlopen(f"{BASE}{path}?{query}", timeout=60) as response:
                raw = response.read()
            data = json.loads(raw)
            if data["header"]["resultCode"] == "00":
                return raw, data["body"]
            reason = data["header"]["resultMsg"]
        except (OSError, ValueError, KeyError) as error:
            # 주소에 키가 들어 있으므로 오류 종류만 남긴다
            reason = f"{type(error).__name__} {getattr(error, 'code', '')}"
        time.sleep(3 * attempt)
    raise RuntimeError(f"{page}쪽 실패: {reason}")


def collect(name, path, key, today):
    folder = ROOT / name / today
    folder.mkdir(parents=True, exist_ok=True)
    (folder / INCOMPLETE).touch()
    _, first = fetch_page(path, key, 1)
    total = int(first["totalCount"])
    pages = math.ceil(total / ROWS)
    received = 0
    for page in range(1, pages + 1):
        target = folder / f"page_{page:04d}.json"
        if not target.exists():
            raw, _ = fetch_page(path, key, page)
            temp = target.with_suffix(".tmp")
            temp.write_bytes(raw)
            temp.replace(target)
            time.sleep(0.1)
        received += len(json.loads(target.read_bytes())["body"]["items"])
        if page % 20 == 0 or page == pages:
            print(f"  {name}: {page}/{pages}쪽")
    if total == received:
        (folder / INCOMPLETE).unlink()
    return total, received


def log(name, path, today, total, received):
    now = datetime.datetime.now().isoformat(timespec="seconds")
    note = "일치" if total == received else "건수 불일치, 확인 필요"
    record(
        [
            name,
            "전체",
            f"{name}/{today}/",
            BASE + path,
            f"numOfRows={ROWS}&type=json",
            now,
            "API에 기준일 확인 필요",
            received,
            total,
            "이용허락범위 제한 없음",
            note,
        ]
    )
    print(f"{name}: 받은 {received} / 전체 {total} ({note})")
    return total == received


def main():
    key = urllib.parse.unquote(env("DATA_GO_KR_SERVICE_KEY"))
    if not key:
        raise SystemExit(".env에 DATA_GO_KR_SERVICE_KEY가 없습니다")
    today = datetime.date.today().isoformat()
    failed = []
    for name, path in APIS:
        print(f"{name} 시작")
        try:
            if not log(name, path, today, *collect(name, path, key, today)):
                failed.append(name)
        except (RuntimeError, KeyError, TypeError, ValueError) as error:
            failed.append(name)
            print(f"{name}: {error}")
    if failed:
        raise SystemExit(f"실패: {', '.join(failed)} (다시 실행하면 이어받음)")
    print("끝.")


if __name__ == "__main__":
    main()
