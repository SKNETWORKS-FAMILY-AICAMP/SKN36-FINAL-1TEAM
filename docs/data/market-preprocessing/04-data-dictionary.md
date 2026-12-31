# 데이터 사전과 DB 스키마 초안

> 이슈 #187·#193·#196, 2026-12-30 실행 기준. 원본과 결과 파일은 저장소에 없다. 컬럼 설명은 [`column_descriptions.json`](../../../data/pipelines/market_preprocessing/config/column_descriptions.json), 표 정의는 [`table_catalog.json`](../../../data/pipelines/market_preprocessing/config/table_catalog.json)에 있다.

**확정 스키마가 아니라 합의용 초안이다.** 마이그레이션은 만들지 않았다. 실행하면 컬럼별 타입·NULL·단위가 담긴 `자동보고서/10_데이터사전.md`와 `schema_draft.json`이 결과 폴더에 생긴다.

## 표 목록과 적재 준비

- **staging 가능:** 격리된 검토용 DB에 넣어 볼 수 있다.
- **서비스:** 사용자에게 보여 주는 DB. 관세청 표 3개는 단위가 확정돼 스키마 합의 뒤 넣을 수 있다. 나머지는 확인이 남았다.

| 표 | 내용 | 행 수 | 기본키 후보 | 상태 | 남은 것 |
|---|---|---|---|---|---|
| `trade_monthly_staging` | 관세청 월별 수출입 | 658 | country, month, hs_code | DB staging 적재 준비 완료 | 2024-12 이전 달의 공식 API 원응답 대조 |
| `export_actual_series_staging` | 국가별 월 수출 시계열 | 658 | country, month | 검증 완료 | 2024-12 이전 달의 공식 API 원응답 대조 |
| `export_summary_staging` | 최근 수출 요약 | 14 | country, period_end | 검증 완료 | 2024-12 이전 달의 공식 API 원응답 대조 |
| `fastmoss_products_staging` | FastMoss 상품(월별) | 979 | country, product_id, snapshot_key | DB staging 적재 준비 완료 | 유형은 표본만 사람 검수, GMV의 세금·환불·할인 기준, 과거 월의 가격은 그 달 가격이 아님 |
| `product_master_staging` | 상품 목록(상품명 포함) | 736 | country, product_id | DB staging 적재 준비 완료 | 유형은 표본만 사람 검수, 상품 URL 없음 |
| `fastmoss_sales_share_staging` | 제품유형별 판매 비중 | 106 | country, snapshot_key, product_type | 검토 필요 | 표본이 국가 전체를 대표하지 않음 |
| `review_metadata_audit` | 시험 리뷰 20건 감사 기록 | 20 | source_id, source_row | 검증 완료 | 없음 |
| `review_aggregates_staging` | 이전 리뷰 집계(빈 표) | 0 | country, product_type_candidate, rating | BLOCKED | 신규 consumer_review_* 표가 대신함 |
| `market_size_staging` | 국가별 화장품 시장규모 | 126 | source_id, source_row, source_column | 서비스 적재 승인 대기 | 주요국 표 단위 표기의 발행기관 확인, 제3자 자료 이용 조건 |
| `price_observations_staging` | 상품 표시가격(최근 월) | 364 | country, product_id, snapshot_key | DB staging 적재 준비 완료 | 용량 표기 없는 상품 |
| `price_bands_staging` | 가격대 구간 | 147 | group_id | 검토 필요 | 표본 10개 미만 구간, 용량이 다른 상품 비교 기준 |
| `manufacturer_website_evidence` | 제조사 홈페이지 확인 기록 | 8 | source_id | 검토 필요 | MOQ·인증 원문 사람 확인 |
| `manufacturer_registrations_staging` | 제조업 등록(등록번호 하나에 한 행) | 4,140 | registration_id | DB staging 적재 준비 완료 | 사업자번호가 자리표시값인 행은 제외됨 |
| `manufacturer_sites_staging` | 제조업 등록에 딸린 공장 | 4,212 | site_id | DB staging 적재 준비 완료 | 주소는 시·군·구까지만 있음 |
| `manufacturer_companies_staging` | 제조사(사업자) | 4,135 | business_number | DB staging 적재 준비 완료 | 현재 영업 여부 |
| `manufacturer_certifications_staging` | CGMP 인증 추출본 | 187 | certification_id | 부분 완료 | 현재 인증 유효성 |
| `manufacturer_certification_links_staging` | 인증-등록 연결 | 187 | certification_id | 부분 완료 | 연결 안 된 인증 |
| `manufacturer_manual_evidence_staging` | MOQ·제형 1차 조사(2026-12-17) | 22 | evidence_id | 참고용 | 같은 업체를 다시 확인한 `manufacturer_reviews_staging`을 쓴다 |
| `manufacturer_reviews_staging` | 제조사 후보 확인 결과 | 102 | manufacturer_review_id | 부분 완료 | 이름만 같은 업체와 번호 없는 업체 확인, 제형 표기 정리 |
| `consumer_review_metadata` | 소비자 리뷰 정보(본문 없음) | 14,592 | review_key | DB staging 적재 준비 완료 | 유형·언어는 표본만 사람 검수, 주제 분류 검증 |
| `consumer_review_product_links` | 리뷰-상품 연결 | 14,592 | review_key | DB staging 적재 준비 완료 | 없음 |
| `consumer_review_rating_counts` | 국가·유형별 별점 수 | 178 | country, product_type_candidate, rating | 서비스 적재 승인 대기 | 상품 편중, 유형은 표본만 검수 |
| `consumer_products_reference` | 리뷰가 있는 상품 | 547 | product_ref | DB staging 적재 준비 완료 | 상품 URL 없음, 유형은 표본만 사람 검수 |
| `consumer_review_coverage` | 42개 조합 리뷰 확보 현황 | 42 | country, product_type_candidate | 구조적 전처리 완료 | 없음 |
| `calendar_source_observations` | 캘린더 원본 행 보존 | 1,672 | observation_id | DB staging 적재 준비 완료 | 없음 |
| `marketing_calendar_events` | 마케팅 행사 | 1,552 | event_id | DB staging 적재 준비 완료 | 공식 근거 없는 행사, 2027년 발표 후 갱신 |
| `marketing_event_occurrences` | 마케팅 행사(국가·플랫폼별) | 1,805 | event_key, country, platform, year, occurrence_no | DB staging 적재 준비 완료 | 공식 근거 없는 행사, 2027년 발표 후 갱신 |
| `calendar_version_comparison` | 두 CSV 행사 비교 | 592 | wide_observation_id, long_observation_id, country | 검증 완료 | 없음 |
| `calendar_source_verification` | 출처 URL 확인 결과 | 76 | url | 검증 완료 | 접속 실패 URL 재확인 |
| `radar_mock_markets` | 목업 시장 | 42 | market_ref | DB staging 적재 준비 완료 | 저장소 최신 목업과 버전 통일 |
| `radar_mock_scenarios` | 목업 시나리오 | 126 | scenario_ref | DB staging 적재 준비 완료 | 화면 6개 축과 목업 5개 점수 불일치 |
| `radar_mock_weeks` | 목업 주간 값 | 1,008 | observation_ref | DB staging 적재 준비 완료 | 실제 판매·재고 자료 필요 |
| `market_size_unit_candidates` | 시장규모 단위 변환 후보 | 126 | source_id, source_row, source_column | 서비스 적재 승인 대기 | 주요국 표 단위 표기의 발행기관 확인, 제3자 자료 이용 조건 |
| `unit_confirmation_register` | 단위 확인 기록 | 6 | confirmation_id | 검토 필요 | KHISS 단위 표기와 이용 조건 |

