# 성분 후보·문헌 근거·원료 선반 조회 API (TL-02·TL-03·S07)

TL-02·TL-03은 성분 랩실 상담 Agent가, 원료 선반은 화면이 부르는 API입니다. TL-02·TL-03의 연결 형식은 [팀 API 어댑터](../../../../docs/api/first-integration.md)의 `FITCH_TL02_URL`, `FITCH_TL03_URL`과 같습니다.

| API | 주소 | 하는 일 |
|---|---|---|
| TL-02 | `POST /api/ingredients/candidates` | 질문에서 성분 후보 찾기 |
| TL-03 | `POST /api/ingredients/evidence` | 성분의 기본 정보와 논문 근거 문장을 출처와 함께 돌려주기 |
| 원료 선반 검색 | `GET /api/ingredients/shelf` | 이름 일부와 효능으로 성분 찾기 |
| 원료 선반 상세 | `GET /api/ingredients/shelf/{성분 ID}` | 성분의 규제 원문 값과 논문 보기 |

## 실행

참조 데이터가 적재된 PostgreSQL 주소를 `FITCH_DATABASE_URL`에 지정하고 저장소 루트에서 실행합니다. 서버를 켤 때 DB를 한 번 읽어 성분 사전과 근거 목록을 만들고, 요청마다 DB를 부르지 않습니다. DB를 다시 적재하면 서버도 다시 켜야 합니다. DB에 연결할 수 없거나 표가 비어 있으면 서버가 켜지지 않습니다.

DB는 데이터 담당자(강민지)에게 받은 DB 파일을 복원해서 준비합니다. 방법은 `data/pipelines/preprocessing/README.md` 맨 위 '받은 DB 파일 복원'에 있습니다. 비밀번호가 든 주소는 커밋하지 않습니다.

```powershell
$env:FITCH_DATABASE_URL = 'postgresql://<사용자>:<비밀번호>@127.0.0.1:<포트>/fitch'
uv run --group backend uvicorn backend.app.domains.ingredients.api:create_app --factory --host 127.0.0.1 --port 8001
```

### 논문 검색 켜기

TL-03이 키워드 + 의미 검색 순위로 논문 문장을 고르게 하려면, 논문 조각을 넣은 Neo4j와 임베딩 모델 폴더(`model.onnx`, `tokenizer.json`)를 지정하고 켭니다. 준비 방법은 `data/pipelines/preprocessing/README.md`의 '한 번에 실행'에 있습니다.

```powershell
$env:NEO4J_URI = 'bolt://127.0.0.1:7687'; $env:NEO4J_USER = 'neo4j'; $env:NEO4J_PASSWORD = '<비밀번호>'
$env:FITCH_EMBED_MODEL_DIR = '<모델 폴더>'
uv run --group backend uvicorn backend.app.domains.ingredients.api:create_app --factory --host 127.0.0.1 --port 8001
```

- `FITCH_EMBED_MODEL_DIR`을 비우면 서버 로그에 경고를 남기고 검색 순위 없이 켜집니다. 넣었는데 Neo4j 값이 빠졌거나 연결할 수 없으면 켜지지 않습니다.
- 근거로 쓰는 논문의 조각이 하나라도 Neo4j에 없으면 켜지지 않습니다. 적재가 덜 된 채 '논문 근거 없음'으로 답하지 않게 하려는 검사입니다. `load_neo4j_chunks.py`를 다시 실행합니다.
- Neo4j 시간 제한은 접속 5초, 조회 30초입니다(`backend/app/ai/retrieval/settings.py`). 넘으면 오류를 냅니다. 서버를 끄면 연결도 닫습니다.
- 켜진 뒤 Neo4j가 멈추면 다른 방식으로 바꿔 답하지 않고 오류를 냅니다.
- Docker로 켤 때는 `.env`의 `FITCH_DATABASE_URL`, `NEO4J_URI`, `EMBED_MODEL_HOST_DIR`을 채웁니다(`.env.example`). `EMBED_MODEL_HOST_DIR`을 비우면 논문 검색을 켜지 않습니다. 모델 폴더는 Git에 올리지 않습니다.

