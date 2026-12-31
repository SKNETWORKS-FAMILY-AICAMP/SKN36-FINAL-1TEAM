# 성분·규제·근거 전처리 (14개국)

대상: 한국을 뺀 14개국(US GB FR DE IT ES JP TH VN ID MY SG PH MX), 세럼·토너·크림.
`../preprocessing/`, `../market_preprocessing/`과 별도로 원본부터 다시 수집해 만든 것이며 아직 팀 DB 설계와 맞추지 않았다.

## 흐름

```text
원본 폴더 ─ collectors(수집) ─ processors(정제) ─ 전처리/전달/<날짜>/*.csv
(저장소 밖)                    읽기만            제외·미연결은 전처리/*.csv
```

## 실행

저장소 루트에서 실행한다. 원본과 결과는 저장소 밖의 **데이터 폴더** 하나에 둔다.

```powershell
pip install -r data/pipelines/ingredient_preprocessing/requirements.txt
```

```powershell
python -m data.pipelines.ingredient_preprocessing.run_pipeline --data-root $env:FITCH_INGREDIENT_ROOT
```

| 옵션 | 내용 |
|---|---|
| `--data-root` | 데이터 폴더. 없으면 `FITCH_INGREDIENT_ROOT` 를 읽는다. 저장소 안이면 멈춘다 |
| `--only ingredients regulations` | 고른 처리기만 실행 |
| `--check` | 건수만 확인하고 저장하지 않는다 |

수집할 때만 `.env.example` 을 데이터 폴더에 `.env` 로 복사해 키를 적는다.

```powershell
python -m data.pipelines.ingredient_preprocessing.collectors.mfds
```

```powershell
python -m pytest data/pipelines/ingredient_preprocessing/tests -q
```

## 코드 구조

| 경로 | 역할 |
|---|---|
| `run_pipeline.py` | 옵션, 실행 순서. 논문 처리기 6개는 기본 실행에서 빠지며 `--only`로 고른다 |
| `report_eda.py` | EDA 보고서 |
| `common/paths.py`, `files.py` | 데이터 폴더 위치, CSV·`.env`·수집기록 |
| `common/normalization.py`, `settings.py`, `dictionaries.py` | 이름 비교 기준, 대상 국가·유형, 성분 사전 |
| `processors/ingredients.py` | 성분 표 |
| `processors/paper_filter.py`, `paper_tables.py` | 논문 선별, 전달표 |
| `processors/combo_evidence.py` | 성분 조합·상충 근거 **후보** 문장. 판정이 아니며 승인 전 |
| `processors/regulations.py`, `regulation_gb_mx.py`, `regulation_asean.py`, `regulation_us.py` | 국가별 규제표 |
| `processors/mx_candidates.py` | 멕시코 성분 연결 후보 |
| `processors/trends_products.py`, `ad_rules.py` | 트렌드·제품, 광고 표현 규칙 |
| `collectors/` | 식약처(`mfds`), 규제·광고 원문(`documents`), Trends(`trends`), 논문(`papers_broad`, `papers_by_ingredient`, `papers_combo`) |
| `config/` | 국가, 유형, 수집 대상, 검색 성분, 광고 규칙, 멕시코 성분명 후보 |

## 원천 (2026-12-30 수집)

| 원천 | 받는 방법 | 이용 범위 |
|---|---|---|
| 식약처 원료성분·사용제한·규제정보 | `collectors/mfds.py` (공공데이터포털 키) | 이용허락범위 제한 없음 |
| 국가별 규제·광고 원문 | `collectors/documents.py`, 자동 접속이 막힌 곳은 직접 저장 | 국가별 확인 필요 |
| 대한화장품협회 성분사전 | `collectors/documents.py` | 확인 필요 |
| EU CosIng 부속서 | 직접 내려받기 | 확인 필요 |
| Google Trends | `collectors/trends.py` (SerpApi 키), 2023-01-01 ~ 2026-12-26 | SerpApi 이용약관 |
| Europe PMC (2023~2026 발행) | `collectors/papers_*.py` | CC BY·CC0 |
| Open Beauty Facts 덤프 | 직접 내려받기 | ODbL |

수집하면 `수집기록.csv`에 주소·일시·건수가 남는다. 데이터를 넘길 때 함께 넘긴다.
아직 받지 못한 것: SCCS, CIR, 브랜드 공식몰 전성분. 조합·상충 논문 수집과 후보 추출은 구현되어 있다.

## 전처리 기준 (초안, 팀 합의 전)

