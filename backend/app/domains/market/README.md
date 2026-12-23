# 시장 조회 API (TL-07 수출 실적·예측)

담당: 강민지. 예측을 만드는 쪽은 `ml/export_forecast/`(임성경)이다. 관련 이슈: #34

진출 추천, 마케팅 리포트, 시장 화면이 같은 수출 실적과 예측을 쓰도록 국가별로 돌려준다.

## 실행

DB는 `data/pipelines/preprocessing/README.md` 맨 위 '받은 DB 파일 복원'으로 준비한다. 저장소 맨 위 폴더에서 실행한다.

**DB에 수출 예측이 들어 있어야 한다.** 예측을 넣기 전에 만든 DB 파일이면 서버는 켜지지만 모든 국가의 `forecast_status`가 `unavailable`이고, 실데이터 테스트(`test_real_data_every_country`)가 실패한다. 이때는 예측이 든 DB 파일을 데이터 담당자(강민지)에게 새로 받거나, 예측 CSV가 있으면 같은 문서의 '수출 예측 적재'를 실행하고 서버를 다시 켠다.

```powershell
$env:FITCH_DATABASE_URL = "postgresql://postgres:localtest@127.0.0.1:55432/fitch"
uv run --group backend uvicorn backend.app.domains.market.api:create_app --factory --host 127.0.0.1 --port 8002
```

`http://127.0.0.1:8002/docs`에서 직접 불러 볼 수 있다. DB는 서버를 켤 때 한 번 읽으므로 다시 적재하면 서버도 다시 켠다.

## 요청과 응답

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
