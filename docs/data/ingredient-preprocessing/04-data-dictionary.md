# 데이터 사전

> 이슈 #192, 2026-12-30 실행 기준. 원본과 결과 파일은 저장소에 없다. **확정 스키마가 아니다.** 현재 결과는 데이터 폴더의 `전처리/`에 UTF-8 CSV로 생긴다. 여러 값은 `|`로 구분한다.

## 표 목록

| 표 | 행 수 | 기본키 후보 | 내용 |
|---|---|---|---|
| `ingredient` | 26,633 | ingredient_id | 성분 |
| `ingredient_alias` | 64,887 | ingredient_id, alias, lang, source_id, match_method | 성분의 다른 이름 |
| `regulation` | 80,196 | regulation_id | 국가×성분 규제 조항 |
| `ad_rule` | 90 | rule_id | 광고 표현 규칙 |
| `paper` | 15,602 | paper_id | 선별된 논문 |
| `paper_ingredient` | 5,883 | paper_id, ingredient_id | 검색어 기준 연결 |
| `product` | 337 | product_id | Open Beauty Facts 제품 |
| `product_ingredient` | 8,716 | product_id, position | 제품 전성분 |
| `trend` | 14,352 | country_code, language, keyword, week_start, request_id | 주간 검색 관심도 |
| `trend_region` | 112 | country_code, keyword, request_id | 국가별 관심도 |
| `source` | 12 | source_id | 출처 |

## 열

| 표 | 열 |
|---|---|
| ingredient | ingredient_id, name_ko, name_en, cas_no, cas_source(CAS를 가져온 곳), mfds_regl_code, kcia_code, origin_note(기원 설명), source_id, match_status(`master`/`unmatched`), name_en_duplicated |
| ingredient_alias | ingredient_id, alias, lang(`ko`/`en`/`mixed`), source_id, match_method |
| regulation | regulation_id, ingredient_id, country_code, substance_name, cas_no, type(`banned`/`restricted`/`allowed_list`), judgement(`금지`/`조건부 사용`/`확인 필요`), max_concentration(원문 문자열), product_scope, conditions, reference(조항 번호), original_region, match_method, source_id, source_file, as_of, review_status |
| ad_rule | rule_id, country_codes, category, judgement, summary_ko, quote_original, source_file, quote_found, needs_check, note, review_status, approve |
| paper | paper_id, pmid, pmcid, doi, year, title, abstract, is_review, study_human, study_animal, study_cell, url, source_id, review_status, authors, license |
| paper_ingredient | paper_id, ingredient_id, query_name, ambiguous_name, review_status |
| product | product_id, barcode, name, brand, product_type, all_types, countries, ingredient_count, matched_count, url, last_modified, source_id, review_status |
| product_ingredient | product_id, position, raw_name, ingredient_id, match_method |
| trend | country_code, language, keyword, week_start, value, request_id, source_id |
| trend_region | country_code, keyword, value, request_id, source_id |
| source | source_id, name, file_path |

## 쓸 때 주의

| 항목 | 내용 |
|---|---|
| 빈 값 | `max_concentration` 94.9%, `product_scope` 95.2%, `as_of` 64.4%가 비어 있다. 비어 있다고 제한이 없다는 뜻이 아니다 |
| `regulation.ingredient_id` | 6.4%(5,136행)가 비어 있다. 성분별 판정에 들어가지 않는다 |
| `regulation.match_method` | 식약처 행의 `unmatched`는 원료성분과 연결되지 않은 물질이라는 뜻이다. 자체 ID는 있다 |
| `product.brand` | 337개 중 325개에 있다. 이용자가 적은 표기라 대소문자와 이름이 통일돼 있지 않다 |
| ID와 바코드 | 문자열로 다룬다 |

## 표 사이 관계

```text
ingredient ─< ingredient_alias
ingredient ─< regulation
ingredient ─< paper_ingredient >─ paper
ingredient ─< product_ingredient >─ product
```

`regulation`, `paper_ingredient`, `product_ingredient`, `ingredient_alias`에 있는 ID는 모두 `ingredient`·`paper`에 존재한다(끊어진 연결 0건).

조합 근거 후보 99행의 논문 참조가 모두 `paper`에 연결된다. 누락됐던 12행에 해당하는 논문 6편을 원본에서 추가했다. 이 6편은 2023년 이전 자료로, 발행 연도 제한이 없는 조합·상충 수집의 예외다.

## 후속 전처리 결과 (#192)

기존 날짜별 `전처리/전달/<날짜>/` 배치도 읽는다. 현재 평면 배치가 있으면 이를 우선한다.

| 파일 | 행 수 | 의미 |
|---|---|---|
| `paper_reference_audit.csv` | 99 | 조합 후보의 논문 참조 확인 |
| `paper_efficacy_candidates.csv` | 541 | 논문 405편의 효능 문장 후보. 성분명·결과·피부 관련어 동시 등장, 눈 관련 문장 제외. 비교물질 언급은 별도 표시 |
| `regulation_document_pages.csv` | 124 | 일본·미국·필리핀·베트남 7개 원문의 쪽별 텍스트·파일 해시. 12쪽은 OCR |
| `regulation_extraction_candidates.csv` | 47 | 일본 별표1 30항목, 미국 M020.10 17항목의 원문 추출 후보 |
| `regulation_table_blocks.csv` | 11 | 일본 제한·보존제·UV 표의 셀 원형. 성분과 농도를 임의로 나누지 않음 |

