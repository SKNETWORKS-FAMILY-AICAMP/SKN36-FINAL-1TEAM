# 시장 조회 API (TL-06 시장 지표 · TL-07 수출 실적·예측)

담당: 강민지. 예측을 만드는 쪽은 `ml/export_forecast/`(임성경)이다. 관련 이슈: #34

진출 추천, 마케팅 리포트, 시장 화면이 같은 시장 지표와 수출 실적·예측을 쓰도록 국가별로 돌려준다.

## 실행

DB는 `data/pipelines/preprocessing/README.md` 맨 위 '받은 DB 파일 복원'으로 준비한다. 저장소 맨 위 폴더에서 실행한다.

**DB에 수출 예측이 들어 있어야 한다.** 예측을 넣기 전에 만든 DB 파일이면 서버는 켜지지만 모든 국가의 `forecast_status`가 `unavailable`이고, 실데이터 테스트(`test_real_data_every_country`)가 실패한다. 이때는 예측이 든 DB 파일을 데이터 담당자(강민지)에게 새로 받거나, 예측 CSV가 있으면 같은 문서의 '수출 예측 적재'를 실행하고 서버를 다시 켠다.

```powershell
$env:FITCH_DATABASE_URL = "postgresql://postgres:localtest@127.0.0.1:55432/fitch"
uv run --group backend uvicorn backend.app.domains.market.api:create_app --factory --host 127.0.0.1 --port 8002
```