### 랩실 서버 연결

랩실 서버는 다른 터미널에서 두 주소를 **함께** 넣고 실행합니다. TL-02만 넣으면 실제 성분 ID에 대한 근거가 샘플 TL-03에 없어 답변이 보류됩니다.

```powershell
$env:FITCH_TL02_URL = 'http://127.0.0.1:8001/api/ingredients/candidates'
$env:FITCH_TL03_URL = 'http://127.0.0.1:8001/api/ingredients/evidence'
uv run --group backend uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port 8000
```

## 읽는 자료

| 표 | 쓰는 열 | 쓰는 곳 |
|---|---|---|
| `ingredients` | `ingredient_id`, `name_ko`, `inci_name`, `effect_codes`, `effect_basis`, `is_core`, `kr_functional`, `source_id` | 후보 값, 효능별 연구 근거 등급, 성분 기본 정보·기능성 고시 함량 근거 |
| `ingredient_aliases` | `alias`, `ingredient_id` | 질문의 성분 이름 찾기 |
| `product_type_ingredients` | `product_type`, `ingredient_id`, `share_pct` | 효능으로 찾을 때 순서 |
| `regulations`, `papers`, `sources`, `countries` | `shelf_source.py`의 SELECT에 있는 열 | 원료 선반의 규제·논문·출처·나라 이름 |
| `evidence` + `papers` | `ingredient_id`, `effect_code`, `paper_id`, `sentence`, `relation`, `review_status`, `evidence_rank`, `year` | 논문 근거 문장(2023~2026, CC BY·CC0) |

- 출처 ID: 성분 기본 정보는 `sources` 표의 출처 번호(현재 모두 3번, 식약처 공공데이터), 기능성 고시 함량은 8번(식약처 기능성화장품 고시), 논문 문장은 논문 ID(`PMC…`)입니다.
- 논문 근거 문장은 자동으로 뽑은 것이며 사람 검수 전입니다(`review_status = '자동 추출'`). 사람이 `오탐 제외`로 바꾼 문장은 쓰지 않습니다.
- 효능 문장의 `relation`에 표시(`이름 확인 필요`·`본문 아님`·`논문 제목`)가 있으면 근거로 쓰지 않습니다. 표시가 새로 생겨도 비어 있지 않으면 뺍니다. 필러·주사 논문인지는 표시된 문장까지 보고 정합니다.
- `evidence_rank`(쓰는 순서)가 1(사람)·2(동물·세포)인 직접 결과만 근거로 씁니다. 섞은 제품(3), 인용·종설(4), 쓰지 않음(9)은 내보내지 않습니다. 효능마다 따로 보므로 한 문장에서 1·2인 효능만 남습니다. sLLM 학습 근거와 같은 기준입니다.
- `evidence_rank` 칸이 없는 예전 DB에서는 서버가 켜지지 않습니다. 새 설계로 표를 다시 만들고 적재해주세요.

## TL-02: 후보를 찾는 순서

랩실 샘플 경로(`lookup_sample_candidates`)와 같은 순서입니다.

