# ML, RAG, 에이전트 데이터 활용 매핑표

> **통합 ERD v5, 2026-12-30.** PostgreSQL + pgvector 기준이다. 표 45개(참조 32 + 서비스 13)와 View 6개. 2026-12-31 공용 DB(기존 EC2)에 표를 만들고 성분·규제와 시장 데이터를 적재했다. 수출 예측 표(#219)는 아직 공용 DB에 없다. 논문은 적재 전이다. Neo4j는 고도화로 미뤘다.

| 기능 | 입력 | 조회 대상 | DB | JOIN·탐색 | 계산·분석 | 원본 확보 | 추가로 필요한 것 |
|---|---|---|---|---|---|---|---|
| 시장 분석 ML | 국가별 월 수출액 | trade_monthly | PostgreSQL | 없음 | 수출 예측 모델(MA3) | 확보(47개월) | 결과를 `market_indicators`에 저장하는 코드 |
| 소비자 리뷰 분석 | 리뷰 본문, 별점 | product_review + 접근 제한 파일 | PostgreSQL + 파일 | review_key로 연결 | 주제·감성 분류 | 본문은 파일에만 | 사람이 붙인 라벨 |
| 피치 레이더 | 8주 목업 | mock.radar_week | PostgreSQL | 상황 1번 | 재고 일수, 예상 대비 차이 | 목업만 있음 | 실제 판매 자료 |
| 성분·규제 확인 | 성분 번호, 국가 | v_regulation_by_country | PostgreSQL | 1번 | 규칙 코드 판정(TL-04) | 일부 | 미연결 조항 승인 |
| 논문 근거 검색(RAG) | 질문, 성분 번호 | paper_chunk, paper, paper_ingredient | PostgreSQL(pgvector) | 조각 → 논문 → 성분 | 의미 검색 + 영어 키워드 검색 | 초록·원본 XML | 번역, 조각, 임베딩, 검색 함수 |
| 성분 조합·충돌 확인 | 실험대 성분 번호들 | ingredient_pair_evidence | PostgreSQL | 성분 → 근거 → 논문 | 규칙 코드 판정(TL-13) | 승인 0건 | 근거 승인 |
| 제조사 추천 | 희망 수량, 유형 | v_manufacturer_candidate | PostgreSQL | View 안에서 처리 | 수량 비교 | 일부 | 제조 유형 정리 |
| 시장 분석 에이전트 | 국가, 유형 | View 4개, search_interest | PostgreSQL | View 안에서 처리 | 없음 | 확보 | 없음 |
| 마케팅 에이전트 | 국가, 기간 | marketing_event, ad_expression_rule | PostgreSQL | 1번 | 문구 검사(TL-05) | 확보 | 없음 |
| 연구 에이전트 | 성분, 국가, 질문 | ingredient, 규제 View, paper_chunk, reference_product | PostgreSQL | 위 도구를 차례로 호출 | 없음 | 일부 | 조합 근거, 효능 자료 |

## 조회 규칙

- 에이전트는 읽기 전용 계정으로 정해진 도구만 쓴다. SQL을 직접 만들지 않는다.
- 답에는 값, 단위, 기준일, 출처, 확인 상태를 함께 넘긴다.
- 규제 판정과 조합 판정은 규칙 코드가 한다. 모델은 설명만 한다.
- `paper_ingredient`는 "그 이름으로 검색됨"이다. 효능 근거로 말하지 않는다.
- 수출 예측은 가장 최근에 완성된 묶음 하나만 읽고, 실적이 아니라 예측이라고 밝힌다. 기준월과 모델 이름을 함께 넘긴다([23번 문서](23-export-forecast-contract.md)).
- `mock` 자료는 학습과 시장 분석 도구에서 읽지 못하게 권한을 나눈다.

## 논문 처리 단계

임베딩은 `text-embedding-3-small` 512차원이고 번역 모델은 조각마다 `translation_model`에 남긴다.

| 단계 | 방법 |
|---|---|
| 수집 | 원본 보관(XML, 없으면 PDF·초록), 논문 정보는 `paper` |
| 이름표 | XML 태그를 코드로 읽어 `label` 부여 |
| 번역 | 언어 모델로 한국어 번역, 영어 원문 함께 보관 |
| 조각 | 이름표가 다른 글은 섞지 않음 |
| 임베딩 | text-embedding-3-small, 512차원 |
| 저장 | `paper_chunk`(halfvec 512, HNSW cosine) |

sLLM은 검색된 근거를 설명에 쓰고, 판정은 규칙 코드가 한다.

## 나중에 더할 표

입력과 출력이 정해지지 않아 지금은 만들지 않는다.

| 후보 | 더할 때 |
|---|---|
| 리뷰 주제·감성 결과 | 사람 라벨로 검증한 뒤 |
| 성분 효능 | 근거가 있는 효능 자료를 받은 뒤 |
| 성분 계열의 조합 규칙 | 후보 18건을 승인하고, AHA 같은 계열에 어떤 성분이 드는지 정한 뒤 |
| 숫자로 바꾼 규제 한도 | 조건별 한도를 사람이 확인한 뒤 |
| 관측값 정정 이력 | 관세청 자동 수집을 시작할 때 |
| 실제 판매·재고 | 판매 채널을 연결할 때 |
