# 원천 데이터 전처리 (01~13, 15, 17, 22, 25~27, 29)

수집한 원천 데이터를 DB 설계(`../db_design/schema_spec.py`)의 테이블 형식 CSV로 정제한다. 관련 이슈: #22
담당: 데이터 전처리(강민지). 원본 데이터와 결과는 **저장소 밖**에 둔다(`data/README.md`, `AGENTS.md` 5장).

## 받은 DB 파일 복원 (DB만 쓰는 팀원용)

**DB만 쓸 사람은 이 부분만 하면 된다.** 원본 데이터나 CSV를 받을 필요가 없고, 전처리나 적재를 실행하지 않는다. 필요한 것은 Docker와 DB 파일(`FITCH_DB덤프_2026-12-29_v10.zip`) 하나다.

DB 파일은 데이터 담당자(강민지)에게 받는다. 저장소에는 올리지 않는다. 압축을 풀고 Docker Desktop을 켠 뒤, **`fitch_db.sql`이 있는 폴더에서** PowerShell을 열어 실행한다. 비밀번호 `localtest`는 자기 PC에서만 쓰는 시험 값이다(127.0.0.1에만 엶). 배포에는 쓰지 않는다.

```powershell
docker run -d --name fitch-pg-test -e POSTGRES_PASSWORD=localtest -e POSTGRES_DB=fitch -p 127.0.0.1:55432:5432 -v "${PWD}:/docker-entrypoint-initdb.d:ro" postgres:17
```

표가 자동으로 만들어진다. **1분쯤 기다린 뒤** 성분 수를 확인한다.

```powershell
docker exec fitch-pg-test psql -U postgres -d fitch -Atc "select count(*) from ingredients"
```

- 2026-12-29 v10 파일은 `22496`이 나온다. `connection to server … failed`나 `does not exist`가 나오면 아직 만드는 중이니 잠시 뒤 다시 확인한다.
- 계속 `does not exist`가 나오면 `fitch_db.sql`이 없는 폴더에서 실행한 것이다. `docker rm -f -v fitch-pg-test`로 지우고 맞는 폴더에서 다시 한다.
- 제조사는 `제조사 A`처럼 이름을 가렸고 문의 주소는 `비공개`다.
- 압축을 푼 폴더는 DB를 쓰는 동안 옮기거나 지우지 않는다.
- 백엔드에 연결할 주소: `$env:FITCH_DATABASE_URL = "postgresql://postgres:localtest@127.0.0.1:55432/fitch"`
- PC를 다시 켠 뒤에는 `docker start fitch-pg-test`만 하면 된다. 다시 만들지 않는다.
- 새 DB 파일을 받으면 `docker rm -f -v fitch-pg-test`로 지우고 처음부터 다시 한다.

---

아래부터는 **전처리를 직접 돌리는 사람**(데이터 담당)이 보는 설명이다.

## 폴더

