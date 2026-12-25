"""제조사 추천(TL-09): 비교 규칙, 재검토 여부, 문의 초안을 가상 제조사로 확인한다.

실데이터 확인(`test_real_data_*`)만 `FITCH_DATABASE_URL`이 있을 때 PostgreSQL에서 돈다.
"""

import json
import os
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.core.reference_db import DATABASE_URL_ENV
from backend.app.domains.ingredients.catalog import PRODUCT_TYPES
from backend.app.domains.manufacturers import source
from backend.app.domains.manufacturers.api import build_app, create_app, create_sample_app
from backend.app.domains.manufacturers.matching import SMALL_BATCH_PREFIX
from backend.app.domains.manufacturers.models import COUNTRY_NAMES, Manufacturer
from backend.app.domains.manufacturers.source import SAMPLE_PATH, load_sample

BASE = "/api/manufacturers"
CONDITIONS = {
    "market_country": "JP",
    "product_type": "세럼",
    "quantity": 1000,
    "budget": 1500,
    "volume_ml": 30,
    "launch_date": "2027-06-01",
}


@pytest.fixture(scope="module")
def client():
    with TestClient(create_sample_app()) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def real_client():
    if not os.environ.get(DATABASE_URL_ENV):
        pytest.skip(f"{DATABASE_URL_ENV}가 있을 때만")
    with TestClient(create_app()) as test_client:
        yield test_client


def snapshot(version=1, **changes):
    return {"condition_version": version, "conditions": {**CONDITIONS, **changes}}


def candidates(client, **changes):
    response = client.post(f"{BASE}/recommendations", json=snapshot(**changes))
    assert response.status_code == 200
    return {row["name"][-1]: row for row in response.json()["candidates"]}


def partners(client, **changes):
    body = client.post(f"{BASE}/recommendations", json=snapshot(**changes)).json()
    return {row["name"][-1]: row for row in body["partners"]}


def review(client, recommended, current):
    return client.post(
        f"{BASE}/recommendations/review", json={"recommended": recommended, "current": current}
    )


def draft(client, **changes):
    body = {**snapshot(), "manufacturer_id": 1, "product_name": "보습 세럼", **changes}
    return client.post(f"{BASE}/inquiry-drafts", json=body)


@pytest.mark.parametrize(
    ("quantity", "status"), [(999, "미충족"), (1000, "충족"), (1001, "충족"), (None, "확인 필요")]
)
def test_moq_boundary(client, quantity, status):
    assert candidates(client, quantity=quantity)["A"]["moq_status"] == status


def test_unpublished_values_need_check(client):
    rows = candidates(client)

    assert rows["D"]["moq_status"] == "확인 필요"
    assert rows["D"]["public_moq"] is None
    assert all(row["unit_price_status"] == "확인 필요" for row in rows.values())
    assert all(row["lead_time_status"] == "확인 필요" for row in rows.values())
    # 표의 false는 '모름'일 수 있어 없다고 단정하지 않는다.
    assert rows["E"]["registration_status"] == "확인 필요"
    assert rows["E"]["cgmp_status"] == "확인 필요"
    assert {"제조업 등록", "CGMP"} <= set(rows["E"]["items_to_confirm"])


def test_undecided_quantity_does_not_ask_for_published_moq(client):
    rows = candidates(client, quantity=None)

    assert rows["A"]["moq_status"] == "확인 필요"
    assert "MOQ" not in rows["A"]["items_to_confirm"]
    assert "MOQ" in rows["D"]["items_to_confirm"]


def test_only_manufacturers_in_expected_order(client):
    # 세럼 확인: 충족(A는 CGMP 확인, B는 아님) → 확인 필요(H는 소량 안내, D는 안내 없음)
    # → 세럼 미확인: 충족(E) → 확인 필요(F) → 미충족(C)
    assert list(candidates(client)) == ["A", "B", "H", "D", "E", "F", "C"]


def test_partners_are_listed_apart_from_manufacturers(client):
    rows = partners(client)

    # '확인 필요'인 I는 제조사에도 파트너에도 넣지 않는다.
    assert list(rows) == ["G"]
    assert "직접 만들지 않을 수 있습니다" in rows["G"]["reasons"][0]
    assert rows["G"]["items_to_confirm"][0] == "실제로 생산하는 제조사"
    assert all(
        "실제로 생산하는 제조사" not in row["items_to_confirm"]
        for row in candidates(client).values()
    )


