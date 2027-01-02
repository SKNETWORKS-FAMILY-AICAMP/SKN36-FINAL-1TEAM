# 시장 지표(TL-06)와 제조사(TL-09) 조회

> 이슈 #239. 조회 부분만 있다. Django·화면·Agent 연결은 아직이다. [Agent 실행 문서](agent-run-v1.md)는 시장·제조사 값의 형식을 이 문서에 맡긴다. 수출 실적·예측(TL-07)은 [23번 문서](../architecture/integrated-erd/23-export-forecast-contract.md#조회-api-tl-07)에 있다.

Django만 내부 키(`X-Internal-Key`)로 부른다. Agent는 같은 함수를 직접 쓴다. 읽기만 하고 저장하지 않는다.

| 주소 | 함수 | 내용 |
|---|---|---|
| `GET /internal/market/export-comparison` | `read_export_comparison()` | 14개국 최근 6개월 수출액(USD), 순위, 최근 3개월 전년 대비 증감률 |
| `GET /internal/market/sales-share/{국가}` | `read_sales_share()` | 제품 유형별 판매량 비중과 상품 수 |
| `GET /internal/manufacturers?product_type=serum&quantity=1000` | `find_manufacturers()` | 제조사 후보 전체를 추천 순서로. `quantity`는 생략할 수 있다 |

값이 틀리면 422, 판매 대상 국가가 아니면 404, DB를 읽지 못하면 503이다.

## 공개 전 확인

`sources[].allow_display`가 `true`가 아니면 이용 조건을 확인하지 않은 자료다. 지금은 모두 `null`이다.

- **판매 비중은 FastMoss 이용 조건을 확인하기 전에 화면에 공개하지 않는다.** API가 막아 주지 않으므로 화면을 만들 때 이 값을 확인한다.
- 제조사 응답에는 실제 업체명이 들어 있다. 공개 여부는 팀이 정한다.

## 시장 지표

- 수출액은 기초화장품(HS 3304991000) 전체다. 세럼·토너·크림으로 나눌 수 없다.
- 최근 6개월 중 빠진 달이 있는 나라는 합계를 비우고, 그때는 모든 나라의 순위도 비운다.
- 판매 비중은 2026년 11월만 쓴다(`SALES_SHARE_MONTH`). 이전 달은 일부 유형만 수집돼 비중이 100%로 나오기도 한다. 새 달을 적재하면 14개국과 세 유형이 고르게 있는지 보고 바꾼다.
- 판매 비중은 수집한 TikTok Shop 상품 안의 비중이다. 시장 점유율로 쓰지 않고, 나라끼리 비교하지 않는다. `product_count`와 `notice`를 함께 보여 준다.
- 말레이시아 크림처럼 상품이 없으면 `unavailable`이다. 0이 아니라 "자료 없음"으로 보여 준다.
- 검색 관심도와 리뷰(약관 확인 전), 가격대(표본 부족)는 넣지 않았다.

## 제조사 비교 규칙

예전 저장소의 강민지 님 규칙을 따른다. 후보는 `v_manufacturer_candidate`의 79곳이고 MOQ 숫자는 15곳에 있다.

| 항목 | 규칙 |
|---|---|
| MOQ | 희망 수량이 공개 MOQ 이상이면 `충족`, 적으면 `미충족`. 둘 중 하나라도 없으면 `확인 필요` |
| 용량 조건 | 문구에 용량(ml)이 있으면 `확인 필요`. 모든 용량을 공개했고 가장 작은 수량보다 적을 때만 `미충족` |
| 제형 조건 | 다른 제형의 수량이면 `확인 필요` |
| 그 밖의 조건 | 판정은 그대로 두고 `reasons`와 `items_to_confirm`에 알린다 |
| 제품 유형 | 가능 제형 원문에 낱말이 있으면 `확인`, 없으면 `확인 필요`. 에센스·앰플은 세럼으로 본다. 토너패드와 아이크림은 토너와 크림으로 보지 않는다 |
| CGMP | 식약처 명단에 있으면 `확인`, 없으면 `확인 필요` |
| 단가·납기 | 항상 `확인 필요` |
| 순서 | 제품 유형 확인 → MOQ 충족 → MOQ나 소량 안내 공개 → CGMP → 작은 MOQ. 수량이 모자라는 곳은 맨 뒤 |

후보 View에는 중개 업체 구분이 없다. 12월 17일 조사와 겹치는 9곳에는 중개라고 적힌 곳이 없고, 나머지 70곳은 구분 기록이 없다.

## 테스트

```powershell
uv run --only-group backend-test --with pytest python -m pytest backend/tests -q
```

`FITCH_TEST_READER_URL`에 시장 자료를 적재한 로컬 DB의 읽기 전용 주소를 넣으면 DB 테스트도 돈다.
