"""식약처 화장품 업체(15020628)와 화장품 GMP 적합업체(15111770). 두 목록을 끝까지 받는다."""

import datetime
import json
import math

from ..client import CollectError, NeedsPerson
from . import store

BASE = "https://apis.data.go.kr/1471000/"
ROWS = 100
LISTS = [
    {
        "name": "business",
        "path": "CsmtcsMfcrtrInfoService02/getCsmtcsMfcrtrInfoList02",
        "extract": "mfds_cosmetic_business_list.csv",
        "fields": [
            "INDUTY",
            "ENTP_SEQ",
            "ENTP_NAME",
            "ENTP_PERMIT_DATE",
            "FACTORY_ADDR",
            "BIZRNO",
        ],
        "not_in_document": [],
    },
    {
        "name": "gmp",
        "path": "CsmtcsGmpStbltCompInfo/getCsmtcsGmpStbltCompInfo",
        "extract": "mfds_cgmp_certified_sites.csv",
        "fields": ["ENTP_NAME", "MFTR_ADDR", "MAKE_MATERIAL_FLAG", "BIZRNO"],
        # 2026-12-31 공식 명세에는 없다. 응답에도 없으면 이름으로 짐작하지 않고 인증을 보류한다
        "not_in_document": ["BIZRNO"],
    },
]


def parse(raw):
    """(전체 건수, 행 목록)."""
    try:
        data = json.loads(raw)
    except ValueError:
        raise CollectError("JSON 이 아닌 응답") from None
    try:
        data = data.get("response", data)
        code = str(data["header"]["resultCode"])
        if code != "00":
            raise CollectError(f"식약처 오류 {code}")
        body = data["body"]
        total, items = int(body["totalCount"]), body.get("items") or []
        if isinstance(items, dict):
            items = items.get("item") or []
            items = items if isinstance(items, list) else [items]
        rows = [i["item"] if set(i) == {"item"} else i for i in items]
    except (KeyError, TypeError, AttributeError, ValueError):
        raise NeedsPerson("응답 형식이 바뀌었습니다") from None
    return total, rows


def collect_list(client, folder, target):
    def page(number):
        params = {"pageNo": number, "numOfRows": ROWS, "type": "json"}
        name = f"{target['name']}_{number:04d}.json"
        raw = store.fetch(folder, name, lambda: client.get(BASE + target["path"], params, parse))
        return parse(raw)

    total, rows = page(1)
    if not total or not rows:
        raise CollectError(f"{target['name']}: 빈 목록")
    totals = {total}
    for number in range(2, math.ceil(total / ROWS) + 1):
        count, more = page(number)
        totals.add(count)
        rows += more
    if totals != {total} or len(rows) != total:
        # 받는 동안 목록이 바뀌었다. 섞인 쪽을 다음 시도에서 다시 받게 지운다
        for path in (folder / "responses").glob(f"{target['name']}_*.json"):
            path.unlink()
        raise CollectError(f"{target['name']}: 전체 {sorted(totals)}건인데 {len(rows)}건을 받음")
    return rows


def collect(client, folder, today=None):
    today = today or datetime.datetime.now(store.KST).date().isoformat()
    files, warnings = {}, []
    for target in LISTS:
        rows = collect_list(client, folder, target)
        absent = [f for f in target["fields"] if not any(row.get(f) for row in rows)]
        if unexpected := set(absent) - set(target["not_in_document"]):
            raise NeedsPerson(f"응답 형식이 바뀌었습니다: {', '.join(sorted(unexpected))} 없음")
        if absent:
            warnings.append(f"{target['name']} 응답에 {', '.join(absent)} 없음. 적재하지 않고 보류")
        store.write_extract(
            folder / target["extract"],
            [*target["fields"], "retrieved"],
            [[*(str(row.get(f) or "").strip() for f in target["fields"]), today] for row in rows],
        )
        files[target["extract"]] = len(rows)
    request = {t["name"]: {"url": BASE + t["path"], "numOfRows": ROWS} for t in LISTS}
    return store.finish(folder, "manufacturers", request, files, warnings)
