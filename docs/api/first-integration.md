# #024 첫 통합 팀 API 어댑터

아래는 현재 브랜치의 연결용 JSON 형식입니다. 팀 API의 최종 경로와 응답이 다르면 이 경계에서 매핑합니다. 서버를 재시작하면 환경 변수를 새로 읽습니다. 주소가 설정된 API의 실패는 `502` 또는 `504`로 반환합니다.

| 설정 | 메서드 | 요청 | 응답 |
| --- | --- | --- | --- |
| `FITCH_TL02_URL` | `POST` | 공통 범위 + `question`, `recent_ingredients`(`ingredient_id`, `name`) | `candidates` 배열(`ingredient_id`, `name`, 선택 `inci`, `tags`, `source_id`, [`effect_evidence`](../../backend/app/domains/ingredients/README.md#tl-02-효능별-연구-근거-등급-effect_evidence)) |
| `FITCH_TL03_URL` | `POST` | 공통 범위 + `question`, `ingredient_ids`, `concentrations` | `facts` 배열 |
| `FITCH_TL16_URL` | `POST` | TL-03과 같은 입력 | `relations` 배열(`relation_id`, `kind`, `path`, `rule_ids`, `source_ids`) |
| `FITCH_TL04_URL` | `POST` | TL-03과 같은 입력 + TL-16 `relations` | `status`, `decision`, `facts` |
| `FITCH_TL13_URL` | `POST` | TL-03과 같은 입력 + TL-16 `relations` | `status`, `facts` |
| `FITCH_NOTE_SAVE_URL` | `POST` | 노트 객체. `Idempotency-Key` 헤더에 `note_id` | 같은 노트 객체 |
| `FITCH_NOTE_READ_URL` | `GET` | 쿼리 `project_id`, `note_id` | 저장한 노트 객체 |

- 공통 범위는 `project_id`, `condition_version`, `market_country`, `product_type`입니다. `concentrations`는 질문 이해 결과의 `ingredient_id`, 숫자 `value`, `%` 단위를 사용합니다. 팀 API 대기 시간은 `FITCH_TEAM_API_TIMEOUT_SECONDS`로 설정합니다. 기본값은 10초입니다.
- `facts` 각 항목은 `fact_id`, `kind`, `value`(문자열), `source_ids`를 담습니다. 일반 상담은 TL-03과 TL-16의 성분·기능·효능·그룹 근거를 사용합니다. 규제와 조합 설명은 TL-16 관계를 전달받은 TL-04·TL-13의 확인된 사실을 사용합니다. 규제 판정 자체는 TL-04가 담당합니다.
- 규칙의 `status`는 `confirmed` 또는 `needs_verification`입니다. TL-04의 확인된 `decision`은 `allowed`, `restricted`, `prohibited`, `not_listed` 중 하나이며 근거가 포함되어야 합니다. `needs_verification`이면 판정을 보류합니다.
- 노트는 `note_id`, `project_id`, `condition_version`, `execution_id`, `created_at`, `draft`, `source_ids`, `used_fact_ids`를 담습니다. 원격 저장 서버는 같은 `note_id`의 저장을 중복 처리하지 않아야 합니다. 저장 응답을 받기 전까지 SQLite에 재시도 정보를 보존하고, 최초와 같은 `request_id`로 재시도하면 같은 노트 ID를 보냅니다. 읽기 주소가 없으면 SQLite에서 조회하며, 주소가 있으면 원격 저장을 마친 노트를 팀 API에서 조회합니다.
- `result.consultation.tool_modes`의 `mock`과 `api`로 실제 호출 경계를 확인할 수 있습니다. TL-16 주소를 비워둔 경우 샘플 흐름에서 그래프 관계는 빈 배열을 사용합니다.

## #024 시카 시연

1. 주소를 설정하지 않고 `uv run --group backend uvicorn backend.app.main:create_app --factory`로 실행합니다.
2. 일본용 세럼 프로젝트에서 `시카를 넣고 싶어요`를 보냅니다. 병풀추출물 후보를 찾고 목표 효능을 되묻습니다.
3. 같은 프로젝트·조건에서 `진정 목적이에요`를 보냅니다. 샘플 근거 `DEMO-04`를 반환합니다.
4. `지금 내용으로 실험 노트 초안 만들어줘`를 보낸 후 응답의 `experiment_note.note_id`로 `GET /projects/{project_id}/lab/notes/{note_id}`를 호출합니다. 상담에서 사용한 근거 ID가 저장된 노트에 유지됩니다.

[요청 예제와 sLLM 형식](ingredient-consultation.md)
