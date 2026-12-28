# 전처리 패키지 품질 보완 (#92)

이미 전처리된 데이터와 별도로 수집한 보완 자료를 대조해 **검토용 보완본**을 만든다.
기존 `preprocessing/`의 원천 수집·01~28 처리 순서와 DB 적재 코드는 변경하지 않는다.
FastMoss API·리뷰·상품 가격은 처리하지 않는다.

## 포함하는 작업

| 영역 | 처리 |
|---|---|
| 서지정보 | PMCID·DOI·정규화 제목으로 중복을 검사하고 신규 목록 통합. 실제 원문 동봉 여부는 별도 표로 구분 |
| 성분 | 정규 한글명 → 정규 INCI → 별칭 순의 검색 후보 색인. 동순위 복수 ID는 모호함 유지 |
| 근거 | 기존 문장과 ID를 보존하며 문맥 후보·참고값·기본 검색 제외 구분. 반대 결과는 별도 보존 |
| 규제 | 미연결 원인 후보 분류와 한도·환산·제품 범위 긴 표 생성. 후보 ID는 확정하지 않음 |
| 제조사 | 미확인 상태, CGMP 폐업·취소·취하·사업장 이력, MOQ·납기 조건 분리 |
| 시장 | 기존값과 추가값의 버전 보존. 단위 확인값 우선 조회표와 보고서 전망·비교 묶음 생성 |
| 논문 본문 | JATS/BioC 문단 위치, 표·각주 보존. 참고문헌·메타데이터를 분리하고 청크 미리보기 생성 |
| 학습 후보 | 기존 사실·논문 단위 fold를 보존해 연결·중복·분할 누수를 점검하고 검수 대기 목록 생성 |

결과는 도메인 API 계약이 아니라 전처리·검수용 파일이다. 효능 코드·등급·규제 판정을
새로 확정하지 않으며, 문헌 검색 및 학습 준비 완료로 표시하지 않는다.

## 입력과 저장 위치

원문·CSV·JSONL·결과 ZIP은 [데이터 관리 기준](../../README.md)에 따라 저장소 밖에 둔다.
이 폴더에는 코드·입출력 열 계약·실행 문서·합성 데이터 테스트만 둔다.

기존 패키지에는 다음 경로가 필요하다.

- `1_DB표/`: `ingredients`, `ingredient_aliases`, `papers`, `regulations`, `rules`,
  `manufacturers`, `sources`, `countries`, `market_indicators`, `market_export`, `market_extra` CSV
- `2_Neo4j용/evidence_neo4j.csv`
- `4_sLLM학습후보/evidence_candidates.jsonl`

추가 수집 패키지에는 다음 자료가 필요하다.

- `논문_신규*_검토정리.csv`: 하나만 자동 선택하며, 여러 개면 `--papers-manifest`로 지정
- `제조사_CGMP_공식대조자료.csv`, `제조사_공개조건_보완후보.csv`
- `시장규모_공식보고서_확인값.csv`, `공식자료_출처및중복대조.csv`
- `원문출처_manifest.csv`와 그 목록의 원문 파일. 원문 경로는 추가 패키지 안에 있어야 한다.

열 계약은 `schemas.py`에 있다. 값은 외부 패키지에서 읽으며 파일명에 들어간 건수를
완료 기준으로 사용하지 않는다. 원문 manifest의 SHA256과 논문 ID도 대조한다.
이 명령은 원문을 내려받거나 네트워크에 접속하지 않는다.

## 실행

저장소 루트에서 Python 3.12 이상으로 실행한다. 명령 자체는 표준 라이브러리만 사용한다.
아래 경로는 받은 패키지의 해제 위치로 바꾼다. 출력은 Git 밖의 **비어 있는 새 폴더**다.

