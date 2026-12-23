"""피치 레이더 시연용 목업 조회 API(TL-10). 랩실 서버와 따로 실행한다."""

from pathlib import Path as FilePath
from typing import Annotated, cast

from fastapi import APIRouter, FastAPI, HTTPException, Path, Request

from backend.app.domains.ingredients.catalog import PRODUCT_TYPES
from backend.app.domains.radar.mock_data import (
    ISO2_TO_ISO3,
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
    name = product_type.strip()
    product = PRODUCT_TYPES.get(name, name.casefold())
    if product not in PRODUCT_TYPES.values():
        raise HTTPException(status_code=422, detail="제품 유형은 세럼·토너·크림·클렌저입니다.")
    code = country.upper()
    found = get_radar_mock(request).markets.get((ISO2_TO_ISO3.get(code, code), product))
    if found is None:
        raise HTTPException(status_code=404, detail="이 국가의 피치 레이더 시연 데이터가 없습니다.")
    return found


def create_app(mock_path: FilePath = RADAR_MOCK_PATH) -> FastAPI:
    app = FastAPI(title="FIT:CH 피치 레이더 시연 API (TL-10)")
    # 목업은 서버를 켤 때 한 번 읽는다. 목업을 다시 만들면 서버도 다시 켠다.
    app.state.radar_mock = load_radar_mock(mock_path)
    app.include_router(router)
    return app
