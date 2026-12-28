# FIT:CH 성분 랩실 샘플 API

저장소 루트에서 FastAPI 서버를 실행합니다. `uv`가 루트의 잠금 파일을 사용해 백엔드 의존성을 설치합니다.

```powershell
uv run --group backend uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port 8000
```

서버의 API 문서는 [Swagger UI](http://127.0.0.1:8000/docs)에서 열 수 있습니다. SQLite는 기본적으로 `data/processed/fitch_lab.sqlite3`에 저장됩니다. 별도 DB를 쓰려면 서버를 켜기 전에 `FITCH_LAB_DB`에 파일 경로를 지정합니다.

기본 추론 모드는 내장 목업입니다. 별도 서버에 연결하려면 실행할 때 `SLLM_GENERATE_URL`에 전체 `POST /generate` 주소를 설정합니다. `SLLM_TIMEOUT_SECONDS`의 기본값은 15초입니다. 서버가 인증을 요구하면 `SLLM_SERVER_API_KEY`에 서버와 같은 키를 넣습니다(`Authorization: Bearer`로 보냅니다). 키는 저장소에 적지 않습니다.

```powershell
$env:SLLM_GENERATE_URL = 'http://127.0.0.1:8080/generate'
uv run --group backend uvicorn backend.app.main:create_app --factory --host 127.0.0.1 --port 8000
```

목업으로 실행할 때는 `SLLM_GENERATE_URL`을 설정하지 않습니다.

팀 API도 `FITCH_TL02_URL`, `FITCH_TL03_URL`, `FITCH_TL16_URL`, `FITCH_TL04_URL`,
`FITCH_TL13_URL`, `FITCH_NOTE_SAVE_URL`, `FITCH_NOTE_READ_URL`에 전체 주소를 개별 설정할 수 있습니다.
설정하지 않은 도구는 기존 샘플 경로를 사용합니다. 노트 저장 주소가 없으면 SQLite에서 저장·조회합니다.
요청과 응답의 연결 형식은 [#024 팀 API 어댑터](../docs/api/first-integration.md)를 참고하세요.

이 서버는 로컬 단일 사용자 시연용입니다. `DEMO-01` 같은 예시 출처로 대화 흐름을 확인하며 규제·함량 문의에는 `needs_verification`을 반환합니다. 실데이터 조회, 인증, 프로젝트 소유권은 팀 API와 연동할 때 적용합니다.

## 참조 자료 API

공통 앱(`backend.app.main`)에 아래 API가 붙어 있습니다. 각 API의 입력과 응답은 링크한 문서에 있습니다.

| 주소 | 도구 | 필요한 설정 |
| --- | --- | --- |
| `/api/ingredients/candidates`, `/evidence`, `/shelf` | [TL-02·TL-03, 원료 선반](app/domains/ingredients/README.md) | `FITCH_DATABASE_URL` |
| `/api/market/...` | [TL-06·TL-07](app/domains/market/README.md) | `FITCH_DATABASE_URL` |
| `/api/manufacturers/...` | [TL-09](app/domains/manufacturers/README.md) | `FITCH_DATABASE_URL` |
| `/api/ingredients/relations` | [TL-16](app/ai/ontology/README.md) | `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD` |
| `/api/radar/...` | [TL-10 피치 레이더 시연용 목업](app/domains/radar/README.md) | 없음 |

- 설정을 비우면 그 API만 `503`으로 답하고 서버는 켜집니다. 설정했는데 연결할 수 없거나 자료가 비어 있으면 서버가 켜지지 않습니다.
- `FITCH_EMBED_MODEL_DIR`까지 지정하면 TL-03이 논문 검색 순위를 씁니다.
- Django는 `X-Internal-Key`에 `INTERNAL_API_KEY`를 넣어 부릅니다. 없거나 틀리면 `401`입니다. 같은 컴퓨터(`127.0.0.1`)에서 부를 때는 키가 없어도 됩니다.
- 랩실 도구를 실제 자료에 연결하려면 `FITCH_TL02_URL`, `FITCH_TL03_URL`, `FITCH_TL16_URL`에 이 서버의 `127.0.0.1` 주소를 넣습니다. TL-02와 TL-03은 함께 넣어야 합니다.
- 자료는 서버를 켤 때 한 번 읽습니다. DB를 다시 적재하면 서버도 다시 켭니다.
- 피치 레이더는 실제 판매 자료가 아닌 시연용 목업입니다. 저장소의 파일을 읽어 DB 없이도 답하며, 파일이 없거나 형식이 다르면 서버가 켜지지 않습니다.

## 흐름 확인

서버를 실행한 뒤 다른 PowerShell 7 터미널에서 실행합니다.

```powershell
$base = 'http://127.0.0.1:8000'
$json = 'application/json; charset=utf-8'
$project = Invoke-RestMethod "$base/projects" -Method Post -ContentType $json -Body (@{
    product_name = '시연용 보습 세럼'
    conditions = @{ market_country = 'KR'; product_type = '세럼' }
} | ConvertTo-Json)
$project | Select-Object project_id, condition_version

$turns = "$base/projects/$($project.project_id)/lab/turns"
$first = Invoke-RestMethod $turns -Method Post -ContentType $json -Body (@{
    request_id = 'first'
    condition_version = $project.condition_version
    message = '보습 성분을 추천해줘'
} | ConvertTo-Json)
$first.result.answer

$next = Invoke-RestMethod $turns -Method Post -ContentType $json -Body (@{
    request_id = 'next'
    condition_version = $project.condition_version
    message = '첫 번째 성분의 근거는?'
} | ConvertTo-Json)
$next.result.answer
$next.parent_execution_id -eq $first.execution_id
(Invoke-RestMethod $turns).turns | Select-Object condition_version, message, execution_id
```

프로젝트에 조건 버전 `1`이 발급됩니다. 첫 응답은 판테놀과 글리세린을, 후속 응답은 판테놀의 예시 출처 `DEMO-01`을 반환합니다. 실행 ID 비교 결과는 `True`이고 이력에는 두 턴이 남습니다.

| API | 동작 |
| --- | --- |
| `POST /projects` | 프로젝트와 조건 버전 `1` 생성 |
| `GET /projects/{project_id}` | 현재 조건 버전과 프로젝트 조회 |
| `PUT /projects/{project_id}/conditions` | 현재 `condition_version`과 전체 `conditions`를 받아 조건 변경 시 새 버전 발급 |
| `GET /projects/{project_id}/lab/experiments` | 현재 프로젝트·조건 버전에서 선택할 수 있는 실험 스냅샷 조회 |
| `POST /projects/{project_id}/lab/turns` | 같은 프로젝트·조건 버전의 앞선 문맥을 불러와 새 질문과 응답 저장 |
| `GET /projects/{project_id}/lab/turns` | 과거 버전까지 대화 이력을 조회하고 이전 버전의 턴에 `needs_review` 표시 |
| `GET /projects/{project_id}/lab/notes/{note_id}` | 생성이 완료되어 저장된 실험 노트 초안과 근거 ID 조회 |
| `POST /projects/{project_id}/lab/experiments-c/apply` | 챗봇이 제안한 C 초안을 확인해 별도 기록으로 저장하고 실험대에 적용 |
| `GET /projects/{project_id}/lab/experiments-c/{experiment_c_id}` | 저장된 실험 C와 비교에 사용한 A·B 스냅샷 조회 |
| `GET /projects/{project_id}/lab/workbench` | 실험대에 담은 성분·농도와 현재 조건 버전에서 적용된 실험 C 조회 |
| `POST /projects/{project_id}/lab/workbench/ingredients` | 성분 담기. 농도(`concentration_percent`)는 생략 가능, 이미 담은 성분은 `409` |
| `PUT /projects/{project_id}/lab/workbench/ingredients/{ingredient_id}` | 농도 저장. `null`을 보내면 비움 |
| `DELETE /projects/{project_id}/lab/workbench/ingredients/{ingredient_id}?condition_version=1` | 성분 빼기 |

같은 `request_id`와 본문을 다시 보내면 기존 응답이 반환됩니다. 같은 ID에 다른 본문을 보내거나 지난 조건 버전으로 새 요청을 보내면 `409`가 반환됩니다. 새 조건 버전은 새 문맥으로 시작합니다.

위 상담 직후 같은 프로젝트에서 `지금 내용으로 실험 노트 초안 만들어줘`를 새 `request_id`로 보냅니다. 추론 결과가 성공하면 응답의 `experiment_note.note_id`로 저장된 초안을 다시 조회할 수 있습니다. 근거가 부족하면 고정 안내문을 반환합니다. 호출 형식과 인용 처리 기준은 [성분 상담 샘플 API](../docs/api/ingredient-consultation.md)에 있습니다.

## 저장 실험 A/B 비교와 후속 질문

위 예제에서 발급받은 프로젝트를 사용합니다. 실험 목록에서 받은 ID와 버전을 첫 질문에 함께 보냅니다.

```powershell
$experiments = Invoke-RestMethod "$base/projects/$($project.project_id)/lab/experiments"
$experiments | Select-Object experiment_id, version, name

$comparison = Invoke-RestMethod $turns -Method Post -ContentType $json -Body (@{
    request_id = 'compare-ab'
    condition_version = $project.condition_version
    message = '이 두 실험 비교해줘'
    experiment_selection = @{
        a = @{ experiment_id = $experiments[0].experiment_id; version = $experiments[0].version }
        b = @{ experiment_id = $experiments[1].experiment_id; version = $experiments[1].version }
    }
} | ConvertTo-Json -Depth 5)
$comparison.result.answer

$followup = Invoke-RestMethod $turns -Method Post -ContentType $json -Body (@{
    request_id = 'compare-ab-followup'
    condition_version = $project.condition_version
    message = '그 차이는 왜 나?'
} | ConvertTo-Json)
$followup.result.answer
$followup.parent_execution_id -eq $comparison.execution_id
```

샘플 A는 12명 중 9명(75.0%), B는 12명 중 11명(91.7%)이 긍정 응답했습니다. 차이(B−A)는 반올림 전 비율로 계산한 뒤 소수점 한 자리로 표시합니다. 후속 질문은 대화에 저장된 두 스냅샷과 `+16.7%p` 결과를 이어받습니다.

실험 저장 API 연동 시 `ExperimentRecords.list_snapshots(project_id, condition_version)`를 구현하고 `create_app(experiment_records=...)`에 전달합니다. 스냅샷에는 실험 ID·버전, 프로젝트·조건 버전, 이름, 성분 목록, 평가 인원·긍정 응답 수를 담습니다. 실제 기록에는 `data_mode="recorded"`를 사용하고 평가값이 없다면 `evaluation=null`로 전달합니다.

## 실험 C 초안 확인과 실험대 적용

앞의 A/B 비교 다음에 실행합니다. 샘플에서는 긍정 응답률이 높게 나온 B의 성분 목록을 후속 검토용 C의 출발점으로 제안합니다.

```powershell
$proposal = Invoke-RestMethod $turns -Method Post -ContentType $json -Body (@{
    request_id = 'draft-c'
    condition_version = $project.condition_version
    message = '비교 결과로 실험 C 초안을 제안해줘'
} | ConvertTo-Json)
$proposal.result.answer
$proposal.experiment_c_draft

$lab = "$base/projects/$($project.project_id)/lab"
(Invoke-RestMethod "$lab/workbench").active_experiment_c
```

초안을 확인한 다음 아래 요청을 보냅니다. 첫 적용 전에는 실험대가 비어 있고, 확인 후에는 새 C ID와 적용된 조합을 조회할 수 있습니다. 같은 초안을 다시 확인하면 처음 저장한 C를 반환합니다. 조건이 바뀌면 이전 초안을 새 조건에 적용할 수 없습니다.

```powershell
$applied = Invoke-RestMethod "$lab/experiments-c/apply" -Method Post -ContentType $json -Body (@{
    condition_version = $project.condition_version
    proposal_execution_id = $proposal.execution_id
} | ConvertTo-Json)
$applied.experiment_c_id
(Invoke-RestMethod "$lab/workbench").active_experiment_c.draft.ingredients
Invoke-RestMethod "$lab/experiments-c/$($applied.experiment_c_id)"
```

## 실험대 성분과 농도

위에서 발급받은 프로젝트를 사용합니다. 세 요청 모두 변경 후의 실험대를 돌려줍니다.

```powershell
$items = "$base/projects/$($project.project_id)/lab/workbench/ingredients"
Invoke-RestMethod $items -Method Post -ContentType $json -Body (@{
    condition_version = $project.condition_version
    ingredient_id = 'sample-panthenol'
    name = '판테놀'
} | ConvertTo-Json)
Invoke-RestMethod "$items/sample-panthenol" -Method Put -ContentType $json -Body (@{
    condition_version = $project.condition_version
    concentration_percent = 2.5
} | ConvertTo-Json)
Invoke-RestMethod "$items/sample-panthenol?condition_version=$($project.condition_version)" -Method Delete
```

농도 단위는 `%`이며 0 이상 100 이하입니다. 비워 두면 아직 정하지 않은 농도이고 `0`과 구분합니다. 저장소의 `bench_items` 표는 ERD의 표·칸 이름(`conc_pct`, `added_at`)을 따릅니다. 담은 성분은 프로젝트에 저장되어 조건 버전이 바뀌어도 남습니다. 변경 요청의 `condition_version`이 지난 버전이면 `409`, 실험대에 없는 성분을 수정·삭제하면 `404`입니다. 실험 C 적용 결과는 `active_experiment_c`에 따로 담기며 이 성분 목록을 바꾸지 않습니다.

## 백엔드 테스트

```powershell
uv run --group backend-test pytest backend/tests
uv run ruff check backend
uv run ruff format --check backend
```
