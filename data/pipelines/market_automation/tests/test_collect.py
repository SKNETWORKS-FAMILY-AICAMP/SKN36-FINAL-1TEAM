import csv
import json

import pytest

from data.pipelines.market_automation.client import Client, CollectError, NeedsPerson
from data.pipelines.market_automation.collectors import customs, mfds, store
from data.pipelines.market_automation.tests.fakes import business, http_error

GATEWAY = (
    b"<OpenAPI_ServiceResponse><cmmMsgHeader><returnAuthMsg>%s</returnAuthMsg>"
    b"<returnReasonCode>%s</returnReasonCode></cmmMsgHeader></OpenAPI_ServiceResponse>"
)


def client(api, **values):
    return Client("SECRET", **{"max_calls": 100, "opener": api} | values)


def get(api, **values):
    params = {"strtYymm": "202611", "endYymm": "202611", "hsSgn": "3304991000", "cntyCd": "US"}
    return client(api, **values).get(customs.URL, params, customs.parse)


def test_missing_key_needs_a_person():
    with pytest.raises(NeedsPerson, match="DATA_GO_KR_SERVICE_KEY"):
        Client(None, max_calls=1)


@pytest.mark.parametrize(
    "failure",
    [
        TimeoutError(),
        ConnectionResetError(),
        http_error(429),
        http_error(503),
        GATEWAY % (b"SERVICETIMEOUT_ERROR", b"05"),
        b"<html>",
    ],
)
def test_temporary_failures_are_retried(api, waits, failure):
    api.failures = [failure, failure]
    assert customs.parse(get(api))
    assert len(api.calls) == 3
    assert waits[:2] == [2, 4]  # 기다리는 시간이 두 배씩 늘어난다


def test_retry_is_limited_and_the_key_stays_out_of_the_message(api):
    api.failures = [http_error(500)] * 9
    with pytest.raises(CollectError) as caught:
        get(api)
    assert len(api.calls) == 4
    assert "SECRET" not in str(caught.value) and "http" not in str(caught.value)


def test_retry_after_is_followed(api, waits):
    api.failures = [http_error(429, retry_after=7)]
    get(api)
    assert waits[0] == 7


@pytest.mark.parametrize(
    "failure",
    [
        http_error(403),
        GATEWAY % (b"SERVICE_KEY_IS_NOT_REGISTERED_ERROR", b"30"),
        GATEWAY % (b"LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR", b"22"),
        http_error(500, body=GATEWAY % (b"DEADLINE_HAS_EXPIRED_ERROR", b"31")),
        b"<response><result>1</result></response>",
    ],
)
def test_permanent_failures_are_not_retried(api, failure):
    api.failures = [failure]
    with pytest.raises(NeedsPerson):
        get(api)
    assert len(api.calls) == 1


def test_call_limit(api):
    api.failures = [http_error(500)] * 9
    with pytest.raises(NeedsPerson, match="호출 한도 2회"):
        get(api, max_calls=2)


def test_windows_never_exceed_one_year():
    assert list(customs.windows("2025-01", "2026-03")) == [
        ("2025-01", "2025-12"),
        ("2026-01", "2026-03"),
    ]
    assert customs.shift("2026-01", -1) == "2025-12"


def test_customs_keeps_raw_responses_and_does_not_ask_twice(api, tmp_path):
    record = customs.collect(client(api), tmp_path, "2026-10", "2026-11")
    assert len(api.calls) == 14
    assert record["files"][customs.EXTRACT]["rows"] == 14 * 3  # 총계 행 포함
    assert "SECRET" not in (tmp_path / store.RECORD).read_text(encoding="utf-8")
    customs.collect(client(api), tmp_path, "2026-10", "2026-11")
    assert len(api.calls) == 14


def test_changed_customs_field_is_refused():
    raw = b"<r><resultCode>00</resultCode><item><year>2026.11</year><statCd>US</statCd></item></r>"
    with pytest.raises(NeedsPerson, match="hsCd"):
        customs.parse(raw)


def test_empty_customs_answer_fails(api, tmp_path):
    api.customs = lambda query: b"<r><resultCode>03</resultCode></r>"
    with pytest.raises(CollectError, match="한 건도"):
        customs.collect(client(api), tmp_path, "2026-11", "2026-11")


def test_mfds_reads_every_page(api, tmp_path):
    record = mfds.collect(client(api), tmp_path, "2026-12-31")
    assert [f["rows"] for f in record["files"].values()] == [150, 3]
    assert record["warnings"] == []
    with (tmp_path / "mfds_cosmetic_business_list.csv").open(encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["ENTP_SEQ"] == "90001" and rows[0]["retrieved"] == "2026-12-31"


def test_mfds_item_wrappers_are_the_same():
    row = business(1)
    for items in ([row], [{"item": row}], {"item": row}, {"item": [row]}):
        raw = {"header": {"resultCode": "00"}, "body": {"totalCount": "1", "items": items}}
        assert mfds.parse(json.dumps(raw)) == (1, [row])


def test_list_that_changes_while_reading_is_read_again(api, tmp_path):
    first = client(api)
    original = first.get

    def shrink(url, params, check):
        raw = original(url, params, check)
        api.business = api.business[:140]
        return raw

    first.get = shrink
    with pytest.raises(CollectError, match="전체"):
        mfds.collect(first, tmp_path, "2026-12-31")
    assert store.read_record(tmp_path) is None
    assert mfds.collect(client(api), tmp_path, "2026-12-31")["files"]


def test_missing_business_number_is_reported_only_for_gmp(api, tmp_path):
    api.gmp = [{k: v for k, v in row.items() if k != "BIZRNO"} for row in api.gmp]
    assert "BIZRNO" in mfds.collect(client(api), tmp_path / "a", "2026-12-31")["warnings"][0]
    api.business = [{k: v for k, v in row.items() if k != "BIZRNO"} for row in api.business]
    with pytest.raises(NeedsPerson, match="BIZRNO"):
        mfds.collect(client(api), tmp_path / "b", "2026-12-31")
