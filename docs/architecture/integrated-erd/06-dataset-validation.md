# 전체 데이터셋 검증 보고서

> **통합 ERD v5, 2026-12-30.** PostgreSQL + pgvector 기준이다. 표 45개(참조 32 + 서비스 13)와 View 6개. 2026-12-31 공용 DB(기존 EC2)에 표를 만들고 성분·규제와 시장 데이터를 적재했다. 수출 예측 표(#219)는 아직 공용 DB에 없다. 논문은 적재 전이다. Neo4j는 고도화로 미뤘다.

아래는 전처리 파일 검증 기록이다(v4 시점). 그 뒤 성분·규제·광고·Trends·논문·참고 제품은 로컬 DB에 실제로 넣어 건수를 확인했다(17번 문서).

## 결론

- **나지인:** 전처리 결과(`issue196_final_a`)를 다시 읽어 설계 구조에 넣었다. 위반 0건.
- **박소희:** 2026-12-30에 받은 최신 결과 CSV 55개와 수집기록을 읽어 설계 구조에 넣었다. 위반 0건. 파일끼리 맞지 않는 번호도 없다.
- 박소희 원본 파일은 받지 않았다. 그래서 원본에서 결과까지의 변환이 맞는지는 확인하지 못했다.

## 확인한 코드와 결과

| 항목 | 상태 |
|---|---|
| 최신 개발 브랜치 | `origin/dev2` `e899db3` |
| 나지인 | #193은 PR #194, #196은 PR #197로 병합. 결과는 Git에 없다(실행 이름 `issue196_final_a`) |
| 박소희 | #190은 PR #191, #192 후속은 PR #198로 병합. 결과는 Git에 없어서 직접 받음 |

기존 `dev`의 ERD, 모델, 마이그레이션은 열지 않았다.

## 데이터별 분석

| 데이터 | 담당 | 최소 관측 단위 | 고유 기준 | 관측 시점 | 단위 | 갱신과 바뀌는 값 | 형태 | 관계 탐색 |
|---|---|---|---|---|---|---|---|---|
| 관세청 수출입 | 나지인 | 한국 × 상대국 × 품목 × 월 | 국가+월+품목 | 2023-01~2026-11 | 달러, kg(원본은 천 달러·톤) | 매월. 지난 값이 정정될 수 있음 | 정형 | 아니오 |
| FastMoss 상품 | 나지인 | 상품 × 월 | 플랫폼+상품 ID, 상품+월 | 2025-09~2026-11 중 9개 월 | 현지 통화, 개 | 매월. 가격·판매량 | 정형 | 아니오 |
| FastMoss 리뷰 | 나지인 | 리뷰 1개 | 리뷰 ID의 해시 | 리뷰 작성일 | 별점 1~5 | 매월. 거의 안 바뀜 | 본문은 비정형 | 아니오 |
| KHISS 시장 규모 | 나지인 | 국가 × 연도 × 분류 | 출처+국가+연도+분류 | 연도 | 단위 미확정 | 매년 | 정형 | 아니오 |
| 시장 가격대 | 나지인 | 계산 결과 | 없음 | 상품 지표와 같음 | 현지 통화 | 상품과 함께 | 정형 | 아니오 |
| 제조사 등록·인증 | 나지인 | 회사, 공장, 인증 | 사업자번호, 등록번호+주소 | 목록 확인일 | 없음 | 매월 | 정형 | 아니오 |
| 제조 유형·MOQ | 나지인 | 업체 × 확인일 | 업체명+확인일 | 확인일 | 개 | 조사할 때 | 일부 문장 | 아니오 |
| 마케팅 캘린더 | 나지인 | 행사 × 국가 × 플랫폼 × 연도 | 행사 키+국가+플랫폼+연도+순번 | 행사 날짜, 확인일 | 없음 | 매월. 날짜와 확인 상태 | 정형 | 아니오 |
| 피치 레이더 목업 | 나지인 | 상황 × 주 | 국가+유형+상황+주차 | 가상 주차 | 개, 일, 점 | 파일 교체 | 정형 | 아니오 |
| Google Trends | 박소희 | 요청 × 국가 × 검색어 × 주 | 요청+국가+검색어+시작일 | 2023-01-01~2026-12-26 | 상대값 0~100 | 매월. 과거 값도 다시 계산됨 | 정형 | 아니오 |
| 식약처 성분 | 박소희 | 성분 1개 | FC-ING 번호 | 수집 2026-12-30 | 없음 | 매월 | 정형 | 논문·조합에서만 |
| 국가별 규제 | 박소희 | 원문 조항 × 성분 × 국가 | 고유 번호 없음. 내용 해시로 대신 | 원문 기준일(식약처는 없음) | 한도는 문장 | 개정될 때 | 조건은 비정형 | 아니오. 한 번 연결 |
| 광고 표현 규칙 | 박소희 | 관할 × 문구 | 관할+인용문 | 문서 기준 | 없음 | 개정될 때 | 문장 | 아니오 |
| Europe PMC 논문 | 박소희 | 논문 1편 | Europe PMC 번호, DOI | 발행 2023~2026 | 없음 | 주 1회 | 초록은 비정형 | 예 |
| Open Beauty Facts | 박소희 | 제품 1개, 전성분 순서 | 바코드, 바코드+순서 | 원본 수정일 | 없음 | 덤프를 받을 때 | 정형 | 아니오. 한 번 연결 |
| 성분 조합·충돌 근거 | 박소희 | 문장 × 성분 두 개 | evidence_id | 발행 연도 | 없음 | 승인할 때 | 문장 | 예 |

## 남은 문제

표를 만드는 데는 지장이 없다. 이번 작업에서 전처리 코드는 고치지 않았다.

| 번호 | 문제 | 근거 | 영향 | 해결 방법 | 담당 |
|---|---|---|---|---|---|
| 1 | 규제 조항 1,919개가 성분과 연결되지 않음 | 멕시코 698개 중 489개, 영국 2,466개 중 650개가 미연결 | 성분이 규제 목록에 없다고 잘못 보일 수 있다 | 조항이 없으면 "확인 필요"로 보여 준다. 연결 후보는 사람이 승인한 것만 넣는다 | 박소희 |
| 2 | 같은 물질이 두 번호로 나뉘었을 수 있음 | 사용제한에만 있는 성분 4,618개 중 109건에 CAS나 CosIng으로 찾은 같은 물질 후보가 남았다 | 원료 성분을 골랐을 때 다른 번호에 붙은 규제가 안 보인다 | 근거를 더 확인한 뒤 합친다. 합치면 옛 번호를 ingredient_merge에 남긴다 | 박소희 |
| 3 | 승인된 성분 조합 근거가 0건 | 논문 후보 99건 중 8건은 사람이 제외했고 91건은 승인 전이다. 성분 계열 규칙 후보 18건(combo_rule_candidates.csv)도 승인 전이다 | S08 조합 검토와 Neo4j 성분 관계가 빈 상태로 시작한다 | 화면은 "확인된 근거 없음"으로 보여 준다. 계열 규칙은 AHA 같은 묶음이 대상이라 지금 표에 넣지 않는다 | 박소희 |
| 4 | 옛 성분 번호 목록을 전처리가 따로 내보내지 않음 | 등록부와 승인한 후보를 비교해 17건을 만들었다 | 적재할 때마다 같은 계산을 다시 해야 한다 | 전처리에서 ingredient_merge.csv를 내보내거나 적재기가 같은 방법으로 만든다 | 박소희, 적재 담당 |
| 5 | 저장소 문서에 승인 상태가 예전 값으로 남음 | docs/data/ingredient-preprocessing 문서에는 성분 17건과 멕시코 49행이 승인 대기로 적혀 있다. 실제 파일에는 모두 승인돼 있다 | 문서만 보면 승인 전 자료를 쓴 것처럼 보인다 | 박소희 문서를 다음 변경에서 고친다 | 박소희 |
| 6 | 월을 모르는 상품 파일 18개 | 파일 이름과 내용에서 조회한 달을 찾지 못했다 | 59행을 쓰지 못한다 | 조회한 달을 확인해 파일 이름에 적는다 | 나지인 |
| 7 | 같은 회사인지 확인할 제조사 8곳 | 이름만 같은 6곳(비티에스, 이든팜, 한국화장품제조, 리얼코스, 에스코스랩, 더원코스메틱)과 번호가 없는 2곳(효운, 스프링컴) | 추천 후보에서 빠져 있다 | 홈페이지의 사업자번호나 주소로 확인한다 | 나지인 |
| 8 | 두 조사의 MOQ가 다른 후보 2곳 | 라온하제 300개, 비마이랩 500개가 12월 17일 조사에는 있고 23일 확인에는 없다 | 최근 확인을 따르므로 MOQ가 빈칸으로 보인다 | 어느 쪽이 맞는지 원문을 확인한다 | 나지인 |

## 끝난 문제

| 문제였던 것 | 지금 상태 | 담당 |
|---|---|---|
| 논문에 저자와 이용 조건이 없음 | 15,602편 모두 authors와 license가 있다 | 박소희 |
| 광고 규칙 승인이 한쪽만 끝남 | 89건 승인. FC-AD-0015는 적용 제외 | 박소희 |
| 조합 근거의 논문과 성분이 연결되지 않음 | 빠진 논문 0편. 성분 번호가 빈 후보 1건은 승인 대상이 아니다 | 박소희 |
| 조합 근거의 관계 이름이 한글 | 09번 문서의 대응표대로 바꿔 넣는다 | 박소희 |
| 제품 브랜드가 모두 비어 있음 | 337개 중 325개에 있다. 12개는 원본에 없다 | 박소희 |
| 제품 수정일이 날짜가 아님 | 337개 모두 날짜 형식이다 | 박소희 |
| 출처 목록에 미국 CFR이 빠짐 | US_CFR을 추가했다. 출처 12개 | 박소희 |
| 성분 번호가 바뀌었는지 확인 | 이전 등록부와 26,633개 번호가 모두 같다 | 박소희 확인, 파일로 대조 |
| 성분 17건과 멕시코 49행의 승인 여부 | 사람이 직접 승인했다. 멕시코 49행은 규제 55행을 연결한다. 영국 금지 조항 2개는 합치면서 끊겨 수동으로 이었다 | 박소희 확인, 파일로 대조 |

## 규제 연결 상태

관할 단위로 묶은 조항 수다.

| 관할 | 연결 | 미연결 | 원문 확보 |
|---|---|---|---|
| EU | 7,909 | 354 | CosIng 부속서와 식약처 |
| ASEAN | 6,776 | 419 | 부속서와 식약처 |
| 영국 | 1,816 | 650 | 부속서 |
| 일본 | 387 | 0 | 식약처 자료만. 일본 원문 없음 |
| 미국 | 183 | 7 | CFR 일부와 식약처 |
| 멕시코 | 209 | 489 | 2010 고시와 2014 개정 |
| 합계 | 17,280 | 1,919 |  |

## 설계 구조에 넣어 본 결과

파이썬 메모리에서만 검사했다. 출처, 원본 파일, 실행 이력 표는 키와 타입 일부만 검사했다. 실제 PostgreSQL에 넣은 결과가 아니다.

| 결과 | 내용 |
|---|---|
| 통과 | 리뷰의 국가·유형이 연결된 상품과 다른 건 0건. 리뷰 표에 다시 적을 필요가 없다 |
| 통과 | 인증의 공장과 회사가 서로 다른 건 0건 |
| 통과 | 이름만 같은 업체는 회사와 연결하지 않았고, 모든 조사 행에 근거 주소나 판단 이유가 있다 |
| 통과 | 추천 후보 79곳(MOQ 숫자 15곳)을 v_manufacturer_candidate 조건만으로 똑같이 재현 |
| 통과 | 가격은 2026-11의 589행에만 있고, 지난달 390행은 판매량만 있다 |
| 통과 | 행사 화면 상태는 evidence_status 하나로 정해진다(별도 컬럼 불필요): OFFICIAL_START_ONLY_END_UNVERIFIED→not_displayable_until_reviewed, OFFICIAL_RANGE_PAST→confirmed, NOT_ANNOUNCED→not_displayable_until_reviewed, RECURRING_RULE_NOT_OFFICIAL→season, THIRD_PARTY_HOLIDAY_UNVERIFIED→season, SOURCE_UNVERIFIED→not_displayable_until_reviewed, PRESS_DATES_MENTIONED_NOT_OFFICIAL→not_displayable_until_reviewed, THIRD_PARTY_HOLIDAY_ESTIMATED→plan, NO_SOURCE_DATA→not_displayable_until_reviewed, NOT_PARTICIPATING_CLAIM→not_displayable_until_reviewed, ESTIMATED_NOT_CONFIRMED→plan |
| 통과 | 실행 기록 10종에서 읽은 건수 = 중복 + 제외 + 보류 + 정제가 모두 성립 |
| 통과 | 주별 검색 관심도의 시작일은 모두 일요일 |
| 통과 | 성분 26,616개의 번호가 모두 등록부(26,633행)에 있다(다시 실행해도 번호가 유지된다) |
| 통과 | 이전에 받은 등록부와 26,633개 번호가 모두 같다(새로 매긴 번호 0개) |
| 통과 | 옛 번호 17개는 등록부에만 있는 번호와 정확히 같고, ingredient에는 없다 |
| 통과 | 승인한 17건의 새 번호가 실제 연결 결과와 같다 |
| 통과 | 별칭 비교값의 가장 긴 길이 1098바이트(B-tree 색인 한계 약 2,700 이내) |
| 통과 | 규제 판정 문구는 목록 종류와 확인 필요 여부로 똑같이 만들어진다(80,190행) |
| 통과 | 성분×국가 판정 53,693건을 관할 단위 표와 국가의 소속 지역만으로 똑같이 재현(국가별 복사 불필요) |
| 통과 | 국가별로 펼친 조항 74,859개가 전처리 결과와 같다 |
| 통과 | 확인이 필요한 광고 예시에는 모두 note가 있다. note가 있는 예시는 자동 허용에 쓰지 않으면 된다 |
| 통과 | 전성분 제품의 국가와 유형 배열은 모두 14개국·3종 안에 있다 |
| 통과 | 조합 근거 후보 99건 중 98건은 구조에 맞고 승인은 0건이다. 그래서 적재할 행은 0건이다 |
| 통과 | 승인된 광고 규칙 89건은 구조에 맞는다(금지 48, 주의 20, 예시 21) |
| 통과 | country: 15행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | jurisdiction: 16행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | product_type: 3행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | data_source: 34행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | source_file: 619행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | pipeline_run: 1행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | trade_monthly: 658행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | market_size_yearly: 126행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | search_interest: 14,464행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | ingredient: 26,616행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | ingredient_merge: 17행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | ingredient_alias: 11,059행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | ingredient_regulation: 17,280행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | ad_expression_rule: 89행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | reference_product: 337행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | reference_product_ingredient: 8,716행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | paper: 15,602행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | paper_ingredient: 5,883행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | ingredient_pair_evidence: 0행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | product: 736행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | product_monthly: 979행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | product_review: 7,117행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | manufacturer: 4,135행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | manufacturer_site: 4,212행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | manufacturer_certification: 187행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | manufacturer_offer: 124행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | marketing_event: 1,805행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | mock.radar_scenario: 126행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | mock.radar_week: 1,008행 — 타입, NOT NULL, UNIQUE, CHECK 위반 0 |
| 통과 | FK 75개에서 부모가 없는 값 0건 |
| 통과 | 공식 상태인데 공식 주소나 확인일이 없는 행사 0건 |
| 통과 | 시작일이 종료일보다 늦은 행사 0건 |
| 통과 | 최근 6개월 수출액·순위·전년동기 성장률 14개국을 trade_monthly만으로 똑같이 재현 |
| 통과 | 국가·유형별 별점 분포 178칸을 product_review와 product만으로 똑같이 재현 |
| 통과 | 가격대 147구간의 표본 수와 중앙값을 product_monthly와 product만으로 똑같이 재현 |
| 통과 | 제품 유형별·월별 판매 비중 106행의 판매량을 똑같이 재현 |
| 통과 | 목업의 재고 일수와 예상 대비 차이 1,008주를 계산으로 재현(저장하지 않아도 됨) |

## 파일별 컬럼

빈칸과 서로 다른 값의 수다. 값은 적지 않았다.

### ad_document_current_review.csv (박소희, 12행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| original_file | 문자 | 0 | 12 |
| rule_count | 정수 | 0 | 9 |
| fresh_source_file | 문자 | 0 | 12 |
| source_url | 문자 | 0 | 12 |
| fresh_sha256 | 문자 | 0 | 12 |
| byte_identical | 문자 | 0 | 2 |
| status | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |

### ad_rule.csv (박소희, 90행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| rule_id | 문자 | 0 | 90 |
| country_codes | 문자 | 0 | 10 |
| category | 문자 | 0 | 46 |
| judgement | 문자 | 0 | 3 |
| summary_ko | 문자 | 0 | 90 |
| quote_original | 문자 | 0 | 90 |
| source_file | 문자 | 0 | 12 |
| quote_found | 문자 | 0 | 8 |
| needs_check | 문자 | 86 | 1 |
| note | 문자 | 86 | 4 |
| review_status | 문자 | 0 | 2 |
| approve | 문자 | 0 | 2 |

### ad_rule_review.csv (박소희, 72행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| rule_id | 문자 | 0 | 72 |
| country_codes | 문자 | 0 | 10 |
| category | 문자 | 0 | 42 |
| judgement | 문자 | 0 | 3 |
| summary_ko | 문자 | 0 | 72 |
| quote_original | 문자 | 0 | 72 |
| source_file | 문자 | 0 | 11 |
| quote_found | 문자 | 0 | 7 |
| needs_check | 문자 | 68 | 1 |
| note | 문자 | 68 | 4 |
| review_status | 문자 | 0 | 1 |
| approve | 문자 | 0 | 2 |
| original_review_status | 문자 | 0 | 2 |
| input_sha256 | 문자 | 0 | 72 |
| source_sha256 | 문자 | 0 | 11 |
| page | 정수 | 54 | 6 |
| quote_verified | 문자 | 0 | 1 |
| check_result | 문자 | 0 | 4 |
| source_excerpt | 문자 | 0 | 72 |
| reason_ko | 문자 | 0 | 6 |
| recommended_decision | 문자 | 0 | 3 |

### ad_source_current_review.csv (박소희, 90행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| rule_id | 문자 | 0 | 90 |
| country_codes | 문자 | 0 | 10 |
| category | 문자 | 0 | 46 |
| judgement | 문자 | 0 | 3 |
| summary_ko | 문자 | 0 | 90 |
| quote_original | 문자 | 0 | 90 |
| source_file | 문자 | 0 | 12 |
| quote_found | 문자 | 0 | 8 |
| needs_check | 문자 | 86 | 1 |
| note | 문자 | 86 | 4 |
| review_status | 문자 | 0 | 1 |
| approve | 문자 | 0 | 2 |
| original_review_status | 문자 | 0 | 2 |
| input_sha256 | 문자 | 0 | 90 |
| fresh_source_file | 문자 | 0 | 12 |
| fresh_sha256 | 문자 | 0 | 12 |
| original_sha256 | 문자 | 0 | 12 |
| source_url | 문자 | 0 | 12 |
| checked_at_utc | 문자 | 0 | 12 |
| byte_identical | 문자 | 0 | 2 |
| quote_pages | 문자 | 0 | 19 |
| text_method | 문자 | 0 | 2 |
| source_check_result | 문자 | 0 | 3 |
| national_control_context_verified | 문자 | 0 | 1 |
| scope_note_ko | 문자 | 0 | 10 |
| legal_currentness_complete | 문자 | 0 | 1 |

### ad_source_pages.csv (박소희, 7행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| source_file | 문자 | 0 | 1 |
| source_sha256 | 문자 | 0 | 1 |
| page | 정수 | 0 | 7 |
| text_method | 문자 | 0 | 1 |
| ocr_confidence_min | 소수 | 0 | 7 |
| ocr_confidence_mean | 소수 | 0 | 7 |
| text_original | 문자 | 0 | 7 |
| review_status | 문자 | 0 | 1 |

### combo_direct_review.csv (박소희, 8행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| evidence_id | 문자 | 0 | 8 |
| ingredient_a | 문자 | 0 | 6 |
| ingredient_b | 문자 | 0 | 6 |
| ingredient_id_a | 문자 | 0 | 6 |
| ingredient_id_b | 문자 | 0 | 6 |
| relation | 문자 | 0 | 3 |
| has_negation | 모두 빈칸 | 8 | 0 |
| ingredient_count | 정수 | 0 | 1 |
| sentence_en | 문자 | 0 | 8 |
| study_human | 문자 | 4 | 1 |
| study_animal | 모두 빈칸 | 8 | 0 |
| study_cell | 문자 | 5 | 1 |
| is_review | 모두 빈칸 | 8 | 0 |
| paper_id | 정수 | 0 | 7 |
| year | 정수 | 0 | 2 |
| doi | 문자 | 0 | 7 |
| title | 문자 | 0 | 7 |
| url | 문자 | 0 | 7 |
| source_id | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |
| ai_check | 문자 | 0 | 3 |
| approve | 문자 | 0 | 1 |
| input_sha256 | 문자 | 0 | 8 |
| check_result | 문자 | 0 | 5 |
| recommended_decision | 문자 | 0 | 3 |
| corrected_ai_check | 문자 | 0 | 3 |
| reason_ko | 문자 | 0 | 8 |
| result_quote | 문자 | 0 | 8 |
| source_scope | 문자 | 0 | 1 |

### combo_evidence_ai_review.csv (박소희, 99행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| evidence_id | 문자 | 0 | 99 |
| ai_check | 문자 | 0 | 4 |

### combo_evidence_candidates.csv (박소희, 99행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| evidence_id | 문자 | 0 | 99 |
| ingredient_a | 문자 | 0 | 48 |
| ingredient_b | 문자 | 0 | 38 |
| ingredient_id_a | 문자 | 1 | 47 |
| ingredient_id_b | 문자 | 0 | 38 |
| relation | 문자 | 0 | 6 |
| has_negation | 모두 빈칸 | 99 | 0 |
| ingredient_count | 정수 | 0 | 2 |
| sentence_en | 문자 | 0 | 73 |
| study_human | 문자 | 49 | 1 |
| study_animal | 문자 | 93 | 1 |
| study_cell | 문자 | 64 | 1 |
| is_review | 문자 | 82 | 1 |
| paper_id | 정수 | 0 | 68 |
| year | 정수 | 0 | 10 |
| doi | 문자 | 0 | 68 |
| title | 문자 | 0 | 68 |
| url | 문자 | 0 | 68 |
| source_id | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |
| ai_check | 문자 | 0 | 4 |
| approve | 문자 | 91 | 1 |

### combo_fulltext_review.csv (박소희, 8행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| evidence_id | 문자 | 0 | 8 |
| ingredient_a | 문자 | 0 | 6 |
| ingredient_b | 문자 | 0 | 6 |
| ingredient_id_a | 문자 | 0 | 6 |
| ingredient_id_b | 문자 | 0 | 6 |
| relation | 문자 | 0 | 3 |
| has_negation | 모두 빈칸 | 8 | 0 |
| ingredient_count | 정수 | 0 | 1 |
| sentence_en | 문자 | 0 | 8 |
| study_human | 문자 | 4 | 1 |
| study_animal | 모두 빈칸 | 8 | 0 |
| study_cell | 문자 | 5 | 1 |
| is_review | 모두 빈칸 | 8 | 0 |
| paper_id | 정수 | 0 | 7 |
| year | 정수 | 0 | 2 |
| doi | 문자 | 0 | 7 |
| title | 문자 | 0 | 7 |
| url | 문자 | 0 | 7 |
| source_id | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |
| ai_check | 문자 | 0 | 3 |
| approve | 문자 | 0 | 1 |
| input_sha256 | 문자 | 0 | 8 |
| source_file | 문자 | 0 | 7 |
| source_sha256 | 문자 | 0 | 7 |
| source_url | 문자 | 0 | 5 |
| fulltext_result | 문자 | 0 | 7 |
| corrected_ai_check | 문자 | 0 | 3 |
| sections_checked | 문자 | 0 | 8 |
| reason_ko | 문자 | 0 | 8 |

### combo_rule_candidates.csv (박소희, 18행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| rule_id | 문자 | 0 | 18 |
| rule_type | 문자 | 0 | 1 |
| country_code | 모두 빈칸 | 18 | 0 |
| target_a | 문자 | 0 | 11 |
| target_b | 문자 | 0 | 11 |
| ph_min | 모두 빈칸 | 18 | 0 |
| ph_max | 모두 빈칸 | 18 | 0 |
| kind | 문자 | 0 | 10 |
| severity | 문자 | 0 | 3 |
| message | 문자 | 0 | 18 |
| grade | 문자 | 0 | 3 |
| source_id | 정수 | 4 | 6 |
| source_url | 문자 | 4 | 6 |
| approve | 모두 빈칸 | 18 | 0 |

### data_review_policy.csv (박소희, 5행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| key | 문자 | 0 | 5 |
| value | 문자 | 0 | 4 |
| reason_ko | 문자 | 0 | 5 |

### ingredient.csv (박소희, 26,616행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| ingredient_id | 문자 | 0 | 26,616 |
| name_ko | 문자 | 0 | 26,431 |
| name_en | 문자 | 1,300 | 25,240 |
| cas_no | 문자 | 20,843 | 4,225 |
| cas_source | 문자 | 20,843 | 2 |
| mfds_regl_code | 문자 | 25,097 | 810 |
| kcia_code | 문자 | 4,831 | 21,785 |
| origin_note | 문자 | 4,681 | 19,150 |
| source_id | 문자 | 0 | 2 |
| match_status | 문자 | 0 | 2 |
| name_en_duplicated | 문자 | 26,550 | 1 |

### ingredient_alias.csv (박소희, 64,887행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| ingredient_id | 문자 | 0 | 26,547 |
| alias | 문자 | 0 | 55,081 |
| lang | 문자 | 0 | 3 |
| source_id | 문자 | 0 | 3 |
| match_method | 문자 | 0 | 6 |

### ingredient_id_registry.csv (박소희, 26,633행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| key | 문자 | 0 | 26,633 |
| ingredient_id | 문자 | 0 | 26,633 |

### ingredient_identity_review.csv (박소희, 126행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| name_ko | 문자 | 0 | 124 |
| name_en | 문자 | 0 | 122 |
| cas_no | 문자 | 2 | 92 |
| method | 문자 | 0 | 2 |
| candidate_id | 문자 | 0 | 82 |
| candidate_name_ko | 문자 | 0 | 82 |
| candidate_name_en | 문자 | 0 | 82 |
| candidate_key | 문자 | 0 | 82 |
| approve | 문자 | 109 | 1 |
| candidate_master_cas | 문자 | 3 | 79 |
| input_sha256 | 문자 | 0 | 126 |
| check_result | 문자 | 0 | 4 |
| recommended_decision | 문자 | 0 | 2 |
| reason_ko | 문자 | 0 | 4 |
| review_status | 문자 | 0 | 1 |

### ingredient_match_candidates.csv (박소희, 126행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| name_ko | 문자 | 0 | 124 |
| name_en | 문자 | 0 | 122 |
| cas_no | 문자 | 2 | 92 |
| method | 문자 | 0 | 2 |
| candidate_id | 문자 | 0 | 82 |
| candidate_name_ko | 문자 | 0 | 82 |
| candidate_name_en | 문자 | 0 | 82 |
| candidate_key | 문자 | 0 | 82 |
| approve | 문자 | 109 | 1 |

### ingredient_matches.csv (박소희, 5,784행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| ingredient_id | 문자 | 0 | 5,753 |
| name_ko | 문자 | 0 | 5,588 |
| name_en | 문자 | 0 | 5,737 |
| cas_no | 문자 | 831 | 3,530 |
| match_method | 문자 | 0 | 5 |
| note | 문자 | 5,761 | 6 |
| review_status | 문자 | 0 | 2 |

### ingredient_source_evidence.csv (박소희, 148행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| input_sha256 | 문자 | 0 | 119 |
| source_file | 문자 | 0 | 4 |
| source_sha256 | 문자 | 0 | 4 |
| annex | 문자 | 0 | 4 |
| reference | 문자 | 0 | 86 |
| chemical_original | 문자 | 0 | 92 |
| inci_original | 문자 | 11 | 77 |
| cas_original | 문자 | 0 | 81 |
| single_identity_support | 문자 | 131 | 1 |
| row_cas_count | 정수 | 0 | 10 |
| row_fingerprint | 문자 | 0 | 93 |
| review_status | 문자 | 0 | 1 |

### ingredient_source_review.csv (박소희, 126행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| name_ko | 문자 | 0 | 124 |
| name_en | 문자 | 0 | 122 |
| cas_no | 문자 | 2 | 92 |
| method | 문자 | 0 | 2 |
| candidate_id | 문자 | 0 | 82 |
| candidate_name_ko | 문자 | 0 | 82 |
| candidate_name_en | 문자 | 0 | 82 |
| candidate_key | 문자 | 0 | 82 |
| approve | 문자 | 109 | 1 |
| input_sha256 | 문자 | 0 | 126 |
| master_sha256 | 문자 | 0 | 82 |
| original_check_result | 문자 | 0 | 4 |
| source_check_result | 문자 | 0 | 4 |
| source_rows | 정수 | 0 | 4 |
| single_support_rows | 정수 | 0 | 2 |
| recommended_decision | 문자 | 0 | 3 |
| reason_ko | 문자 | 0 | 5 |
| review_status | 문자 | 0 | 1 |

### jp_ingredient_match_candidates.csv (박소희, 130행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| match_candidate_id | 문자 | 0 | 130 |
| substance_name_original | 문자 | 0 | 130 |
| referencing_rows | 정수 | 0 | 3 |
| name_en_candidate | 문자 | 86 | 44 |
| candidate_ingredient_id | 문자 | 86 | 44 |
| name_match_method | 문자 | 0 | 3 |
| match_basis | 문자 | 0 | 2 |
| review_status | 문자 | 0 | 1 |
| approve | 모두 빈칸 | 130 | 0 |

### jp_name_review.csv (박소희, 44행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| match_candidate_id | 문자 | 0 | 44 |
| substance_name_original | 문자 | 0 | 44 |
| candidate_ingredient_id | 문자 | 0 | 44 |
| master_name_en | 문자 | 0 | 44 |
| master_cas | 문자 | 19 | 25 |
| reference_name_en | 문자 | 0 | 44 |
| reference_cas | 문자 | 18 | 26 |
| name_check | 문자 | 0 | 1 |
| cas_check | 문자 | 0 | 5 |
| review_result | 문자 | 0 | 3 |
| review_note | 문자 | 0 | 8 |
| identity_scope | 문자 | 0 | 4 |
| name_evidence_url | 문자 | 0 | 3 |
| name_evidence_locator | 문자 | 0 | 28 |
| cas_evidence_url | 문자 | 18 | 7 |
| cas_evidence_locator | 문자 | 18 | 25 |
| reviewed_master_fingerprint | 문자 | 0 | 44 |
| reviewer | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |
| human_approval_in_candidates | 모두 빈칸 | 44 | 0 |
| ja_evidence_url | 문자 | 0 | 1 |
| ja_evidence_locator | 문자 | 0 | 31 |

### jp_name_review_evidence.csv (박소희, 44행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| match_candidate_id | 문자 | 0 | 44 |
| substance_name_original | 문자 | 0 | 44 |
| candidate_ingredient_id | 문자 | 0 | 44 |
| reference_name_en | 문자 | 0 | 44 |
| reference_cas | 문자 | 18 | 26 |
| identity_scope | 문자 | 0 | 4 |
| review_note | 문자 | 0 | 6 |
| expected_master_fingerprint | 문자 | 0 | 44 |
| name_source_file | 문자 | 0 | 3 |
| name_source_sha256 | 문자 | 0 | 3 |
| name_source_page | 정수 | 1 | 23 |
| name_source_url | 문자 | 0 | 3 |
| name_source_locator | 문자 | 0 | 28 |
| cas_source_file | 문자 | 18 | 9 |
| cas_source_sha256 | 문자 | 18 | 9 |
| cas_source_page | 모두 빈칸 | 44 | 0 |
| cas_source_url | 문자 | 18 | 7 |
| cas_source_locator | 문자 | 18 | 25 |
| ja_source_file | 문자 | 0 | 1 |
| ja_source_sha256 | 문자 | 0 | 1 |
| ja_source_page | 정수 | 0 | 8 |
| ja_source_url | 문자 | 0 | 1 |
| ja_source_locator | 문자 | 0 | 31 |

### jp_name_review_issues.csv (박소희, 4행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| match_candidate_id | 문자 | 0 | 4 |
| substance_name_original | 문자 | 0 | 4 |
| candidate_ingredient_id | 문자 | 0 | 4 |
| master_name_en | 문자 | 0 | 4 |
| master_cas | 문자 | 2 | 2 |
| reference_name_en | 문자 | 0 | 4 |
| reference_cas | 문자 | 0 | 4 |
| name_check | 문자 | 0 | 1 |
| cas_check | 문자 | 0 | 3 |
| review_result | 문자 | 0 | 2 |
| review_note | 문자 | 0 | 4 |
| identity_scope | 문자 | 0 | 4 |
| name_evidence_url | 문자 | 0 | 2 |
| name_evidence_locator | 문자 | 0 | 4 |
| cas_evidence_url | 문자 | 0 | 3 |
| cas_evidence_locator | 문자 | 0 | 4 |
| reviewed_master_fingerprint | 문자 | 0 | 4 |
| reviewer | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |
| human_approval_in_candidates | 모두 빈칸 | 4 | 0 |
| ja_evidence_url | 문자 | 0 | 1 |
| ja_evidence_locator | 문자 | 0 | 4 |

### jp_regulation_candidates.csv (박소희, 232행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| candidate_id | 문자 | 0 | 232 |
| country_code | 문자 | 0 | 1 |
| annex | 정수 | 0 | 3 |
| section_original | 문자 | 113 | 6 |
| substance_name_original | 문자 | 0 | 100 |
| scope_original | 문자 | 0 | 18 |
| value_original | 문자 | 38 | 50 |
| value_kind | 문자 | 0 | 4 |
| amount_original | 소수 | 59 | 37 |
| unit_original | 문자 | 59 | 2 |
| is_group_total | 문자 | 222 | 1 |
| notes_original | 문자 | 0 | 3 |
| source_file | 문자 | 0 | 1 |
| source_sha256 | 문자 | 0 | 1 |
| page | 정수 | 0 | 9 |
| table_index | 정수 | 0 | 2 |
| logical_row | 정수 | 0 | 20 |
| scope_column | 정수 | 0 | 3 |
| name_bbox_json | 문자 | 0 | 106 |
| value_bbox_json | 문자 | 0 | 36 |
| verification_status | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |
| approve | 모두 빈칸 | 232 | 0 |

### jp_regulation_extraction_audit.csv (박소희, 11행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| page | 정수 | 0 | 9 |
| table_index | 정수 | 0 | 2 |
| annex | 정수 | 0 | 3 |
| source_name_lines | 정수 | 0 | 8 |
| assigned_name_lines | 정수 | 0 | 8 |
| source_value_lines | 정수 | 0 | 11 |
| assigned_value_lines | 정수 | 0 | 11 |
| substance_groups | 정수 | 0 | 10 |
| output_rows | 정수 | 0 | 10 |
| status | 문자 | 0 | 1 |

### mx_identity_review.csv (박소희, 341행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| substance_name | 문자 | 0 | 311 |
| reference | 문자 | 0 | 311 |
| chemical_name_original | 문자 | 175 | 137 |
| english_guess | 문자 | 26 | 298 |
| candidate_id | 문자 | 69 | 255 |
| candidate_name_ko | 문자 | 69 | 255 |
| candidate_name_en | 문자 | 69 | 255 |
| candidate_cas | 문자 | 147 | 184 |
| note | 문자 | 287 | 1 |
| approve | 문자 | 292 | 1 |
| input_sha256 | 문자 | 0 | 341 |
| check_result | 문자 | 0 | 4 |
| recommended_decision | 문자 | 0 | 2 |
| reason_ko | 문자 | 0 | 4 |
| reference_url | 문자 | 340 | 1 |
| review_status | 문자 | 0 | 1 |

### mx_match_candidates.csv (박소희, 341행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| substance_name | 문자 | 0 | 311 |
| reference | 문자 | 0 | 311 |
| chemical_name_original | 문자 | 175 | 137 |
| english_guess | 문자 | 26 | 298 |
| candidate_id | 문자 | 69 | 255 |
| candidate_name_ko | 문자 | 69 | 255 |
| candidate_name_en | 문자 | 69 | 255 |
| candidate_cas | 문자 | 147 | 184 |
| note | 문자 | 287 | 1 |
| approve | 문자 | 292 | 1 |

### mx_source_evidence.csv (박소희, 111행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| input_sha256 | 문자 | 0 | 97 |
| evidence_type | 문자 | 0 | 2 |
| reference | 문자 | 0 | 103 |
| matched_terms | 문자 | 0 | 94 |
| cas_reference | 문자 | 3 | 96 |
| english_names | 문자 | 0 | 104 |
| candidate_name_agrees | 문자 | 22 | 1 |
| source_file | 문자 | 0 | 47 |
| source_sha256 | 문자 | 0 | 46 |
| paired_file | 문자 | 48 | 1 |
| paired_sha256 | 문자 | 48 | 1 |
| review_status | 문자 | 0 | 1 |

### mx_source_review.csv (박소희, 341행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| substance_name | 문자 | 0 | 311 |
| reference | 문자 | 0 | 311 |
| chemical_name_original | 문자 | 175 | 137 |
| english_guess | 문자 | 26 | 298 |
| candidate_id | 문자 | 69 | 255 |
| candidate_name_ko | 문자 | 69 | 255 |
| candidate_name_en | 문자 | 69 | 255 |
| candidate_cas | 문자 | 147 | 184 |
| note | 문자 | 287 | 1 |
| approve | 문자 | 292 | 1 |
| input_sha256 | 문자 | 0 | 341 |
| master_sha256 | 문자 | 69 | 255 |
| source_check_result | 문자 | 0 | 8 |
| dof_name_verified | 문자 | 0 | 1 |
| dof_source_file | 문자 | 0 | 2 |
| dof_source_sha256 | 문자 | 0 | 2 |
| dof_current_copy_identical | 문자 | 0 | 1 |
| dof_item_rows | 문자 | 0 | 311 |
| dof_conditions | 문자 | 0 | 124 |
| eu_spanish_version | 문자 | 0 | 1 |
| eu_english_version | 문자 | 0 | 1 |
| eu_support_rows | 정수 | 0 | 2 |
| pubchem_support_rows | 정수 | 0 | 2 |
| reuse_as_mx_regulation | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |

### paper.csv (박소희, 15,602행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| paper_id | 문자 | 0 | 15,602 |
| pmid | 정수 | 25 | 15,577 |
| pmcid | 문자 | 18 | 15,584 |
| doi | 문자 | 16 | 15,586 |
| year | 정수 | 0 | 10 |
| title | 문자 | 0 | 15,600 |
| abstract | 문자 | 0 | 15,599 |
| is_review | 문자 | 12,338 | 1 |
| study_human | 문자 | 10,407 | 1 |
| study_animal | 문자 | 13,878 | 1 |
| study_cell | 문자 | 11,637 | 1 |
| url | 문자 | 0 | 15,602 |
| source_id | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |
| authors | 문자 | 0 | 15,471 |
| license | 문자 | 0 | 2 |

### paper_attribution_audit.csv (박소희, 15,602행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| paper_id | 문자 | 0 | 15,602 |
| authors_missing | 모두 빈칸 | 15,602 | 0 |
| license_missing | 모두 빈칸 | 15,602 | 0 |
| license_original | 문자 | 0 | 2 |
| reuse_status | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |

### paper_efficacy_candidates.csv (박소희, 541행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| evidence_id | 문자 | 0 | 541 |
| paper_id | 정수 | 0 | 405 |
| ingredient_id | 문자 | 0 | 88 |
| ingredient_name | 문자 | 0 | 88 |
| outcome_candidate | 문자 | 0 | 30 |
| sentence_original | 문자 | 0 | 476 |
| negation_present | 문자 | 509 | 1 |
| is_review | 문자 | 461 | 1 |
| study_human | 문자 | 399 | 1 |
| study_animal | 문자 | 476 | 1 |
| study_cell | 문자 | 299 | 1 |
| context_flags | 문자 | 474 | 1 |
| source_url | 문자 | 0 | 405 |
| source_id | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |
| approve | 모두 빈칸 | 541 | 0 |

### paper_exclusions.csv (박소희, 445행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| paper_id | 문자 | 0 | 445 |
| pmid | 정수 | 45 | 400 |
| pmcid | 문자 | 1 | 444 |
| doi | 문자 | 45 | 400 |
| year | 정수 | 0 | 4 |
| title | 문자 | 0 | 444 |
| status | 문자 | 0 | 1 |
| reason | 문자 | 0 | 2 |
| is_review | 문자 | 428 | 1 |
| study_human | 문자 | 428 | 1 |
| study_animal | 문자 | 435 | 1 |
| study_cell | 문자 | 431 | 1 |
| review_status | 문자 | 0 | 1 |

### paper_ingredient.csv (박소희, 5,883행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| paper_id | 문자 | 0 | 4,439 |
| ingredient_id | 문자 | 0 | 206 |
| query_name | 문자 | 0 | 206 |
| ambiguous_name | 문자 | 4,786 | 1 |
| review_status | 문자 | 0 | 1 |

### paper_original_review.csv (박소희, 17행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| paper_id | 문자 | 0 | 17 |
| pmcid | 문자 | 0 | 17 |
| authors_xml | 문자 | 0 | 17 |
| license_urls | 문자 | 1 | 1 |
| license_text_original | 문자 | 0 | 8 |
| body_present | 문자 | 10 | 1 |
| source_file | 문자 | 0 | 17 |
| source_sha256 | 문자 | 0 | 17 |
| source_url | 문자 | 0 | 13 |
| metadata_check | 문자 | 0 | 1 |
| reuse_approval | 모두 빈칸 | 17 | 0 |
| review_status | 문자 | 0 | 1 |

### paper_reference_audit.csv (박소희, 99행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| evidence_id | 문자 | 0 | 99 |
| paper_id | 정수 | 0 | 68 |
| reference_status | 문자 | 0 | 2 |
| review_status | 문자 | 0 | 1 |

### paper_review_sample.csv (박소희, 50행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| paper_id | 정수 | 0 | 50 |
| pmid | 정수 | 0 | 50 |
| pmcid | 문자 | 0 | 50 |
| doi | 문자 | 0 | 50 |
| year | 정수 | 0 | 4 |
| title | 문자 | 0 | 50 |
| status | 문자 | 0 | 1 |
| reason | 문자 | 0 | 2 |
| is_review | 문자 | 43 | 1 |
| study_human | 문자 | 34 | 1 |
| study_animal | 문자 | 45 | 1 |
| study_cell | 문자 | 40 | 1 |
| review_status | 문자 | 0 | 1 |
| 실제로_무관 | 모두 빈칸 | 50 | 0 |

### paper_screening.csv (박소희, 22,526행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| paper_id | 문자 | 0 | 22,526 |
| pmid | 정수 | 102 | 22,424 |
| pmcid | 문자 | 43 | 22,483 |
| doi | 문자 | 74 | 22,452 |
| year | 정수 | 0 | 4 |
| title | 문자 | 0 | 22,520 |
| status | 문자 | 0 | 3 |
| reason | 문자 | 15,596 | 4 |
| is_review | 문자 | 18,069 | 1 |
| study_human | 문자 | 14,664 | 1 |
| study_animal | 문자 | 19,868 | 1 |
| study_cell | 문자 | 17,053 | 1 |
| review_status | 문자 | 0 | 1 |

### paper_search_ingredients.csv (박소희, 8,747행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| paper_id | 문자 | 0 | 7,117 |
| query_name | 문자 | 0 | 210 |
| ambiguous_name | 문자 | 5,181 | 1 |

### product.csv (박소희, 337행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| product_id | 문자 | 0 | 337 |
| barcode | 정수 | 0 | 337 |
| name | 문자 | 17 | 315 |
| brand | 문자 | 12 | 206 |
| product_type | 문자 | 0 | 3 |
| all_types | 문자 | 0 | 4 |
| countries | 문자 | 0 | 23 |
| ingredient_count | 정수 | 0 | 57 |
| matched_count | 정수 | 0 | 56 |
| url | 문자 | 0 | 337 |
| last_modified | 날짜 | 0 | 218 |
| source_id | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |

### product_exclusions.csv (박소희, 227행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| barcode | 정수 | 0 | 227 |
| name | 문자 | 42 | 181 |
| reason | 문자 | 0 | 2 |

### product_ingredient.csv (박소희, 8,716행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| product_id | 문자 | 0 | 337 |
| position | 정수 | 0 | 85 |
| raw_name | 문자 | 0 | 3,291 |
| ingredient_id | 문자 | 1,045 | 1,262 |
| match_method | 문자 | 0 | 7 |

### product_unmatched_ingredients.csv (박소희, 906행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| raw_name | 문자 | 0 | 906 |
| count | 정수 | 0 | 11 |

### regulation.csv (박소희, 80,190행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| regulation_id | 문자 | 0 | 80,190 |
| ingredient_id | 문자 | 5,081 | 5,795 |
| country_code | 문자 | 0 | 14 |
| substance_name | 문자 | 0 | 7,165 |
| cas_no | 문자 | 10,675 | 3,860 |
| type | 문자 | 0 | 3 |
| judgement | 문자 | 0 | 3 |
| max_concentration | 문자 | 76,140 | 538 |
| product_scope | 문자 | 76,342 | 219 |
| conditions | 문자 | 52,461 | 1,898 |
| reference | 문자 | 51,653 | 7,610 |
| original_region | 문자 | 0 | 9 |
| match_method | 문자 | 0 | 9 |
| source_id | 문자 | 0 | 6 |
| source_file | 문자 | 0 | 20 |
| as_of | 문자 | 51,653 | 7 |
| review_status | 문자 | 0 | 1 |

### regulation_coverage.csv (박소희, 14행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country_code | 문자 | 0 | 14 |
| regulation_rows | 정수 | 0 | 6 |
| unlinked_rows | 정수 | 0 | 6 |
| coverage_status | 문자 | 0 | 1 |
| no_match_label | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |

### regulation_document_pages.csv (박소희, 124행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country_code | 문자 | 0 | 4 |
| source_file | 문자 | 0 | 7 |
| source_sha256 | 문자 | 0 | 7 |
| page | 정수 | 0 | 61 |
| text_method | 문자 | 0 | 2 |
| ocr_confidence_min | 소수 | 112 | 12 |
| ocr_confidence_mean | 소수 | 112 | 12 |
| text_original | 문자 | 0 | 124 |
| review_status | 문자 | 0 | 1 |

### regulation_exclusions.csv (박소희, 21,073행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| source_id | 문자 | 0 | 4 |
| region | 문자 | 0 | 9 |
| name | 문자 | 0 | 6,148 |
| reason | 문자 | 0 | 2 |

### regulation_extraction_candidates.csv (박소희, 47행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| candidate_id | 문자 | 0 | 47 |
| country_code | 문자 | 0 | 2 |
| ingredient_id | 문자 | 30 | 17 |
| substance_name_original | 문자 | 0 | 47 |
| rule_type_candidate | 문자 | 0 | 2 |
| max_concentration_original | 문자 | 30 | 10 |
| scope_original | 문자 | 0 | 2 |
| conditions_original | 문자 | 0 | 2 |
| source_file | 문자 | 0 | 2 |
| source_sha256 | 문자 | 0 | 2 |
| page | 정수 | 0 | 2 |
| reference | 문자 | 0 | 47 |
| match_method | 문자 | 0 | 3 |
| review_status | 문자 | 0 | 1 |
| approve | 모두 빈칸 | 47 | 0 |

### regulation_summary.csv (박소희, 53,693행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| ingredient_id | 문자 | 0 | 5,795 |
| country_code | 문자 | 0 | 14 |
| judgement | 문자 | 0 | 3 |
| needs_check | 문자 | 43,766 | 1 |
| sources | 문자 | 0 | 9 |
| row_count | 정수 | 0 | 5 |
| review_status | 문자 | 0 | 1 |

### regulation_table_blocks.csv (박소희, 11행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| block_id | 문자 | 0 | 11 |
| country_code | 문자 | 0 | 1 |
| source_file | 문자 | 0 | 1 |
| source_sha256 | 문자 | 0 | 1 |
| page | 정수 | 0 | 9 |
| table_index | 정수 | 0 | 2 |
| cells_json | 문자 | 0 | 11 |
| needs_manual_split | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |

### regulation_unlinked_review.csv (박소희, 1,919행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| claim_key | 문자 | 0 | 1,919 |
| ingredient_id | 모두 빈칸 | 1,919 | 0 |
| substance_name | 문자 | 0 | 1,684 |
| cas_no | 문자 | 681 | 781 |
| type | 문자 | 0 | 3 |
| judgement | 문자 | 0 | 3 |
| max_concentration | 문자 | 1,628 | 172 |
| product_scope | 문자 | 1,815 | 43 |
| conditions | 문자 | 1,434 | 300 |
| reference | 문자 | 0 | 1,734 |
| original_region | 문자 | 0 | 5 |
| match_method | 문자 | 0 | 2 |
| source_id | 문자 | 0 | 5 |
| source_file | 문자 | 0 | 18 |
| as_of | 문자 | 0 | 7 |
| country_codes | 문자 | 0 | 5 |
| expanded_rows | 정수 | 0 | 4 |
| resolution_status | 문자 | 0 | 1 |
| review_status | 문자 | 0 | 1 |

### regulation_unmatched.csv (박소희, 1,870행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| source_id | 문자 | 0 | 5 |
| substance_name | 문자 | 0 | 1,734 |
| type | 문자 | 0 | 3 |
| cas_no | 문자 | 637 | 781 |
| ingredient_id | 문자 | 1,868 | 2 |

### source.csv (박소희, 12행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| source_id | 문자 | 0 | 12 |
| name | 문자 | 0 | 12 |
| file_path | 문자 | 0 | 9 |

### trend.csv (박소희, 14,352행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country_code | 문자 | 0 | 14 |
| language | 문자 | 0 | 2 |
| keyword | 문자 | 0 | 23 |
| week_start | 날짜 | 0 | 208 |
| value | 정수 | 0 | 100 |
| request_id | 문자 | 0 | 23 |
| source_id | 문자 | 0 | 1 |

### trend_region.csv (박소희, 112행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country_code | 문자 | 0 | 14 |
| keyword | 문자 | 0 | 8 |
| value | 정수 | 0 | 47 |
| request_id | 문자 | 0 | 8 |
| source_id | 문자 | 0 | 1 |

### calendar_source_observations.jsonl (나지인, 1,672행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| checked_at | 모두 빈칸 | 1,672 | 0 |
| collected_at | 모두 빈칸 | 1,672 | 0 |
| countries | 목록·묶음 | 0 | 18 |
| country_scope | 문자 | 0 | 2 |
| end | 날짜 | 40 | 636 |
| event_category | 문자 | 215 | 3 |
| event_key | 문자 | 0 | 206 |
| event_name | 문자 | 0 | 220 |
| observation_id | 문자 | 0 | 1,672 |
| parse_status | 문자 | 0 | 5 |
| platforms | 목록·묶음 | 0 | 10 |
| prep_hint | 문자 | 1,030 | 3 |
| product_type | 모두 빈칸 | 1,672 | 0 |
| source_claim | 문자 | 0 | 19 |
| source_id | 문자 | 0 | 2 |
| source_institution | 문자 | 215 | 32 |
| source_row | 정수 | 0 | 1,459 |
| source_urls | 목록·묶음 | 0 | 58 |
| source_version | 문자 | 0 | 2 |
| start | 날짜 | 39 | 641 |
| year | 정수 | 0 | 5 |

### calendar_source_verification.jsonl (나지인, 76행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| access_status | 문자 | 0 | 6 |
| event_date_bindings | 정수 | 0 | 3 |
| source_tier | 문자 | 0 | 3 |
| url | 문자 | 0 | 76 |

### calendar_version_comparison.jsonl (나지인, 592행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country | 문자 | 0 | 14 |
| dates_equal | 참거짓 | 0 | 2 |
| decision | 문자 | 0 | 2 |
| long_end | 날짜 | 0 | 71 |
| long_new_urls | 목록·묶음 | 0 | 14 |
| long_observation_id | 문자 | 0 | 352 |
| long_start | 날짜 | 0 | 68 |
| platforms | 목록·묶음 | 0 | 3 |
| wide_end | 날짜 | 1 | 70 |
| wide_observation_id | 문자 | 0 | 122 |
| wide_start | 날짜 | 1 | 67 |

### consumer_products_reference.jsonl (나지인, 547행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country | 문자 | 0 | 14 |
| found_in_local_products | 참거짓 | 0 | 1 |
| official_product_id | 정수 | 0 | 547 |
| product_name_variants | 목록·묶음 | 0 | 538 |
| product_ref | 문자 | 0 | 547 |
| product_type_basis | 문자 | 0 | 10 |
| product_type_candidate | 문자 | 231 | 3 |
| product_url | 모두 빈칸 | 547 | 0 |
| source_ids | 목록·묶음 | 0 | 389 |

### consumer_review_coverage.jsonl (나지인, 42행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| conditional_analysis_count | 정수 | 0 | 40 |
| country | 문자 | 0 | 14 |
| first_review_date | 날짜 | 0 | 42 |
| last_review_date | 날짜 | 0 | 30 |
| low_rating_sample_only_count | 정수 | 0 | 2 |
| product_count | 정수 | 0 | 12 |
| product_type_candidate | 문자 | 0 | 3 |
| retained_review_count | 정수 | 0 | 39 |
| sample_status | 문자 | 0 | 2 |
| top_product_share_pct | 소수 | 0 | 40 |

### consumer_review_metadata.jsonl (나지인, 14,592행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| analysis_status | 문자 | 0 | 3 |
| collected_at | 문자 | 70 | 1,645 |
| collection_orders | 목록·묶음 | 0 | 5 |
| country | 문자 | 0 | 14 |
| json_path | 문자 | 0 | 144 |
| language | 모두 빈칸 | 14,592 | 0 |
| language_candidate | 문자 | 4,517 | 11 |
| language_candidate_basis | 문자 | 0 | 7 |
| language_status | 문자 | 0 | 1 |
| low_rating_sample_only | 참거짓 | 0 | 2 |
| pii_flags | 목록·묶음 | 0 | 4 |
| product_link_status | 문자 | 0 | 1 |
| product_ref | 문자 | 0 | 547 |
| product_type_basis | 문자 | 0 | 10 |
| product_type_candidate | 문자 | 5,943 | 3 |
| product_type_verified | 모두 빈칸 | 14,592 | 0 |
| rating | 정수 | 0 | 5 |
| review_date | 날짜 | 0 | 1,219 |
| review_key | 문자 | 0 | 14,592 |
| script_hint | 목록·묶음 | 0 | 12 |
| sentiment | 모두 빈칸 | 14,592 | 0 |
| short_text_manual_review | 참거짓 | 0 | 2 |
| source_id | 문자 | 0 | 550 |
| source_row | 정수 | 0 | 10 |
| text_length | 정수 | 0 | 389 |
| text_present | 참거짓 | 0 | 2 |
| topic | 모두 빈칸 | 14,592 | 0 |

### consumer_review_product_links.jsonl (나지인, 14,592행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country | 문자 | 0 | 14 |
| existing_db_status | 문자 | 0 | 1 |
| exists_in_previous_raw | 참거짓 | 0 | 2 |
| link_status | 문자 | 0 | 1 |
| match_source_ids | 목록·묶음 | 0 | 389 |
| official_product_id | 정수 | 0 | 547 |
| product_ref | 문자 | 0 | 547 |
| review_key | 문자 | 0 | 14,592 |

### consumer_review_rating_counts.jsonl (나지인, 178행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country | 문자 | 0 | 14 |
| is_nationally_representative | 참거짓 | 0 | 1 |
| product_type_candidate | 문자 | 0 | 3 |
| rating | 정수 | 0 | 5 |
| review_count | 정수 | 0 | 61 |
| service_approval | 문자 | 0 | 1 |

### export_actual_series_staging.jsonl (나지인, 658행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country | 문자 | 0 | 14 |
| export_amount_native | 정수 | 0 | 639 |
| export_amount_usd | 정수 | 0 | 639 |
| month | 날짜 | 0 | 47 |
| source_amount_unit | 문자 | 0 | 1 |
| source_id | 문자 | 0 | 4 |
| statistic_scope | 문자 | 0 | 1 |

### export_summary_staging.jsonl (나지인, 14행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country | 문자 | 0 | 14 |
| last_6m_export_native | 정수 | 0 | 14 |
| last_6m_export_usd | 정수 | 0 | 14 |
| last_six_months | 목록·묶음 | 0 | 14 |
| period_end | 날짜 | 0 | 1 |
| rank_within_14_countries | 정수 | 0 | 14 |
| recent_3m_yoy_pct | 소수 | 0 | 14 |
| unit | 문자 | 0 | 1 |
| validation_status | 문자 | 0 | 1 |

### fastmoss_products_staging.jsonl (나지인, 979행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country | 문자 | 0 | 14 |
| currency | 문자 | 0 | 11 |
| displayed_price | 소수 | 356 | 336 |
| displayed_price_high | 소수 | 0 | 606 |
| displayed_price_low | 소수 | 0 | 567 |
| gmv_currency_estimate | 문자 | 0 | 11 |
| gmv_unit_verified | 모두 빈칸 | 979 | 0 |
| listing_count | 정수 | 0 | 3 |
| observed_raw_to_display_ratio | 문자 | 0 | 58 |
| period_basis | 문자 | 0 | 3 |
| period_candidate | 날짜 | 0 | 9 |
| period_gmv_raw | 소수 | 0 | 879 |
| period_units_sold | 정수 | 0 | 722 |
| price_basis | 문자 | 0 | 2 |
| price_variant_count | 정수 | 0 | 3 |
| product_id | 정수 | 0 | 725 |
| product_type | 문자 | 0 | 3 |
| raw_floor_price | 소수 | 0 | 557 |
| realized_average_price | 모두 빈칸 | 979 | 0 |
| shop_id | 정수 | 0 | 428 |
| snapshot_key | 날짜 | 0 | 9 |
| source_id | 문자 | 0 | 236 |
| source_row | 정수 | 0 | 10 |
| validation_status | 문자 | 0 | 1 |
| volume_evidence | 문자 | 558 | 1 |
| volume_unit | 문자 | 558 | 2 |
| volume_value | 소수 | 558 | 40 |

### fastmoss_sales_share_staging.jsonl (나지인, 106행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country | 문자 | 0 | 14 |
| gmv_share_pct | 모두 빈칸 | 106 | 0 |
| period_units_sold | 정수 | 0 | 105 |
| product_count | 정수 | 0 | 23 |
| product_type | 문자 | 0 | 3 |
| scope | 문자 | 0 | 1 |
| snapshot_key | 날짜 | 0 | 9 |
| unit_share_pct | 소수 | 0 | 85 |
| validation_status | 문자 | 0 | 1 |

### manufacturer_certification_links_staging.jsonl (나지인, 187행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| business_number | 정수 | 0 | 175 |
| candidate_site_count | 정수 | 0 | 5 |
| certification_id | 문자 | 0 | 187 |
| link_status | 문자 | 0 | 3 |
| registration_id | 정수 | 6 | 172 |
| site_id | 문자 | 6 | 181 |

### manufacturer_certifications_staging.jsonl (나지인, 187행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| business_number | 정수 | 0 | 175 |
| certification_id | 문자 | 0 | 187 |
| company_name | 문자 | 0 | 175 |
| country | 문자 | 0 | 1 |
| current_certification_status | 모두 빈칸 | 187 | 0 |
| raw_material_flag | 문자 | 0 | 1 |
| retrieved_at | 날짜 | 0 | 1 |
| site_address | 문자 | 4 | 59 |
| source_id | 문자 | 0 | 1 |
| source_row | 정수 | 0 | 187 |
| source_url | 문자 | 0 | 1 |
| validation_status | 문자 | 0 | 1 |

### manufacturer_companies_staging.jsonl (나지인, 4,135행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| business_number | 정수 | 0 | 4,135 |
| cgmp_current_status | 모두 빈칸 | 4,135 | 0 |
| country | 문자 | 0 | 1 |
| names | 목록·묶음 | 0 | 4,134 |
| registration_count | 정수 | 0 | 3 |
| registration_ids | 목록·묶음 | 0 | 4,135 |

### manufacturer_manual_evidence_staging.jsonl (나지인, 22행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| business_number | 정수 | 16 | 6 |
| checked_at | 날짜 | 0 | 1 |
| company_name | 문자 | 0 | 22 |
| country | 문자 | 0 | 1 |
| evidence_id | 문자 | 0 | 22 |
| lead_time | 모두 빈칸 | 22 | 0 |
| manufacturer_confirmed | 모두 빈칸 | 22 | 0 |
| moq_conditions | 문자 | 0 | 19 |
| moq_native | 정수 | 3 | 4 |
| official_contact_url | 문자 | 1 | 21 |
| raw_company_role | 문자 | 0 | 20 |
| source_id | 문자 | 0 | 1 |
| source_row | 정수 | 0 | 22 |
| source_url | 문자 | 0 | 22 |
| supported_forms_claim | 문자 | 0 | 21 |
| unit_cost | 모두 빈칸 | 22 | 0 |
| validation_status | 문자 | 0 | 1 |

### manufacturer_registrations_staging.jsonl (나지인, 4,140행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| business_number | 정수 | 0 | 4,135 |
| company_name | 문자 | 0 | 4,135 |
| country | 문자 | 0 | 1 |
| industry | 문자 | 0 | 1 |
| permit_date | 날짜 | 0 | 2,062 |
| registration_id | 정수 | 0 | 4,140 |
| registration_status | 문자 | 0 | 1 |
| retrieved_at | 날짜 | 0 | 1 |
| site_address | 문자 | 91 | 254 |
| site_count | 정수 | 0 | 4 |
| source_id | 문자 | 0 | 1 |
| source_row | 정수 | 0 | 4,140 |
| source_url | 문자 | 0 | 1 |

### manufacturer_reviews_staging.jsonl (나지인, 102행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| business_number | 정수 | 10 | 92 |
| business_number_basis | 문자 | 0 | 6 |
| candidate_status | 문자 | 0 | 4 |
| checked_at | 날짜 | 0 | 1 |
| company_name | 문자 | 0 | 102 |
| country | 문자 | 0 | 1 |
| decision_reason | 문자 | 0 | 6 |
| manufacturer_review_id | 문자 | 0 | 102 |
| moq_conditions | 문자 | 15 | 34 |
| moq_native | 정수 | 81 | 5 |
| official_contact_url | 문자 | 15 | 87 |
| recommendation_candidate | 참거짓 | 0 | 2 |
| registered_business_number | 정수 | 17 | 85 |
| review_decision | 문자 | 0 | 2 |
| review_note | 문자 | 15 | 68 |
| source_id | 문자 | 0 | 2 |
| source_row | 정수 | 0 | 63 |
| supported_forms_claim | 문자 | 17 | 77 |
| validation_status | 문자 | 0 | 1 |

### manufacturer_sites_staging.jsonl (나지인, 4,212행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| business_number | 정수 | 0 | 4,135 |
| company_name | 문자 | 0 | 4,135 |
| country | 문자 | 0 | 1 |
| industry | 문자 | 0 | 1 |
| listed_count | 정수 | 0 | 4 |
| permit_date | 날짜 | 0 | 2,062 |
| registration_id | 정수 | 0 | 4,140 |
| registration_status | 문자 | 0 | 1 |
| retrieved_at | 날짜 | 0 | 1 |
| site_address | 문자 | 29 | 254 |
| site_id | 문자 | 0 | 4,212 |
| source_id | 문자 | 0 | 1 |
| source_row | 정수 | 0 | 4,212 |
| source_url | 문자 | 0 | 1 |

### manufacturer_website_evidence.jsonl (나지인, 8행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| business_number_matches | 목록·묶음 | 0 | 5 |
| has_cgmp_claim | 참거짓 | 0 | 2 |
| has_moq_statement | 참거짓 | 0 | 2 |
| source_id | 문자 | 0 | 8 |
| source_url | 문자 | 0 | 8 |
| text_character_count | 정수 | 0 | 8 |
| validation_status | 문자 | 0 | 1 |

### market_size_staging.jsonl (나지인, 126행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| actual_or_estimate | 모두 빈칸 | 126 | 0 |
| collected_at | 모두 빈칸 | 126 | 0 |
| country | 문자 | 0 | 9 |
| currency | 모두 빈칸 | 126 | 0 |
| market_scope | 문자 | 0 | 12 |
| scale | 모두 빈칸 | 126 | 0 |
| source_column | 정수 | 0 | 3 |
| source_id | 문자 | 0 | 4 |
| source_row | 정수 | 0 | 14 |
| source_url | 문자 | 0 | 1 |
| validation_status | 문자 | 0 | 1 |
| value_native | 정수 | 0 | 114 |
| year | 정수 | 0 | 3 |

### market_size_unit_candidates.jsonl (나지인, 126행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| applied_to_staging | 참거짓 | 0 | 1 |
| conversion_basis | 문자 | 0 | 2 |
| country | 문자 | 0 | 9 |
| derived_bn_usd_candidate | 소수 | 0 | 114 |
| market_scope | 문자 | 0 | 12 |
| owner_interpretation | 문자 | 0 | 2 |
| service_approval | 문자 | 0 | 1 |
| source_column | 정수 | 0 | 3 |
| source_id | 문자 | 0 | 4 |
| source_label | 문자 | 0 | 1 |
| source_row | 정수 | 0 | 14 |
| value_native | 정수 | 0 | 114 |
| verification_status | 문자 | 0 | 2 |
| year | 정수 | 0 | 3 |

### marketing_calendar_events.jsonl (나지인, 1,552행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| checked_at | 날짜 | 1,514 | 1 |
| collected_at | 모두 빈칸 | 1,552 | 0 |
| conflicting_ranges | 목록·묶음 | 0 | 1 |
| countries | 목록·묶음 | 0 | 17 |
| country_participation_verified | 참거짓 | 0 | 2 |
| country_scope | 문자 | 0 | 2 |
| date_rule_check | 문자 | 0 | 3 |
| display_as_confirmed | 참거짓 | 0 | 2 |
| end | 날짜 | 40 | 636 |
| event_category | 문자 | 95 | 3 |
| event_id | 문자 | 0 | 1,552 |
| event_key | 문자 | 0 | 206 |
| event_name | 문자 | 0 | 214 |
| observation_id | 문자 | 0 | 1,551 |
| official_date_verified | 참거짓 | 0 | 2 |
| official_evidence_scope | 문자 | 1,514 | 2 |
| official_source_url | 문자 | 1,514 | 16 |
| parse_status | 문자 | 0 | 5 |
| platforms | 목록·묶음 | 0 | 9 |
| prep_hint | 문자 | 1,031 | 3 |
| press_mention_urls | 목록·묶음 | 0 | 46 |
| product_type | 모두 빈칸 | 1,552 | 0 |
| related_observation_ids | 목록·묶음 | 0 | 83 |
| scope_class | 문자 | 0 | 5 |
| source_claim | 문자 | 0 | 18 |
| source_id | 문자 | 0 | 2 |
| source_institution | 문자 | 95 | 32 |
| source_row | 정수 | 0 | 1,459 |
| source_urls | 목록·묶음 | 0 | 58 |
| source_version | 문자 | 0 | 2 |
| start | 날짜 | 39 | 641 |
| state | 문자 | 0 | 11 |
| ui_status_candidate | 문자 | 0 | 4 |
| year | 정수 | 0 | 5 |

### marketing_event_occurrences.jsonl (나지인, 1,805행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| checked_at | 날짜 | 1,767 | 1 |
| country | 문자 | 0 | 14 |
| end | 날짜 | 53 | 636 |
| event_category | 문자 | 108 | 3 |
| event_id | 문자 | 0 | 1,552 |
| event_key | 문자 | 0 | 206 |
| event_name | 문자 | 0 | 214 |
| occurrence_no | 정수 | 0 | 5 |
| official_source_url | 문자 | 1,767 | 16 |
| platform | 문자 | 0 | 9 |
| prep_hint | 문자 | 1,035 | 3 |
| source_id | 문자 | 0 | 2 |
| source_row | 정수 | 0 | 1,459 |
| source_urls | 목록·묶음 | 0 | 58 |
| start | 날짜 | 52 | 641 |
| state | 문자 | 0 | 11 |
| ui_status_candidate | 문자 | 0 | 4 |
| year | 정수 | 0 | 5 |

### price_bands_staging.jsonl (나지인, 147행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| comparability | 문자 | 0 | 2 |
| country | 문자 | 0 | 14 |
| currency | 문자 | 0 | 11 |
| group_id | 문자 | 0 | 147 |
| largest_shop_pct | 소수 | 0 | 18 |
| max | 소수 | 0 | 130 |
| median | 소수 | 0 | 129 |
| min | 소수 | 0 | 129 |
| platform | 문자 | 0 | 1 |
| price_kind | 문자 | 0 | 1 |
| product_type_candidate | 문자 | 0 | 3 |
| q25 | 소수 | 0 | 136 |
| q75 | 소수 | 0 | 134 |
| sample_count | 정수 | 0 | 13 |
| sample_status | 문자 | 0 | 2 |
| shop_count | 정수 | 0 | 9 |
| snapshot_key | 날짜 | 0 | 1 |
| validation_status | 문자 | 0 | 1 |
| volume_unit | 문자 | 38 | 2 |
| volume_value | 소수 | 38 | 30 |

### price_observations_staging.jsonl (나지인, 364행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country | 문자 | 0 | 14 |
| currency | 문자 | 0 | 11 |
| displayed_price | 소수 | 0 | 253 |
| displayed_price_high | 소수 | 0 | 253 |
| displayed_price_low | 소수 | 0 | 253 |
| gmv_currency_estimate | 문자 | 0 | 11 |
| gmv_unit_verified | 모두 빈칸 | 364 | 0 |
| listing_count | 정수 | 0 | 3 |
| observed_raw_to_display_ratio | 문자 | 0 | 20 |
| period_basis | 문자 | 0 | 3 |
| period_candidate | 날짜 | 0 | 1 |
| period_gmv_raw | 소수 | 0 | 298 |
| period_units_sold | 정수 | 0 | 282 |
| platform | 문자 | 0 | 1 |
| price | 소수 | 0 | 253 |
| price_basis | 문자 | 0 | 1 |
| price_kind | 문자 | 0 | 1 |
| price_variant_count | 정수 | 0 | 3 |
| product_id | 정수 | 0 | 364 |
| product_type | 문자 | 0 | 3 |
| raw_floor_price | 소수 | 0 | 257 |
| realized_average_price | 모두 빈칸 | 364 | 0 |
| shop_id | 정수 | 0 | 209 |
| snapshot_key | 날짜 | 0 | 1 |
| source_id | 문자 | 0 | 136 |
| source_row | 정수 | 0 | 10 |
| validation_status | 문자 | 0 | 1 |
| volume_evidence | 문자 | 207 | 1 |
| volume_unit | 문자 | 207 | 2 |
| volume_value | 소수 | 207 | 30 |

### product_master_staging.jsonl (나지인, 736행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country | 문자 | 0 | 14 |
| has_monthly_metrics | 참거짓 | 0 | 2 |
| launch_date | 날짜 | 0 | 479 |
| platform | 문자 | 0 | 1 |
| platform_category | 문자 | 0 | 3 |
| product_id | 정수 | 0 | 736 |
| product_ref | 문자 | 0 | 736 |
| product_type | 문자 | 0 | 3 |
| shop_id | 정수 | 0 | 433 |
| shop_name | 문자 | 0 | 413 |
| source_id | 문자 | 0 | 223 |
| source_row | 정수 | 0 | 10 |
| title | 문자 | 0 | 722 |
| validation_status | 문자 | 0 | 1 |
| volume_unit | 문자 | 417 | 2 |
| volume_value | 소수 | 417 | 42 |

### review_aggregates_staging.jsonl (나지인, 0행)

빈 파일이다.

### review_metadata_audit.jsonl (나지인, 20행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| country_context | 문자 | 0 | 1 |
| expectation_vs_usage | 모두 빈칸 | 20 | 0 |
| product_link_status | 문자 | 0 | 1 |
| product_type_candidate | 모두 빈칸 | 20 | 0 |
| quality | 문자 | 0 | 1 |
| rating | 정수 | 0 | 2 |
| review_date | 날짜 | 0 | 9 |
| shipping_vs_product | 모두 빈칸 | 20 | 0 |
| source_id | 문자 | 0 | 2 |
| source_row | 정수 | 0 | 10 |
| topic | 모두 빈칸 | 20 | 0 |
| validation_status | 문자 | 0 | 1 |

### trade_monthly_staging.jsonl (나지인, 658행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| collected_at | 모두 빈칸 | 658 | 0 |
| country | 문자 | 0 | 14 |
| export_amount_native | 정수 | 0 | 639 |
| export_amount_usd | 정수 | 0 | 639 |
| export_weight_kg | 소수 | 0 | 621 |
| export_weight_native | 소수 | 0 | 621 |
| hs_code | 정수 | 0 | 1 |
| import_amount_native | 정수 | 0 | 503 |
| import_amount_usd | 정수 | 0 | 503 |
| import_weight_kg | 소수 | 0 | 446 |
| import_weight_native | 소수 | 0 | 446 |
| month | 날짜 | 0 | 47 |
| product_type | 모두 빈칸 | 658 | 0 |
| provisional | 모두 빈칸 | 658 | 0 |
| reporter_country | 문자 | 0 | 1 |
| source_amount_unit | 문자 | 0 | 1 |
| source_id | 문자 | 0 | 4 |
| source_row | 정수 | 0 | 584 |
| source_url | 문자 | 0 | 1 |
| source_weight_unit | 문자 | 0 | 1 |
| statistic_scope | 문자 | 0 | 1 |
| validation_status | 문자 | 0 | 1 |

### unit_confirmation_register.jsonl (나지인, 6행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| applied_to_staging | 참거짓 | 0 | 2 |
| confirmation_id | 문자 | 0 | 6 |
| dataset | 문자 | 0 | 2 |
| decided_on | 날짜 | 4 | 1 |
| official_basis_status | 문자 | 0 | 2 |
| open_question | 문자 | 0 | 3 |
| owner_answer | 문자 | 0 | 4 |
| owner_reply_status | 문자 | 0 | 1 |
| recorded_on | 날짜 | 0 | 1 |
| scope | 문자 | 0 | 6 |
| service_approval | 문자 | 0 | 2 |
| source_label | 문자 | 0 | 3 |
| source_url | 문자 | 0 | 5 |

### radar_mock_markets.jsonl (나지인, 42행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| assumptions | 목록·묶음 | 0 | 4 |
| channel_claim | 문자 | 0 | 14 |
| country | 문자 | 0 | 14 |
| data_source_type | 문자 | 0 | 1 |
| is_mock | 참거짓 | 0 | 1 |
| market_ref | 문자 | 0 | 42 |
| market_settings | 목록·묶음 | 0 | 42 |
| original_market_id | 문자 | 0 | 42 |
| product_name | 문자 | 0 | 3 |
| product_type | 문자 | 0 | 3 |
| source_id | 문자 | 0 | 1 |

### radar_mock_scenarios.jsonl (나지인, 126행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| description | 문자 | 0 | 5 |
| events | 목록·묶음 | 0 | 5 |
| initial_review_count | 정수 | 0 | 1 |
| initial_stock | 정수 | 0 | 1 |
| is_mock | 참거짓 | 0 | 1 |
| market_ref | 문자 | 0 | 42 |
| scenario_id | 문자 | 0 | 3 |
| scenario_name | 문자 | 0 | 3 |
| scenario_ref | 문자 | 0 | 126 |
| source_id | 문자 | 0 | 1 |
| summary_original | 목록·묶음 | 0 | 126 |

### radar_mock_weeks.jsonl (나지인, 1,008행)

| 컬럼 | 읽힌 형태 | 빈칸 | 서로 다른 값 |
|---|---|---|---|
| data_source_type | 문자 | 0 | 1 |
| forecast_sales | 정수 | 0 | 31 |
| inbound | 정수 | 0 | 2 |
| is_mock | 참거짓 | 0 | 1 |
| lost_sales | 정수 | 0 | 1 |
| market_ref | 문자 | 0 | 42 |
| observation_ref | 문자 | 0 | 1,008 |
| on_order | 정수 | 0 | 3 |
| ordered | 정수 | 0 | 2 |
| rating | 소수 | 0 | 4 |
| review_count | 정수 | 0 | 6 |
| sales | 정수 | 0 | 84 |
| scenario_ref | 문자 | 0 | 126 |
| source_id | 문자 | 0 | 1 |
| source_json_path | 문자 | 0 | 1,008 |
| source_row | 정수 | 0 | 8 |
| stock | 정수 | 0 | 390 |
| stock_days | 소수 | 0 | 351 |
| validation_status | 문자 | 0 | 1 |
| vs_forecast_pct | 소수 | 0 | 169 |
| week | 정수 | 0 | 8 |
| week_start | 날짜 | 0 | 8 |
