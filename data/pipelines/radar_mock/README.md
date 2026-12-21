# 피치 레이더 시연용 목업 (UI-38~40, UI-43, TL-10)

관련 이슈: #25 · 담당: 강민지. **실제 판매·재고·평점이 아닌 중간발표 시연용 목업**이다. 화면에는 '시연 데이터'를 표시한다(모든 값에 `is_mock: true`).

| 파일 | 내용 |
|---|---|
| `build_radar_mock.py` | 입력값(주간 판매·예측·입고·평점)과 계산식. 실행하면 JSON을 만든다 |
| `../../fixtures/radar/pitch_radar_mock.json` | 화면·API가 읽는 결과 파일 (스크립트로만 고친다) |
| `tests/test_radar_mock.py` | JSON이 식과 요청 조건에 맞는지 검사 |

```powershell
cd data/pipelines/radar_mock
python -X utf8 build_radar_mock.py                       # JSON 다시 만들기 (표준 라이브러리만 사용)
uv run --no-project --with pytest python -m pytest -q tests
```

## 상황 3개 (기간 2026-11-02 ~ 12-27, 8주, 제품 '시연용 세럼 A' · 미국)

| 상황 ID | 이름 | 핵심 |
|---|---|---|
| `radar_normal` | 정상 | 판매가 예측 ±3% 안. 8주차 재고 일수 33.5일 |
| `radar_competitor_launch` | 경쟁 제품 출시 | 6주차 출시(`events`) → 8주차 판매 348 / 예측 535 = **-35.0%** |
| `radar_promo_season` | 행사 시즌 | 행사 4~5주차(`events`의 `start_week`·`end_week`) → 행사 뒤 6·7·8주차 -22.1% · -18.5% · -10.0% |

- 제조사 재발주 납기: `reorder.lead_time_days` = 21일 (시연용 값).
- 주별 값: `sales`, `forecast_sales`, `inbound`(재발주 입고), `stock`(주말 재고), `stock_days`, `vs_forecast_pct`, `rating`, `is_mock`.
- 판매 현황 카드와 레이더는 `summary`(8주차 기준)를 쓴다.

## 계산식

반올림은 모두 **사사오입**(파이썬 `round()`의 오사오입·부동소수점 차이로 화면 값이 달라지지 않게).

| 항목 | 상태 | 식 |
|---|---|---|
| 재고 | 확정 | 지난주 재고 + 입고 - 판매 |
| 재고 일수 | 확정 | 남은 재고 ÷ 주간 예측 판매 × 7 (소수 1자리) |
| 이번 주 예측 대비 % | 제안 | (실제 - 예측) ÷ 예측 × 100 (소수 1자리) |
| 평점 지난달 대비 | 제안 | 최근 4주 주간 평점 평균 - 그 전 4주 평균 (소수 2자리) |
| 재발주 필요 | 제안 | 재고 일수 < 납기 |
| 레이더 5개 지표 (D-15) | 제안 | 아래 표 |

| 레이더 지표 | 식 (0~100 정수) |
|---|---|
| 판매 달성 `sales_achievement` | 8주차 판매 ÷ 예측 × 100, 최대 100 |
| 판매 추세 `sales_trend` | 50 + (최근 4주 판매 합 ÷ 그 전 4주 합 - 1) × 100 |
| 재고 건전성 `stock_health` | 재고 일수 D, 납기 L: D<L → D÷L×100 / L≤D≤2L → 100 / D>2L → 100-(D-2L)÷L×50 |
| 고객 평점 `customer_rating` | (최근 4주 평균 평점 - 1) ÷ 4 × 100 |
| 예측 신뢰도 `forecast_reliability` | 100 - 8주 MAPE(%) |

'제안' 항목은 화면·이상 감지 담당과 확정 전이다. 바뀌면 `build_radar_mock.py`의 함수와 `FORMULAS`를 고치고 JSON을 다시 만든다.