`http://127.0.0.1:8002/docs`에서 직접 불러 볼 수 있다. DB는 서버를 켤 때 한 번 읽으므로 다시 적재하면 서버도 다시 켠다. `price_bands` 표(#62)가 없는 예전 DB에서는 서버가 켜지지 않으니 최신 설계 SQL로 다시 만들고 적재한다.

## TL-07 수출 실적·예측

`GET /api/market/exports/{국가 코드}` — `JP`와 `JPN` 둘 다 된다. 응답의 국가 코드는 3글자다.

기간은 선택이다. `?start_month=2025-12&end_month=2026-11`처럼 `YYYY-MM`으로 보내며 양 끝 달을 포함한다. 생략하면 전체 기간(실적과 예측)을 준다. 형식이 틀리거나 시작이 끝보다 늦으면 422다. 기간은 `rows`만 거른다.

| 필드 | 뜻 |
|---|---|
| `country`, `country_name` | 국가 코드, 한글 이름 |
| `unit` | 금액 단위. `usd_k` = 천 달러 |
| `actual_status`, `forecast_status` | `available` 또는 `unavailable`(없음). 그 나라에 쓸 수 있는 자료가 있는지를 뜻하며 요청한 기간과 상관없다 |
| `rows` | 월별 행. 팀이 합의한 7열 `country, month, actual, pred, model_version, base_period, created_at` 뒤에 예측 구간 `pred_low`(하한), `pred_high`(상한)를 붙였다 |
| `sources` | 출처. `source_id`(DB 번호), `name`(이름), `attribution`(화면에 보여 줄 문구) |

- 실적 행은 `actual`만, 예측 행은 `pred`, 예측 구간, 모델 정보만 있다. `base_period`는 예측에 쓴 마지막 실적 월, `created_at`은 예측을 만든 시각(UTC)이다.
- 예측은 공식 예측인 MA3만 준다. 최근 3개월 평균이라 1~3개월 값이 같다. 화면 문구는 `ml/WORKLOG.md`의 '화면 연결 방침'을 따른다.
- 예측이 없거나, 기준월이 마지막 실적 월과 다르거나, 예측값이 지금 DB의 최근 3개월 실적 평균과 다르면(실적이 정정된 경우) `forecast_status`가 `unavailable`이다. 다른 값으로 채우지 않는다. 뺀 나라는 서버 로그에 경고로 남는다.
- 실적을 다시 적재했으면 예측도 다시 적재하고 서버를 다시 켠다(`data/pipelines/preprocessing/README.md`의 '수출 예측 적재').
- 한국은 수출 대상국이 아니어서 실적과 예측이 모두 `unavailable`이다. 서비스 15개국이 아니면 404다.
- 금액은 관세청 HS 3304991000(기초화장품) 수출액이다. 특정 제품 판매량이나 창업자 매출로 표현하지 않는다.
- 예측 구간은 시장 분석 화면(S03)에 보여 준다(2026-12-24 결정). 실적 달은 `null`이고, 구간 없이 적재한 옛 예측도 `null`이다.
- 예측 구간을 보여 줄 때는 이 안내를 함께 표시한다: "과거 예측 오차의 10~90% 범위이며, 앞으로의 실적이 이 안에 들 확률은 확인되지 않았습니다."
- 나라별 하한·상한을 더해 여러 나라의 합계 구간으로 쓰지 않는다. 지금 구간은 14개국에 같은 비율을 쓴 방식이며, 나라별 방식으로 바꿀지는 ML 담당과 확인 중이다.

## TL-06 시장 지표

`GET /api/market/indicators/{국가 코드}?product_type=세럼` — `product_type`은 선택이다. 세럼·토너·크림·클렌저 또는 `serum`·`toner`·`cream`·`cleanser`를 받는다. 고르면 검색 관심도, 제품 유형별 판매 비중, 가격대만 그 유형으로 좁히고, 수출과 피부 고민은 그대로다(제품 유형별로 나뉘지 않은 자료다).

여섯 지표마다 `status`, `unit`, `period_start`, `period_end`, `sources`(출처 표시 문구 포함)를 함께 준다. 자료가 없으면 `status`가 `unavailable`이고 값은 비어 있다.

| 필드 | 내용 | 계산 |
|---|---|---|
| `exports` | 월별 수출액, 최근 12개월 합계, 최근 3개월 증감률 | 월별 `yoy_pct`는 전년 같은 달, `recent_3m_yoy_pct`는 전년 같은 3개월 합계와 비교(%) |
| `search_interest` | 제품 유형별 검색 관심도, 순위, 월별 추이 | 주 값을 월 평균으로 바꿈(주 시작일 기준, 끝나지 않은 달 제외). `yoy_change_points`는 전년 같은 3개월과의 차이(점) |
| `needs` | 피부 고민 7종 관심도 | `ratio_to_average` = 국가 값 ÷ 한국을 뺀 14개국 평균 |
| `tiktok_share` | TikTok Shop 판매 비중(%, 매출이 아니라 판매량 기준) | 전처리에서 계산한 가공 지표 |
| `tiktok_price` | 제품 유형별 가격대(아래쪽·가운데·위쪽), 상품 수, 상점 수 | `price_bands` 표 그대로. `unit`은 현지 통화 |
| `reviews` | TikTok Shop 리뷰의 만족·불만 주제, 글 수, 상품 수 | `review_topics` 표(#165). 비율 = 그 주제를 말한 글 ÷ 그 나라·유형의 글 |

`tiktok_price.items`의 `reliability`:

| 값 | 표의 상태 | 쓰는 법 |
|---|---|---|
| `usable` | 사용 가능 | 가격 전략의 근거로 쓴다 |
| `few_products` | 참고(상품 적음) | 상품 수와 함께 참고로만 보여 준다 |
| `one_shop` | 참고(상점 치우침) | 한 상점이 절반을 넘는다. 시장 가격대라고 쓰지 않는다 |
| `insufficient` | 자료 부족 | 가격이 비어 있다. 0이 아니라 `확인 필요`로 보여 준다 |

검색 관심도의 최근 3개월 중 빈 달이 있으면 그 유형의 `recent_3m_avg`와 같은 묶음의 `rank`가 모두 비어 있다. 다른 나라와 다른 지표는 그대로다. 한 묶음에서 1~3위를 보려면 `product_type` 없이 부른다.

쓸 때 지킬 것:

- **수출액에는 클렌저가 없다.** HS 3304991000에는 클렌저(HS 3401300000)가 들어 있지 않다. `exports.excluded_product_types`로 알려 주며, 클렌저 시장의 근거로 쓰지 않는다.
- **검색 관심도는 나라끼리 비교하지 않는다.** 나라와 검색어 묶음마다 최고점이 100이다. `groups`의 `en`(15개국)과 `local`(현지어, 10개국)도 기준이 다르므로 섞거나 평균 내지 않는다. 나라 비교는 `exports`로 한다.
- 피부 고민은 같은 고민 안에서만 나라끼리 비교한다. 고민끼리는 `value`가 아니라 `ratio_to_average`로 본다.
- `beauty_top10_categories`(뷰티 상위 10개 카테고리 안의 비중)와 `skincare_top50_product_types`(스킨케어 상위 50개 제품 안의 비중)는 분모가 달라 더하거나 비교하지 않는다. FastMoss 자료는 RAG와 학습에 쓰지 않는다.
- **가격대는 TikTok Shop 인기 상품의 가격이며 그 나라 전체 시장 가격이 아니다.** 용량을 맞추지 않았고 통화도 달라 나라끼리 비교하지 않는다. 화면에는 `product_count`와 출처를 함께 표시한다.
- **리뷰는 TikTok Shop 글이며 그 나라 소비자 전체의 의견이 아니다.** 원문은 주지 않는다. 언급이 5건보다 적은 주제와 배송·판매자 평가는 뺐고, 한 글이 여러 주제에 들어가 비율을 더해도 100이 아니다. `top_product_pct`가 높으면 한 상품의 평가에 가깝다. 피부 고민 검색 관심도와 섞지 않는다.
- 리뷰 표가 없는 예전 DB나 조회 권한이 없는 계정에서도 서버가 켜지고 `reviews`만 `unavailable`이다.
- 한국은 `exports`, `tiktok_share`, `tiktok_price`, `reviews`가 `unavailable`이다.

요구사항 정의서 TL-06 가운데 아직 주지 않는 것은 응답의 `not_provided`에 항목과 이유가 있다. 그 나라에 자료가 없다는 뜻인 `unavailable`과 다르다.

- TikTok 상위 상품: 상품 원자료 대신 가공 지표만 준다.
- 해외 판매가: DB에 없다.

DB에 있는 시장 규모는 단위가 추정이고 TL-06 출력 항목이 아니어서 뺐다.

### 시장 화면 묶음

`GET /api/market/overview` — 시장 화면은 15개국 자료를 한 번에 쓰므로 나라마다 부르지 않게 묶어 준다. 값은 다른 주소가 주는 것과 같다.

| 필드 | 내용 |
|---|---|
| `comparison` | 아래 '국가 비교'(14개국)와 같은 응답 |
| `countries.{2글자 코드}.indicators` | `GET /api/market/indicators/{국가 코드}`와 같은 응답 |
| `countries.{2글자 코드}.exports` | `GET /api/market/exports/{국가 코드}`와 같은 응답 |

### 국가 비교

`GET /api/market/indicators?countries=JP&countries=US` — `countries`를 생략하면 시장 분석 14개국이다. 같은 나라를 두 번 보내도 한 번만 세고, 서비스 15개국이 아닌 코드가 있으면 404다.

| 필드 | 내용 |
|---|---|
| `exports.countries` | 나라별 최근 6개월 수출액, 최근 12개월 합계, 최근 3개월 증감률 |
| `exports.total` | 고른 나라의 합계와 증감률, 합계에 들어간 나라(`countries`) |
| `needs.items` | 피부 고민별로 나라의 값과 14개국 평균 대비 배수 |

- 모든 나라를 `exports.period_end` 기준으로 계산한다. 나라마다 마지막 달이 다르면 모두 있는 마지막 달을 쓴다.
- 합계의 증감률은 합계끼리 비교한 값이다. 전년 수출액을 가중치로 쓴 평균과 같다. 나라별 증감률을 단순 평균하지 않는다.
- 수출 자료가 없는 한국은 `unavailable`로 남고 합계에서 빠진다. 합계에 필요한 달이 한 나라라도 비면 합계도 비어 있다.
- 검색 관심도, TikTok 판매 비중, 가격대는 나라끼리 비교할 수 없어 넣지 않았다. 나라를 고른 뒤 위의 국가별 주소로 본다.