```powershell
python -m data.pipelines.preprocessing_quality build --baseline-dir "<기존 패키지>" --supplement-dir "<추가 패키지>" --output-dir "<새 보완본 폴더>"
python -m data.pipelines.preprocessing_quality verify --baseline-dir "<기존 패키지>" --supplement-dir "<추가 패키지>" --output-dir "<보완본 폴더>"
```

`build`는 입력 폴더와 겹치는 출력, Git 안의 출력, 비어 있지 않은 출력을 거부한다.
입력 열·ID·원문 해시·경로 검사는 출력 생성 전에 수행한다. 실행 도중 실패한 폴더는
완료본으로 사용하지 말고 새 출력 폴더에서 다시 실행한다. 기존 파일은 삭제하지 않는다.

미리보기 크기는 `--chunk-chars`와 `--overlap-chars`로 조절한다. 기본값은 각각 1,200문자와
150문자이며 토큰 수가 아니다. `verify`는 결과의 `preview_settings.json`을 읽어 검사한다.
T-06 검색 평가에서 선택한 설정이 인계되지 않았으므로 **모든 청크는 production_ready=false**다.

## 결과 읽는 순서

1. `processing_summary.json`: 처리 건수와 미완료 상태
2. `validation_result.json`: 원본 보존·연결·분할·원문 위치 등 정합성 검사
3. `01_성분논문/papers.csv`, `paper_text_availability.csv`: 서지 통합과 실제 원문 유무
4. `02_기존근거/`: 문맥 후보·참고값·제외 목록·반대 결과
5. `03_규제/`, `04_제조사/`, `05_시장통계/`: 조건과 상태를 보존한 검수 표
6. `06_문헌정제/`: 정제 블록, 검토 후보 문서, 청크 미리보기
7. `08_검수대기/`, `09_학습검수/`: 사람이 확인할 항목과 기존 학습 후보 점검

기존 논문 목록의 `has_fulltext=true`를 이번 출력에 원문이 있다는 뜻으로 쓰지 않는다.
`paper_text_availability.csv`와 `input_locations.json`으로 실제 원문 위치를 확인한다.
원문 파일은 기본적으로 복제하지 않고 추가 패키지의 상대 경로와 SHA256을 보존한다.

## 해석 기준과 남는 검수

- 기본 검색 제외는 원문 삭제가 아니다. 반대 결과를 긍정 후보와 함께 검토하되 같은 물질·효능·경로인지 확인한다.
- 별칭·규제의 유일 이름 후보도 물질 동일성을 확정한 결과가 아니다. 그룹·염·유도체·복합물은 사람이 확인한다.
- 공식 기능 매핑 상태와 논문 등급 검수 상태를 분리한다. 논문 추가만으로 등급을 올리지 않는다.
- CGMP 기록은 회사 수가 아니며 명단 기준일 이후 현재 상태를 증명하지 않는다. 익명 업체와 자동 연결하지 않는다.
- 시장값은 `comparison_group` 안에서 비교한다. 제품 범위·기간·보고서 버전·전망 구분이 다르면 섞지 않는다.
- 공개 통계의 단위 확인은 기존 미확인값이나 재사용 권한의 확인이 아니다. 보고서 전망을 자체 ML 예측·실측으로 바꾸지 않는다.
- 본문 문단과 표·각주는 원문 위치를 보존한다. 표는 별도 블록이며 청크 미리보기에서는 제외한다.
- 학습 후보의 질문·정답을 생성하지 않으며 `training_ready=false`를 유지한다. 서비스 계약 연결 보류는 별도 검토한다.
- 법령 최신성·사람 내용 검수·검색 성능·최종 학습/평가셋은 이 명령의 완료 판정에 포함하지 않는다.

`verify`가 실패하면 이전 성공 보고서를 무효화하고 0이 아닌 종료 코드를 반환한다.
건수는 입력에서 계산하며 특정 날짜의 21편·264행 등을 검증 정답으로 고정하지 않는다.

## 코드 검증