- 원본은 읽기만 한다. 다시 실행하면 같은 결과가 나와야 한다. 손으로 정한 값은 별도 CSV에 적고 코드가 읽는다.
- 원문에 없는 값은 추측해 채우지 않는다. 빈 값은 빈칸으로 둔다.
- AI가 뽑거나 판단한 값은 `review_status=auto`, 사람이 확인한 값만 `approved`.
- EU 원문은 FR DE IT ES에 적용하고 GB에는 적용하지 않는다. 식약처의 `유럽`은 EU로 합친다.
- ASEAN 문서와 국가별 문서가 다르면 더 엄격한 쪽을 보여 주고 "확인 필요"를 붙인다.
- 식약처 API와 각국 공식 원문이 다르면 원문을 우선한다.
- 성분은 이름이 같을 때만 자동 연결한다. CAS·CosIng으로 찾은 것은 후보로만 두고 사람이 승인한다.
- 영국은 legislation.gov.uk 부속서 XML(개정 반영본), 멕시코는 2010 고시에 2014 개정을 적용한다.
- 일본 미백·주름은 "의약부외품 승인 필요" 경고까지만 하고 유효성분은 추천하지 않는다.
- Google Trends는 같은 요청 묶음 안의 값만 비교한다.
- 논문과 성분의 연결은 "그 이름으로 검색됨"이라는 뜻이며 효능·조합 근거가 아니다.
- 제외한 행은 지우지 않고 `전처리/제외목록_*.csv`에 사유와 함께 남긴다.

판정 값: 규제는 `금지` / `조건부 사용` / `확인 필요` / `금지·제한 목록에 없음`(허용이라는 뜻이 아님),
광고 표현은 `사용 불가` / `주의` / `사용 가능 예시`. 화면 담당자와 합의가 필요하다.
논문 근거를 넘기는 형식은 ML 담당자와 합의가 필요하다.

## 주의

- 광고 표현 규칙(`ad_rule.csv`)은 `approve=Y`만 화면에 쓴다(2026-12-30 기준 89개 승인·1개 적용 제외(`FC-AD-0015=N`)). 멕시코 성분 연결 후보는 **사람 승인 전**이며 화면에 쓰지 않는다.
- 규제표에 없다고 허용이라는 뜻이 아니다. ASEAN 부속서(II·III·IV·VI·VII)는 PDF 표를 자동으로 읽은 것이고, 미국은 21 CFR의 화장품 금지·제한 조항과 색소 절만 넣었고(M020 자외선 차단제 제외), 일본 공식 원문은 아직 넣지 않았다.
- 성분 ID(`FC-ING-…`)는 이 작업에서 새로 붙인 것이다.

## 파일 이름과 코드 구조 정리 (#192)

전달용 CSV와 중간 결과 파일은 영어 snake_case 이름을 사용한다. 기존 원본 폴더와 `전처리/전달/` 경로는 유지한다. 한글 설명·주석과 원문 내용은 유지한다.

| 기존 중간 파일 | 새 파일 |
|---|---|
| `성분ID.csv` | `ingredient_id_registry.csv` |
| `연결결과.csv` | `ingredient_matches.csv` |
| `연결후보.csv` | `ingredient_match_candidates.csv` |
| `논문_선별.csv` | `paper_screening.csv` |
| `제외목록_논문.csv` | `paper_exclusions.csv` |
| `논문_보류표본.csv` | `paper_review_sample.csv` |
| `논문_검색성분.csv` | `paper_search_ingredients.csv` |
| `조합근거_후보.csv` | `combo_evidence_candidates.csv` |
| `조합근거_AI검토.csv` | `combo_evidence_ai_review.csv` |
| `규제_미연결.csv` | `regulation_unmatched.csv` |
| `규제_판정요약.csv` | `regulation_summary.csv` |
| `제외목록_규제.csv` | `regulation_exclusions.csv` |
| `멕시코_연결후보.csv` | `mx_match_candidates.csv` |
| `제외목록_제품.csv` | `product_exclusions.csv` |
| `제품_미연결성분.csv` | `product_unmatched_ingredients.csv` |

새 파일이 없으면 기존 한글 파일을 읽는다. 다시 실행하면 영어 이름으로 저장하며, 기존 파일을 삭제하거나 이름을 바꾸지는 않는다. 두 파일이 모두 있으면 영어 파일을 사용하므로 이후 검수는 영어 파일에 적는다. 성분 ID와 수동 검수값도 같은 방식으로 이어받는다. `combo_evidence_ai_review.csv`는 자동 생성하지 않는 별도 검토 입력이다.