후보는 `review_status=auto`이며 승인하지 않았다. 기존 `regulation.csv`·`ad_rule.csv`는 바꾸지 않았다. OCR 신뢰도는 모델 점수이며 정확도 보증이 아니다. OCR의 띄어쓰기·표·숫자는 원문과 대조해야 한다. M020 후보는 독점 적용·병용·제형 조건을 원문으로 함께 보존했으며 일반 화장품 허용 판정으로 사용하지 않는다.

## 일본 표 상세 분리

| 파일 | 행 수 | 의미 |
|---|---|---|
| `jp_regulation_candidates.csv` | 232 | 별표2~4의 성분 묶음 106개를 적용 범위별로 펼친 행. 원문 농도·단위·합계량·각주·PDF 좌표 보존 |
| `jp_regulation_extraction_audit.csv` | 11 | 표별 성분·값 텍스트의 누락·중복과 좌표 정렬 검사 |
| `jp_ingredient_match_candidates.csv` | 130 | 기존 별표1과 상세 표의 원문 이름. 44개는 번역을 거친 ID 후보가 있고 나머지는 이름 검토 필요 |

`blank_in_source`, `circle_in_source`, `prohibited_in_source`, `amount_in_source`는 원문 표기를 구분한 값이다. 허용·금지의 서비스 판정이 아니다. `amount_original`은 원문의 숫자 문자열이며 `unit_original`과 `is_group_total`, 적용 범위·각주를 함께 읽어야 한다. 232행은 원문 검토 후보이며 `regulation.csv`에 자동 병합하지 않는다.

## 일본 이름 검수 파일

| 파일 | 행 수 | 의미 |
|---|---|---|
| `jp_name_review_evidence.csv` | 44 | 대조한 공식 명칭·CAS·근거 URL·쪽/행·원문 해시·마스터 지문. 저장소 밖 검수 입력 |
| `jp_name_review.csv` | 44 | 이름·CAS 검사 결과. `NAME_CONFIRMED` 40, `SCOPE_REVIEW_REQUIRED` 3, `CAS_CONFLICT` 1 |
| `jp_name_review_issues.csv` | 4 | 이름 검수 통과 외 추가 확인 대상 |

`name_check`는 정확한 영문명·별칭 일치 여부, `cas_check`는 CAS를 독립적으로 확인한 범위를 나타낸다. `review_result`는 이름 대조 결과이며 사람 승인·규제 판정이 아니다. 원문 해시가 달라지면 중단하고, 마스터 지문이 바뀌면 `STALE_MASTER`로 보류한다. `human_approval_in_candidates`는 기존 후보의 승인값을 읽어 표시한 것이며 이 처리기가 승인값을 만들지는 않는다.

## 통합 ERD 문서 후속 수정

`paper.authors`는 원본 `authorString`(없으면 `authorList.author.fullName`), `paper.license`는 원본 `license`다. 저자는 15,602/15,602편에 있고 이용 조건 문자열도 15,602편 모두 있다. 기존 빈 저자 10편은 공식 PMC XML의 저자 명단으로 보완했다. 라이선스 문자열이 있다는 사실만으로 화면·학습·RAG 사용을 승인하지 않는다.

`product.last_modified`는 Unix 초 또는 ISO 시각에서 변환한 UTC 기준 `YYYY-MM-DD`다. 현재 337개 모두 유효하다. `source`에 `US_CFR`을 추가했다. 성분 ID와 규제 판정은 유지했다.

논문·조합 연결은 본명이 유일할 때 우선하고, 본명이 없으면 유일한 영문 동의어를 쓴다. 같은 본명이 여러 원료를 가리키면 동의어로 우회하지 않는다. 성분 검색 연결은 275행 증가했고, 조합 후보의 빈 성분 번호는 10칸에서 1칸으로 줄었다. 이는 효과·안전·나노 물성의 동일성을 인정한 것이 아니다.

검수 파일과 사람 확인이 남은 항목은 [06-erd-followup.md](06-erd-followup.md)를 따른다. 앞 절의 `ad_rule.csv` 미변경 설명은 이전 단계 기록이며, 이번에는 충돌 예시 4개의 요약·설명만 보완하고 승인값은 유지했다.

## 추가 원문 검수

`paper_original_review.csv` 17편, `ingredient_source_review.csv` 126개와 원문 행 근거, `combo_fulltext_review.csv` 8건을 추가했다. 최신 조합 전문 판단과 원문 대조 범위는 [07-original-source-review.md](07-original-source-review.md)를 따른다. 기존 초록 검수 결과와 사람 승인 여부를 구분한다.

## 멕시코·광고 원문 재대조

`mx_source_review.csv` 341행, `mx_source_evidence.csv` 111행, `ad_source_current_review.csv` 90행, `ad_document_current_review.csv` 12행을 추가했다. 원문 지지와 사람 승인·규제 판정은 다르다. 최신 범위와 재실행 방법은 [08-mexico-ad-source-review.md](08-mexico-ad-source-review.md)를 따른다.