1. **질문에 나온 성분 이름**: 한글명·INCI·별칭을 띄어쓰기·대소문자 차이 없이 비교하고, 위치마다 가장 긴 이름을 잡습니다(질문 순서, 중복 없음).
   - 한 글자 이름(금·꿀 등)은 '금지'처럼 일반 단어에 섞여 쓰지 않습니다.
   - 제품 유형 이름(크림 등)은 같은 이름의 원료가 있어도 성분으로 보지 않습니다.
   - 식약처 자료에 없는 통칭(시카·어성초·비타민B3·니아신아마이드·nicotinamide·살리실산 등 18개)은 `catalog.COMMON_NAMES`의 팀 사전으로 찾습니다.
   - 줄여 부르는 이름(세라마이드·펩타이드·레티노이드·AHA·BHA·PHA·알로에·호호바·아르간·로즈힙)은 `short_names.csv`의 대표 성분을 모두 돌려줍니다. 전체 목록이 아니라 자료에 효능 근거(논문 등급·공식 자료)나 논문 문장이 있는 성분만 골랐습니다. 호호바·아르간·로즈힙 오일은 근거가 없지만 이름이 가리키는 성분이 분명해 두었습니다. 세라마이드에이피처럼 뺀 성분은 정확한 이름으로 찾습니다. 이름을 더할 때는 이 파일만 고치고 서버를 다시 켭니다.
   - '헥사펩타이드'처럼 다른 이름의 뒷부분이면 줄인 이름으로 보지 않습니다. BHA는 상담에서 뜻하는 살리실릭애씨드를 돌려줍니다. INCI가 'BHA'인 산화방지제는 '비에이치에이'로 찾습니다.
2. **후속 질문**: "첫 번째/두 번째 성분", "그 성분·이 성분·방금", 직전 성분이 있을 때의 "○○ 목적이에요"는 `recent_ingredients`에서 고릅니다.
3. **목표 효능**: 보습·진정·미백·주름·각질·장벽·항산화·피지(자료의 효능 코드)로 찾고, 프로젝트 제품 유형에서 많이 쓰는 성분부터 최대 5개를 돌려줍니다.
4. "근거·출처·규제·함량…"으로 시작하는 질문은 직전 성분을 돌려줍니다. 그 밖에는 빈 목록입니다.

## TL-02: 효능별 연구 근거 등급 (`effect_evidence`)

후보마다 `effect_evidence` 배열을 함께 돌려줍니다. 추천에 쓰는 효능(`tags`)마다 하나씩, `tags`와 같은 순서입니다. 랩실 결과(`result.ingredients`)와 대화 이력에도 그대로 남습니다. 형식은 `backend/app/ai/agents/lab.py`의 `EffectEvidence` 한 곳에서 정의합니다.

**등급은 연구 근거의 양과 종류이며, 효과의 크기나 효과 보장이 아닙니다.** 모두 자동으로 계산했고 사람 검수 전입니다.

```json
{
  "effect": "보습", "grade": "B",
  "paper_count": 4, "human_paper_count": 1, "nonhuman_paper_count": 2, "other_paper_count": 1,
  "no_effect_paper_count": 0, "official_sources": ["CosIng"],
  "review_status": "unreviewed", "has_human_study": true
}
```

| 필드 | 뜻 |
|---|---|
| `effect` | 효능 코드 |
| `grade` | `A`~`D`. `null`은 등급 없음이며 D보다 낮다는 뜻이 아님 |
| `paper_count` | 근거로 쓸 수 있는 논문 수 = 아래 세 가지의 합. 효과 없음 논문은 들어 있지 않음 |
| `human_paper_count` | 그 성분의 효과를 사람에게서 직접 본 논문 수. 바르지 않은 시험과 효과 없음 논문은 뺌 |
| `nonhuman_paper_count` | 그 성분의 효과를 동물·세포·시험관·화학 실험으로만 직접 본 논문 수 |
| `other_paper_count` | 그 밖의 논문 수: 여러 성분을 섞은 제품, 시술과 함께 쓴 결과, 인용·종설 |
| `no_effect_paper_count` | 효과가 없거나 나빠졌다는 논문 수. 섞은 제품·시술 병행 연구도 들어 있어 그 성분만의 효과가 없다는 뜻은 아님 |
| `official_sources` | 공식 자료 이름(`CosIng`, `식약처 고시`). 없으면 빈 배열 |
| `review_status` | `unreviewed` 사람 검수 전, `unknown` 모름. 지금 자료에 검수 완료는 없음 |
| `has_human_study` | `human_paper_count`가 1 이상일 때만 `true`. 등급으로 추정하지 않음 |

