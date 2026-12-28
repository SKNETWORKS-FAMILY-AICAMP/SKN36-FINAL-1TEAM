"""피치 레이더 시연용 목업 조회 API(TL-10). 공통 앱에 붙어 있고 따로 켤 수도 있다."""

from pathlib import Path as FilePath
from typing import Annotated, cast

from fastapi import APIRouter, FastAPI, HTTPException, Path, Request

from backend.app.domains.ingredients.catalog import PRODUCT_TYPE_ERROR, product_type_code
from backend.app.domains.market.exports import to_iso3
from backend.app.domains.radar.mock_data import (
    RADAR_MOCK_PATH,
    RadarMarket,
    RadarMarketList,
    RadarMock,
    load_radar_mock,
)

router = APIRouter(prefix="/api/radar", tags=["피치 레이더 시연 데이터 (TL-10)"])

CountryCode = Annotated[
    str, Path(pattern=r"^[A-Za-z]{2,3}$", description="국가 코드 2글자(US) 또는 3글자(USA)")
]
ProductTypeName = Annotated[
    str, Path(description="세럼·토너·크림·클렌저 또는 serum·toner·cream·cleanser")
]


def get_radar_mock(request: Request) -> RadarMock:
    return cast(RadarMock, request.app.state.radar_mock)


@router.get("/markets")
def markets(request: Request) -> RadarMarketList:
    return get_radar_mock(request).index


@router.get("/markets/{country}/{product_type}")
def market(country: CountryCode, product_type: ProductTypeName, request: Request) -> RadarMarket:
    product = product_type_code(product_type)
    if product is None:
        raise HTTPException(status_code=422, detail=PRODUCT_TYPE_ERROR)
    found = get_radar_mock(request).markets.get((to_iso3(country), product))
    if found is None:
        raise HTTPException(status_code=404, detail="이 국가의 피치 레이더 시연 데이터가 없습니다.")
    return found


def attach_data(app: FastAPI, mock: RadarMock) -> None:
    app.state.radar_mock = mock


def create_app(mock_path: FilePath = RADAR_MOCK_PATH) -> FastAPI:
    app = FastAPI(title="FIT:CH 피치 레이더 시연 API (TL-10)")
    # 목업은 서버를 켤 때 한 번 읽는다. 목업을 다시 만들면 서버도 다시 켠다.
    attach_data(app, load_radar_mock(mock_path))
    app.include_router(router)
    return app