@pytest.mark.parametrize("quantity", [99, 100, None])
def test_unchecked_moq_is_never_met_or_unmet(client, quantity):
    row = partners(client, quantity=quantity)["G"]

    assert row["public_moq"] == 100
    assert row["moq_status"] == "확인 필요"
    assert row["moq_condition"] == "100개부터"
    assert "공개 MOQ는 아직 확인하지 않은 값입니다." in row["reasons"]
    assert "MOQ" in row["items_to_confirm"]


def test_both_internal_notes_are_hidden():
    condition = "[제조업 등록·CGMP 미확인 · false는 모름] [MOQ는 확인 전 공개값] 500개부터"
    row = load_sample()[6].model_copy(update={"moq_condition": condition})
    with TestClient(build_app([row], "recorded")) as test_client:
        assert partners(test_client)["G"]["moq_condition"] == "500개부터"


def test_unmet_moq_is_last_even_if_product_type_is_confirmed(client):
    rows = candidates(client, quantity=500, product_type="세럼")

    # A는 세럼을 만들지만 MOQ 미충족이고, F는 제형도 MOQ도 공개하지 않은 곳이다.
    assert rows["A"]["product_type_status"] == "확인"
    assert list(rows).index("F") < list(rows).index("A")


def with_moq_condition(moq_condition, public_moq=1000, **changes):
    update = {"moq_condition": moq_condition, "public_moq": public_moq}
    row = load_sample()[0].model_copy(update=update)
    with TestClient(build_app([row], "recorded")) as test_client:
        return candidates(test_client, **changes)["A"]


@pytest.mark.parametrize(
    "moq_condition",
    ["100mL 이상 1,000개 · 50mL 미만 3,000개", "300~500ml 기준만 해당", "50 ㎖ 이상 기준"],
)
@pytest.mark.parametrize("quantity", [1000, 5000, None])
def test_moq_by_volume_needs_check(moq_condition, quantity):
    row = with_moq_condition(moq_condition, quantity=quantity)

    assert row["moq_status"] == "확인 필요"
    assert "MOQ 적용 조건" in row["items_to_confirm"]
    assert "30ml" in row["reasons"][0]


def test_quantity_below_smallest_moq_of_all_volumes_is_unmet():
    row = with_moq_condition("용량별: 100mL 이상 1,000개 · 100mL 미만 3,000개", quantity=999)

    assert row["moq_status"] == "미충족"
    assert "가장 작은 수량 1,000개보다 적습니다" in row["reasons"][0]
    assert "MOQ 적용 조건" in row["items_to_confirm"]


@pytest.mark.parametrize("moq_condition", ["300~500ml 기준만 해당", "50 ㎖ 이상 기준"])
def test_quantity_below_moq_of_some_volumes_needs_check(moq_condition):
    row = with_moq_condition(moq_condition, quantity=999)

    # 공개하지 않은 용량의 MOQ는 모르므로 미충족으로 단정하지 않는다.
    assert row["moq_status"] == "확인 필요"
    assert "가장 작은 수량 1,000개보다 적" in row["reasons"][0]
    assert "30ml" in row["reasons"][0]


@pytest.mark.parametrize("moq_condition", ["용량별: 100mL 이상 1,000개", "300~500ml 기준만 해당"])
@pytest.mark.parametrize(("quantity", "order"), [(999, ["F", "A"]), (1000, ["A", "F"])])
def test_quantity_below_moq_by_volume_is_last(moq_condition, quantity, order):
    rows = {row.name[-1]: row for row in load_sample()}
    by_volume = rows["A"].model_copy(update={"moq_condition": moq_condition})
    with TestClient(build_app([by_volume, rows["F"]], "recorded")) as test_client:
        assert list(candidates(test_client, quantity=quantity)) == order


def test_conflicting_moq_is_not_reported_as_unpublished():
    condition = "MOQ 확인 필요: 공식 페이지에 300개부터와 1,000개부터가 함께 있음"
    row = with_moq_condition(condition, quantity=500, public_moq=None)

    assert row["moq_status"] == "확인 필요"
    assert row["reasons"][0] == "공개된 MOQ가 서로 달라 확인이 필요합니다."
    assert "MOQ" in row["items_to_confirm"]


def test_moq_by_volume_with_undecided_volume():
    row = with_moq_condition("100mL 이상 1,000개", volume_ml=None)

    assert row["moq_status"] == "확인 필요"
    assert "미정" in row["reasons"][0]
    assert "None" not in row["reasons"][0]