- 등급 기준은 `data/pipelines/preprocessing/13_paper_effects.py` 맨 위 설명에 있습니다. B에는 인체 연구가 있는 효능과 동물·세포 연구만 있는 효능이 함께 있으므로, 인체 연구는 `has_human_study`로 확인합니다.
- `has_human_study`가 `false`여도 사람 연구가 전혀 없다는 뜻은 아닙니다. 섞은 제품을 사람에게 바른 연구는 그 성분만의 효과로 볼 수 없어 `other_paper_count`에, 효과가 없었던 사람 연구는 `no_effect_paper_count`에 들어갑니다.
- 논문 수의 `null`은 0편이 아니라 자료에 값이 없다는 뜻입니다. `grade`가 `null`일 때 `official_sources`가 있으면 공식 자료 근거가 있는 효능이고, `official_sources`와 `paper_count`가 둘 다 비어 있으면 근거 정보가 없는 효능입니다.
- `effect_basis`의 `_참고` 효능(추천에 쓰지 않음)과 `표시` 문구(`근거가 적음` 등)는 넘기지 않습니다. 근거 수준은 `grade`와 논문 수로 전달합니다.
- 등급은 추천 순서와 후보 선택에 쓰지 않습니다. 샘플 성분과 이 필드가 생기기 전의 대화 기록은 빈 배열입니다.

## TL-03: 근거를 고르는 방법

성분마다 아래 순서로 돌려줍니다. 자료에 없는 성분 ID는 건너뜁니다.

1. 기본 정보(`ingredient:<성분 ID>`): 이름(효능 분류), 출처 3번. 랩실 샘플 근거(`catalog_facts`)와 같은 형식. 효능 분류가 없으면 이름만
2. 기능성 고시 함량(`functional:<성분 ID>`): 식약처 기능성화장품 고시 성분(40개)만. 예: "나이아신아마이드 식약처 기능성화장품 고시 함량: 미백 2~5%", 출처 8번. 사실 전달만 하며, 허용 여부 판정은 TL-04가 합니다.
3. 논문 문장(`paper:<성분 ID>:<논문 ID>:<문장 번호>`) 최대 2개: 질문의 목표 효능에 맞는 문장 → 바르는 화장품 연구 → 논문 검색 순위 → 최근 연도 순서. 쓸 수 있는 문장이 없으면 논문 문장 없이 1·2번만 돌려줍니다.
   - 논문 검색은 성분마다 따로 하고, 검색에 걸린 조각(최대 100개) 안에 있는 근거 문장의 순위만 씁니다. 조각 전체는 내보내지 않습니다. 검색에 걸리지 않은 문장은 걸린 문장 뒤에 둡니다.
   - 검색이 근거가 없다고 판단한 성분은 논문 문장을 넣지 않습니다. 논문 검색을 켜지 않으면 검색 순위만 빠집니다.
   - 질문 번역이 없어, 질문을 성분의 INCI 이름과 효능 영어 낱말(`query_terms.csv`)로 바꿔 찾습니다.
   - 문장 앞에 성분 이름을 붙입니다. 예: `판테놀(PANTHENOL) 관련 논문: Panthenol hydrates. (2023)`. EAA 같은 약어만 있는 문장도 어느 성분의 근거인지 알 수 있습니다. INCI가 없으면 한글 이름만 쓰고, 이름 속 대괄호는 소괄호로 바꿉니다(답변의 `[근거 ID]`와 헷갈리지 않게). 거르기·중복 확인·순서는 이름을 붙이기 전 문장으로 정합니다.
   - 문장 번호는 문장 내용으로 만든 12자리입니다. 논문에 근거가 늘거나 순서가 바뀌어도 저장한 답변이 같은 문장을 가리킵니다. 문장을 고치면 번호도 바뀝니다.
   - 바르는 화장품과 상황이 다른 연구는 뒤로 미룹니다(제외하지는 않음). 필러·주사 논문은 논문 전체 문장, 먹는 보충제·식품·동물실험은 그 말이 나온 문장만입니다(쓰는 1,564문장 중 86문장).
   - 그 성분의 근거가 아닌 문장은 뺍니다(`evidence_filters.py`). 키워드 줄·표처럼 본문이 아닌 것과, 이름만 비슷한 다른 물질입니다. 예: PLGA(글라이콜릭애씨드), Poly-L-Lactic Acid(락틱애씨드), 락토바이오닉애씨드(글루코노락톤), 코카미도프로필베타인(베타인), 아데노신 수용체(아데노신), 아세틸헥사펩타이드-8(팔미토일트라이펩타이드-1). 이름 검사는 오탐을 확인한 성분만 합니다.
   - 선크림·SPF 제품·자외선 차단 필터를 다룬 문장은 뒤로 미룹니다(선크림은 서비스 범위 밖이지만 지우지는 않음). 세럼·크림 성분이 자외선 손상을 줄이는 기능은 미루지 않고, 질문에 "자외선"이 있으면 앞에 둡니다. 자료의 '자외선' 분류는 대부분 선크림 문장이라 글에서 찾습니다.
   - 제조 방법만 설명하는 문장은 뒤로 미루고, 따옴표·콜론·하이픈 모양만 다른 같은 문장은 하나만 씁니다. 소수점·부등호·수 앞의 부호가 다르면 다른 문장으로 봅니다.
   - 문장 속 글자 모양 태그(`<i>` 등)와 줄바꿈은 빼고 한 줄 글자로만 넘깁니다(외부 텍스트).