```powershell
uv run --no-sync pytest data/pipelines/preprocessing_quality/tests -q
uv run --no-sync ruff check data/pipelines/preprocessing_quality
uv run --no-sync ruff format --check data/pipelines/preprocessing_quality
```

테스트는 임시 폴더에 작은 합성 패키지를 만들어 실행한다. 실제 원문·리뷰·업체 정보를
저장소 테스트 자료로 복제하지 않는다. 다른 도메인과 기존 전처리 API·실행 순서는 변경하지 않는다.

## 후속 점검: 등급 추적·CAS 후보·학습 중복

`build`와 `verify`를 통과한 보완본에 대해 다음 명령을 실행한다.
결과는 기존 보완본과 다른 Git 밖의 새 폴더에 저장한다.

```powershell
python -m data.pipelines.preprocessing_quality.followup --baseline-dir "<기존 패키지>" --quality-dir "<검증된 보완본>" --output-dir "<새 후속 점검 폴더>"
```

- **효능 등급 추적:** 기존 `13_paper_effects.py`의 순수 계산 함수와 정책 상수를
  재사용해 성분·효능별 사람/직접/반대/산정 논문 ID, 근거 문장 ID, 시험 조건을
  기록한다. 데이터 경로를 요구하는 기존 스크립트 전체를 import하지 않고 AST로
  해당 정의만 읽는다. 규칙 파일 SHA256과 이번 점검 시각을 남기며, 원래 등급
  산정 시각은 알 수 없어 공란이다. 저장된 등급·논문 수와의 차이는 별도 표다.
- **규제 CAS 점검:** 미연결 행에 실제 적힌 CAS와 성분 사전을 검사숫자까지 대조한다.
  잘못된 번호·복수 ID·혼합물·교정 이력을 보존하며 어떤 후보도 자동 연결하지 않는다.
  `02_규제CAS/규제_우선검토_후보.csv`는 후보가 있는 규제를 한 행씩 모은 검수표다.
- **학습 중복 점검:** 공백·문자 폭·대소문자를 정규화한 동일 문장과 토큰 5-gram
  Jaccard 0.85 이상 유사 문장을 확인한다. 숫자·부정어를 지우지 않지만 유사 문장의
  사실 동일성은 보장하지 않는다. 동일 논문/동일 문장 연결로 분할 묶음만 제안하고
  유사 문장은 자동으로 묶지 않는다. 기존 fold·사실·정답·학습 가능 상태를 바꾸지 않는다.

- **학습 입력 정제본:** 붙어 나온 절 제목, 숫자 범위의 대시, 공백을 정리한
  `prepared_fact_text`를 별도 필드로 만든다. 원래 `fact`, `service_fact`와 모든 원래
  필드는 그대로 보존한다. 태스크·성분·효능·논문·정제 문장이 모두 같은 후보만
  중복 표시하며, 같은 문장으로 서로 다른 효능을 설명하는 후보는 합치지 않는다.
  기존 계약 보류와 제공된 규제표의 한국 금지 표기 성분은 목적·국가 검수 대기로
  분리한다. 규제표의 현행성을 새로 확정하거나 세계 공통 금지로 해석하지 않는다.
  정제본도 `NOT_TRAIN_READY`이며 질문·정답을 만들거나 원래 후보를 삭제하지 않는다.

`followup_summary.json`에서 결과 건수와 10개 기계 검사를 확인한다.
효능 추적표에는 저장된 효능뿐 아니라 기존 근거에서 발견된 미표시 효능도 포함하므로
행 수가 기존 효능 매핑 수와 같지 않다. 추적표 생성과 불일치 없음은 사람 검수 완료를 뜻하지 않는다.
기준 입력이 기존 보완본 검증 당시의 SHA256과 다르면 실행을 거부한다.

이 점검은 신규 성분 효능 확정·규제 현행성·최종 RAG 평가·최종 학습셋을 완료하지 않는다.