@pytest.mark.parametrize(("quantity", "status"), [(999, "미충족"), (1000, "충족")])
def test_other_moq_condition_is_reported(quantity, status):
    row = with_moq_condition("프리몰드 용기 기준 · 디자인 용기 5,000개", quantity=quantity)

    assert row["moq_status"] == status
    assert "MOQ 적용 조건" in row["items_to_confirm"]
    assert "적용 조건" in row["reasons"][1]


@pytest.mark.parametrize("quantity", [999, 1000, 5000])
@pytest.mark.parametrize(
    "moq_condition", ["토너·앰플·세럼 기준", "세럼 기준", "토너·세럼 기준 · 일정 문의 필요"]
)
def test_moq_of_other_formulations_needs_check(moq_condition, quantity):
    row = with_moq_condition(moq_condition, product_type="크림", quantity=quantity)

    assert row["moq_status"] == "확인 필요"
    assert "크림에 맞는 수량을 확인" in row["reasons"][0]
    assert "MOQ 적용 조건" in row["items_to_confirm"]


@pytest.mark.parametrize(
    "moq_condition",
    # 그 제형이 들어 있거나, 제형이 아닌 기준이거나, 뒤에 다른 품목의 수량을 덧붙인 문구
    ["토너·크림 기준", "일반 용기 기준 · 튜브 10,000개", "제품 기준", "1,000개부터 · 세럼 기준"],
)
def test_moq_of_same_or_unnamed_formulation_is_compared(moq_condition):
    assert with_moq_condition(moq_condition, product_type="크림")["moq_status"] == "충족"


def test_plain_moq_has_no_extra_condition(client):
    rows = candidates(client)

    # E는 내부 메모를 뺀 문구가 '100개부터'다. D·H는 MOQ가 없어 'MOQ'만 묻는다.
    assert all("MOQ 적용 조건" not in rows[name]["items_to_confirm"] for name in "ABCDEFH")


def test_small_batch_notice_is_not_treated_as_moq(client):
    rows = candidates(client, quantity=100)
    row = rows["H"]

    # A는 MOQ가 공개된 곳, D는 MOQ도 소량 안내도 없는 곳이다.
    assert [rows[name]["small_batch_notice"] for name in "HAD"] == [True, False, False]

    assert row["moq_status"] == "확인 필요"
    assert row["public_moq"] is None
    assert "MOQ" in row["items_to_confirm"]
    assert "소량 생산 안내" in row["reasons"][0]


def test_small_batch_notice_does_not_outrank_product_type():
    rows = {row.name[-1]: row for row in load_sample()}
    cream_only = rows["H"].model_copy(update={"formulations": "크림"})
    with TestClient(build_app([cream_only, rows["D"]], "recorded")) as test_client:
        assert list(candidates(test_client)) == ["D", "H"]


@pytest.mark.parametrize(
    ("stored", "shown"),
    [
        ("[제조업 등록·CGMP 미확인 · false는 모름] 100개부터", "100개부터"),
        ("[제조업 등록·CGMP 미확인 · false는 모름]", None),
        ("[토너] 500개부터", "[토너] 500개부터"),
        (None, None),
    ],
)
def test_internal_note_is_hidden(stored, shown):
    row = load_sample()[0].model_copy(update={"moq_condition": stored})
    with TestClient(build_app([row], "recorded")) as test_client:
        assert candidates(test_client)["A"]["moq_condition"] == shown


def test_toner_pad_is_not_toner(client):
    rows = candidates(client, product_type="토너")

    assert rows["A"]["product_type_status"] == "확인"
    assert rows["E"]["product_type_status"] == "확인 필요"


@pytest.mark.parametrize(
    ("formulations", "status", "reason"),
    [
        ("토너·세럼", "확인", "공개된 가능 제형: 세럼(에센스·앰플 포함)"),
        # 넓게 적은 곳도 있어 못 만든다고 단정하지 않는다.
        ("기초·크림", "확인 필요", "공개된 가능 제형에 세럼 표기가 없습니다."),
        (None, "확인 필요", "가능 제형이 공개되지 않았습니다."),
    ],
)
def test_unlisted_and_unpublished_formulations_are_distinguished(formulations, status, reason):
    row = load_sample()[0].model_copy(update={"formulations": formulations})
    with TestClient(build_app([row], "recorded")) as test_client:
        candidate = candidates(test_client)["A"]

    assert candidate["product_type_status"] == status
    assert candidate["formulations"] == formulations
    assert [text for text in candidate["reasons"] if "제형" in text] == [reason]