`common/artifacts.py`는 중간 파일 이름과 호환 경로를, `common/ingredient_index.py`는 규제·제품이 공유하는 성분명 연결을 관리한다. 전처리기는 `main(check=False)`로 실행하며 실행기가 옵션을 명시적으로 전달한다. `--check`는 모든 전처리기에서 파일을 저장하지 않는다. 새 데이터 폴더에서는 먼저 일반 실행으로 선행 결과를 만들어야 한다.

## 후속 처리와 현재 파일 배치

현재 결과는 `전처리/*.csv`에 둔다. 기존 `전처리/전달/<날짜>/`도 읽으며, `전처리/ingredient.csv`가 있으면 평면 배치를 우선해 같은 위치에 저장한다.

- `paper_tables`: 조합 후보가 참조하는 누락 논문을 원본에서 추가하고 `paper_reference_audit.csv`를 만든다. 원본이 없거나 제외·보류 논문을 참조하면 중단한다.
- `paper_efficacy`: 초록의 성분명·피부 관련어·결과 표현이 함께 있는 문장을 `paper_efficacy_candidates.csv`에 남긴다. 비교·대조 물질 언급을 표시하며 승인 전이다.
- `regulation_documents`: 일본·미국·필리핀·베트남 핵심 원문 7개를 쪽별 텍스트와 원문 해시로 저장한다. 일본 금지 목록·미국 M020.10은 후보로, 일본 나머지 표는 셀 원형으로 저장한다. 기존 규제 판정표에는 자동 반영하지 않는다.

스캔본의 로컬 OCR이 필요할 때만 `pip install -r data/pipelines/ingredient_preprocessing/requirements-ocr.txt`로 선택 의존성을 설치한다.

```powershell
python -m data.pipelines.ingredient_preprocessing.run_pipeline --data-root $env:FITCH_INGREDIENT_ROOT --only regulation_documents --ocr
```

OCR 결과는 같은 원문 해시일 때 재사용한다. 후보의 `approve` 값은 재실행해도 보존한다. `--check`는 파일을 저장하지 않는다. OCR 결과와 규제 후보는 원문 대조 전이며 서비스용 허용 판정이 아니다.

### 일본 표 상세 처리

`regulation_jp`는 PDF 4~12쪽의 표 11블록을 좌표로 분리한다. 성분명 묶음의 중심과 값의 중심이 유일하게 맞지 않으면 중단한다. 적용 범위가 앞에 적힌 셀은 들여쓰기로 범위와 성분명을 구분한다. 원문 해시·쪽·셀 좌표·숫자·단위·합계량·각주를 함께 남긴다.

`jp_match_candidates`는 `config/jp_name_candidates.csv`의 AI 번역 후보를 성분 사전의 정확한 영문명·별칭과 대조한다. 결과는 연결 후보일 뿐 확정 ID가 아니며, 사람 승인 전에는 규제 판정에 합치지 않는다. 국가별 명칭·수화물·혼합물은 별도 확인해야 한다.

```powershell
python -m data.pipelines.ingredient_preprocessing.run_pipeline --data-root $env:FITCH_INGREDIENT_ROOT --only regulation_jp jp_match_candidates
```

새 CSV 3개는 `전처리/`에 저장한다. 이전 승인값은 같은 후보 ID일 때 유지하고, `--check`는 어떤 파일도 저장하지 않는다. 원형 표의 분리 완료 여부도 원문 해시가 맞는 경우에만 갱신한다.

### 일본 이름 검수 재실행

`jp_name_review`는 저장소 밖 `전처리/jp_name_review_evidence.csv`와 근거 원문을 읽어 44개 후보의 영문명·별칭·CAS를 대조한다. 원문 파일과 해시를 확인하며, 검수 이후 마스터가 바뀌면 결과를 보류한다. `jp_name_review.csv`는 전체 결과, `jp_name_review_issues.csv`는 추가 확인 목록이다. 이름 통과·CAS 결측·CAS 충돌·혼합물 범위를 구분하고 사람 승인과 규제 판정은 바꾸지 않는다. 근거가 없는 데이터 폴더에서는 검수를 생략했다고 출력한다.

```powershell
python -m data.pipelines.ingredient_preprocessing.run_pipeline --data-root $env:FITCH_INGREDIENT_ROOT --only jp_name_review
```

공식 병기표·영문 번역의 발행 시점은 2008/2016년이다. 이 처리기는 명칭 대조에만 사용하며, 영문 자료의 오래된 농도·허용 조건을 현재 규제표에 덮어쓰지 않는다. 이름 대조 통과가 CAS 결측 해소나 서비스 적재 승인을 의미하지 않는다.