## 원료 선반(S07) 검색과 상세

화면설계서 S07의 원료 선반에 쓰는 API입니다. 계산은 `shelf.py`, 자료 읽기는 `shelf_source.py`에 있습니다.

```text
GET /api/ingredients/shelf?query=판테&effects=보습&effects=진정&page=1&page_size=20
GET /api/ingredients/shelf/ING01623?market_country=FR
```

| 값 | 설명 |
|---|---|
| `query` | 찾을 글자(100자까지). 비우면 전체 |
| `effects` | 효능 필터. 여러 번 쓸 수 있음 |
| `page`, `page_size` | 1부터, 한 쪽 기본 20개·최대 50개 |
| `market_country` | 상세에서 꼭 필요함. 2글자(FR)와 3글자(FRA) 모두 가능 |

없는 성분은 404, 모르는 효능·서비스 대상이 아닌 나라·범위를 벗어난 쪽 번호는 422입니다. 공통 앱에서 쓰는 방법은 [백엔드 README](../../../README.md)의 "참조 자료 API"에 있습니다. 따로 켜면 부르는 쪽을 확인하지 않으므로 외부에 열지 않습니다.

- `build_shelf(catalog, evidence, rows)`: 서버를 켤 때 한 번 만듭니다. 앞의 두 값은 TL-02·TL-03이 쓰는 것을 그대로 받고, `rows`는 `read_shelf_rows(conn)`으로 읽습니다.
- `search_shelf(shelf, query, effects, page, page_size)`: 한글명·영문명·별칭의 일부와 효능 이름으로 찾습니다. 효능 필터는 자료의 9개를 모두 받고, 여러 개면 하나라도 맞는 성분입니다. 이름이 똑같은 것 → 앞부분 → 중간 → 효능 순서입니다. 한 쪽은 최대 50개입니다.
- `get_detail(shelf, ingredient_id, market_country)`: 기본 정보, 판매 국가 규제, 다른 나라 규제, 서로 다른 논문 최대 2건입니다. 없는 성분은 `None`, 서비스 대상이 아닌 나라는 `ValueError`입니다.

규제는 원본 표의 값만 전달하며 허용·금지 판정은 TL-04가 합니다.