def test_only_serum_reason_mentions_essence_and_ampoule(client):
    assert "공개된 가능 제형: 토너 포함" in candidates(client, product_type="토너")["A"]["reasons"]


def test_response_keeps_version_and_marks_sample(client):
    body = client.post(f"{BASE}/recommendations", json=snapshot(3, product_type="Serum")).json()

    assert body["condition_version"] == 3
    assert body["conditions"]["product_type"] == "세럼"
    assert body["data_mode"] == "sample"
    assert draft(client).json()["data_mode"] == "sample"


@pytest.mark.parametrize("data_mode", ["recorded", "sample"])
def test_given_rows_keep_their_data_mode(data_mode):
    with TestClient(build_app(load_sample()[:1], data_mode)) as test_client:
        body = test_client.post(f"{BASE}/recommendations", json=snapshot()).json()

    assert body["data_mode"] == data_mode
    assert len(body["candidates"]) == 1


def test_changed_conditions_need_review(client):
    body = review(client, snapshot(1), snapshot(2, quantity=500, market_country="US")).json()

    assert body["needs_review"] is True
    assert body["changed_items"] == [
        {"field": "market_country", "label": "판매 국가", "before": "일본", "after": "미국"},
        {"field": "quantity", "label": "희망 생산 수량", "before": "1,000개", "after": "500개"},
    ]


def test_every_condition_is_compared(client):
    changes = {
        "market_country": "US",
        "product_type": "크림",
        "quantity": None,
        "budget": None,
        "volume_ml": None,
        "launch_date": None,
    }
    body = review(client, snapshot(1), snapshot(2, **changes)).json()

    assert {item["field"] for item in body["changed_items"]} == CONDITIONS.keys()


@pytest.mark.parametrize("current", [snapshot(1), snapshot(3), snapshot(3, product_type="serum")])
def test_same_values_need_no_review(client, current):
    body = review(client, snapshot(1), current).json()

    assert body["needs_review"] is False
    assert body["changed_items"] == []


@pytest.mark.parametrize("current", [snapshot(1), snapshot(2, quantity=500)])
def test_inconsistent_versions_are_rejected(client, current):
    assert review(client, snapshot(2), current).status_code == 422


def test_inquiry_contains_conditions_and_official_link(client):
    body = draft(client).json()

    assert body["subject"] == "[생산 문의] 보습 세럼 (세럼)"
    for text in ("일본", "1,000개", "1,500만원", "30ml", "2027-06-01"):
        assert text in body["body"]
    assert body["official_inquiry_url"] == "https://example.com/manufacturer-1"
    assert "@" not in body["body"]


def test_empty_conditions_are_undecided(client):
    empty = {"market_country": "JP", "product_type": "세럼"}
    body = draft(client, conditions=empty).json()["body"]

    assert body.count("미정") == 4
    assert "None" not in body


def test_subject_stays_on_one_line(client):
    subject = draft(client, product_name="세럼\r\nBcc: someone").json()["subject"]

    assert "\n" not in subject and "\r" not in subject


def test_partner_inquiry_asks_for_actual_manufacturer(client):
    question = "실제로 생산하는 제조사가 어디인지"

    assert f"1. {question}" in draft(client, manufacturer_id=7).json()["body"]
    assert question not in draft(client).json()["body"]


@pytest.mark.parametrize("manufacturer_id", [9, 99])
def test_inquiry_only_for_listed_companies(client, manufacturer_id):
    assert draft(client, manufacturer_id=manufacturer_id).status_code == 404


@pytest.mark.parametrize("changes", [{"product_type": "선크림"}, {"quantity": 0}, {"budget": -1}])
def test_invalid_conditions_are_rejected(client, changes):
    assert client.post(f"{BASE}/recommendations", json=snapshot(**changes)).status_code == 422


@pytest.mark.parametrize("country", ["CA", "ZZ"])
def test_countries_out_of_service_are_rejected(client, country):
    response = client.post(f"{BASE}/recommendations", json=snapshot(market_country=country))

    assert response.status_code == 422
    assert "15개국" in response.json()["detail"][0]["msg"]
    assert review(client, snapshot(1), snapshot(2, market_country=country)).status_code == 422
    assert draft(client, **snapshot(market_country=country)).status_code == 422