## 추가 수집본 통합과 보류 분리

기존 `build`/`verify` 보완본, `followup` 결과, 추가 수집 인계본을 통합한다.
아래 입력은 원문·데이터가 보관된 **외부 폴더**이며, 결과도 Git 밖의 새 폴더로 지정한다.

```powershell
python -m data.pipelines.preprocessing_quality.merge --baseline-dir "<기존 패키지>" --quality-dir "<검증된 1차 보완본>" --followup-dir "<후속 점검본>" --collection-dir "<추가 수집 인계본>" --supplement-dir "<이전 추가 수집본>" --output-dir "<새 통합본>"
python -m data.pipelines.preprocessing_quality.verify_integrated "<통합본>"
```

`merge`는 원본 입력의 지문과 이전 검증 상태를 확인한 뒤 복사·통합한다.
입력 폴더가 다른 PC로 옮겨진 경우에도 이전 입력 경로의 상대 위치와 SHA256을 대조한다.
기존 결과 덮어쓰기·입출력 중첩·Git 내부 출력·입력 밖을 가리키는 경로를 거부한다.
네트워크·DB·추가 패키지는 사용하지 않는다. 추가 수집의 내용 판정은 외부 인계본에서 받는다.

추가 수집 인계본에는 다음 CSV와 검증 지문이 필요하다.

- `논문_신규수집_검토목록.csv`, `논문_기존중복_제외기록.csv`, `논문_원문출처_manifest.csv`
- `4개국_시장규모_신규수집.csv`, `시장_출처와_검증기록.csv`, `논문_검색범위와_응답지문.csv`
- `수집검증결과.json`, `파일목록_SHA256.csv`와 실제 확보한 원문 파일

필드 계약은 `merge.py`의 읽기 경로와 `tests/test_merge.py`의 합성 입력 예시를 참조한다.
파일명은 기존 인계 계약이며, 행수나 지원 국가 수를 검증 정답으로 고정하지 않는다.

통합본은 다음과 같이 구분한다.

| 결과 | 의미 |
|---|---|
| `01_성분논문/paper_inventory_all_records.csv` | 보류·식별자 미확정 포함 전체 수집 기록. `record_id`로 구분 |
| `01_성분논문/papers.csv` | 저장소의 PMCID, `PMID`+번호, `DOI`+12자리·최대 20자 계약을 만족하는 기본표 |
| `01_성분논문/papers_excluding_explicit_holds.csv` | 명시적 보류 제외 서지. 내용 검수 완료라는 뜻은 아님 |
| `01_성분논문/paper_readiness.csv` | 보류 사유·원문 동봉·RAG 후보 상태 |
| `05_시장통계/market_size_all_versions.csv` | 원문 단위·통화·버전·전망 구분을 보존한 전체 관측 목록 |
| `05_시장통계/market_size_country_reference_view.csv` | 출처·통화 배율을 확인한 국가별 참고값. 국가 간 직접 비교 가능을 뜻하지 않음 |
| `06_문헌정제/` | 비보류 원문의 블록·문서·청크 미리보기. 운영 준비 전 |
| `09_학습검수/` | 기존 사실·ID·fold와 후속 정제안·용도 검수 상태를 보존한 후보 |
| `10_보류자료/` | 논문·미확정 식별자·보류 원문/블록·시장 비교·학습 용도 보류 |
| `11_후속검수/` | 효능 등급 추적·규제 CAS·학습 중복 점검의 이전 산출물 |

원문 없는 자료의 본문은 만들지 않는다. 실제 동봉 파일은 `paper_text_availability.csv`와
`07_출처검증/retained_fulltext_manifest.csv`를 기준으로 확인한다.
보류 원문은 `10_보류자료/raw/`에 따로 두고 기본 블록·문서·청크에서 제외한다.
새 논문의 PMCID·PMID가 없고 `DOI`+12자리 번호도 받지 않았으면 `paper_id`를 공란으로 보류하며 임의 식별자를 배정하지 않는다.

