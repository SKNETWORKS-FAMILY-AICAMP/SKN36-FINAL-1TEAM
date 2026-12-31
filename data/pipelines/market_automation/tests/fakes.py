"""가짜 API 응답. 실제 관측값이 아니라 시험용으로 만든 값이며 운영 DB 에 넣지 않는다."""

import io
import json
import urllib.error
import urllib.parse
from email.message import Message

from data.pipelines.market_automation.collectors.customs import shift

TEST_DB = "FITCH_TEST_DATABASE_URL"
CUSTOMS_ITEM = (
    "<item><year>{month}</year><statCd>{country}</statCd><statCdCntnKor1>x</statCdCntnKor1>"
    "<statKor>기타</statKor><hsCd>{hs}</hsCd><expWgt>{kg}</expWgt><expDlr>{usd}</expDlr>"
    "<impWgt>0</impWgt><impDlr>0</impDlr><balPayments>{usd}</balPayments></item>"
)


def http_error(code, retry_after=None, body=b""):
    headers = Message()
    if retry_after:
        headers["Retry-After"] = str(retry_after)
    return urllib.error.HTTPError(
        "https://x/?serviceKey=SECRET", code, "", headers, io.BytesIO(body)
    )


class FakeApi:
    """주소를 보고 응답을 만든다. failures 에 넣은 것을 먼저 하나씩 돌려준다."""

    def __init__(self):
        self.calls, self.failures = [], []
        self.usd = 1_234_567
        self.last_month = "2026-12"
        self.skip = set()  # (국가, 월)
        self.revised = {}  # {(국가, 월): 정정된 수출 달러}
        self.business = [business(i) for i in range(1, 151)]
        self.gmp = [gmp(i) for i in range(1, 4)]

    def __call__(self, url, timeout):
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        self.calls.append((parts.path, query))
        if self.failures:
            failure = self.failures.pop(0)
            if isinstance(failure, Exception):
                raise failure
            return io.BytesIO(failure)
        if "nitemtrade" in parts.path:
            return io.BytesIO(self.customs(query))
        rows = self.gmp if "Gmp" in parts.path else self.business
        size, page = int(query["numOfRows"]), int(query["pageNo"])
        body = {"totalCount": len(rows), "items": rows[(page - 1) * size : page * size]}
        return io.BytesIO(json.dumps({"header": {"resultCode": "00"}, "body": body}).encode())

    def customs(self, query):
        first, last = (f"{query[k][:4]}-{query[k][4:]}" for k in ("strtYymm", "endYymm"))
        items = CUSTOMS_ITEM.format(month="총계", country="-", hs="-", kg=1, usd=1)
        while first <= min(last, self.last_month):
            if (query["cntyCd"], first) not in self.skip:
                items += CUSTOMS_ITEM.format(
                    month=first.replace("-", "."),
                    country=query["cntyCd"],
                    hs=query["hsSgn"],
                    kg=1000,
                    usd=self.revised.get((query["cntyCd"], first), self.usd),
                )
            first = shift(first, 1)
        return (
            "<response><header><resultCode>00</resultCode></header>"
            f"<body><items>{items}</items></body></response>"
        ).encode()


def business(i, **values):
    return {
        "INDUTY": "화장품제조",
        "ENTP_SEQ": str(90000 + i),
        "ENTP_NAME": f"시험업체{i}",
        "ENTP_PERMIT_DATE": "20200102",
        "FACTORY_ADDR": "서울특별시 중구",
        "BIZRNO": f"{9100000000 + i}",
    } | values


def gmp(i):
    return {
        "ENTP_NAME": f"시험업체{i}",
        "MFTR_ADDR": "서울특별시 중구",
        "MAKE_MATERIAL_FLAG": "CGMP",
        "BIZRNO": f"{9100000000 + i}",
    }