## 표 사이 관계

```text
product_master ─< fastmoss_products
product_master ─< consumer_review_metadata (사용할 수 있는 리뷰)
fastmoss_products ─ price_observations ─(집계)─ price_bands
consumer_products_reference ─< consumer_review_product_links >─ consumer_review_metadata
manufacturer_companies ─< manufacturer_registrations ─< manufacturer_sites
manufacturer_companies ─< manufacturer_reviews (등록된 번호만)
manufacturer_sites ─< manufacturer_certification_links >─ manufacturer_certifications
calendar_source_observations ─< marketing_calendar_events ─< marketing_event_occurrences
radar_mock_markets ─< radar_mock_scenarios ─< radar_mock_weeks      (mock 스키마)
```

이 관계들은 실제 데이터에서 끊어진 연결이 0건임을 검사했다.

## 적재 규칙 제안

| 항목 | 제안 |
|---|---|
| 재적재 | 기본키로 UPSERT. 같은 `data_version`이면 건너뜀 |
| 정정 이력 | 값이 바뀌면 이전 행을 `audit`에 남김. 관세청은 지난달 값이 정정될 수 있음 |
| 날짜 | 관측 기준일, 수집일, 처리 시각을 다른 컬럼으로 저장. 모르면 NULL |
| 버전 | 모든 행에 `source_id`, `run_id`, `data_version` |
| 목업 | `mock` 스키마에만 두고 `CHECK (is_mock)`. 실제 표와 합친 VIEW 금지 |
| 단위 | 확정된 관세청은 원본 값·단위·달러·kg을 한 행에. 확정 전인 시장 규모는 후보 표에 따로 |
| 판매금액 | `gmv_currency_estimate`는 추정값. 화면의 인기 순위는 판매수량으로 계산 |
| 월별 가격 | `price_basis`가 `request_day_price_not_of_this_month`인 행은 가격을 NULL로 넣고 판매량만 쓴다 |
| 제조사 추천 | `recommendation_candidate`가 true인 행만. 제외 업체는 추천하지 않음 |
| 상품 연결 | 리뷰는 국가 + 공식 상품 ID. 상품 상세와 합칠 때는 월까지 지정 |

## 함께 정해야 할 것

- **국가 코드:** 이번 결과는 ISO2. 이전 DB 설계는 ISO3였다. `countries` 표에 둘 다 두고 외래키는 하나로 정한다.
- **제품 유형:** `serum`, `toner`, `cream`. 이전 설계에 있던 클렌저는 뺀다.
- **`sources` 표:** 출처 주소, 이용 조건, 화면 표시·학습·RAG 허용 여부를 공통으로 관리한다.
- **캘린더:** 한 행사에 국가와 쇼핑몰이 여럿일 수 있다. DB에는 국가와 쇼핑몰마다 한 행으로 펼친 `marketing_event_occurrences`를 넣는다. 연결 표는 만들지 않는다.
- **가격대:** 용량과 통화까지 구분해야 해서 국가·유형·월만으로는 유일하지 않다.

`dev2`에는 DB 모델과 마이그레이션이 없어 충돌은 없다. FastMoss DB는 없고 원본 JSON과 CSV만 있다.