시장값은 원문 통화 배율만 `Decimal`로 환산한다. 공통 USD 환산은 수행하지 않는다.
국가별 참고에 사용할 수 있어도 국가 간 비교는 보류될 수 있으므로 두 뷰를 합산하지 않는다.
보고서 전망을 자체 ML 예측으로 바꾸거나 효능 등급·규제 연결을 자동 확정하지 않는다.

`validation_result.json`은 이번 통합본 검사, `파일목록_SHA256.csv`는 manifest 자신을 제외한
전달 파일 전체의 지문이다. `verify_integrated`는 상대경로로 원문 위치·표 각주·보류 분리·
학습 후보 분할과 전체 파일 지문을 다시 확인한다. 기존 과거 검증 보고서는 이번 검사와 구분한다.

## 공개 원문 후속 수집과 검수 뷰

최근 추가 보완 작업의 코드도 같은 패키지에 포함한다. 실제 논문·판정표·출처 응답·
원료사 참고값·수집 결과 ZIP은 계속 Git 밖에 보관한다. 개인 경로와 특정 논문 목록을
코드에 넣지 않으며 입력·출력 경로를 직접 지정한다. 기존 전처리 01~28, API, DB 적재,
열린 PR의 리뷰·가격대·규제 시행일·Neo4j 처리 파일은 변경하지 않는다.

### 출처 검색·공개 파일 수집

```powershell
python -m data.pipelines.preprocessing_quality.public_sources discover --records "<논문 CSV>" --output-dir "<새 검색 결과>"
python -m data.pipelines.preprocessing_quality.public_sources fetch --plan "<공개 URL 계획 JSON>" --output-dir "<새 원문 캐시>"
```

논문 CSV는 `doi` 또는 `pmid`와 `collection_id` 또는 `paper_id`를 제공한다.
OpenAlex에서 서지·공개 위치만 조회하며 초록 전체를 요청하지 않는다.
수집 계획은 `record_id`, `url`, `kind`(`pdf`/`html`/`json`/`xml`)를 가진 JSON 배열이다.
HTTPS·기본 인증서 검증·요청 시간/파일 크기 제한을 사용하고 로그인·결제·메시지 전송은 하지 않는다.
Windows 기본 인증서 검증 클라이언트를 쓸 때만 `fetch --windows-client`를 지정한다.

HTTP 200, 공개 색인의 `is_oa`, PDF 링크 발견은 원문 확보·재사용 허용 판정이 아니다.
빈 응답과 PDF 대신 받은 접근 페이지를 구분하고, 결과는 계속 `production_ready=false`다.
접근 실패는 원문이 영구적으로 없다는 뜻이 아니다.

### 라이선스·식별자를 확인한 원문 전처리

```powershell
uv run --no-project --with beautifulsoup4 --with pymupdf python -m data.pipelines.preprocessing_quality.public_papers --manifest "<원문 검수 JSON>" --source-dir "<원문 폴더>" --existing-manifest "<기존 원문 CSV>" --output-dir "<새 원문 보완본>"
```

`--existing-manifest`는 여러 번 지정할 수 있다. 기존 원문 CSV의 `paper_id`/`record_id`와
`sha256`을 대조해 같은 원문을 다시 추가하지 않는다. 원문 검수 JSON 배열의 필드는 다음과 같다.

| 필드 | 의미 |
|---|---|
| `record_id`, `paper_id`, `title`, `doi` | 기존 서지 식별자·제목·DOI. 임의 새 PMID/PMCID를 만들지 않음 |
| `file`, `sha256`, `source_url` | 원문 폴더 안의 상대 파일명·전체 SHA-256·공개 출처 |
| `license_url` | 이번 명령이 지원하는 CC BY 2.0/3.0/4.0 링크 |
| `license_evidence_url`, `license_evidence_section` | 원문 또는 출판사 권리 항목을 확인한 외부 검수 기록. 코드가 원격 권리를 새로 판정하지 않음 |
| `explicit_hold`, `hold_reason` | JSON boolean 보류 여부와 사유. 식별자 미확정은 반드시 보류 |