def test_service_countries_are_accepted(client):
    assert len(COUNTRY_NAMES) == 15
    for code, name in COUNTRY_NAMES.items():
        response = draft(client, **snapshot(market_country=code.lower()))
        assert f"- 판매 국가: {name}" in response.json()["body"]


def test_product_type_error_lists_shared_names(client):
    response = client.post(f"{BASE}/recommendations", json=snapshot(product_type="선크림"))

    assert all(name in response.json()["detail"][0]["msg"] for name in PRODUCT_TYPES)


def test_contact_columns_are_rejected():
    row = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))["manufacturers"][0]

    with pytest.raises(ValidationError):
        Manufacturer.model_validate({**row, "phone": "02-000-0000"})


# ── DB에서 읽기 ──


def use_rows(monkeypatch, rows):
    """DB 대신 rows를 돌려주는 연결을 끼운다."""

    @contextmanager
    def cursor(**_):
        yield SimpleNamespace(execute=lambda _sql: SimpleNamespace(fetchall=lambda: rows))

    @contextmanager
    def connection(_url):
        yield SimpleNamespace(cursor=cursor)

    monkeypatch.setattr(source, "read_only_connection", connection)
    monkeypatch.setenv(DATABASE_URL_ENV, "postgresql://unused")


def test_app_reads_manufacturers_from_db(monkeypatch):
    use_rows(monkeypatch, [row.model_dump() for row in load_sample()])
    with TestClient(create_app()) as test_client:
        body = test_client.post(f"{BASE}/recommendations", json=snapshot()).json()

    assert body["data_mode"] == "recorded"
    assert body["candidates"] and body["partners"]


def test_masked_inquiry_url_is_returned_as_null(monkeypatch):
    rows = [{**row.model_dump(), "official_inquiry_url": "비공개"} for row in load_sample()]
    use_rows(monkeypatch, rows)
    with TestClient(create_app()) as test_client:
        body = test_client.post(f"{BASE}/recommendations", json=snapshot()).json()
        inquiry = draft(test_client)

    listed = body["candidates"] + body["partners"]
    assert listed and all(row["official_inquiry_url"] is None for row in listed)
    assert inquiry.status_code == 200
    assert inquiry.json()["official_inquiry_url"] is None


def test_app_without_db_address_does_not_use_sample(monkeypatch):
    monkeypatch.delenv(DATABASE_URL_ENV, raising=False)

    with pytest.raises(RuntimeError, match=DATABASE_URL_ENV):
        create_app()


@pytest.mark.parametrize("vendor_types", [[], ["중개·협업"]])
def test_db_without_manufacturers_stops_the_server(monkeypatch, vendor_types):
    rows = [row.model_dump() for row in load_sample() if row.vendor_type in vendor_types]
    use_rows(monkeypatch, rows)

    with pytest.raises(RuntimeError, match="적재"):
        create_app()


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("official_inquiry_url", "없음"),
        ("official_inquiry_url", ""),
        ("vendor_type", "공장"),
        ("public_moq", 0),
    ],
)
def test_malformed_db_value_stops_the_server(monkeypatch, column, value):
    rows = [row.model_dump() for row in load_sample()]
    rows[0][column] = value
    use_rows(monkeypatch, rows)

    with pytest.raises(ValidationError, match=column):
        create_app()


def test_real_data_recommendation(real_client):
    body = real_client.post(f"{BASE}/recommendations", json=snapshot()).json()
    everyone = body["candidates"] + body["partners"]

    assert body["data_mode"] == "recorded"
    assert body["candidates"] and body["partners"]
    assert not any("false는 모름" in (row["moq_condition"] or "") for row in everyone)
    # 전처리의 머리말이 바뀌면 small_batch_notice가 모두 false가 되므로 여기서 알 수 있게 한다.
    assert any(row["small_batch_notice"] for row in body["candidates"]), SMALL_BATCH_PREFIX


def test_real_data_inquiry_draft(real_client):
    first = real_client.post(f"{BASE}/recommendations", json=snapshot()).json()["candidates"][0]
    body = draft(real_client, manufacturer_id=first["manufacturer_id"]).json()

    assert body["data_mode"] == "recorded"
    assert body["official_inquiry_url"] == first["official_inquiry_url"]