- `data_status`의 `확인 필요`는 연결된 규제 자료가 없다는 뜻이고 허용이라는 뜻이 아닙니다. `자료 있음`도 허용이라는 뜻이 아닙니다.
- 한도가 `null`이면 한도가 없다는 뜻이 아니라 원문 확인이 필요하다는 뜻입니다. 숫자는 `limit_scope`(적용 제품)·`conc_basis`(기준 물질)·`limit_note`와 함께 보여 줍니다.
- `source.display_scope`가 `가능`이 아니면 이용 조건에 맞는 범위만 화면에 보여 줍니다.

## 한계

- 효능 코드는 성분 22,496개 중 238개에만 있습니다(2026-12-28 전처리 파일 기준). 효능 검색은 그 범위 안에서 결과가 나옵니다.
- 효능 근거 문장은 성분 548개, 6,377문장이고, 사람·동물·세포에서 직접 확인한 결과(`evidence_rank` 1·2)만 남기고 다른 물질·키워드 줄·중복을 빼면 성분 448개, 1,564문장입니다(2026-12-28 전처리 파일 기준). 불가리스쑥추출물은 23문장이 모두 빠져 논문 근거가 없습니다. 질문과 관련이 약한 문장도 나올 수 있습니다.
- 검색은 성분만 맞아도 근거가 있다고 봅니다. "병풀추출물이 탈모에 효과 있어?"처럼 성분은 있지만 물어본 내용이 없는 질문에도 다른 효능의 문장이 나옵니다. 답을 쓰는 쪽에서 문장이 질문에 맞는지 확인해야 합니다.
- 판테놀은 섞은 제품 연구와 인용 문장뿐이라(`evidence_rank` 3·4) 논문 문장이 나오지 않습니다.
- 요청의 함량(`concentrations`)과 논문의 농도 언급 문장(`ingredient_concentration_evidence.csv`, 2,198문장)은 아직 쓰지 않습니다. 농도 언급 문장에는 "확산 32% 증가"처럼 배합 농도가 아닌 수치가 섞여 있어 걸러 낸 뒤 씁니다.
- 줄인 이름은 정해 둔 것만 찾습니다. 라벤더·캐모마일·유산균처럼 종류나 부위가 여러 가지인 이름은 아직 찾지 못합니다.

## 검증

```powershell
uv run --group backend-test pytest backend/tests
uv run ruff check backend
uv run ruff format --check backend
```

실데이터 확인(`test_real_data_*`)은 `FITCH_DATABASE_URL`이 있을 때만 돕니다. 나머지는 DB 없이 합성 자료로 돕니다. 논문 검색 연결(`test_ingredient_search.py`)은 가짜 검색 결과로 봅니다.

### 논문 검색을 넣기 전과 비교 (2026-12-27, 로컬 DB)

답이 있는 검수 질문 75개 중 정답 논문의 문장이 TL-03 자료에 있는 42개로 쟀습니다. 돌려준 논문 문장(성분마다 최대 2개)에 정답 논문이 있으면 맞은 것으로 셌습니다.

| 방법 | 맞은 질문 |
|---|---:|
| 검색 순위 없이 | 25 / 42 |
| 논문 검색(지금 방식) | 35 / 42 |
| 질문을 영어로 번역했다고 가정 | 39 / 42 |

- 12개가 좋아지고 2개가 나빠졌습니다. 검색 방식을 정할 때 쓴 질문이라 독립된 평가 점수가 아닙니다. 논문만 맞는지 보았고 문장이 정답인지는 보지 않았습니다.
- 읽는 조각이 10개일 때도 맞은 질문은 35개였습니다. 다만 "나이아신아마이드 여드름에 도움 돼?"에 미백 문장만 나와 100개로 늘렸습니다.
- 검색 시간은 성분당 보통 0.25초, 가장 길 때 0.78초였습니다. 답이 없는 질문 18개는 성분 번호가 없어 재지 못했습니다.