파일이 없으면 미확보, 재사용 근거가 없으면 이용 조건 보류로만 기록하고 본문을 복사하지 않는다.
검수자는 링크 존재 외에 실제 이용 조건을 확인해야 한다. 이 명령은 모든 공개·NC/ND 라이선스를
자동 허용하는 범용 권리 판정기가 아니다.

PMC HTML의 본문·그림 설명·표 구조와 원문 위치, 과학 표기의 위첨자/아래첨자 HTML을 보존한다.
이미지 수식은 주소만 남기고 복원하지 않는다. PDF는 쪽·블록·좌표를 유지하며 반복 문구도
원래 쪽 위치를 보존한다. 표는 본문과 중복될 수 있는 별도 뷰다. PDF 읽기 순서는 사람 확인 전이다.
식별자 보류 원문·블록은 `held/`로 분리한다. 효능·등급·인체 논문 수·최종 학습셋은 확정하지 않는다.

### pH·별칭·CAS 및 시장규모 참고 환산

```powershell
python -m data.pipelines.preprocessing_quality.review_views --base-dir "<통합 인계본>" --output-dir "<새 검수 뷰>"
python -m data.pipelines.preprocessing_quality.review_views --market-file "<시장규모 CSV>" --fx-json "<World Bank 응답 JSON>" --output-dir "<새 환율 참고 뷰>"
```

기준 통합본의 pH 역할/공란 사유, 동순위 모호한 별칭 후보 묶음, 규제 CAS 후보 상세를 만든다.
모든 공란을 수집 누락으로 보지 않고 문헌 참고·다른 물질·원료 용액 측정값을 구분한다.
기존 pH 수치·성분 연결·규제 판정은 그대로이며 그룹 공통 범위로 확대하지 않는다.
원료사 자료에서 사람이 확인한 목적별 수치는 외부 검수표로 유지하고 코드에 값 자체를 넣지 않는다.

환율은 World Bank `PA.NUS.FCRF` 원문 응답을 받고 동일 국가·연도의 현지통화 기본단위를
연평균 LCU/USD로 나눈 참고값만 만든다. `--fx-json`은 여러 번 지정할 수 있다.
시장 CSV는 기존 `country_code`, `period`, `currency`, `value_in_base_currency`,
`is_publisher_forecast` 필드를 제공한다. 결측·미래 환율은 추정하지 않고 전망을 실적으로 바꾸지 않는다.
환율이 있어도 시장 범위·보고서 발행 시점·실적/추정 구분이 같아진 것이 아니므로
`cross_country_usd_comparable`와 `automatic_rank_eligible`은 false다.

최근 외부 보완본의 재현 확인 결과는 원문 추가 3편(검토 2·DOI 보류 1),
일반 검토 블록 86개·보류 PDF 블록 123개, pH 42행·별칭 후보 116행/44묶음·CAS 대조 29행이다.
기존 시장 관측 85행 중 동일 연도 참고 환산 9행이 기존 결과와 일치했다.
이 숫자는 해당 인계본의 점검 결과이며 코드의 필수 정답 건수로 고정하지 않는다.
미확보 논문 목록은 확보 상태 목록이며 서비스의 필수 수집 목록이 아니다.

새 원문 파서 테스트에는 BeautifulSoup4·PyMuPDF가 필요하다. 설치되지 않은 환경에서는
해당 선택 기능 테스트만 skip하며 실제 실행 환경에서는 두 패키지를 포함해 검사한다.
기존 `build`/`verify`/`merge`의 표준 라이브러리 실행 방식과 공용 의존성 설정은 바꾸지 않았다.
