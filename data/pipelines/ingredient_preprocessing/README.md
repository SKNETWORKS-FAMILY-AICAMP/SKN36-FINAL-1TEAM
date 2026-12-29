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
| `run_pipeline.py` | 옵션, 실행 순서 |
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
아직 받지 못한 것: SCCS, CIR, 브랜드 공식몰 전성분, 성분 조합·충돌 근거.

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

- 광고 표현 규칙(`ad_rule.csv`)과 멕시코 성분 연결 후보는 **사람 승인 전**이다. 화면에 쓰지 않는다.
- 규제표에 없다고 허용이라는 뜻이 아니다. ASEAN 부속서(II·III·IV·VI·VII)는 PDF 표를 자동으로 읽은 것이고, 미국은 21 CFR의 화장품 금지·제한 조항과 색소 절만 넣었고(M020 자외선 차단제 제외), 일본 공식 원문은 아직 넣지 않았다.
- 성분 ID(`FC-ING-…`)는 이 작업에서 새로 붙인 것이다.
