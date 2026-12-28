"""피치 레이더 조회 API(TL-10): 응답이 목업 JSON과 같고 시연 데이터로 표시되는지 확인한다."""

import json
from copy import deepcopy

import pytest
from fastapi.testclient import TestClient

from backend.app.domains.market.exports import ISO2_TO_ISO3
from backend.app.domains.radar.api import create_app
from backend.app.domains.radar.mock_data import (
    RADAR_MOCK_PATH,
    build_radar_mock,
    load_radar_mock,
)

MOCK = json.loads(RADAR_MOCK_PATH.read_text(encoding="utf-8"))
MARKET_IDS = sorted(MOCK["markets"])
COPIED_FIELDS = (
    "market_id",
    "country_iso3",
    "country_name",
    "product_type",
    "product_type_name",
    "product_name",
    "channel",
    "borrowed_assumptions",
    "scenarios",
)


@pytest.fixture(scope="module")
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


def test_market_list_covers_14_countries_and_4_product_types(client):
    body = client.get("/api/radar/markets").json()

    assert body == {
        "is_mock": True,
        "notice": MOCK["notice"],
        "markets": MOCK["market_index"],
    }
    assert len(body["markets"]) == 14 * 4
    assert {market["country_iso3"] for market in body["markets"]} == (
        set(ISO2_TO_ISO3.values()) - {"KOR"}
    )


@pytest.mark.parametrize("market_id", MARKET_IDS)
def test_every_market_matches_mock_file(client, market_id):
    source = deepcopy(MOCK["markets"][market_id])
    for scenario in source["scenarios"]:
        for event in scenario["events"]:
            event.setdefault("dates", [])
    response = client.get(f"/api/radar/markets/{source['country_iso3']}/{source['product_type']}")

    assert response.status_code == 200
    body = response.json()
    assert {field: body[field] for field in COPIED_FIELDS} == {
        field: source[field] for field in COPIED_FIELDS
    }
    assert body["is_mock"] is True
    assert body["notice"] == MOCK["notice"]
    assert body["units"] == MOCK["units"]
    assert body["event"]["name"] == source["event"]["name"]
    assert body["event"]["demo_days"] == source["event"]["demo_days"]
    assert body["score_guide"] == MOCK["formulas"]["radar"]


def test_lead_time_uses_selected_country_not_reference_market(client):
    germany = client.get("/api/radar/markets/DEU/serum").json()["reorder"]

    # 목업 README의 표: 독일 해상 60일, 납기 112일 (기준 시장 미국은 22일, 74일)
    assert germany["lead_time_breakdown"] == {
        "production_days": 45,
        "ocean_days": 60,
        "customs_inbound_days": 7,
    }
    assert germany["lead_time_days"] == 112
    assert germany["moq_units"] == 1000


@pytest.mark.parametrize("path", ["US/serum", "us/세럼", "usa/SERUM"])
def test_country_and_product_type_spellings(client, path):
    response = client.get(f"/api/radar/markets/{path}")

    assert response.status_code == 200
    assert response.json()["market_id"] == "USA_serum"


@pytest.mark.parametrize(
    ("path", "status_code"),
    [
        ("KR/serum", 404),
        ("KOR/serum", 404),
        ("CAN/serum", 404),
        ("USA/선크림", 422),
        ("U1/serum", 422),
        ("USAA/serum", 422),
    ],
)
def test_missing_market_is_an_error(client, path, status_code):
    assert client.get(f"/api/radar/markets/{path}").status_code == status_code


def _not_mock(data):
    data["is_mock"] = False


def _week_not_mock(data):
    data["markets"]["USA_serum"]["scenarios"][0]["weeks"][0]["is_mock"] = False


def _missing_market(data):
    del data["markets"]["USA_serum"]


def _different_lead_time(data):
    data["markets"]["USA_serum"]["scenarios"][0]["summary"]["lead_time_days"] += 1


def _empty(data):
    data["markets"] = {}
    data["market_index"] = []


def _listed_twice(data):
    data["market_index"].append(data["market_index"][0])


def _other_market_inside(data):
    data["markets"]["USA_serum"] = deepcopy(data["markets"]["DEU_serum"])


def _same_place_under_two_ids(data):
    extra = {"market_id": "USA_serum_2"}
    data["markets"]["USA_serum_2"] = deepcopy(data["markets"]["USA_serum"]) | extra
    listed = next(ref for ref in data["market_index"] if ref["market_id"] == "USA_serum")
    data["market_index"].append(listed | extra)


def _scenario(data):
    return data["markets"]["DEU_serum"]["scenarios"][0]


def _missing_scenario(data):
    data["markets"]["DEU_serum"]["scenarios"].pop()


def _repeated_scenario(data):
    data["markets"]["DEU_serum"]["scenarios"].append(deepcopy(_scenario(data)))


def _missing_last_week(data):
    _scenario(data)["weeks"].pop()


def _shorter_than_other_markets(data):
    _scenario(data)["weeks"].pop()
    _scenario(data)["summary"]["week"] -= 1


def _weeks_out_of_order(data):
    _scenario(data)["weeks"].reverse()


def _skipped_calendar_week(data):
    _scenario(data)["weeks"][-1]["week_start"] = "2027-12-31"


def _no_weeks(data):
    _scenario(data)["weeks"] = []


def _negative_stock(data):
    _scenario(data)["weeks"][0]["stock"] = -1


def _rating_over_five(data):
    _scenario(data)["weeks"][0]["rating"] = 5.1


def _score_over_100(data):
    _scenario(data)["summary"]["radar"]["sales_trend"] = 101


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (_not_mock, "is_mock"),
        (_week_not_mock, "is_mock"),
        (_missing_market, "시장 목록과 시장별"),
        (_different_lead_time, "납기"),
        (_empty, "시장 목록과 시장별"),
        (_listed_twice, "시장 목록과 시장별"),
        (_other_market_inside, "시장 목록과 내용"),
        (_same_place_under_two_ids, "국가와 제품 유형이 같은"),
        (_missing_scenario, "기준 시장과"),
        (_repeated_scenario, "겹칩니다"),
        (_missing_last_week, "마지막 주"),
        (_shorter_than_other_markets, "기준 시장과"),
        (_weeks_out_of_order, "이어지지"),
        (_skipped_calendar_week, "이어지지"),
        (_no_weeks, "이어지지"),
        (_negative_stock, "stock"),
        (_rating_over_five, "rating"),
        (_score_over_100, "sales_trend"),
    ],
)
def test_broken_mock_stops_startup(change, reason):
    data = deepcopy(MOCK)
    change(data)

    with pytest.raises(ValueError, match=reason):
        build_radar_mock(data)


@pytest.mark.parametrize("text", ["", "{", "[]", "{}"])
def test_unreadable_file_names_the_file(tmp_path, text):
    path = tmp_path / "broken.json"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ValueError, match="broken.json"):
        load_radar_mock(path)


def test_missing_file_stops_startup(tmp_path):
    with pytest.raises(FileNotFoundError):
        create_app(tmp_path / "none.json")