| 파일 | 내용 |
|---|---|
| `_common.py` | 데이터 위치(인자·환경변수), CSV 읽기·쓰기, 처리 기록, DB 설계에서 열 목록·길이 읽기. 04·25가 함께 쓰는 관세청 수집 기간도 `CUSTOMS_PERIOD`로 여기에 있다(새 달을 받으면 끝 달을 고친다) |
| `01_countries.py` ~ `10_product_type_ingredients.py` | 테이블별 전처리 |
| `_manufacturers.py` | 09가 쓰는 제조사 확인 결과 적용 함수 |
| `11_ingredient_aliases.py` | 성분 별칭 표(이름 → 성분 ID). 백엔드 성분 찾기(TL-02·03)가 읽음. 표준 한글명에 일상 표기 규칙(애씨드→산 등)을 적용한 이름과 사람이 정한 흔한 이름(비타민C·시카·PDRN 등)도 더함 |
| `12_evidence.py` | 성분별 논문 효능 근거 문장. 수집 단계 문장 중 07을 통과한 논문만, 효능마다 한 행. 농도 근거는 성분 이름 바로 옆에 적힌 바르는 제품의 배합 농도만(`_concentration.py`). 모두 `자동 추출`(사람 검수 전). #49에서 더한 논문 31편은 `evidence_added.csv`에 고른 문장만 넣으며 조합 근거도 여기서만 나옴. TL-03은 효능 행만 읽음. 2026-12-24: 전체 논문 수집에서 고른 769행을 붙이고, 읽은 판정(`evidence_reading.csv`)과 행별 수정(`evidence_fixes.csv`)을 `_evidence_reading.py`로 적용. 새 효능 문장을 더하면 판정도 함께 넣어야 하며 없으면 멈춤 |
| `ingredients_added.csv` | 식약처 원료성분 목록에 없어 03이 이어 붙이는 성분 목록(규제표·제품 전성분·협회 사전에서 나온 것). `name_ko_status`는 한글명을 어디서 가져왔는지, `regulation_names`는 05가 규제 행을 잇는 데만 쓰는 원문 문구. 협회(KCIA) 사전에서 온 성분은 이름 대신 `kcia_code`만 적고 실행할 때 원본에서 읽는다. 이름·INCI·CAS가 기존 성분과 겹치면 03이 멈춘다. **사전에 있다는 것은 사용 가능하다는 뜻이 아님** |
| `evidence_added.csv`·`_evidence_added.py` | 새 논문 31편에서 고른 근거와 뺀 이유(문장 대신 문장을 찾을 짧은 글만 적음)와, 원본에서 그 문장을 찾아 행으로 만드는 코드. 원본에서 문장을 하나로 찾지 못하면 멈춤. AI가 읽고 골랐으며 사람 검수 전 |
| `_evidence_restore.py` | 12가 쓰는 함수: 전에 뺐던 조합 문장(시너지 후보·함께 언급)과 % 문장(개선율·순도·참고 수치)을 종류를 나눠 넣음 |
| `_evidence_names.py` | 12가 쓰는 함수: 효능 문장이 다른 물질 이야기면 문장에 적힌 성분으로 옮기고, 옮길 곳이 없으면 표시해 남김. 이름 규칙은 백엔드 `evidence_filters.py`를 그대로 불러 씀 |
| `_product_names.py` | 10이 쓰는 함수: 카테고리가 없는 제품을 이름으로 헤어·샤워·메이크업 등으로 나눔 |
| `evidence_restore_review.csv` | 되살린 문장을 AI가 모두 읽고 정한 판정(논문·성분·짝마다 한 줄, 이유 포함). 개선율로 뽑힌 문장이 이 표에 없거나 표의 줄이 원본과 이어지지 않으면 12가 멈춤 |
| `effects_extra.csv` | 논문이 1~2편뿐이거나 팀 분류만 있는 성분의 효능에 붙이는 설명(13이 읽음). `effect_basis`의 `_참고`에만 적고 `effect_codes`에는 넣지 않음 |
| `13_paper_effects.py` | 효능마다 논문 근거 등급 A~D를 붙임(2026-12-24 결정, 기준은 파일 맨 위 설명). A·B·C는 `effect_codes`에 넣고, D(논문 1~2편)는 `effect_basis`의 `_참고`에만 적음. 공식 자료로 정한 효능은 지우지 않고 등급만 붙임. 한 논문은 효과 있음과 없음 중 한쪽에만 세고, 해치지 않았다거나 다른 물질과 견주기만 한 문장은 효과 없음으로 세지 않는다. 논문은 27의 `evidence_rank`로 세므로 **12 → 26 → 27 → 13 순서로 돌리며, 03을 다시 돌리면 13도 다시 돌린다** |
| `15_market_entry_checks.py` | 국가별 진입 확인 항목(확인할 기관·할 일·공개 수수료·공식 주소·확인일). 시장 추천 화면(UI-09)의 '다음에 할 일' 근거. 14·16번은 비어 있음 |
| `17_price_bands.py` | 국가별 제품 가격대(14개국 × 유형 4개). 마케팅 기획서 가격 전략(F-13) 근거. 상품 분류는 원본 행 번호로 적혀 있어 FastMoss 원본이 바뀌면 멈춤. 유형별 판매 순위로 더한 상품은 원본 폴더의 `fastmoss_tiktok/상품찾기/`·`상품찾기_리뷰용/`에서 읽고(모두 2026-11 자료. 다른 달은 새 폴더에 받고 코드의 `FOUND_DIRS`와 `PERIOD`를 함께 바꿈. 원본에도 있는 상품의 판매량·판매액이 원본과 다르면 멈춤), 분류는 결과 폴더의 `가격대/새상품_판단.csv`를 따름(상품 ID가 있어 저장소에 없음, 데이터 담당 보관). 판단이 없는 상품이 있으면 멈춤. 상품 분류 목록은 `_기록/price_bands_검수_상품분류.csv`에 남김 |
| `25_market_extra.py` | 관세청 HS 3401300000 → 클렌저 수출액·중량, FastMoss → 스킨케어 판매 채널 비중과 상위 집중도 (이슈 #69) |
| `29_ingredient_market.py` | FastMoss 상위 상품 제목에 적힌 성분을 나라별로 집계 (이슈 #69). 검수 파일 `_기록/ingredient_market_검수_상품제목.csv`에는 상품명이 있어 공유·커밋하지 않는다 |
| `31_review_topic_table.py` | 20번이 만든 리뷰 주제 집계를 DB 표 `review_topics`로 옮김 (이슈 #165). 리뷰 원문·상품명·상점명은 넣지 않음. 20번 뒤에 실행 |
| `22_related_ingredients.py` | 효능 근거가 없는 성분 → 근거가 있는 가까운 성분(`related_ingredients.csv`). 가리키는 성분의 논문이 1~2편뿐이면(1쌍) `note`에 적는다. 화면의 '비슷한 성분 근거 보기'용이며 효능을 그대로 옮기지 않는다. 사람이 관계를 확인한 행은 `review_status`를 `확인함`으로 바꾸고 다시 돌린다(지금은 52행 모두 `확인 전`). 왼쪽 성분에 효능이 생기면 멈추므로 그 행을 뺀다 |
| `collect_customs.py` | 관세청 수출입(기초화장품·클렌저)을 공식 API로 다시 받아 새 달과 고쳐진 값을 찾는다. DB와 정리 폴더의 표는 고치지 않는다. 아래 '주 1회 자동 수집' |
| `refresh_export_tables.py` | 새로 받은 자료로 수출 표 2개를 별도 폴더에 다시 만들어 **사람이 승인할 목록**을 만들고, `--apply`면 승인한 표만 바꾼 결과 폴더를 만든다. DB와 정리 폴더는 고치지 않는다 |
| `_snapshots.py`·`_made_folder.py`·`_approval_marks.py`·`_run_script.py` | 자동 수집이 함께 쓰는 함수: 지난번 자료와 견주기, 코드가 만든 폴더 바꾸기, 승인 칸 읽기, 전처리 코드 실행하기 |
| `collect_papers.py`·`extract_papers.py` | 논문 검색·본문 받기와 문장 후보 뽑기(Europe PMC·PMC). 오래 걸려 아래 '실행' 순서에는 없다. 방법과 결과는 [논문수집_정리.md](논문수집_정리.md) |
| `find_new_papers.py`·`add_approved_papers.py` | 새 논문 배치. 앞의 것은 새 논문을 찾아 **사람이 승인할 후보 문장 목록**을 만들고, 뒤의 것은 승인한 문장을 지금 결과에 붙여 전처리·검사·조각·벡터까지 이어서 한다. 둘 다 DB와 정리 폴더는 고치지 않는다. 방법은 [논문수집_정리.md](논문수집_정리.md) 9번 |
| `collect_weekly.py`·`register_weekly_task.ps1` | 매주 월요일 관세청 수집, 수출 표 견주기, 새 논문 찾기를 차례로 돌리고 결과를 기록한다. DB는 고치지 않는다. 예약 방법은 [논문수집_정리.md](논문수집_정리.md) 9번 |
| `_new_papers.py`·`_added_rows.py` | 새 논문 배치가 쓰는 함수: 승인 칸 읽기와 근거 행 만들기, 전에 있던 값이 그대로인지 보기 |
| `export_collected_evidence.py` | 읽고 고른 근거(`evidence_collected.csv`)로 07·12·27이 읽는 `정리파일_추가분/` 세 파일을 만듦. 고른 근거가 바뀔 때만 07 앞에서 돌림 |
| `26_evidence_tidy.py`·`_evidence_tidy.py` | 읽고 고칠 근거 행을 고치고(`evidence_row_fixes.csv`), 문장에 붙은 소제목·절 번호를 떼고, 문장 부호만 다른 같은 문장을 한 행으로 합침. 효능만 다른 행은 빼지 않고 문장 표기만 먼저 나온 것으로 맞춤. 성분마다 다른 판정은 `evidence_row_labels.csv`, 특정 성분에만 맞는 조건 글은 `evidence_note_owners.csv`에 둠. 바뀐 근거 번호는 `_기록/evidence_문장정리.csv`에 남김. **12와 `apply_ingredient_additions.py` 다음, 27 앞. 다시 돌릴 때는 12부터** |
| `fill_evidence_rank.py` | `evidence_neo4j.csv`의 쓰는 순서를 근거 번호로 맞춰 `evidence.csv`에 채움. 27이 끝에서 부르므로 보통은 따로 돌리지 않음. 저장소 밖에서 근거를 합쳐 27을 다시 돌릴 수 없는 결과에만 따로 돌림 |
| `27_evidence_labels.py` | `evidence.csv`에 근거 종류·결과 방향·시험 대상·쓴 방법·조건·쓰는 순서(`evidence_rank`)를 붙여 `Neo4j용/evidence_neo4j.csv`를 만듦. 쓰는 순서는 `evidence.csv`에도 채움(성분 API가 1·2만 씀). DB에 못 넣는 행은 `in_evidence_csv=false`로 남김 |
| `build_ingredient_additions.py`·`_ingredient_additions.py` | 읽고 고른 판단 표(`effect_review.csv` 등 8개)로 성분 보강 추가분을 만듦. 판단 표가 바뀔 때만 돌림. 방법과 결과는 [성분보강_정리.md](성분보강_정리.md) |
| `apply_ingredient_additions.py` | 성분 보강 추가분(논문·근거·별칭)을 결과에 붙임. **12 다음, 26 앞** |
| `apply_regulation_additions.py` | 공식 원문에서 더 찾은 규제와 출처를 결과에 붙이고 `countries.csv`의 규제 행 수를 고침. **05·11 다음, `apply_regulation_fixes.py` 앞** |
| `apply_regulation_fixes.py`·`_regulation_fixes.py` | 원문과 다시 맞춘 규제 값·연결을 고침. 고칠 값은 `regulation_fixes.csv`, 성분별 규칙은 `regulation_ingredient_rules.csv`, 물질 묶음은 `regulation_groups.csv`에 둠. 원문에 있는데 표에 없던 행은 `regulation_added.csv`·`regulation_added_sources.csv`에 두고 `apply_regulation_additions.py`로 먼저 붙임. 여러 번 돌려도 결과가 같음. **`apply_regulation_additions.py` 다음, 26 앞** |
| `apply_regulation_links.py` | 묶음 규제("…와 그 염류" 등)에 드는데 빠졌던 성분을 규제 표에 이음(2026-12-26 담당자 승인). 이을 성분과 이유는 `regulation_links.csv`. 원문 단서에 맞으면 쓸 수 있는 금지는 "조건부 금지"로 붙임. 기존 연결은 바꾸지 않고 여러 번 돌려도 결과가 같음. **`apply_regulation_fixes.py` 다음** |
| `build_neo4j_tables.py` | 리뷰(나라 평균으로 보정한 별점)와 제조사(번호)의 Neo4j용 표. 리뷰 정리(18) 뒤에 돌림 |
| `28_review_topic_accuracy.py` | 사람이 채운 리뷰 주제 검수표 → 만족·불만을 나눈 주제별 정밀도·재현율·F1. 판정이 없으면 계산하지 않음 |
| `18_reviews.py` ~ `21_review_signals.py`, `23_review_low_rating.py`, `24_customer_basis.py` | 틱톡샵 리뷰 정리·집계와 sLLM 학습 후보. DB 표가 아니라서 아래 '실행' 순서와 `manifest.json`에 없다. 'FastMoss 리뷰와 sLLM 학습 후보'를 본다 |
| `verify_outputs.py` · `_blank_reasons.py` | 결과 검증 + `manifest.json` 대조. 표마다 빈칸을 세고 `blank_reasons.csv`에 이유가 없는 빈칸이 있으면 실패 |
| `load_postgres.py` | 결과 CSV → PostgreSQL 참조 테이블 17개 적재(아래 'PostgreSQL 적재 (데이터 담당용)') |
| `load_radar.py` | 피치 레이더 시연용 목업 → PostgreSQL 표 2개 적재 |
| `load_neo4j.py` | PostgreSQL → Neo4j 성분·효능·규제·논문 근거·성분 관계 그래프 적재(아래 'Neo4j 적재 (데이터 담당용)') |
| `30_rag_chunks.py` · `check_rag_chunks.py` | 논문 본문·초록을 1,000자 조각으로 나누고 원문과 다시 견줌. 조각이 없는 논문은 `_rag_settings.py`의 `NO_TEXT_PAPERS`에 이유가 없으면 실패. 본문 XML에 초록이 없으면 목록의 초록을 앞에 붙임. 본문 폴더 목록은 `_rag_settings.py`. 결과는 `RAG/1000/` |
| `embed_chunks.py` | 새 조각만 벡터로 만듦(모델 파일은 자동으로 받지 않음) |
| `load_neo4j_chunks.py` | 조각·벡터·색인을 Neo4j에 넣음. 바뀐 논문만 바꿈 |
| `compare_rag_search.py` | 검수한 평가 질문으로 검색 방법 비교 |
| `check_databases.py` | 두 DB에 접속되는지, PostgreSQL이 지금 설계와 같은 구조인지 확인(DB는 바꾸지 않음) |
| `run_pipeline.py` | 위 적재를 순서대로 한 번에 실행(아래 '한 번에 실행') |
| `manifest.json` | 결과 파일별 행 수·SHA-256 (결과 파일 대신 커밋) |
| `_rules_text.py` | 06이 쓰는 함수: 규칙의 안내 문구에서 파일 경로·표 이름·검수 메모를 빼고 화면에 보여 줄 글로 만든다. 작업용 말이 남으면 06이 멈춘다 |
| `rules_definitions.py` | 팀이 수집 단계에 적어 둔 규칙 정의(그룹·pH·충돌·처방 점검, **데이터만**). `06_rules.py`와 `rules_build.py`가 import한다. 원본 위치는 규칙 담당과 확정 전 |
| `load_forecast.py` | ML 수출 예측 CSV → `market_indicators` 예측 행 적재(아래 '수출 예측 적재') |
| `rules_build.py` | 수집 단계 규칙표를 만들던 스크립트(전처리 실행 순서에는 없음). 정의는 `rules_definitions.py`에서 가져온다 |
| `_matching.py` | 파일·경로와 상관없는 이름·라이선스·정규식 처리 함수. `tests/`에서 바로 테스트한다 |
| `extract_asean_annexes.py` | 수집 보조(전처리 실행 순서에 없음, 한 번만): ASEAN 부속서 묶음 PDF → `asean_annex_IV_colorants.csv`·`asean_annex_VI_preservatives.csv`·`asean_annex_VII_uv_filters.csv`. 이 파일만 `pdfplumber`·`pymupdf`가 필요(`uvx --with pdfplumber --with pymupdf python …`). 만든 CSV는 `원본데이터/규제표/`에 둔다(05가 읽음, 없으면 멈춤) |
| `../db_design/schema_spec.py` | DB 설계 원본(테이블·열·타입·필수 여부). 전처리 열 목록·길이의 기준 |
| `../db_design/build_db_design.py` | 설계 원본 → `fitch_schema.sql`(참조 표)·`fitch_schema_service.sql`(서비스 표)·ERD 그림 (양식 docx를 주면 설계 문서까지) |

## 준비

- Python 3.11 이상(팀 기준 3.12). 전처리·검증은 **표준 라이브러리만** 쓴다(설치할 패키지 없음).
- `../db_design/build_db_design.py`만 `matplotlib`(ERD)이 필요하고, 설계 문서 docx까지 만들 때 `python-docx`가 필요하다.
- 데이터 폴더(저장소 밖, 전처리를 직접 돌릴 때만 필요) 구조:

```text
<데이터 폴더>/
  원본데이터/                 수집 원본 (읽기만)
    제조사/manufacturers_확인결과.csv   공식 홈페이지로 확인하고 데이터 담당이 승인한 제조사 결과 (09가 읽음, 없으면 멈춤)
    제조사/manufacturers_추가확인.csv   새로 찾아 공식 홈페이지로 확인한 제조사 63곳 (09가 읽음, 없으면 멈춤). 두 파일은 데이터 담당자(강민지)에게 받음
  가공데이터_수집단계초안/00_안내/   data_usage_policy.csv·source_license.csv (02가 출처 이용 범위로 읽음)
  가공데이터_수집단계초안/비용/      entry.csv (02·15가 읽음)
  가공데이터_수집단계초안/성분효능/  ingredient_efficacy_evidence.csv · ingredient_concentration_evidence.csv (12가 읽음)
```

- 결과 폴더(`--out-dir`, 없으면 `<데이터 폴더>/전처리데이터`)의 `_기록/`에 **유지 파일 5개**가 있어야 이전과 같은 결과가 나온다.
  처음 받을 때 인계받은 결과 폴더의 `_기록/`에서 복사한다.

| 유지 파일 | 쓰는 곳 | 없으면 |
|---|---|---|
| `ingredient_id_map.csv` | 03·05 | 성분 ID(`ING00001`…)를 새로 매겨 다른 테이블·팀 데이터와 어긋남 |
| `ingredients_ID합침.csv` | 03 | 합친 ID 기록이 사라짐 |
| `ingredients_검수_매칭실패.csv`, `ingredients_검수_중복합침.csv` | 03 | 검수 파일의 'Claude 2차 의견' 열이 비워짐 |
| `rules_검수_근거문장_1차판정.csv` | 06 | 근거 문장 판정이 없어 규칙 등급이 달라짐 |

- 17은 결과 폴더의 `가격대/새상품_판단.csv`도 있어야 한다(없으면 멈춤). 이 파일도 인계받은 결과 폴더에서 같은 위치로 복사한다.
- `ingredient_id_map.csv`는 **지금 `manifest.json`을 만든 번호표**로 시작한다(성분 추가 #48·#53까지 번호가 들어 있는 22,525행, SHA-256 `d2dfe4e29f…`). #48 이전 번호표로 시작하면 행 수는 같아도 추가 성분의 ID가 다르게 매겨져 `verify_outputs.py`가 실패한다. 이때 `--write-manifest`로 덮지 말고 번호표를 바꿔 처음부터 다시 돌린다.

## 실행

데이터 위치는 인자(`--data-dir`, `--out-dir`) 또는 환경변수(`FITCH_DATA_DIR`, `FITCH_OUT_DIR`)로 준다. Windows 콘솔에서 한글 출력이 깨지지 않게 `-X utf8`을 붙인다.

```powershell
$env:FITCH_DATA_DIR = "D:\fitch\데이터 수집"
$env:FITCH_OUT_DIR  = "D:\fitch\전처리데이터"      # 생략하면 <데이터 폴더>\전처리데이터
cd data/pipelines/preprocessing
foreach ($s in "01_countries","02_sources","06_rules","03_ingredients","04_market_export",
               "05_regulations","07_papers","08_market_indicators","09_manufacturers","10_product_type_ingredients",
               "11_ingredient_aliases","12_evidence") {
  python -X utf8 "$s.py"; if (-not $?) { break }
}
$added = "$env:FITCH_DATA_DIR\추가수집_2026-12-24"
python -X utf8 apply_ingredient_additions.py --result-dir "$added\성분보강"
python -X utf8 apply_regulation_additions.py `
  --addition "$added\13개국규제\sources_추가분.csv" "$added\13개국규제\regulations_추가분.csv" `
  --addition "$added\미국규제\sources_추가분_연방.csv" "$added\미국규제\regulations_추가분_연방.csv" `
  --addition regulation_added_sources.csv regulation_added.csv
foreach ($s in "apply_regulation_fixes","apply_regulation_links","26_evidence_tidy","27_evidence_labels","13_paper_effects","15_market_entry_checks",
               "17_price_bands","22_related_ingredients","25_market_extra","29_ingredient_market") {
  python -X utf8 "$s.py"; if (-not $?) { break }
}
python -X utf8 verify_outputs.py
```

- **순서**: `06_rules`를 `03_ingredients` 앞에 돌린다. 03이 06의 `rules.csv`(성분 그룹 정의)를 읽고, 05·10은 03의 `ingredients.csv`, 04·05·06·08은 01의 `countries.csv`, 출처 번호를 쓰는 스크립트는 02의 `sources.csv`를 읽는다. 11은 03의 `ingredients.csv`와 05의 `regulations.csv`를 읽으므로 맨 뒤에 돌린다.
- **추가분:** `apply_*` 세 개를 빼면 2026-12-24에 더하거나 고친 논문·근거·별칭·규제·출처가 결과에서 빠지고 `verify_outputs.py`가 실패한다. 01·02·05·07·11·12 중 하나라도 다시 돌리면 세 개와 그 뒤 스크립트도 다시 돌린다. 여러 번 돌려도 결과가 같다. 추가분 파일은 저장소 밖 `추가수집_2026-12-24/`에 있다.
- 전체 실행은 약 1분 30초(05가 1분 남짓).
- 한 스크립트만 고쳤으면 그 스크립트와 그 결과를 읽는 뒤 스크립트만 다시 돌리면 된다.
- 각 스크립트는 결과 CSV, `_기록/전처리_기록.csv`(테이블별 원본·결과·제외 행 수, 매칭률, 결측, 검수 수, 처리 일시), 검수·제외 목록을 쓴다.

### 주 1회 자동 수집 (관세청·새 논문, 따로 실행)

```powershell
python -X utf8 collect_weekly.py --data-dir <데이터 폴더>
```

새 논문은 [논문수집_정리.md](논문수집_정리.md) 9번을 본다. 아래는 관세청이다.

| 순서 | 하는 일 | 실행 |
|---|---|---|
| 1 | 자료를 받아 지난번과 견주기 | `collect_customs.py` (주간 실행에 포함) |
| 2 | 수출 표를 다시 만들어 지금 표와 견주기 | `refresh_export_tables.py` (주간 실행에 포함) |
| 3 | `승인할_변경.csv`를 읽고 `승인` 칸에 `O` 적기 | 사람 |
| 4 | 승인한 표만 바꾸고 검사하기 | `refresh_export_tables.py --apply` |
| 5 | DB에 넣기 | 이 코드에 없음. 담당자 확인을 받고 따로 한다 |

- **받는 곳:** 공공데이터포털 [품목별 국가별 수출입실적(GW)](https://www.data.go.kr/data/15100475/openapi.do)의 기초화장품(3304991000)과 클렌저(3401300000). 매월 15일쯤 지난달까지의 값이 나온다. 처음 모은 2023~2026년 파일은 수출입무역통계 사이트에서 받은 것이고, 2026-12-29에 API로 받은 값과 모두 같았다.
- **인증키:** 환경변수 `DATA_GO_KR_KEY`나 `<데이터 폴더>/_keys/data_go_kr.txt`에서 읽는다. 이 API의 활용신청을 한 계정의 키여야 하고, 아니면 `HTTP 403`으로 멈춘다.
- **결과:** 1번은 `원본데이터/관세청/관세청_자동/<실행일>/`, 2번은 `전처리데이터_수출확인/`, 4번은 `전처리데이터_수출반영/`에 둔다. 원본의 기존 파일과 `전처리데이터/`의 표는 읽기만 한다. 성공·실패는 `전처리데이터/_기록/주간수집_기록.txt`에 남는다.
- **수집이 멈추는 경우:** 받은 줄이 10% 넘게 줄거나, 응답의 합계가 총계와 다르거나, 대상 14개국에 빠진 달이 있으면 저장하지 않는다. 하루에 한 번만 받는다.
- **달라진 것이 없으면** 1번은 기록만 남기고 2번은 폴더를 만들지 않는다.
- **승인:** 달마다 14개국이 모두 있어야 해서 표 하나를 한 번에 승인한다. 줄마다의 값은 `달라진_줄.csv`에서 본다. 2번을 다시 돌려도 내용이 같으면 `O`·`X`가 남고, 승인한 뒤 `전처리데이터/`의 수출 표가 바뀌면 4번이 멈춘다.
- **중량:** API는 정수 kg으로 줄여서 준다. 톤으로 바꿀 때 딱 절반이면(예: 1,550kg) 지난번 값을 그대로 쓴다.
- **기간:** 수출 실적은 2023~2027년(`_common.CUSTOMS_YEARS`)을 받아 표에 넣는다. 다른 시장 자료는 2023~2026년 그대로다. 파일 이름의 `2023-2026`은 수출 예측 코드도 쓰는 이름이라 2027년 값이 들어가도 바꾸지 않는다. 2028년부터는 이 기간을 다시 늘려야 받는다.
- **기준 바꾸기:** 반영 폴더를 새 `전처리데이터/`로 삼고 원본 파일, `manifest.json`, `CUSTOMS_PERIOD`를 고치는 일은 담당자가 한다.
- **윈도우 예약:** `register_weekly_task.ps1 -DataDir <데이터 폴더> -Python <python.exe>` (기본 월요일 10시). 단계마다 30분, 전체 3시간까지 기다린다.

### FastMoss 리뷰와 sLLM 학습 후보 (18~21·23·24, 따로 실행)

| 파일 | 하는 일 | 결과 위치 |
|---|---|---|
| `18_reviews.py` | 기간 밖·대상 외 상품·유형과 다른 옵션을 산 글 제외, 본문과 옵션 이름의 이름·연락처 가림, 글 상태 구분, sLLM 분류 입력, 시험용 200건 뽑기 | `<결과 폴더>/리뷰/` |
| `19_sllm_evidence.py` | 12의 효능 근거 → sLLM 학습 후보와 사람 검수표 | `<결과 폴더>/sLLM/` |
| `20_review_topics.py` | `리뷰주제_분류.csv` → 나라·제품 유형별 만족·불만 주제 | `<결과 폴더>/리뷰/` |
| `21_review_signals.py` | `리뷰신호_분류.csv` → 전체 느낌·잘 맞음·재구매·피부 타입 집계 | `<결과 폴더>/리뷰/` |
| `23_review_low_rating.py` | 별점 3점 이하 글에 함께 나온 불만 주제(TL-11) → `낮은별점_불만주제.csv`. 원인이라는 뜻은 아니다. 낮은 별점만 골라 받은 글(`낮은별점_따로받은글.csv`)이 있으면 `collected_as`로 나눠 건수만 적고 일반 리뷰에 더하지 않는다. 18의 분석 기간·상품 제외·제품 유형 통일은 여기에도 적용한다 | `<결과 폴더>/리뷰/` |
| `24_customer_basis.py` | 나라 × 제품 유형별 니즈 순위·리뷰·피부 타입·가격대를 한 줄로(UI-27) → `첫고객_근거표.csv`. `price_bands.csv`(#62)가 없으면 가격은 빈칸. 리뷰·니즈·가격의 기간이 서로 달라 기간과 출처를 따로 적는다(리뷰는 20의 첫·마지막 작성일, 니즈·가격은 원천의 기간과 출처 번호) | `<결과 폴더>/리뷰/` |

```powershell
python -X utf8 18_reviews.py
python -X utf8 20_review_topics.py
python -X utf8 31_review_topic_table.py   # DB 표 review_topics. verify_outputs.py보다 먼저
python -X utf8 21_review_signals.py
python -X utf8 23_review_low_rating.py
python -X utf8 24_customer_basis.py      # 01·08 결과도 읽음. 가격은 price_bands.csv(#62)가 있을 때만
uv run --no-project --with "pydantic>=2.9,<3" --with "psycopg[binary]>=3.2,<4" python -X utf8 19_sllm_evidence.py --in-dir "<evidence.csv가 있는 결과 폴더>" --skip-file "<뺄 문장 CSV>" --fold-file "<지난번 성분_묶음 CSV>"   # 처음 만들 때만 --fold-file을 뺌
```

- 18은 `<데이터 폴더>/코드/리뷰수집_팀원용`의 원본을 읽기만 한다. 시험용 200건과 검수표는 이미 있으면 덮어쓰지 않는다. **새 결과 폴더에서 돌릴 때는 `리뷰/`의 `개인정보_직접가림.csv`와 `정답표본_200건.csv`를 먼저 복사한다.** 가림 파일이 없거나 빈 파일이면 18이 멈추고, 가릴 이름이 0개면 `주의`를 출력한다(이름이 sLLM 입력에 그대로 나가는 것을 막음).
- 19는 `relation`에 표시가 붙은 효능 문장과, 같은 성분의 농도·조합·참고 수치·순도 근거로도 쓰인 문장을 효능 학습 후보에서 뺀다. 그 성분의 개선율(`result`)로 확인한 문장은 남긴다. 뺀 문장은 `sLLM/근거문장_제외.csv`에 이유와 함께 남는다(`부정·상반·불확실`, `방법·배경`, `약어·키워드`, `단서가 붙음`, `여러 성분에 연결됨`, `길이`, `다른 근거에도 쓰임`, `논문이 다른 묶음에도 있음`, `서비스가 쓰지 않는 문장`). `부정·상반·불확실`은 낱말로 찾은 것이라 긍정 결과가 함께 적힌 문장도 있다. 읽고 확인하기 전에는 학습·평가에 쓰지 않는다. 이 규칙 전(2026-12-23 #71)에 만든 `sLLM/` 결과는 다시 만든다. `근거문장_검수표.csv`는 이미 있으면 덮어쓰지 않으므로, 이번 후보에 없는 행이 있다는 `주의`가 나오면 이름을 바꿔 두고 다시 실행한 뒤 검수한 답을 `fact_id`로 옮긴다.
- **분류 파일 2개는 이 코드가 만들지 않는다.** 지금 값은 Claude가 원문을 읽고 채웠고 사람 확인 전이다. 18을 다시 돌린 뒤 새 글이나 바뀐 글은 미분류로 세므로 분류를 채우고 20·21을 다시 돌린다.
- `개인정보_직접가림.csv`(사람이 읽고 찾은 이름)는 실명이 있어 공유하거나 커밋하지 않는다. 리뷰 원문과 결과도 저장소에 올리지 않는다.
- `sllm_review_input.jsonl`의 `use`가 `eval`·`classify_only`인 글은 학습에 쓰지 않는다.
- 20·21·23의 결과에는 `source`와, 실제로 센 글의 첫·마지막 작성일(`first_date`·`last_date`, UTC)이 있다. 셀 글이 없으면 비율과 날짜는 0이 아니라 빈칸이다.
- 20·21의 `notice`와 24의 `review_notice`는 글의 절반 이상이 한 상품이나 한 판매점에서 나온 칸에 붙는 안내다. 화면에 집계를 보여 줄 때 함께 표시한다.
- `evidence_candidates.jsonl`에는 후보마다 `task`(팀 sLLM 계약의 태스크 이름)와 `licenses`(근거 논문의 라이선스)가 있다.
- `service_fact`는 서비스(TL-03, `backend/app/domains/ingredients/evidence.py`)가 모델에 넘기는 `fact_id`·`kind`·`value`·`source_ids` 그대로다. 학습 입력에는 이쪽을 쓰고, `fact.fact_id`(`EV-해시`)는 검수표와 맞출 때 쓴다. 규칙을 베끼지 않고 서비스 코드를 불러 만들기 때문에 pydantic·psycopg가 필요하다(DB 접속은 없음). `service_fact.fact_id` 끝의 문장 번호는 문장 내용으로 만들어 `evidence.csv`에 근거가 늘어도 그대로다. 2026-12-25 전에 만든 학습 후보는 끝이 순번이라 서비스와 다르다.
- 등급에서 참고로 낮춘 필링·시술 문장은 `--skip-file`로 후보에서 뺀다. 다시 만들 때마다 넘겨야 한다.
- 성분별 묶음(fold)은 한 번 정하면 바꾸지 않는다. 문장 수 차례로 담는 방식이라 근거가 조금만 늘어도 거의 모든 성분의 번호가 바뀌고, 그러면 평가용으로 빼 둔 성분이 학습 쪽으로 섞인다. 돌릴 때마다 `sLLM/성분_묶음.csv`를 쓰므로 다음 실행에 `--fold-file`로 넘긴다. 새로 들어온 성분만 가장 적게 찬 묶음에 들어간다. 근거가 없어진 성분의 번호도 파일에 남아, 근거가 돌아오면 같은 묶음을 쓴다. 결과 폴더에 `성분_묶음.csv`가 있는데 `--fold-file`을 빼거나, 행이 없는 파일을 넘기면 멈춘다. 일부러 전부 다시 나누려면 그 파일을 다른 곳으로 옮기고 `--fold-file` 없이 돌린다.
- 논문이 속하는 묶음은 저장하지 않고 돌릴 때마다 다시 계산한다. 성분 번호가 같아도 논문은 다른 묶음으로 옮겨질 수 있으므로, 옛 후보로 학습하고 새 후보로 평가하지 않는다. 학습과 평가에는 한 번에 만든 같은 후보 파일을 쓴다.
- `service_deferred`가 `true`인 후보는 서비스가 뒤로 미루는 문장(먹는 연구·동물실험·필러·제조 방법)이다. 학습에 쓸지는 sLLM 담당이 정한다.

## 결과 (2026-12-24 실행 기준, 행 수는 `manifest.json`과 같음)

| 결과 파일 | DB 테이블 | 행 | 주요 출처 (source_id) · 이용 범위 |
|---|---|---:|---|
| `countries.csv` | countries | 15 | 팀 정의(15개국, 시장 분석 14 + 한국) |
| `sources.csv` | sources | 114 | 출처 목록 자체. 출처별 화면 노출·RAG·학습 허용 범위가 열로 들어 있음 |
| `ingredients.csv` | ingredients | 22,496 | 식약처 원료성분 OpenAPI(3) · 가능. `ingredients_added.csv`의 545개는 출처가 다름: 각국 규제 원문(9) 423 · 협회 사전(4, 🟡 이름 매칭만·RAG·학습 불가) 105 · Open Beauty Facts(96) 17. 원료성분 목록에 없는 아젤라익애씨드·벤조일퍼옥사이드는 같은 출처의 제한성분 자료로 추가(한국 금지 성분: 사전에 있어도 사용 가능하다는 뜻이 아님) |
| `regulations.csv` | regulations | 13,544 | 행마다 실제 문서에 연결(기준일이 있음): EU 부속서(22)·ASEAN(25·26·27·98, RAG·학습 미확인)·한국 고시(38)·영국 부속서(42~46)·일본 별표(23, 가공 지표만) 등. 식약처 API 보충(3) 616행과 일본 영문 임시 번역(17) 2행은 기준일이 빈칸 |
| `rules.csv` | rules | 490 | 광고 표현 KR(61, 요약·링크만)·JP(60)·ASEAN(58, RAG·학습 미확인)·EU·영국(59)·인도네시아(100)·태국(101~103, 두 나라 모두 이용 조건 미확인이라 RAG·학습 미확인), CIR(7, 링크만·RAG 불가), 원료사 TDS(21, 수치만) 등 20개 출처(출처 없음 9행) |
| `papers.csv` | papers | 2,270 | CC BY·CC0 논문만(2023~2026). `paper_id`는 PMCID(1,700편)이고, PMC에 없는 148편은 `PMID`+번호(예: `PMID38497297`), PubMed에도 없는 422편은 `DOI`+12자리(예: `DOI009e2538901c`, 원래 DOI는 `doi` 칸). 팀이 넣은 `원본데이터/논문/팀_추가/` 본문 XML 2편 포함(본문은 이 폴더에 있음). 피부·화장품 쓰임과 관계없는 논문은 `papers_off_topic.csv`(사유 포함)로, 제목에 표시 없는 철회 논문은 07의 `RETRACTED` 목록으로 뺌 |
| `market_export.csv` | market_indicators | 1,316 | 관세청(1) · 수출액·중량 14개국 × 2023-01~2026-11. **ML(T-07) 입력과 같은 값**(검증 7번) |
| `market_indicators.csv` | market_indicators | 20,928 | Google Trends(20, 조건부)·FastMoss(2, **가공 지표만·RAG·학습 불가**)·KHISS(19, 학습 미확인) |
| `manufacturers.csv` | manufacturers | 102 | **제조사 87곳**(기존 24 + 추가 63). 나머지 15행은 제조사가 아니며 구분(`vendor_type`)을 붙여 둔 곳(중개·협업 8, 확인 필요 5, 제조업 아님 2). 식약처 등록·CGMP 대조. 이메일·전화 열 없음 |
| `market_entry_checks.csv` | market_entry_checks | 20 | 각국 공식 기관 안내(97) 14 · 화장품법 시행규칙(36) 6. 시장 14개국 각 1행, 한국 6행 |
| `price_bands.csv` | price_bands | 56 | FastMoss(2, **가공 지표만·RAG·학습 불가**) · 2026-11 스킨케어 판매 상위 50개 + 유형별 판매 순위 상품 중 해당 유형. 사용 가능 42 · 참고 13 · 자료 부족 1 |
| `market_extra.csv` | market_indicators | 1,386 | 관세청(1) 클렌저 수출 1,316 · FastMoss(2, **가공 지표만**) 판매 채널 70 |
| `ingredient_market.csv` | ingredient_market | 204 | FastMoss(2, **가공 지표만**) · 14개국, 2026-11 |
| `review_topics.csv` | review_topics | 840 | FastMoss(2, **가공 지표만**) · 14개국 × 유형 4개 × 주제 15개, 2024-01~2026-12 |
| `product_type_ingredients.csv` | product_type_ingredients | 996 | Open Beauty Facts(96) · 같은 브랜드·같은 전성분 제품, 사람이 확인한 같은 제품 바코드(OCR만 다른 것, 같은 제품명 계열에서 향(에센셜 오일·향료)만 다른 처방 — 남길 바코드는 OCR이 깨끗하고 전성분이 더 완전한 쪽)는 한 번만 셈 · 사전 성분을 하나도 못 맞춘 제품(광고 글·다른 언어 전성분·쉼표 없이 띄어쓰기만 있는 OCR 전성분 등 — 실제 전성분인데 못 맞춘 것도 있음)은 분모에서 뺌(`_기록/product_type_ingredients_검수_성분0개.csv`) · ODbL, 출처 표기 '© Open Beauty Facts contributors (ODbL), FIT:CH 집계' |
| `ingredient_co_use.csv` | ingredient_co_use | 76,707 | Open Beauty Facts(96) · 같이 쓰였다는 사실은 시너지·안전성 근거가 아님 |
| `ingredient_aliases.csv` | ingredient_aliases | 57,357 | 03·05 결과에서 만듦: 표준 한글명 22,496 · 표준 INCI 20,943 · 일상 표기(규칙) 5,945 · 별칭 4,450 · KCIA 표기 1,276(🟡 이름 매칭만, RAG·학습 불가) · 규제 원문 표기 1,869 · 흔한 이름(지정) 378(32 + 성분 보강 346) |
| `evidence.csv` | evidence | 9,661 | 지금은 효능 7,806 · 조합 708 · 농도 651 · 참고 수치 430 · 개선율 49 · 순도 17행이다(2026-12-26). 이 칸의 나머지 건수는 7,007행일 때 기준이다. 그 뒤 전체 수집에서 고른 769행을 더하고 틀린 행을 고치거나 뺐으며([논문수집_정리.md](논문수집_정리.md)), 성분 보강 311행을 더했고([성분보강_정리.md](성분보강_정리.md)), 26에서 같은 문장 249행을 합치고 틀린 연결 21행을 뺐다. 수집 단계 `ingredient_efficacy_evidence.csv` 5,343행 → 성분 92개, 성분·논문·문장의 짝 4,719개(같은 문장도 성분이나 논문이 다르면 따로 셈)를 효능마다 한 행으로(다른 물질의 문장 296행은 문장에 적힌 성분으로 옮김. 옮긴 뒤 같은 문장이 겹쳐 행이 줄었고 없어진 문장은 없음). 제외 262(성분 표와 이어지지 않는 이름 19: 화장품 성분 이야기가 아닌 EGF·NAD+, papers에 없는 논문 243), 같은 행 중복 476. 여기에 농도 근거 398행(성분 35개·논문 86편)과 읽고 고른 50행(`evidence_added.csv`: 새 논문 14편 43행(#49), 기존 논문 7편 7행(#53)), 되살린 조합 424행·개선율 50행·참고 수치 115행·순도 18행·농도 4행을 더함. 다른 물질이 이어진 행은 읽고 맞는 성분으로 옮기고, 옮길 곳이 없는 것만 뺌. 농도는 **논문에서 쓴 값이며 권장량·규제 한도가 아님** |

- `market_indicators` 사용 규칙(비교 단위, 기간, FastMoss 학습 제외 등)은 08이 결과 폴더에 쓰는 `README_market_indicators_사용규칙.txt`를 따른다.
- `regulations.max_conc_pct` 빈칸은 '한도 없음'이 아니다. 원문 한도가 숫자 하나가 아닌 행('(a) 2,5 %'처럼 제품 종류별 값, '0,6 % (as acid)'처럼 환산 기준이 붙은 값, 씻어내는·남기는 제품별 두 값 등)은 숫자를 비우고 원문 한도 글자를 `conditions`에 그대로 둔다. 규칙·화면은 빈칸이면 `conditions`의 한도 글자를 보거나 `확인 필요`로 표시한다.
- 제품 종류별 한도(2026-12-22 추가): `regulations`에 `leave_on_max_pct`(남기는 제품 = 토너·세럼·크림)·`rinse_off_max_pct`(씻어내는 제품 = 클렌저)·`conc_basis`(한도 기준 물질, 예: acid = 산으로서)·`limit_note`(채운 방법·원문 단서)를 더했다. `max_conc_pct`는 그대로 둔다. 금지가 아닌 7,412행 중 2,235행에 숫자가 있다(2026-12-26 기준. 원문 번호별 확인 1,299 · 원문 한도 하나 554 · 수동 확인 268 · 일본 씻어내는/씻어내지 않는 열 93 · 씻어내는 제품 전용 17 · 그 밖 4). 우리 제품 유형에 실제로 쓰이는 성분(`product_type_ingredients`에 있는 성분)의 금지 아닌 행은 544행 중 285행(`max_conc_pct`만 보면 151행)이고, 나머지는 숫자 한도가 없거나(색소 사용 부위 등) 염모제·두발·구강 전용 등 범위 밖이다. 수동 확인은 05의 `LIMIT_MANUAL` 표로, 원문 한도와 적용 범위(`product_scope`)를 한 행씩 대조해 정했다(값은 원문 그대로, 분자량 환산 안 함). EU·UK 향료 성분의 '0.001 %(남기는)·0.01 %(씻어내는) 넘으면 성분 표시'(85행)는 최대 한도가 아니라 표시 의무 기준이라 숫자를 넣지 않고 `limit_note`에만 적는다. 일본 원문의 괄호 값('(0.80) g')은 구 기준 참고값이라 넣지 않는다. 두 칸이 빈칸이면 '한도 없음'이 아니라 '원문 확인'이다. **`limit_note`가 `확인 필요`로 시작하는 행은 `status`가 `restricted`이고 `conditions`에 숫자가 있어도 '확인 필요'로 판정한다**(ASEAN III A6의 에스터·아민염 등 61행, 멕시코 보존제 2번 2행, 그 밖에 이름·범위를 원문만으로 정하지 못한 29행. 모두 92행이고 이 가운데 10행은 `status`가 `prohibited`다. A6의 이름 목록은 `_limits.py`의 `AHA_CHECK`. TL-04에서 이렇게 읽는 것은 규칙 담당과 확인할 것).
- 원문 번호별 한도(2026-12-23 추가): 글로만 적힌 한도를 `_limits.py` 표로 옮겼다(처음 1,171행. 그 뒤 성분별로 나눈 행 등이 늘어 지금 숫자가 있는 행은 1,299행). 표의 숫자가 그 행의 원문에 없으면 05가 멈추고, 원문과 대조한 정답표(`tests/limits_expected.csv`)와 다르면 테스트가 실패한다. 여러 성분의 합계만 정한 한도(멕시코 파라벤 혼합 0.8 %)와 특정 목적에만 허용하는 한도(붕사 0.76 %)는 숫자를 비우고 이유를 적었다. 2급 아민·잔류 아크릴아마이드·땅콩 단백질 같은 불순물 기준은 최대 농도가 아니어서 숫자를 비우고 이유만 `limit_note`에 적었다. `conc_basis`가 있는데 `basis_factor`가 빈 행은 성분 함량과 바로 비교하지 말고 `확인 필요`로 표시한다.
- 일부 제품에만 적용되는 한도(2026-12-23 추가): 한도가 얼굴 제품 등 일부 제품이나 조건에만 적용되면 `limit_scope`에 그 범위를 적는다(2026-12-26 기준 201행: 얼굴 제품 129 · 화장품(0.1% 미만만 가능) 34 · 염모용 22 · 얼굴 크림 5 · 얼굴·손·입술 제품 4 · 얼굴·손 제품 2 · 씻어내는 화장품(0.1% 미만만 가능) 2 · 남기는 제품은 얼굴·손만 1 · 미세입자 1 · 원료 불순물 기준 1). 규칙은 값이 있으면 제품이 그 범위에 드는지 먼저 확인하고, 범위 밖이거나 부위를 모르면 숫자로 판정하지 말고 `확인 필요`로 표시한다. '얼굴 크림'은 토너·세럼에 적용하지 않는다. 빈칸은 범위 표시가 없다는 뜻일 뿐이고, 다른 조건(바디로션 별도 한도, 만 3세 미만 금지 등)은 `limit_note`·`conditions`에 있다. 얼굴 제품 등의 범위 표는 `_limits.py`의 `SCOPE_BY_REF`이고, 원문에 얼굴이라는 말이 없으면 05가 멈춘다. 염모용 범위는 `_regulation_fixes.py`가 붙인다.
- 다른 제품에는 금지인 행의 설명(2026-12-27 추가): 원문이 '두발용 5 %, 기타 제품에는 사용금지'처럼 우리 제품에 쓰지 못하게 한 131행(한국 130 · 일본 1)은 `apply_regulation_links.py`가 `limit_note`에 그 까닭을 적는다(`_regulation_scope.py`). 한도 숫자와 `status`는 바꾸지 않는다. 보존제로 쓸 때의 한도가 따로 있는 성분은 그 말도 적는다. 설명이 빈 채로 남으면 `verify_outputs.py`가 멈춘다.
- 단서가 있는 빈칸(2026-12-27 추가): `verify_outputs.py`가 '찾지 못함'·'확인 필요'로 비운 모든 열에서, 같은 행이나 다른 표에 답이 될 만한 글이 있는 행을 센다(`_blank_hints.py`). 수가 `blank_hints.csv`와 다르면 멈춘다. 값을 채우지는 않는다. `use`가 '판정·등급'인 열은 채우면 규제 판정이나 효능 등급이 바뀔 수 있어 담당자가 정한다. 적힌 행을 하나씩 사람이 확인한 것은 아니다.
- 단서로 채운 빈칸(2026-12-27 담당자 요청): `apply_regulation_links.py`가 `_clue_fill.py`로 `limit_note` 602행(원문 용도와 숫자를 옮기지 않은 까닭), `product_scope` 18행, `cas_no` 95개(`ingredient_cas_added.csv`)를 채운다. 한도 숫자·`status`·성분 연결은 바꾸지 않는다. 05는 CAS로 규제를 이으므로 이 95개를 빼고 읽는다. 논문 농도·항목 번호·상품 제목의 성분·최소 주문 수량·pH는 틀린 값이 되거나 번호·경고가 바뀔 수 있어 채우지 않았다(`blank_hints.csv`).
- 환산 계수(2026-12-22 추가): `basis_factor` = 성분 1 %가 기준 물질(`conc_basis`) 몇 %인지(기준 물질 분자량 × 개수 ÷ 성분 분자량). 판정은 `성분 함량 × basis_factor ≤ 한도`, 화면 안내는 `한도 ÷ basis_factor`(성분 기준 한도)로 쓴다. 예: 징크글루코네이트 0.1435 → '아연으로서 1 %' = 성분 약 6.97 %, 소듐벤조에이트 0.8475 → '산으로서 0.5 %' = 성분 약 0.59 %. 분자량은 PubChem 공개 값(조회 2026-12-22, 05의 `MW`에 CID와 함께 적음)이고 원문 한도 숫자는 바꾸지 않는다. 성분 자체가 기준 물질이면 1. 기준 물질 행 751행 중 167행에 값이 있다(2026-12-26 기준). 빈 584행 중 456행은 원문 번호별 한도의 염·에스터 등으로 분자량을 아직 넣지 않았고, 115행은 EU 알루미늄 묶음을 성분별로 나눈 행이다. 나머지 13행(ASEAN 칼슘·마그네슘·징크락테이트 = 수화물 형태가 여럿, EU·UK·ASEAN 징크설페이트 = 무수물·수화물 형태가 원문에 없음, UK 옥토크릴렌 '산으로서' = 성분과 관계 불분명, EU·UK·ASEAN 징크퍼옥사이드 = 과산화수소 양 기준, 일본 수용액 2행 = 용액의 양 기준, EU 징크다이부틸다이티오카바메이트 = 대상인지 확인 필요)은 `limit_note`에 이유를 적었다.
- `regulations.product_scope`는 원문 범위 문장을 그대로 둔다(일부는 원문 구분을 옮긴 짧은 이름 — JP 열 구분, ASEAN 'Column 1~3', MX 제10조 '구강용 제품' 등). 원문이 제외 조건만 적은 행은 제외 문장이 들어 있다(65행 — EU·UK 'Not to be used in …', MX 'No se podrá emplear …'·'No se permite …'·'Excepto …'·'No utilizar …', ASEAN '…제품 제외(Column 2)'). ASEAN '점막에 닿지 않는 제품만(Column 3)' 19행은 제외 문장이 아니라 적용 대상('…만') 문장이다. 이런 행은 적용 대상이 아니라 제외 대상이므로 시작 문구로 구분해 읽는다. 'All cosmetic products, with the exception of …'(EU·UK·ASEAN), MX 'Sin restricción para todo tipo de productos, excepto …'·'Para todo tipo de productos a excepción de …', KR '염모제 외(…)', JP '…이외'처럼 한 문장에 적용·제외가 섞인 행도 있고, MX 'En productos que no se enjuagan'처럼 'no'가 들어가도 적용 대상인 행이 있으므로 낱말 'no'·'not'만으로 판단하지 않는다.
- 규제 원문이 염·에스터 이름을 적은 행(예: 'and its sodium salt', 'y sus sales de sodio, calcio…', 멕시코 동의어 칸의 염 이름)은 적힌 형태마다 행을 나눠 연결한다. 멕시코 공통명이 묶음 이름('Sulfitos y bisulfitos inorgánicos'·'Tetraboratos' 등)이면 이름 변환으로는 안 이어지므로, 동의어 칸 조각을 철자 변환해 찾은 후보와 독립 검토가 원문·사전을 직접 대조해 찾은 것을 원문과 확인해 코드(`MX_TWO`·`MX_SALTS`·`MX_INCI_FIX`)에 적었다(철자 변환이 못 다루는 이름이 있어 자동 전수는 아님). 동의어가 여러 줄에 흩어진 항목(아황산염 76 등)은 한 목록이 줄을 넘어 이어진 것으로 보고 모든 줄에 같은 구성원을 둔다. 멕시코 색소 비고에 범위가 여럿이면(산화·비산화 염모제 등, 범위마다 한도가 다름) 범위 부분만 원문 그대로 ' / '로 이어 `product_scope`에 넣고 한도는 conditions 원문에서 읽는다. 멕시코 `ref_no`의 번호 앞자리가 같은 행(4·4-2·4-3·4-4)은 원문 한 항목이므로 묶어 읽는다. 한도가 빈 이어지는 줄 행은 conditions에 한도 줄 번호를, 첫 줄에만 적힌 항목 공통 금지 조건(붕산 4·살리실산 9)은 '항목공통조건_첫줄'로 함께 적는다. 원문이 '및 그 염류(and its salts)'라고만 적고 어떤 염인지 밝히지 않은 행은 본체에만 연결한다(추정 연결로 다른 물질이 섞이는 것을 막기 위함). 같은 물질인데 표기만 달라 놓친 행은 원문 CAS·번호로 대조해 05의 `LATE_LINK`에, 한 행에 여러 성분을 적은 행은 `NAME_SPLIT`에 적어 연결한다(#42). 염 표기의 예외는 형태를 다른 근거로 확인한 경우뿐이다: 멕시코 '…y sus sales (y ésteres)' 행 중 같은 고시의 같은 물질 묶음이 구성원 이름을 다른 표에 적은 것(제한 6~6-5 파라벤 → 보존제 4 동의어 칸), 식약처가 같은 고시명에 대응시킨 묶음(같은 원문인 EU·UK·ASEAN 옥살산 III 3은 같은 구성원으로 통일), 본체가 사전에 없고 다른 관할 원문이 같은 물질의 염 이름을 적은 경우(MX 금지 13 bis 2 → EU·UK·ASEAN 1230 'HCl salt'와 같은 염). 염 성분으로 규제를 조회할 때는 본체 성분의 규제도 함께 확인해야 한다.
- 논문 본문 XML은 `원본데이터/논문/fulltext_xml/`과 `원본데이터/논문/팀_추가/`(팀이 넣은 2편), `원본데이터/논문/조합논문_추가_2026-12-23/fulltext_xml/`(7편) 세 곳에 있다. 본문을 RAG에 적재할 때는 세 폴더를 모두 읽고, `papers.csv`의 `paper_id`에 있는 논문만 쓴다(`fulltext_xml/`에는 철회돼 뺀 PMC12358819 등 목록에 없는 XML도 있음).
- 2026-12-23에 더한 조합·성분 논문 31편 중 14편에서 근거 43행을 넣었다(효능 22 · 농도 16 · 조합 5). 효능 22행 중 17행은 그 논문의 결과가 아니라 다른 연구를 인용하거나 알려진 사실을 설명한 문장이다(`evidence_added.csv`의 `note`에 표시, 결과 CSV·DB에는 이 표시가 없음). 섞은 제품 하나를 시험한 논문은 그 효과를 성분 하나의 효능이나 두 성분의 시너지로 적지 않았다. 뺀 이유는 `_기록/evidence_추가논문_제외목록.csv`에 있다. 기존 논문도 조합 문장을 다시 읽어 조합 5행을 더했다. 이때 넣은 조합 10행은 모두 세포·인공 피부·적출 피부 시험이라 사람에게 바른 효과로 표현하지 않는다. 그 뒤 근거가 늘어 지금 `relation`이 `시너지`인 행은 37행(성분 조합 22쌍, 논문 18편)이다(2026-12-26). 37행의 시험 대상은 세포·시험관 29 · 화학·이론 4 · 동물 1 · 사람 1 · 사람+세포·시험관 1 · 확인 필요 1행이므로, 사람에게 바른 효과로 쓰기 전에 `evidence_neo4j.csv`의 `test_subject`를 확인한다. `06_rules.py`의 근거 논문 수에는 아직 반영하지 않았다. 필링 시술·병용 치료·흡수 시험 논문이 섞여 있으므로 RAG에 넣기 전에 `_기록/papers_검수_주의.csv`(16편)를 확인한다.
- `evidence.relation`(2026-12-23 추가): `시너지`·`주의`는 문장을 읽고 고른 것이고, `시너지 후보`·`함께 언급`은 자동으로 뽑고 틀린 짝만 읽어서 뺀 것이다(`주의 후보`는 읽어 보니 맞는 것이 없어 0행). 자동으로 뽑은 것은 '함께 연구된 논문이 있음'으로만 보여 주고 효과가 좋아진다고 쓰지 않는다.
- `evidence_type`의 `result`(개선율·변화율)·`purity`(순도)·`number`(참고 수치)는 배합 농도가 아니다. `result`는 그 성분의 결과로 읽고 확인한 문장이지만 비교한 다른 물질의 %도 함께 적힌 문장이 있어, 숫자만 떼어 쓰지 않고 문장과 출처를 함께 보여 준다. `result`에는 세포·동물 시험도 섞여 있어 사람에게 바른 효과로 쓰지 않는다. 효과가 작았다는 결과도 들어 있으므로 화면에서는 "개선율" 대신 "측정된 변화"로 부른다. `number`는 개선 효과가 아니며 `relation`에 구분(`흡수·제형`·`부작용`·`섞은 제품`·`먹는 시험`·`주사·시술`·`시험 농도`·`비슷한 물질`·`비교 대상`·`피부 속 변화`·`제조·수율`)이 있다. `비교 대상`은 그 성분과 견준 **다른 물질**의 값이다. 권장 농도 계산에 쓰지 않는다.
- `efficacy` 행의 `relation`은 보통 비어 있다. `이름 확인 필요`(그 성분 이야기인지 알 수 없음)·`본문 아님`(키워드 줄·문헌 검색 방법)은 효능 근거로 보여 주지 않는다. `논문 제목`은 제목이므로 결과 문장처럼 쓰지 않는다.
- `effect_basis`의 `표시`(`근거가 적음`·`주로 인용 근거`·`근거 부족`)는 자료를 확인할 때 보는 짧은 설명이며 성분 조회 API는 넘기지 않는다. 화면과 챗봇은 `등급`과 논문 수로 근거 수준을 알린다. `등급`이 없는 효능은 쓸 수 있는 논문이 없고 공식 자료(CosIng·식약처 고시)만 있는 것이다. 등급은 AI가 읽은 결과로 계산했고 사람 검수 전이다.
- `effect_basis`의 `_참고`는 추천에 쓰지 않는 효능이다(한국 금지 성분, 논문 1~2편, 다른 종·시술 병행 연구, 팀 분류만 있는 것). 성분 이름으로 물었을 때 `설명`과 함께 보여 준다. `effect_codes`의 `자외선`은 자외선차단 고시 성분이며 추천 순서는 맨 뒤다.
- `rules.message`는 화면에 그대로 보여 줄 수 있는 글이다(2026-12-28에 그룹·pH·조합·처방 점검 80행의 작업 메모를 뺌). **조합 규칙(`conflict`) 중 `source_id`가 빈 행(X04·X05·X07·X17)은 뒷받침하는 근거를 찾지 못한 것이라 충돌로 단정하지 않고 `확인 필요`로 보여 준다.** `grade`로는 구분되지 않는다(출처가 있는 규칙에도 red가 8개 있음). Neo4j의 `RULE_CONFLICT`·`RULE_SYNERGY` 관계에는 `source_id`가 없으므로 `rule_id`로 PostgreSQL `rules`를 찾아 본다.
- 하이드로퀴논은 식약처 원료성분 목록에 없어 `ingredients.group_ids`로 찾을 수 없다. X16은 제품 전성분의 영문명에 `G-HYDROQUINONE` 행의 `target_a` 정규식을 직접 적용해 판정한다.
- `rules`의 광고 행 중 `kind`가 **`기준`으로 끝나는 행(`금지 기준`·`실증 기준`)은 단어 목록이 아니라 문구를 쓸 때 지킬 기준**이므로 글자로 찾지 않는다. EU·영국은 10개 모두 기준이라 글자로 찾을 행이 없다. 어느 나라든 글자 대조에서 걸리지 않았다고 '문제 없음'을 내지 않고 `확인 필요`로 둔다. ASEAN `금지 표현`도 예시이며, EU·영국 기준 10개도 규정의 모든 항목을 옮긴 것이 아니다. 인도네시아·태국은 자국 지침(72행·40행)이 ASEAN 예시에 더해져 있다. 두 나라는 비슷한 허용 표현이 있어(예: 태국 `ผิวขาว` 금지, `ผิวขาวใส` 허용) 단어만 찾아 막지 않고 `message`의 고치는 방향(허용 조건·제품 종류 포함)을 함께 보여 준다. `target_a`에 `;`가 있으면 표현이 여럿이므로 나눠서 찾고, 대소문자는 구분하지 않는다. ASEAN·인도네시아·태국 원문이 한 칸에 `/`·쉼표·괄호·접속사·띄어쓰기로 묶어 적은 39행은 완성된 문구로 풀어 `target_a`에 넣고 원문은 `message`의 `원문:`에 남겼다(`ad_expressions_asean_eu.csv`의 `search` 열, 우리가 푼 것이며 현지어 확인 전). 인도네시아 최상급 `ter-`는 앞붙이라 자주 쓰는 낱말만 적었으므로 전체가 아니다. 미국·멕시코는 기준이 없어 `확인 필요`로 둔다.
- 미국 색소(`regulations`의 `US`·`colorant`)는 특정 제품에만 허용된 10개(염색용 헨나, 매니큐어용 실버 등)를 `restricted`로, 나머지를 `allowed_list`로 둔다. `allowed_list`여도 아무 데나 쓸 수 있다는 뜻이 아니다. 용도(눈 주위·외용만 등)와 한도가 `product_scope`·`conditions`에 있으므로 **꼭 함께 읽는다**. 21 CFR Part 82의 레이크 색소는 이 표에 없으므로 표에 없다고 '사용 불가'로 답하지 않고 `확인 필요`로 둔다.
- `ingredient_related`: 연결된 성분의 근거임을 함께 표시한다. `review_status`가 `확인 전`이면 사람이 확인하지 않은 관계라고 함께 보여 준다. 효능·농도를 원래 성분의 것으로 쓰지 않는다.
- `ingredient_co_use`: `product_type`이 `skincare`인 행(52,954)은 스킨케어 전체(바디·마스크·선크림 포함), `other`인 행(9,049)은 헤어·샤워·메이크업 등의 집계다. 랩실에서는 `other`를 쓰지 않는다. 네 유형의 제품도 들어 있으므로 더하지 않고, 유형별 자료가 모자랄 때만 참고로 쓴다. 조회할 때 `product_type`을 꼭 지정한다.
- `manufacturers.vendor_type`: 제조사 수를 말할 때는 `제조사` 87곳만 센다. 제조사 추천에도 `제조사`만 쓴다. `중개·협업` 8곳은 제조사와 섞지 않고 파트너로 따로 보여 준다(TL-09 응답의 `partners`). `확인 필요`·`제조업 아님` 7곳은 화면에 보여 주지 않는다.
- `market_export`의 2026년은 1~11월만 있다. 연도 합계를 다른 해와 그대로 비교하지 않는다(같은 달끼리 비교).
- `market_entry_checks`는 기획 단계 안내용이다. 수수료가 바뀔 수 있으므로 `fee_note`(적용 범위)와 `checked_at`(확인일)을 금액과 함께 보여 준다. `fee_amount` 빈칸은 0원이 아니라 금액 정보가 없다는 뜻이라 `fee_note`를 보여 주고, 0은 `fee_note`에 적힌 범위의 공개 금액이 0이라는 뜻이다(예: EU는 CPNP 이용료만 0, 안전성 평가·대행 비용은 별도).
- `price_bands`는 TikTok Shop 인기 상품의 실제 판매 가격(판매액 ÷ 판매량)이며 그 나라 전체 시장 가격이 아니다. 용량을 맞추지 않아 국가끼리 싸다·비싸다고 비교하지 않는다. `status`가 `참고(상점 치우침)`이면 시장 가격대라고 쓰지 않고, `자료 부족`이면 가격이 빈칸이므로 `확인 필요`로 보여 준다. 화면에는 `product_count`와 출처 `FastMoss(2026-11) 기반 FIT:CH 가공`을 함께 표시한다. 옵션(용량·개수)이 여러 개인 상품은 섞인 평균이다. 쿠폰·행사로 할인된 가격은 실제 판매 가격이라 그대로 두고, 제목이 경품·증정용이거나 1바트처럼 값을 받지 않은 것과 같은 가격만 뺐다. 원래 분류와 관계없이 얼굴 전체에 바르는 단품이면 넣고, 옵션이 섞여 본품 가격을 알 수 없는 상품(11개)과 여드름 치료용 연고·크림·세럼, 치료 성분 제품(15개)은 뺐다(두 묶음은 팀 확인 필요). 유형별 순위로 더한 상품은 그달 10개 이상 팔린 것만 쓴다. 가격 이상값은 칸 가운데값의 10배를 넘거나 1/20보다 낮은 것만 뺀다(1개). 표시 가격은 단위가 맞지 않아 이상값 판단에 쓰지 않는다. 유럽·일본·싱가포르는 수십 개만 팔린 상품도 있어 덜 확실하다. 상품 분류는 AI가 제목을 읽고 정했으며 사람 검수 전이다.
- **클렌저 수출**(`cleanser_export_usd`·`cleanser_export_ton`, 뷰 `v_cleanser_export`): HS 3401300000은 피부세척용 전체라 몸을 씻는 제품도 들어 있다. 화면에 "피부세척용 제품(HS 3401.30)"이라고 적는다. `export_value`(HS 3304991000)와 더하지 않고, 수출 예측(TL-07)의 실적으로 쓰지 않는다. 25번은 `CUSTOMS_PERIOD`(2023-01~2026-11)의 모든 달이 14개국에 있는지 보고, 빠진 달이 있으면 그 달을 알리고 멈춘다. 새 달의 관세청 자료를 받으면 `CUSTOMS_PERIOD`의 끝 달도 고친다.
- **판매 채널**(`channel_share`·`top_seller_share`, 뷰 `v_sales_channel`): TikTok Shop 안의 비중이며 전체 유통 채널이 아니다. 2026-11 월간으로 받았지만 상위 50개 상품의 판매량이 같은 달 상품 파일과 4~13배 달라 기간을 확인하지 못했다. 화면과 기획서에 "기간 확인 필요"를 함께 표시한다. 08의 '뷰티 상위10 카테고리 판매량 비중'도 같은 파일에서 나왔다.
- **`review_topics`**: TikTok Shop 리뷰를 센 값이라 그 나라 소비자 전체의 의견이 아니다. 비율은 `praise_count`·`complaint_count` ÷ `text_count`이고, 한 글이 여러 주제에 들어가 더해도 100%가 아니다. 주제 분류는 Claude가 했고 사람 확인 전이다. 한국은 없다.
- **`ingredient_market`**: 상위 상품 **제목에 적힌** 성분이다. 전성분이 아니고, 성분 때문에 팔렸다는 뜻도 아니다. `상위 상품 중 몇 개에 적혀 있음`으로 보여 준다. 한 상품에 성분이 여럿이라 비중을 더하지 않는다. `자료 부족`(상품 3개 미만)은 비중이 없고, `한 상점 치우침`은 한 브랜드의 인기일 수 있다. `사용 가능`은 상품 수(5개 이상)와 상점 쏠림만 보고 정하며, 한 상품에 판매량이 몰렸는지는 보지 않는다. 상품 한 개가 비중의 절반을 넘을 수도 있으므로 `units_share_pct`는 `product_count`와 함께 보여 준다. 여기 있다고 그 나라에서 쓸 수 있는 성분이라는 뜻이 아니므로 규제(TL-04)를 따로 확인한다.
- `manufacturers.mfds_registered`·`cgmp`는 설계상 NOT NULL이라 대조하지 못한 업체도 `false`다. `biz_no`가 빈칸인 업체의 `false`는 '미등록'이 아니라 '모름'이다(`moq_condition` 앞 '[제조업 등록·CGMP 미확인 …]').
- KR 원문 제한·보존제·자외선 행 중 `max_conc_pct`가 빈 행은 범위·한도가 `conditions`의 원문 사용한도 글자에 있다(한국어 문장을 숫자로 나누면 잘못 나눌 위험이 있어 그대로 둠). 규칙·화면은 한도 빈칸을 '허용'이 아니라 '확인 필요'로 다룬다.
- 수출 예측(ML, TL-07)은 전처리 01~17에 없고 `load_forecast.py`로 따로 적재한다(아래 '수출 예측 적재'). 실적은 04(관세청 2023-01~)에서만 넣고, 실적·관측 행은 `model_version`·`base_period`·`horizon`·`created_at`이 모두 빈칸이다.
- `ingredient_aliases`의 일상 표기는 표준 한글명에 표기 규칙(…릭·…익애씨드→…산, …닉애씨드→…ㄴ산, …틱애씨드→…트산, 애씨드→산, 하이알루·하이드로·하이드록시→히…, 글라이→글리, 마이드→미드, 이름 앞·숫자 뒤 다이·트라이→디·트리, 메티콘→메치콘)을 적용해 만든다. 다른 성분의 이름과 같거나 두 성분에서 같은 이름이 나오면 버리고 `_기록/ingredient_aliases_일상표기_제외.csv`에 남긴다. 규칙 밖의 불규칙 표기(아스코르브산·시트르산·구연산·젖산 등)와 'vitamin C' 같은 통칭은 규칙으로 만들지 않고, 사람이 정한 32개만 `흔한 이름(지정)`으로 넣는다. 저장소 밖 옛 12번이 별도로 붙였던 규제 원문 이름(토코페롤 이성질체·과탄산나트륨 등 12개)은 규제 행 재연결과 함께 따로 정한다.

## 검증

`verify_outputs.py`가 결과 폴더에서 다음을 검사한다. 하나라도 어긋나면 종료 코드 1.

1. 열 목록·순서가 DB 설계와 같음, 모든 행의 칸 수가 머리글과 같음
2. 빈 테이블 없음
3. 필수(NOT NULL) 칸에 빈 값 없음
4. VARCHAR 길이 초과 없음
5. 기본키 중복 없음
6. 외래키(source_id·country_code·ingredient_id)가 결과 안에 있음
7. 수출 실적·예측 중복 없음(`ux_market_export`: 국가·지표·월·모델 버전·기준월)
8. 수출 실적(금액·중량)이 관세청 14개국 원본과 같음(원본 파일이 없으면 실패)
9. `ingredient_aliases.csv`: 열 목록, 성분 ID가 `ingredients.csv`에 있음, 모든 성분에 표준 한글명 행, 일상 표기가 성분 하나만 가리킴
10. `price_bands.csv`: 14개국 × 유형 4개가 모두 있고, 가격이 빈 행은 `자료 부족`뿐임
11. 빈칸마다 `blank_reasons.csv`에 이유가 있고, 적힌 빈칸 수와 실제가 같음(표마다 빈칸 수를 출력)
12. `manifest.json`과 행 수·SHA-256이 같음(다르면 실패 — 결과 CSV에는 실행 날짜가 들어가지 않아 같은 입력이면 바이트가 같음)

빈칸이 늘거나 줄어 실패하면 먼저 채울 수 있는지 찾아보고, 그래도 비워야 하면 `blank_reasons.csv`에 이유와 행 수를 적는다. 상태는 세 가지다: `해당 없음`(원래 비는 칸), `찾지 못함`(찾았지만 자료가 없음), `확인 필요`(아직 다시 봐야 함). 모르는 이유를 `해당 없음`으로 적지 않는다. 한 묶음 안에서 하나가 채워지고 다른 하나가 비면 수가 같아 이 검사로는 못 찾고, `manifest.json` 대조에서 걸린다.

결과를 일부러 바꿨으면 `python -X utf8 verify_outputs.py --write-manifest`로 manifest를 갱신해 같이 커밋한다. 저장 전에 바뀐 파일·행 수를 출력하고, 다른 검사에 실패가 있으면 저장하지 않는다. 행 수가 줄었거나 빠진 파일이 있으면 `--force`를 함께 줄 때만 저장한다.
`manifest.json`이 없거나 결과 파일 항목이 빠져 있어도 실패로 센다.
유지 파일(`_기록/`)이 빠졌거나 실행 순서를 틀리면 SHA-256이 달라져 실패한다. 03은 `rules.csv`가 없거나 `sources.csv`보다 오래됐으면(06을 다시 안 돌림), 03·05는 코드에 적은 성분 ID가 다른 성분을 가리키면 멈춘다.

전처리 스크립트 안의 설계·규칙 검사는 `_common.require()`로 한다. `assert`와 달리 `python -O`로 실행해도 꺼지지 않고, 어기면 `CheckError`로 멈춘다.

### 단위 테스트 (데이터 없이)

`tests/`는 원본 데이터 없이 도는 단위 테스트다. 이름·라이선스·그룹 정규식·전성분 나누기 함수(`_matching.py`)의 오탐·누락 사례와 `_common.py`(경로 설정·검사·설계 열 읽기), `load_postgres.py`(적재 순서·덮어쓰기·끝 표시)를 본다. `data/` 영역에 아직 의존성 설정이 없어 pytest는 임시 환경으로 실행한다.

```powershell
cd data/pipelines/preprocessing
uvx --with "pydantic>=2.9,<3" --with "psycopg[binary]>=3.2,<4" --with numpy pytest tests -q -p no:cacheprovider
```

## PostgreSQL 적재 (데이터 담당용)

CSV를 새로 만들었을 때만 한다. DB만 쓸 사람은 맨 위 '받은 DB 파일 복원'을 본다. 로컬 DB를 켜는 명령도 거기 있다(빈 DB에서 시작).

`load_postgres.py`가 검증을 통과한 결과 CSV를 PostgreSQL에 넣는다. 표준 라이브러리만 쓰고, CSV는 `psql` 표준 입력으로 흘려 넣는다(`COPY … FROM STDIN`). `data/pipelines/preprocessing`에서 실행하고, `<…>`는 자기 폴더로 바꾼다.

```powershell
# 1) 설계 SQL 만들기(ERD 그림 때문에 matplotlib 필요)
uvx --with matplotlib python -X utf8 ../db_design/build_db_design.py "<설계 출력 폴더>"
# 2) 적재(빈 DB면 --schema로 테이블부터)
python -X utf8 load_postgres.py --data-dir "<데이터 폴더>" --psql "docker exec -i fitch-pg-test psql -U postgres -d fitch" --schema "<설계 출력 폴더>/fitch_schema.sql"
```

- `fitch_schema.sql`은 참조 표만 만든다. `users`는 Django 회원 모델이 만들고, 여기에 연결되는 서비스 표는 그다음에 `fitch_schema_service.sql`로 만든다. `users`가 없으면 이 파일은 오류로 멈춘다.
- 한 트랜잭션이다. 하나라도 실패하면 아무것도 바뀌지 않는다. 끝나면 테이블별 CSV 행 수와 DB 행 수를 대조한다.
- `countries`·`sources`는 번호를 바꾸지 않고 덮어쓴다(UPSERT).
- `ingredients`·`manufacturers`는 번호를 유지하며 갱신한다. 성분 ID·업체명이 같으면 고치고, 새 행은 더하고, CSV에서 빠진 행만 지운다. 그래서 제조사 추천 기록이 있어도 다시 적재할 수 있다. 추천 기록이 가리키는 제조사가 CSV에서 빠지거나 업체명이 바뀌면 멈춘다.
- 나머지 13개 테이블은 지우고 다시 넣는다. `market_indicators`는 실적·관측 행(`model_version` 없음)만 지우고 ML 예측 행은 남긴다.
- `CASCADE`를 쓰지 않는다. 다른 테이블이 지울 행을 가리키면 멈추고 아무것도 바꾸지 않는다(먼저 그쪽을 비우거나 다시 만든다).
- 자동 번호(SERIAL)는 적재 뒤 최댓값으로 맞춘다. `regulations.reg_id`(규제 번호)는 자동 번호가 아니라 전처리가 만든 값이라 같은 파일을 다시 적재하면 같다.
- 규제 번호는 묶음 행을 나누지 않고 성분 연결이나 한도만 고치면 그대로다. 묶음 행을 성분별로 나누거나 원문 이름·항목 번호·성분 사전 이름을 고치면 바뀔 수 있다. 그래서 규제표를 고친 뒤에는 PostgreSQL과 Neo4j를 같은 파일로 함께 다시 적재한다. Neo4j의 옛 규제 노드는 `load_neo4j.py`가 지운다.
- `reg_id` 형식이 숫자에서 글자로 바뀌었으므로(#59) 전에 만든 DB는 새 설계 SQL로 다시 만든다. 옛 DB에 새 파일을 넣으면 오류로 멈춘다.
- 2026-12-22 로컬 PostgreSQL 17 시험: 빈 DB 생성(테이블 22·뷰 7) → 11개 파일 적재 → 다시 적재까지 제약 위반 0건, 행 수 일치. 빈 문자열 대신 NULL, 배열 칸, 뷰 7개, `pg_trgm` 검색이 동작함을 확인했다. ML 예측 행은 다시 적재해도 남고, `evidence`가 논문을 가리키면 적재가 멈추고 데이터가 그대로인 것도 확인했다.
- 2026-12-22 `ingredient_aliases`(설계에 표 추가)와 `evidence`를 적재 대상에 넣었다. 새 표가 있으므로 전에 만든 DB는 새 설계 SQL로 다시 만든다. 로컬 PostgreSQL 17에서 빈 DB 생성(테이블 23) → 12개 표 적재 → 다시 적재까지 행 수가 맞는 것을 확인했다.
- 2026-12-23 `market_entry_checks`(설계에 표 추가)를 적재 대상에 넣었다. 전에 만든 DB는 새 설계 SQL로 다시 만들거나 이 표를 추가해야 한다. 로컬 PostgreSQL 17에서 빈 DB 생성(테이블 24) → 13개 표 적재 → 다시 적재까지 행 수가 맞고, 같은 국가의 같은 확인 항목은 두 번 들어가지 않는 것을 확인했다.
- 2026-12-23 `price_bands`(설계에 표 추가)를 적재 대상에 넣었다. 전에 만든 DB는 새 설계 SQL로 다시 만들거나 이 표를 추가해야 한다. 로컬 PostgreSQL 17에서 빈 DB 생성(테이블 25) → 14개 표 적재 → 다시 적재까지 행 수가 맞고, 중복 행과 상태에 맞지 않는 가격은 들어가지 않는 것을 확인했다.
- 2026-12-24 논문 조각(`rag_chunks`)을 PostgreSQL 설계에서 뺐다. 본문과 벡터는 Neo4j에만 둔다(#86). 피치 레이더 표 3개와 업체명 중복 방지를 더했으므로 전에 만든 DB는 새 설계 SQL로 다시 만든다(#85). 로컬 PostgreSQL 17에서 빈 DB 생성(테이블 28) → 15개 표와 피치 레이더 표 3개 적재 → 다시 적재까지 행 수가 맞고, 제조사 추천 기록이 있어도 제조사 번호가 그대로인 것을 확인했다.
- 2026-12-24 `ingredient_market`(설계에 표 추가)과 `market_extra.csv`를 적재 대상에 넣었다. `market_indicators.metric`의 허용 값과 뷰 2개도 늘었으므로 전에 만든 DB는 새 설계 SQL로 다시 만든다. 로컬 PostgreSQL 17에서 빈 DB 생성(테이블 29) → 16개 표 적재 → 다시 적재까지 행 수가 맞다.
- 2026-12-29 `review_topics`(설계에 표 추가, #165)를 적재 대상에 넣었다. 전에 만든 DB는 새 설계 SQL로 다시 만들고 적재한다. 다시 만들기 전에도 시장 API는 켜지며 리뷰만 `unavailable`이다.
- 2026-12-24 서비스 테이블을 팀 ERD에 맞췄다(테이블 30). 실험대(`bench_items`)와 저장한 문서(`saved_documents`)를 더하고 프로젝트·노트·실행 번호를 UUID로 바꿨으므로 전에 만든 DB는 새 설계 SQL로 다시 만든다. 적재하는 참조 테이블 18개는 바뀌지 않았다.
- 2026-12-25 성분 별칭 표와 겹치는 `ingredients`의 `aliases`·`kcia_names`·`search_text`를 DB에서 뺐다. 결과 CSV에는 05·10·11이 읽으므로 남기고, 적재할 때만 건너뛴다. 피치 레이더 상황 표는 `radar_status`의 `scenario_name`·`scenario_order`로 합쳤다. 전에 만든 DB는 새 설계 SQL로 다시 만든다. 로컬 PostgreSQL 17에서 참조 표만 있는 빈 DB 생성 → 15개 표와 피치 레이더 표 2개 적재 → 다시 적재까지 행 수가 맞는 것을 확인했다.
- 공용 DB 접속 설정·마이그레이션(`backend/app/core/`, `backend/migrations/`)과는 별개의 데이터 적재 도구다. 팀 공용 DB에 넣는 방법은 PM과 정한다.

## Neo4j 적재 (데이터 담당용)

`load_neo4j.py`가 PostgreSQL의 국가·성분·규제·논문·근거 표를 읽어 Neo4j 그래프를 만든다(#86). 근거의 번호·결과 방향은 PostgreSQL에 없어 `27_evidence_labels.py`가 만든 `evidence_neo4j.csv`에서 가져온다. PostgreSQL을 먼저 적재한 뒤 `data/pipelines/preprocessing`에서 실행한다. 조합 규칙(성분 그룹의 충돌·시너지), 논문이 확인한 시너지, 함께 쓰는 성분, 비슷한 성분, 제품 유형도 함께 넣는다. 논문 조각과 벡터는 `load_neo4j_chunks.py`가 따로 넣는다. 제품·리뷰는 아직 넣지 않는다.

```powershell
# 1) 로컬 Neo4j 켜기(처음 한 번). <비밀번호>는 8자 이상
docker run -d --name fitch-neo4j -e NEO4J_AUTH=neo4j/<비밀번호> -p 127.0.0.1:7474:7474 -p 127.0.0.1:7687:7687 neo4j:5-community
# 2) 준비될 때까지 기다리기(보통 1분 안에 '준비됨'이 나온다. 안 나오면 docker logs fitch-neo4j 확인)
curl.exe --silent --retry 30 --retry-delay 2 --retry-all-errors --output NUL http://127.0.0.1:7474; if ($?) { "준비됨" }
# 3) 접속 정보
$env:NEO4J_URI = "bolt://127.0.0.1:7687"; $env:NEO4J_USER = "neo4j"; $env:NEO4J_PASSWORD = "<비밀번호>"
# 4) 적재
uvx --with "neo4j>=5.26,<6" python -X utf8 load_neo4j.py --evidence "<결과 폴더>/Neo4j용/evidence_neo4j.csv" --psql "docker exec -i fitch-pg-test psql -U postgres -d fitch"
```

컨테이너를 켜자마자 적재하면 `ServiceUnavailable`로 실패한다. 다시 켰을 때(`docker start fitch-neo4j`)도 2)부터 한다.

| 관계 | 뜻 |
|---|---|
| `(Country)-[:FOLLOWS]->(Jurisdiction)` | 나라가 따르는 규제 관할(EU·ASEAN은 여러 나라가 함께 씀) |
| `(Regulation)-[:ISSUED_BY]->(Jurisdiction)` | 규제를 정한 관할 |
| `(Regulation)-[:APPLIES_TO]->(Ingredient)` | 규제가 적용되는 성분 |
| `(Ingredient)-[:HAS_EFFECT]->(Effect)` | 추천에 쓰는 효능(`effect_codes`). 근거 종류·논문 등급·검수 상태를 함께 둠 |
| `(Ingredient)-[:EFFECT_REFERENCE]->(Effect)` | 추천에 쓰지 않는 참고 효능(`effect_basis`의 `_참고`). 효능이 있다고 답하는 데 쓰지 않음. 등급이 A여도 같으며, `note`(한국 금지 성분 등 쓰지 않는 이유)가 있으면 함께 보여 줌 |
| `(Evidence)-[:ABOUT]->(Ingredient)` | 근거 문장이 말하는 성분(조합 근거는 두 성분) |
| `(Evidence)-[:ON_EFFECT]->(Effect)` | 근거 문장이 말하는 효능(효능 근거만) |
| `(Evidence)-[:FROM_PAPER]->(Paper)` | 출처 논문 |

- **규제 판정에 쓰지 않는다.** 한도 열(`max_conc_pct` 등)과 사용 조건 원문은 넣지 않았다. 규제 이름(`raw_name`)에는 원문 그대로 `if it contains > 0.005 %` 같은 숫자가 들어 있을 수 있는데, 이 숫자로 판정하지 않는다. 판정은 규제 번호(`reg_id`)로 PostgreSQL의 규제표를 보고 한다(TL-04).
- **시행 전 유예와 나라별 예외는 그래프에 없다.** 예를 들어 페나세틴은 아세안에서 2027-04-24부터 금지이고 말레이시아는 예외인데, 그래프에는 아세안 금지로만 나온다. 나라별로 답하기 전에 `reg_id`로 PostgreSQL 규제표의 `limit_note`와 `conditions`를 확인한다.
- **성분에서 규제가 안 나와도 "규제 없음"이 아니다.** 성분에 연결되지 않은 규제가 절반 가까이 되므로 "확인 필요"로 답한다.
- **`HAS_EFFECT`가 있어도 그 나라에서 쓸 수 있다는 뜻이 아니다.** 추천하기 전에 PostgreSQL 규제표로 나라별 확인(TL-04)을 한다. 2026-12-26 자료에서 추천 효능이 있으면서 EU·영국·아세안의 금지 규제와 연결된 성분은 4-메칠벤질리덴캠퍼(ING00147), 인체지방유래중간엽줄기세포배양액(ING13772), 페트롤라툼(ING17226)이다. 페트롤라툼처럼 조건이 붙은 금지와 4-메칠벤질리덴캠퍼의 아세안 규제처럼 유예 중인 금지가 섞여 있으므로 규제 원문과 `limit_note`·`conditions`를 함께 본다.
- **근거는 쓸 수 있는 문장만 넣는다.** 오탐과 표시(`이름 확인 필요`·`본문 아님`·`논문 제목`)가 붙은 문장, PostgreSQL에 없는 문장은 뺀다. 효과가 없었다는 문장도 대부분 여기서 빠지고, 아래 `counter_evidence.csv`에 `넣음`으로 적은 것만 넣는다. 그 논문 수는 `HAS_EFFECT`·`EFFECT_REFERENCE`의 `no_effect_paper_count`로 본다.
- **근거를 쓸 때 볼 값:** `evidence_rank`(작을수록 먼저 씀), `review_status`(사람 검수 전), `test_condition`(함께 보여 줄 조건). 조합·농도 등 효능이 아닌 근거에는 `evidence_rank`가 없다.
- **조합 근거(`evidence_type`이 `combo`)의 `시너지 후보`·`함께 언급`은 시너지 근거가 아니다.** 성분끼리 직접 잇지 않고 근거의 `relation`에만 둔다. `exclude_reason`이 있으면 먹거나 주사한 시험이라 바르는 조합의 근거로 쓰지 않는다.
- `counter_evidence.csv`에 `넣음`으로 적은 근거(98행)는 표시가 붙었거나 `in_evidence_csv=false`여도 넣는다. 성분을 직접 시험했지만 효과가 없거나 나빠진 결과로, 상담에서 상반된 결과를 보여 줄 때 쓴다. 추천 효능(`HAS_EFFECT`)에는 쓰지 않는다. AI가 문장을 읽고 골랐고 사람 검수 전이다. 넣을 번호가 근거 표에 없거나 좋은 결과가 섞이면 멈춘다. 읽고 넣지 않은 82행도 `보류`(46)·`제외`(36)로 적어 두고, 목록에 없는 '효과 없음·나쁨' 직접 결과가 새로 생기면 적재 전에 멈춘다. 이 표로 Neo4j를 이미 만들었다면 `load_neo4j.py`와 `load_neo4j_chunks.py`를 차례로 다시 실행한다.
- PostgreSQL의 `evidence`와 `evidence_neo4j.csv`가 다르면 멈춘다. 논문을 늘렸으면 12 → 26 → 27 → 13을 돌리고 PostgreSQL을 다시 적재한 뒤 실행한다.
- 다시 적재해도 중복이 생기지 않고, PostgreSQL에서 빠진 노드는 지운다. 다른 적재가 만든 관계가 붙은 노드가 빠졌으면 멈춘다.
- **지금 그래프보다 10% 넘게 줄면 지우기 전에 멈춘다**(노드·관계 종류별, `load_neo4j.py`의 `MAX_SHRINK`). 먼저 PostgreSQL이 잘리지 않았는지 확인하고, 일부러 줄였으면 `--force`를 붙인다. 빈 그래프에 처음 넣을 때는 걸리지 않는다.
- 다른 적재가 노드에 넣은 속성(벡터 등)은 다시 적재해도 남는다. 이 파일이 넣던 열을 빼거나 이름을 바꿀 때는 옛 이름을 `RETIRED_PROPS`에 적어야 옛 값이 지워진다.
- 한 트랜잭션이다. 실패하거나 원본과 수가 다르면 그래프는 그대로다.
- 2026-12-25 시험(PostgreSQL 17, Neo4j 5 Community): 노드 35,693개(성분 22,496·규제 13,166·국가 15·효능 9·관할 7), 관계 21,309개(그중 규제–성분 6,911·추천 효능 448·참고 효능 769). 두 번 적재해 수와 내용이 PostgreSQL과 같고, 빠진 행 정리와 실패 시 되돌림도 확인했다.

### 실제 Neo4j로 확인하는 시험 (따로 실행)

단위 테스트는 DB 없이 돌고, `test_real_`로 시작하는 시험은 건너뛴다. 적재 코드를 고쳤으면 **새로 띄운 빈 Neo4j**에서 이 시험도 돌린다. 중복, 삭제, 되돌림, 다른 적재의 속성 보존, 크게 줄 때 멈추는지를 작은 합성 자료로 본다. 쓰던 그래프를 지우지 않도록 환경변수 이름이 적재용과 다르고, 그래프가 비어 있지 않으면 실패한다.

```powershell
docker run -d --rm --name fitch-neo4j-test -e NEO4J_AUTH=neo4j/<비밀번호> -p 127.0.0.1:7688:7687 -p 127.0.0.1:7475:7474 neo4j:5-community
curl.exe --silent --retry 30 --retry-delay 2 --retry-all-errors --output NUL http://127.0.0.1:7475; if ($?) { "준비됨" }
$env:NEO4J_TEST_URI = "bolt://127.0.0.1:7688"; $env:NEO4J_TEST_USER = "neo4j"; $env:NEO4J_TEST_PASSWORD = "<비밀번호>"
uvx --with "neo4j>=5.26,<6" pytest tests/test_load_neo4j.py -k real -q -p no:cacheprovider
docker stop fitch-neo4j-test; Remove-Item Env:NEO4J_TEST_URI, Env:NEO4J_TEST_USER, Env:NEO4J_TEST_PASSWORD
```

## 피치 레이더 목업 적재 (데이터 담당용)

저장소의 시연용 목업(`data/fixtures/radar/pitch_radar_mock.json`)을 `radar_status`·`radar_weekly`에 넣는다. 국가를 먼저 적재한 DB에서 실행한다. 원본 데이터 폴더는 필요 없다.

```powershell
python -X utf8 load_radar.py --psql "docker exec -i fitch-pg-test psql -U postgres -d fitch"
```

- 현황 168행(시장 56개 × 상황 3개), 주간 1,344행(8주)이 들어간다. 상황 이름과 버튼 순서는 현황 행에 있다. 다시 실행하면 두 표를 지우고 다시 넣는다.
- 모두 시연용 값이다(`is_mock`). 실제 판매·재고가 아니며, 제조사 이름도 시연용이다.
- 피치 레이더 API(TL-10)는 아직 이 표가 아니라 목업 파일을 읽는다.

## 수출 예측 적재 (데이터 담당용)

ML 담당(임성경)에게 받은 예측 CSV를 넣는다. 관세청 실적을 먼저 적재한 DB에서 `data/pipelines/preprocessing` 폴더에서 실행한다. 예측 CSV는 저장소에 올리지 않는다.

```powershell
python -X utf8 load_forecast.py --file "<예측 CSV>" --psql "docker exec -i fitch-pg-test psql -U postgres -d fitch"
```

- **CSV 만들기:** ML 담당의 변환 코드 `ml/export_forecast/to_db_csv.py`가 예측 결과의 열 이름과 단위 표기(천달러 → `usd_k`, 값은 그대로)를 바꿔 만든다. `ml` 폴더에서 `uv run python -m export_forecast.to_db_csv`로 실행한다. 2026-12-24 기준 이 코드는 `feat/ml-tl07-db-csv` 브랜치(`10a9f11`)에 있고 아직 `dev`에 없다. 기준월이 2026-11로 정해져 있어 다음 기준월 파일은 ML 담당이 코드를 고쳐 만든다.
- **전달 형식(2026-12-22, `10a9f11`에 기록):** 국가 코드는 3글자(ISO3), 단위는 천 달러(`usd_k`), `base_period`는 예측에 쓴 마지막 실적 월이다.
- **실적을 다시 적재하면(`load_postgres.py`) 예측도 다시 적재한다.** 실적이 달라져 대조에서 멈추면 ML 담당에게 새 예측을 받는다. 그 전까지 TL-07은 최근 3개월 실적이 바뀐 나라의 예측을 `unavailable`로 준다.
- 파일 열: `country_code, period, horizon, actual, value, lower_value, upper_value, unit, model_version, base_period, created_at`. `horizon` 0은 실적, 1~3은 예측이다.
- 공식 예측인 MA3만 받는다. 실험안 파일이면 멈춘다.
- 파일의 실적이 DB의 관세청 실적과 하나라도 다르면 아무것도 바꾸지 않고 멈춘다. 실적은 대조만 하고 넣지 않는다.
- 예측 구간(`lower_value`·`upper_value`)도 넣는다(2026-12-24에 시장 분석 화면에 보여 주기로 정함). 예측 행의 구간이 비었거나 `하한 ≤ 예측 ≤ 상한`이 아니면 몇 번째 줄인지 알리고 멈춘다. 구간 없이 적재한 DB는 같은 파일을 다시 적재하면 채워진다. 받은 파일의 구간은 과거 예측 오차의 10~90% 범위로 14개국에 같은 비율을 쓴 방식이며, 나라별 방식으로 바꿀지는 ML 담당과 확인 중이다.
- 같은 모델·기준월을 다시 넣으면 바꿔 넣는다. `created_at`은 예측을 만든 시각이고 UTC로 저장한다.
- 조회는 `backend/app/domains/market/`(TL-07)이 한다.

## 알려진 한계

- 추가 제조사(`manufacturers_추가확인.csv`) 63곳은 CGMP 명단에서 찾은 60곳과 소량 생산 검색으로 찾은 3곳이다. 2026-12-23에 AI가 공식 홈페이지에서 위탁 생산과 스킨케어 생산을 확인해 정리했고, 데이터 담당이 추가를 승인했다. 한 곳씩 사람이 검수하지는 않았다. 60곳은 공개 MOQ가 없어 빈칸이고, 소량 생산 안내만 있는 곳은 `moq_condition`에 '소량 안내 있음'으로 적고(9곳) 근거 페이지 주소를 원본의 `메모`에 남겼다. 새 업체는 이 파일 맨 뒤에 붙인다. 기존 업체와 사업자번호가 겹치거나, 법인 표기·공백·기호·대소문자 차이를 뺀 이름이 겹치면 09가 멈춘다.
- 확인했지만 넣지 않은 업체: CGMP 업체 170곳 중 110곳(홈페이지를 찾지 못하는 등 미확인 53, 제외 권장 23, 스킨케어 제품이나 위탁 생산 근거가 부족한 확인 필요 17, 스킨케어 외 위주 17)과 소량 생산 검색 업체 11곳 중 8곳(중개·협업 6, 확인 필요 2). 업체별 이유는 실제 업체명이 있어 저장소 밖 확인표에 있다.
- `formulations`에 '에센스'나 '앰플'이 있으면 '세럼'도 더한다(18곳). 제조사 추천(TL-09)이 '세럼'이라는 낱말로 찾고, 10의 제품 분류도 에센스·앰플을 세럼으로 보기 때문이다. 홈페이지에 '세럼'이라고 적혀 있다는 뜻은 아니다.
- 제조사 확인 결과(`manufacturers_확인결과.csv`)는 2026-12-23에 AI가 공식 홈페이지에서 찾아 정리하고 데이터 담당이 승인한 값이다. 실제 업체명이 있어 저장소에 넣지 않는다. 식약처 명단은 2026-12-17에 받은 파일이라 그 뒤의 변경은 반영되지 않았다. 후보를 늘리거나 다시 확인하면 이 파일을 고친다(업체 목록이 원본과 다르면 09가 멈춤). 뺀 업체와 이유는 `_기록/manufacturers_제조사아님·확인필요.csv`에 있다.
- `_기록/전처리_기록.csv`의 처리 일시는 실행한 날짜다(manifest 대조 대상 아님).
- 팀 코딩 규칙의 Ruff(줄 길이 100)는 아직 적용하지 않았다. 저장소에 `data/` 영역 Ruff 설정이 없고, 적용하면 줄 바꿈만 수백 곳이 바뀌어 리뷰가 어려워 별도 작업으로 둔다.
- 스크립트 이름이 숫자로 시작해 모듈로 import하지 않고 스크립트로 실행한다. 그래서 테스트할 순수 함수는 `_matching.py`로 옮겨 두었고, 스크립트 전체 흐름은 위 '실행' + `verify_outputs.py`로 확인한다.
- `data/` 영역의 `pyproject.toml`(pytest·Ruff 설정)은 공용 실행·의존성 설정이라 PM과 조율 후 추가한다.

## 한 번에 실행 (PostgreSQL + Neo4j + 논문 검색)

기준은 팀 ERD(2026-12-28)다. 웹이 읽는 표는 PostgreSQL에, 에이전트가 찾는 관계와 논문 조각은 Neo4j에 넣는다. ERD의 `논문 RAG(rag_chunks)`는 Neo4j의 `Chunk` 노드다.

| ERD의 칸·관계 | Neo4j에서 |
|---|---|
| `paper_id` | `(Chunk)-[:PART_OF]->(Paper)` 관계와 속성 |
| 언급한 성분(관계 그림) | `(Chunk)-[:MENTIONS]->(Ingredient)` 관계 |
| 규제 문서용 칸 | 없음. 논문만 넣고, 규제는 규제표와 규칙 코드가 판정한다 |
| 나머지 칸 | 같은 이름의 속성 |

```powershell
$env:NEO4J_URI = "bolt://127.0.0.1:7687"; $env:NEO4J_USER = "neo4j"; $env:NEO4J_PASSWORD = "<비밀번호>"
uvx --with "neo4j>=5.26,<6" --with numpy --with "onnxruntime>=1.20,<2" --with "tokenizers>=0.21,<0.23" python -X utf8 run_pipeline.py --data-dir "<데이터 폴더>" --model-dir "<모델 폴더>" --psql "docker exec -i fitch-pg-test psql -U postgres -d fitch"
```

- 순서: 결과 검사 → 조각 → 원문 대조 → 벡터 → PostgreSQL → 피치 레이더 목업 → Neo4j 그래프 → Neo4j 조각. `--dry-run`은 명령만 보여 주고, `--from`·`--to`로 일부만 실행한다.
- 시작하기 전에 두 DB에 접속되는지, PostgreSQL이 지금 설계와 같은 구조인지 먼저 본다. 전에 만든 DB면 다른 칸을 알려 주고 멈춘다. DB는 바꾸지 않는다.
- **처음 만들거나 구조가 바뀌었을 때:** 새 DB를 만들고 `--schema "<출력 폴더>/fitch_schema.sql"`을 붙인다. 이 SQL은 `../db_design/build_db_design.py <출력 폴더>`가 만든다. 표가 하나라도 있는 DB에는 쓰지 않는다. 서비스 표(`fitch_schema_service.sql`)는 Django 회원 표가 생긴 뒤에 따로 만든다.
- **내용만 바뀌었을 때:** 같은 명령을 `--schema` 없이 다시 실행한다. 글이 그대로인 조각은 벡터를 다시 계산하지 않고, 바뀐 논문의 조각만 바꾼다.
- DB의 소수 자릿수를 넘어 반올림될 값이 있으면 PostgreSQL 적재 전에 멈춘다.
- 파일을 만드는 단계가 모두 끝난 뒤에 DB를 바꾼다. 앞 단계에서 멈추면 DB에는 이전 자료가 남는다. PostgreSQL까지 넣고 Neo4j에서 멈추면 두 DB의 시점이 다르므로 고친 뒤 `--from graph`로 이어 간다.
- `<모델 폴더>`에는 `intfloat/multilingual-e5-small`(MIT)의 ONNX 파일 `model.onnx`와 `tokenizer.json`을 둔다. 모델을 바꾸면 `backend/app/ai/retrieval/settings.py`를 고치고 모든 벡터를 다시 만든다.
- 백엔드는 `backend.app.ai.retrieval.paper_search.PaperSearch`로 검색한다. 질문은 영어로 넘긴다. 번역이 없을 때의 임시 검색어는 `query_terms.keyword_query`다.
- 검색 결과의 `has_evidence`가 거짓이면 답을 만들지 않고 "근거를 찾지 못했어요"라고 한다. 질문에 나온 성분을 모두 다룬 논문이 있거나, 가장 가까운 조각의 코사인 유사도가 0.88 이상이면 참이다. 0.88은 논문 140편으로 정했고, 전체 논문에서는 답이 있는 질문 75개를 모두 통과시키고 답이 없는 질문 18개 중 13개를 걸렀다(2026-12-25). 못 거른 5개는 "로열젤리와 벤조일퍼옥사이드의 시너지"처럼 성분은 나오지만 물어본 내용은 없는 질문이다. 답을 쓰기 전에 원문이 질문에 맞는지 한 번 더 확인해야 한다. 모델을 바꾸면 다시 잰다. "임신부"·"두피" 같은 조건이 맞는지는 보지 못한다.
- 문장의 절반 이상이 선크림 이야기인 조각은 지우지 않고 맨 뒤로 보낸다.
- 물어본 성분의 근거가 있는 논문의 조각을 20% 올린다. 조각 글에 나온 이름으로 올리면 점수가 떨어져 논문 단위로 바꿨다.

2026-12-25 비교(논문 140편, 검수한 질문 64개. 고친 질문 11개는 벡터가 없어 뺌):

| 방법 | 5위 안 | 10위 안 | MRR |
|---|---:|---:|---:|
| 키워드 | 73.4% | 81.2% | 0.475 |
| 의미 | 71.9% | 79.7% | 0.468 |
| 혼합 | 71.9% | 84.4% | 0.503 |
| 혼합 + 성분 20%(지금 방식) | 71.9% | 85.9% | 0.501 |

질문이 적어 방법 사이의 차이는 1~2문항이다. 어느 방법이 낫다고 말할 수 없다.

2026-12-25 전체 논문(논문 2,235편, 조각 87,747개, 같은 검수 질문 75개):

| 방법 | 5위 안 | 10위 안 | MRR |
|---|---:|---:|---:|
| 키워드 | 65.3% | 69.3% | 0.437 |
| 의미 | 57.3% | 68.0% | 0.422 |
| 혼합 | 64.0% | 74.7% | 0.459 |
| 혼합 + 성분 20%(지금 방식) | 66.7% | 76.0% | 0.465 |

논문이 많아져 정답 문장 하나를 찾기가 더 어려워졌다. 정답으로 정한 조각만 맞은 것으로 세므로, 다른 논문의 알맞은 조각이 나와도 틀린 것으로 나온다. 방식을 고를 때 쓴 질문으로 잰 값이라 독립된 평가 점수가 아니다.

2026-12-25 시험(PostgreSQL 17, Neo4j 5 Community, 빈 DB): PostgreSQL 표 17개, Neo4j 노드 131,530개(그중 조각 87,747개)를 넣었다. 조각 나누기와 대조 2분, 그래프 39초, 조각 넣기 4분이 걸렸다. 새 글 8,075개의 벡터를 만드는 데 약 10분이 걸렸으므로 처음부터 모두 만들면 2시간쯤 걸린다. 논문 19편은 본문과 초록이 모두 없어 조각이 없다.

## 패키지 품질 보완 (#92)

이미 전처리된 CSV와 별도 수집 자료를 대조하려면 [품질 보완 명령](../preprocessing_quality/README.md)을 사용한다. 기존 01~28 실행 순서·효능 등급·적재 코드는 변경하지 않으며, 입력·결과는 저장소 밖에 둔다.
