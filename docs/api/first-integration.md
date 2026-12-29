# #024 첫 통합 팀 API 어댑터

아래는 현재 브랜치의 연결용 JSON 형식입니다. 팀 API의 최종 경로와 응답이 다르면 이 경계에서 매핑합니다. 서버를 재시작하면 환경 변수를 새로 읽습니다. 주소가 설정된 API의 실패는 `502` 또는 `504`로 반환합니다.

| 설정 | 메서드 | 요청 | 응답 |
| --- | --- | --- | --- |
| `FITCH_TL02_URL` | `POST` | 공통 범위 + `question`, `recent_ingredients`(`ingredient_id`, `name`) | `candidates` 배열(`ingredient_id`, `name`, 선택 `inci`, `tags`, `source_id`, [`effect_evidence`](../../backend/app/domains/ingredients/README.md#tl-02-효능별-연구-근거-등급-effect_evidence)) |
| `FITCH_TL03_URL` | `POST` | 공통 범위 + `question`, `ingredient_ids`, `concentrations` | `facts` 배열 |
| `FITCH_TL16_URL` | `POST` | TL-03과 같은 입력 | `relations` 배열(`relation_id`, `kind`, `path`, `rule_ids`, `source_ids`) |
| `FITCH_TL04_URL` | `POST` | TL-03과 같은 입력 + TL-16 `relations` | `status`, `decision`, `facts`, 선택 `as_of_date` |
| `FITCH_TL13_URL` | `POST` | TL-03과 같은 입력 + TL-16 `relations` | `status`, `facts` |
| `FITCH_NOTE_SAVE_URL` | `POST` | 노트 객체. `Idempotency-Key` 헤더에 `note_id` | 같은 노트 객체 |
| `FITCH_NOTE_READ_URL` | `GET` | 쿼리 `project_id`, `note_id` | 저장한 노트 객체 |

- 공통 범위는 `project_id`, `condition_version`, `market_country`, `product_type`입니다. `concentrations`는 질문 이해 결과의 `ingredient_id`, 숫자 `value`, `%` 단위를 사용합니다. 팀 API 대기 시간은 `FITCH_TEAM_API_TIMEOUT_SECONDS`로 설정합니다. 기본값은 10초입니다.
- `facts` 각 항목은 `fact_id`, `kind`, `value`(문자열), `source_ids`를 담습니다. 일반 상담은 TL-03의 근거만 사용하고 TL-16을 호출하지 않습니다. 규제와 조합 설명은 TL-16 관계를 전달받은 TL-04·TL-13의 확인된 사실을 사용합니다. 규제 판정 자체는 TL-04가 담당합니다.
- 규칙의 `status`는 `confirmed` 또는 `needs_verification`입니다. TL-04의 확인된 `decision`은 `allowed`, `restricted`, `prohibited`, `not_listed` 중 하나이며 근거가 포함되어야 합니다. `needs_verification`이면 판정을 보류합니다.
- TL-04·TL-13에 더할 칸과 TL-05 형식은 [아래](#tl-04tl-13tl-05-판정-형식)에 있습니다.
- 노트는 `note_id`, `project_id`, `condition_version`, `execution_id`, `created_at`, `draft`, `source_ids`, `used_fact_ids`를 담습니다. 원격 저장 서버는 같은 `note_id`의 저장을 중복 처리하지 않아야 합니다. 저장 응답을 받기 전까지 SQLite에 재시도 정보를 보존하고, 최초와 같은 `request_id`로 재시도하면 같은 노트 ID를 보냅니다. 읽기 주소가 없으면 SQLite에서 조회하며, 주소가 있으면 원격 저장을 마친 노트를 팀 API에서 조회합니다.
- `result.consultation.tool_modes`의 `mock`과 `api`로 실제 호출 경계를 확인할 수 있습니다. TL-16 주소를 비워둔 경우 샘플 흐름에서 그래프 관계는 빈 배열을 사용합니다.

## TL-04·TL-13·TL-05 판정 형식

> 2026-12-29 작성. TL-04·TL-13은 확정, TL-05는 제안입니다. 모두 구현 전입니다.
> 기존 칸은 그대로 두고 칸을 더합니다. 예시의 성분·숫자·출처는 모두 형식 설명용 가짜 값입니다.

### 공통

- `facts`에는 출처가 있는 근거만, `reasons`(문자열 배열)에는 농도 없음처럼 출처가 없는 사유를 담습니다. 없으면 빈 배열입니다.
- `needs_verification`은 실패가 아니라 `200` 응답입니다. 이때도 확인한 `facts`와 `reasons`를 돌려줍니다.
- `market_country`는 지금처럼 2글자(`JP`)로 받고, DB의 3글자(`JPN`) 변환은 각 도구가 합니다.

### TL-04 규제 판정

요청은 위 표와 같고, `ingredient_ids`에는 성분을 하나만 넣습니다.

```json
{
  "project_id": "9f8e7d6c-5b4a-4c3d-8e1f-0a9b8c7d6e5f",
  "condition_version": 1,
  "market_country": "JP",
  "product_type": "세럼",
  "question": "이 성분 규제 확인해 줘",
  "ingredient_ids": ["ING-TEST-001"],
  "concentrations": [{"ingredient_id": "ING-TEST-001", "value": 2.0, "unit": "%"}],
  "relations": []
}
```

| 추가 칸 | 값 | 설명 |
| --- | --- | --- |
| `limit_exceeded` | `true` / `false` / `null` | 한도 초과 여부. 농도가 없거나 한도와 비교할 수 없으면 `null` |
| `reasons` | 문자열 배열 | 출처가 없는 사유 |

한도를 넘은 경우:

```json
{
  "status": "confirmed",
  "decision": "restricted",
  "limit_exceeded": true,
  "facts": [
    {"fact_id": "regulation:REG-TEST-001", "kind": "regulation", "value": "성분A의 최대 함량은 1%", "source_ids": ["SRC-TEST-01"]}
  ],
  "reasons": [],
  "as_of_date": "2026-12-29"
}
```

농도가 없는 경우:

```json
{
  "status": "confirmed",
  "decision": "restricted",
  "limit_exceeded": null,
  "facts": [
    {"fact_id": "regulation:REG-TEST-001", "kind": "regulation", "value": "성분A의 최대 함량은 1%", "source_ids": ["SRC-TEST-01"]}
  ],
  "reasons": ["농도가 없어 한도 초과 여부를 확인하지 못했어요."],
  "as_of_date": "2026-12-29"
}
```

### TL-13 조합 검토

요청은 TL-04와 같은 칸에 `ph`(선택, 숫자. 모르면 `null`)를 더하고, `ingredient_ids`에는 성분을 2개 이상 넣습니다.

```json
{
  "project_id": "9f8e7d6c-5b4a-4c3d-8e1f-0a9b8c7d6e5f",
  "condition_version": 1,
  "market_country": "JP",
  "product_type": "세럼",
  "question": "두 성분 같이 써도 돼?",
  "ingredient_ids": ["ING-TEST-001", "ING-TEST-002"],
  "concentrations": [],
  "ph": null,
  "relations": []
}
```

| 추가 칸 | 값 | 설명 |
| --- | --- | --- |
| `result` | `conflict` / `caution` / `synergy` / `none` / `null` | 여러 개면 `conflict` > `caution` > `synergy` 순으로 하나. `needs_verification`이면 `null` |
| `reasons` | 문자열 배열 | 출처가 없는 사유 |

`none`은 등록된 규칙에 걸린 것이 없다는 뜻이며, 안전하다는 뜻이 아닙니다. 출처가 없는 조합 규칙은 충돌로 단정하지 않고 `needs_verification`으로 돌려줍니다.

`ph`가 `null`이면 `reasons`에 pH를 확인하지 못했다고 적습니다. 이때 다른 규칙에 걸리면 그 결과를 그대로 돌려주고, 걸린 것이 없는데 pH 규칙이 있는 성분이면 `none`이 아니라 `needs_verification`으로 돌려줍니다.

```json
{
  "status": "confirmed",
  "result": "caution",
  "facts": [
    {"fact_id": "combination:X-TEST-01", "kind": "combination", "value": "성분A와 성분B를 함께 쓰면 자극이 늘 수 있음", "source_ids": ["SRC-TEST-02"]}
  ],
  "reasons": ["pH가 없어 pH 조건은 확인하지 못했어요."],
  "as_of_date": "2026-12-29"
}
```

### TL-05 광고 표현 검사

주소 설정 이름은 `FITCH_TL05_URL`, 메서드는 `POST`로 제안합니다.

```json
{"market_country": "JP", "text": "검사할 광고 문구"}
```

| 응답 칸 | 값 | 설명 |
| --- | --- | --- |
| `status` | `confirmed` / `needs_verification` | 걸린 표현이 있으면 `confirmed`, 없으면 `needs_verification` |
| `matches` | 배열 | 걸린 표현. `expression`, `rule_id`, `kind`, `message`, `source_ids`. 없으면 빈 배열 |
| `reasons` | 문자열 배열 | 출처가 없는 사유 |

걸린 표현이 있는 경우:

```json
{
  "status": "confirmed",
  "matches": [
    {"expression": "예시 표현", "rule_id": "JP-AD-TEST", "kind": "금지 표현", "message": "다른 표현으로 바꿔 주세요.", "source_ids": ["SRC-TEST-03"]}
  ],
  "reasons": []
}
```

걸린 표현이 없는 경우에도 "문제 없음"으로 표시하지 않습니다.

```json
{
  "status": "needs_verification",
  "matches": [],
  "reasons": ["등록된 표현에는 걸리지 않았지만 문구 전체를 확인한 것은 아니에요."]
}
```

### 정한 것

1~4는 2026-12-29에 PM과 정했습니다.

1. **연결 코드:** `lab_tools.py`는 PM이 이 문서에 맞춰 고칩니다(구현 전).
2. **확인 필요:** `needs_verification`이어도 `facts`와 `reasons`를 화면까지 넘깁니다. 판정 근거로는 쓰지 않고 '확인 필요'의 이유로만 보여줍니다.
3. **조합 규칙 없음:** TL-13이 `none`이면 `facts`가 비어도 정상입니다. 화면에는 "안전"이 아니라 "확인된 조합 규칙 없음"처럼 표시합니다.
4. **pH:** `ph`는 선택값이고, 없으면 `null`입니다. `null`이면 pH 확인은 '확인 필요'로 처리합니다. 실험대의 pH 저장은 PM이 추가합니다.

**확인 중:** TL-05의 주소 이름과 형식

## #024 시카 시연

1. 주소를 설정하지 않고 `uv run --group backend uvicorn backend.app.main:create_app --factory`로 실행합니다.
2. 일본용 세럼 프로젝트에서 `시카를 넣고 싶어요`를 보냅니다. 병풀추출물 후보를 찾고 목표 효능을 되묻습니다.
3. 같은 프로젝트·조건에서 `진정 목적이에요`를 보냅니다. 샘플 근거 `DEMO-04`를 반환합니다.
4. `지금 내용으로 실험 노트 초안 만들어줘`를 보낸 후 응답의 `experiment_note.note_id`로 `GET /projects/{project_id}/lab/notes/{note_id}`를 호출합니다. 상담에서 사용한 근거 ID가 저장된 노트에 유지됩니다.

[요청 예제와 sLLM 형식](ingredient-consultation.md)
