# Django ↔ FastAPI 요청·응답 형식 (초안)

> 2026-12-28 작성. **12/29에 확정**한다. 기준 코드는 `dev`에 병합된 #139의 `POST /internal/runs`다.
> 아직 구현하지 않은 제안이며, 확정 전에는 바뀔 수 있다.

## 1. 원칙

- Django가 로그인·소유권을 확인하고 저장한다. FastAPI는 계산만 하고 **아무것도 저장하지 않는다.**
- FastAPI가 계산에 필요한 값(조건, 실험대, 직전 대화)은 Django가 요청에 담는다.
- 지금 뼈대의 필드는 그대로 두고 **칸을 더하기만** 한다. 새 칸은 모두 선택이라 지금 코드도 계속 동작한다.
- 이메일 같은 회원 정보는 보내지 않는다.

## 2. 호출

`POST /internal/runs`, 헤더 `X-Internal-Key` (지금 뼈대 그대로)

## 3. 요청

| 필드 | 필수 | 구분 | 설명 |
| --- | --- | --- | --- |
| `run_id` | O | 기존 | Django가 먼저 만든 실행 ID |
| `project_id` | O | 기존 | |
| `condition_version` | O | 기존 | |
| `feature` | O | 기존 | `ingredient`(랩실) / `planning`(상품 제작) / `marketing`(리포트) |
| `message` | O | 기존 | 질문. 버튼 요청이면 버튼 글자를 넣는다. 최대 2,000자 |
| `conditions` | O | 기존 | 지금 `ConditionsSerializer` 그대로 |
| `action` | | 추가 | 버튼으로 온 요청. 없으면 질문을 보고 판단 |
| `workbench` | | 추가 | 실험대 성분 `[{ingredient_id, name, concentration_percent}]` |
| `context` | | 추가 | 직전 응답의 `context`를 **그대로** 돌려준다 |
| `experiments` | | 추가 | A/B 비교할 때만. `{a, b}` |

- `action` 값: `recommend`, `add`, `remove`, `check_regulation`, `compare`, `draft_c`, `experiment_note`, `request_doc`, `manufacturer`
- `context`는 같은 프로젝트·`condition_version`·`feature`의 **마지막 성공 실행** `result.context`다. 조건 버전이 바뀌면 보내지 않는다. Django는 속을 해석하지 않는다.
- `experiments`의 `a`·`b`: `{experiment_id, version, name, ingredients: [이름], evaluation: {participants, positive_responses} | null, data_mode}`
- 농도 단위는 %이고, 모르면 `null`이다.

```json
{
  "run_id": "5b0f6c1e-2d7a-4f0e-9a3d-1c2b3a4d5e6f",
  "project_id": "9f8e7d6c-5b4a-4c3d-8e1f-0a9b8c7d6e5f",
  "condition_version": 1,
  "feature": "ingredient",
  "message": "보습 성분을 추가해 줘",
  "conditions": {
    "market_country": "JP",
    "product_type": "세럼",
    "quantity": 3000,
    "budget": null,
    "volume_ml": 30,
    "launch_date": null
  },
  "action": "add",
  "workbench": [
    {"ingredient_id": "sample-panthenol", "name": "판테놀", "concentration_percent": null}
  ],
  "context": null
}
```

## 4. 응답 (200)

| 필드 | 구분 | 설명 |
| --- | --- | --- |
| `run_id` | 기존 | 요청과 같은 값 |
| `answer` | 기존 | 화면에 보여줄 문장 |
| `is_mock` | 기존 | 목업·샘플을 하나라도 쓰면 `true` |
| `status` | 추가 | `answered` / `needs_clarification` / `insufficient_evidence` / `needs_approval` |
| `agent` | 추가 | `market` / `ingredient` / `regulation` / `experiment` / `request` / `strategy` / `content` |
| `proposal` | 추가 | 실험대 변경 제안. 없으면 `null` |
| `regulation` | 추가 | `[{ingredient_id, decision, reasons, source_ids, as_of_date}]` |
| `facts` | 추가 | 답변 근거 `[{fact_id, kind, value, source_ids}]` |
| `steps` | 추가 | `[{agent, tool, mode, status, latency_ms}]` |
| `model_calls` | 추가 | 모델 이름, 모드, 처리 시간 등 |
| `validation` | 추가 | `{passed, retried, reason}`. 모델을 부르지 않으면 `null` |
| `context` | 추가 | 다음 요청에 그대로 돌려보낼 값 |