## 통합 ERD 데이터 후속 검수

```powershell
python -m data.pipelines.ingredient_preprocessing.run_pipeline --data-root $env:FITCH_INGREDIENT_ROOT --only sources combo_evidence paper_tables trends_products ad_rules ad_review erd_review
```

- `sources`: 성분을 다시 만들지 않고 공통 출처 목록만 갱신한다. `ingredients`도 같은 목록을 사용한다.
- `paper_tables`: `authors`, `license`를 원본 응답에서 추가한다. 논문·조합의 연결은 공통 `paper_ingredients`가 본명과 유일한 영문 동의어를 대조한다.
- `trends_products`: 제품 수정일을 UTC 날짜로 바꾼다. 잘못된 시각은 날짜로 잘라 넣지 않고 오류로 중단한다.
- `ad_review`: 금지·주의 규칙과 충돌 예시를 원문과 대조한다. `--ocr`로 이미지 쪽을 로컬 OCR할 수 있다. `ad_source_pages.csv`는 원문 해시가 맞을 때만 재사용한다. OCR은 표의 행·열 의미를 보장하지 않는다.
- `erd_review`: 성분·멕시코 후보, 조합 직접 근거 8건, 규제 미연결, 출처·이용 조건을 검수표로 만든다. 추천은 자동 검수이며 사람의 `approve`를 바꾸지 않는다.
- 조합 재검수 `config/combo_review.json`은 기존 AI 입력의 잘못된 라벨을 수정한다. 인용문까지 포함한 후보 ID에만 적용한다. `combo_direct_review.csv`에 이유와 적용 범위를 남긴다. 기존 가설 문장 2개는 결과 인용문 교체가 필요하며, 이 검수표가 새 근거의 승인이나 적재를 뜻하지 않는다.
- 화면 담당자는 `data_review_policy.csv`와 `regulation_coverage.csv`를 전달받아 반영해야 한다. 이 전처리 변경이 화면 코드를 바꾸지는 않는다.

입력 후보의 해시를 검수표에 남긴다. 후보 원본이 바뀌면 검수표를 다시 만들어야 한다. 그룹·염·혼합물을 한 물질과 합치지 않고, 번역명 일치만으로 규제 연결을 승인하지 않는다. 상세 결과는 `docs/data/ingredient-preprocessing/06-erd-followup.md`에 있다.


### 공개 원문 검수 후속

`paper_tables`는 원본 저자가 비어 있을 때만 저장소 밖 `original_review_sources/<수집일>/inventory.json`과 XML을 검증해 보완한다. 공식 호스트·원문 해시·PMCID·제목이 맞아야 하며 편집자와 참고문헌 저자는 제외한다. 기존 저자와 license는 덮어쓰지 않는다.

`paper_originals`는 원문 17편의 저자·이용 조건 URL 검수표를, `identity_sources`는 CosIng 원문 행과 성분 후보의 대조표를, `combo_originals`는 전문 검수표를 만든다. 전문 검수 설정의 원문 해시가 맞을 때만 SPB의 AI 라벨을 제품으로 보정한다. 초록 검수와 최신 전문 검수를 구분하고 최신 전문 결과를 먼저 읽는다. 사람의 approve는 바꾸지 않는다. 세부 범위는 `07-original-source-review.md`에 있다.


### 멕시코·광고 공식 원문 재대조

`mx_source_review`는 DOF 항목 위치·화학명 블록과 EU 스페인어·영어 명칭 및 PubChem 기탁 동의어를 대조한다. EU 조건을 멕시코 판정에 쓰지 않고, 복수 CAS 중 하나만 같은 것은 지지로 분류하지 않는다. `ad_source_current`는 공식 재수집본의 파일 해시와 인용 페이지를 확인한다. 이미지 원문은 해시가 같은 OCR만 재사용한다. 국가별 문구·제품 범위 검토와 사람 승인은 별도다.

두 처리기는 저장소 밖 `mx_ad_review_sources/<수집일>/inventory.json`, `mx_pubchem_sources/<수집일>/inventory.json`과 그 파일을 읽는다. 같은 통합 날짜의 언어별 기술 리비전도 기록한다. 원문이 없으면 검수를 생략하며 `--check`는 저장하지 않는다. 최신 결과와 한계는 `08-mexico-ad-source-review.md`에 있다. 새 검수표의 approve는 원 후보의 복사값이며 원 후보 승인값을 변경하지 않는다.
