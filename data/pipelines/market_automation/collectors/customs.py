"""관세청 품목별 국가별 수출입실적(15100475). 국가마다 최대 1년씩 받는다. 응답은 XML 이다."""

import datetime
import xml.etree.ElementTree as ET

from data.pipelines.market_preprocessing.common.normalization import COUNTRIES, POLICY

from ..client import CollectError, NeedsPerson
from . import store

URL = "https://apis.data.go.kr/1220000/nitemtrade/getNitemtradeList"
EXTRACT = "customs_api_extract.csv"
# 응답 필드 -> 전처리가 읽는 열. 단위는 API 문서에 적힌 달러와 kg 이다
FIELDS = {
    "year": "기간",
    "statCd": "국가",
    "hsCd": "HS코드",
    "statKor": "품목명",
    "expWgt": "수출 중량(kg)",
    "expDlr": "수출 금액(달러)",
    "impWgt": "수입 중량(kg)",
    "impDlr": "수입 금액(달러)",
    "balPayments": "무역수지(달러)",
}
OPTIONAL = {"statKor", "balPayments"}
NO_DATA = "03"


def shift(month, count):
    """'2026-11' 에서 count 개월 뒤."""
    total = int(month[:4]) * 12 + int(month[5:7]) - 1 + count
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def last_month(today=None):
    today = today or datetime.datetime.now(store.KST).date()
    return shift(f"{today:%Y-%m}", -1)


def windows(start, end):
    """한 번에 최대 12개월."""
    while start <= end:
        stop = min(shift(start, 11), end)
        yield start, stop
        start = shift(stop, 1)


def parse(raw):
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise CollectError("XML 이 아닌 응답") from None
    code = root.findtext(".//resultCode")
    if code is None:
        raise NeedsPerson("응답 형식이 바뀌었습니다: resultCode 없음")
    if code.strip() == NO_DATA:
        return []
    if code.strip().strip("0"):
        raise CollectError(f"관세청 오류 {code.strip()}")
    rows = []
    for item in root.iter("item"):
        row = {tag: (item.findtext(tag) or "").strip() for tag in FIELDS}
        if missing := [t for t in FIELDS if t not in OPTIONAL and not row[t]]:
            raise NeedsPerson(f"응답 형식이 바뀌었습니다: {', '.join(missing)} 없음")
        rows.append(row)
    return rows


def collect(client, folder, start, end):
    rows = []
    for country in (c["iso2"] for c in COUNTRIES):
        for first, last in windows(start, end):
            params = {
                "strtYymm": first.replace("-", ""),
                "endYymm": last.replace("-", ""),
                "hsSgn": POLICY["customs_hs"],
                "cntyCd": country,
            }
            name = f"{country}_{params['strtYymm']}-{params['endYymm']}.xml"
            raw = store.fetch(folder, name, lambda params=params: client.get(URL, params, parse))
            rows += [[row[tag] for tag in FIELDS] for row in parse(raw)]
    if not rows:
        raise CollectError(f"{start}~{end} 자료가 한 건도 없습니다")
    store.write_extract(folder / EXTRACT, FIELDS.values(), rows)
    request = {"url": URL, "hsSgn": POLICY["customs_hs"], "start": start, "end": end}
    return store.finish(folder, "customs", request, {EXTRACT: len(rows)})