- `proposal`: `{changes: [{op, ingredient_id, name, replaces, concentration_percent, reason}], rejected: [{ingredient_id, name, reason}]}`. `op`은 `add` / `remove` / `replace`
- `decision`: `allowed` / `restricted` / `prohibited` / `not_listed` / `needs_verification`
- `status`가 `needs_approval`이면 **Django는 실험대를 바꾸지 않는다.** 사용자가 승인하면 Django가 `proposal`대로 저장한다. 이때 FastAPI는 다시 부르지 않는다.
- 문서·노트·의뢰서처럼 `agent`마다 다른 결과는 해당 기능을 붙일 때 칸을 정해 추가한다.

```json
{
  "run_id": "5b0f6c1e-2d7a-4f0e-9a3d-1c2b3a4d5e6f",
  "answer": "[시연용 샘플] 보습 후보로 글리세린을 제안해요. 적용할까요?",
  "is_mock": true,
  "status": "needs_approval",
  "agent": "ingredient",
  "proposal": {
    "changes": [
      {
        "op": "add",
        "ingredient_id": "sample-glycerin",
        "name": "글리세린",
        "replaces": null,
        "concentration_percent": null,
        "reason": "보습 목적 후보"
      }
    ],
    "rejected": []
  },
  "regulation": [
    {
      "ingredient_id": "sample-glycerin",
      "decision": "needs_verification",
      "reasons": ["목업 판정"],
      "source_ids": [],
      "as_of_date": null
    }
  ],
  "facts": [
    {"fact_id": "ingredient:sample-glycerin", "kind": "ingredient_profile", "value": "글리세린(보습)", "source_ids": ["DEMO-02"]}
  ],
  "steps": [
    {"agent": "ingredient", "tool": "TL-02", "mode": "mock", "status": "success", "latency_ms": 12}
  ],
  "model_calls": [],
  "validation": null,
  "context": {"ingredients": [], "facts": []}
}
```

## 5. 실패

| 상태 코드 | 뜻 |
| --- | --- |
| `401` | 내부 키가 다름 |
| `422` | 요청 형식 오류 |
| `502` / `503` | 모델·도구 연결 실패, 잘못된 응답 |
| `504` | 시간 초과 |

- 본문은 `{"error": {"code", "message", "service"}}` (`service`는 도구 오류일 때만)
- Django는 2xx가 아니면 실행을 `failed`로 저장한다 (지금 뼈대 그대로).
- "근거 부족"과 "확인 필요"는 실패가 아니라 `200`이다.

## 6. 12/29에 정할 것

1. **시간 제한:** 지금 Django → FastAPI는 30초, gunicorn·Nginx는 60초다. ②↔③ 재검토는 모델을 여러 번 부르므로 `AI_TIMEOUT_SECONDS`를 50초로 올리고 FastAPI는 45초 안에 끝내는 안.
2. **중복 요청:** 뼈대에는 `request_id`가 없어 버튼을 두 번 누르면 실행이 두 번 생긴다. Django에서 `request_id`로 막는 안.
3. **`ai_runs` 칸:** 뼈대의 `AiRun`은 ERD와 다르다. `parent_run_id`, `input`, `validation_result`, `actor`, `workflow` 등이 없고, 상태 값도 `running`/`succeeded`/`failed`뿐이다 (ERD에는 대기 `pending`이 있다). ERD에 맞출지와 시점.
4. **저장할 표:** 실험대와 실험 노트 표가 뼈대에 아직 없다. 실험대·대화는 박소희, 노트·실험은 임성경이 옮기는 안.
5. **`feature`와 `agent`:** `feature`는 화면 구분 3개를 유지하고, Agent 7개는 응답의 `agent`로 구분하는 안.
