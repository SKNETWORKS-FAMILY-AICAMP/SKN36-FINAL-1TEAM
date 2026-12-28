# 피치 레이더 조회 API (TL-10)

담당: 강민지. 관련 이슈: #75, 목업: #25

피치 레이더 화면(UI-38~40, UI-43)에 **시연용 목업**을 돌려준다. 실제 판매·재고·평점이 아니며, 화면에 '시연 데이터'를 표시해야 한다. 값의 근거와 계산식은 [목업 README](../../../../data/pipelines/radar_mock/README.md)에 있다.

## 실행

공통 앱에 붙어 있다. 공통 앱에서 쓰는 방법은 [백엔드 README](../../../README.md)의 "참조 자료 API"에 있다. 따로 켤 때는 DB 없이 저장소 맨 위 폴더에서 실행한다.

```powershell
uv run --group backend uvicorn backend.app.domains.radar.api:create_app --factory --host 127.0.0.1 --port 8003
```

`http://127.0.0.1:8003/docs`에서 직접 불러 볼 수 있다. `data/fixtures/radar/pitch_radar_mock.json`은 서버를 켤 때 한 번 읽으므로 목업을 다시 만들면 서버도 다시 켠다. 파일이 없거나 형식이 다르면 서버가 켜지지 않는다. 시장마다 상황과 주차가 기준 시장과 같은지, 재고·평점·점수가 범위 안인지도 이때 확인한다.

## API

| 주소 | 내용 |
|---|---|
| `GET /api/radar/markets` | 고를 수 있는 시장 56개(14개국 × 제품 유형 4가지) |
| `GET /api/radar/markets/{국가 코드}/{제품 유형}` | 고른 시장의 상황 3개와 8주 값. 예: `/api/radar/markets/US/serum` |

- 국가 코드는 `US`와 `USA` 둘 다 된다. 제품 유형은 세럼·토너·크림·클렌저 또는 `serum`·`toner`·`cream`·`cleanser`를 받는다.
- 목업에 없는 국가(한국 포함)는 404, 네 가지가 아닌 제품 유형과 형식이 틀린 국가 코드는 422다. 다른 시장 값으로 채우지 않는다.

시장 하나의 응답:

| 필드 | 뜻 |
|---|---|
| `is_mock`, `notice` | 시연 데이터 표시(항상 `true`)와 안내 문구 |
| `market_id`, `country_iso3`, `country_name`, `product_type`, `product_type_name` | 시장 |
| `product_name`, `channel`, `event` | 시연용 제품 이름, 채널, 그 나라 쇼핑 행사와 날짜 |
| `units` | 필드별 단위 |
| `reorder` | 최소 주문 수량(MOQ)과 납기. 해상 운송일은 고른 나라 값 |
| `borrowed_assumptions` | 그 시장 근거가 없어 기준 시장(미국 세럼) 값을 그대로 쓴 설정 |
| `score_guide` | 레이더 지표 5개의 계산 설명. `status`가 `제안`이면 팀 확정 전 |
| `scenarios` | 정상·경쟁 제품 출시·행사 시즌. 각각 8주 값(`weeks`), 8주차 카드와 레이더 값(`summary`), 행사·출시 주차(`events`, 날짜 `dates`는 쇼핑 행사만 있고 경쟁 제품 출시는 빈 목록) |

## 한계

- TL-10의 입력은 프로젝트·상황·기간이지만, 이 API는 프로젝트의 국가와 제품 유형으로 부르고 상황 3개와 8주 값을 한 번에 준다. 상황이나 기간을 조건으로 보내도 걸러지지 않으므로 받은 쪽에서 고른다.
- 화면 설계의 앞으로 2주 예측과 검색 관심·마케팅 반응·가격 경쟁력 신호는 목업에 없어 주지 않는다.
- 분포·민감도·검증 결과는 화면에 쓰지 않아 응답에서 뺐다. 필요하면 목업 JSON을 본다.

## 검증

```powershell
uv run --group backend-test pytest backend/tests/test_radar_api.py
uv run ruff check backend
uv run ruff format --check backend
```
