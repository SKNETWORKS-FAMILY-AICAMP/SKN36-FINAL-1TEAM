# Agent 실행 요청·응답 v1 (초안)

이슈: #242. 상태: **팀 합의 전 초안**. 성분 상담(`feature: ingredient`) 한 건을 기준으로 한다. 성분 ID·문장·숫자는 모두 예시 값이다.

## 흐름

```text
화면 ── POST /api/projects/{id}/ai-runs/ ──> Django ── POST /internal/runs ──> FastAPI
화면 <───────────── run ───────────────────  Django <──────── 결과 ──────────  FastAPI
```

- Django: 로그인·소유권 확인, 프로젝트 문맥 구성, 실행 기록(`ai_runs`)과 대화 저장
- FastAPI: 계산만 하고 저장하지 않는다

## 1. 화면 → Django

```json
{
  "request_id": "11111111-1111-4111-8111-111111111111",
  "feature": "ingredient",
  "action": "add",
  "message": "더할 성분 찾기"
}
```

| 칸 | 설명 |
|---|---|
| `request_id` | 화면이 만든 번호. 같은 번호는 다시 실행하지 않는다 |
| `action` | 버튼이면 `add` / `remove` / `review`, 직접 입력이면 `null` (새로 추가) |

## 2. Django → FastAPI

```json
{
  "run_id": "22222222-2222-4222-8222-222222222222",
  "feature": "ingredient",
  "action": "add",
  "message": "더할 성분 찾기",
  "project": {
    "condition_version": 1,
    "market_country": "US",
    "product_type": "serum",
    "skin_concerns": ["건조"],
    "target_effects": ["보습"]
  },
  "bench": {
    "ph": 5.5,
    "items": [{"ingredient_id": "FC-ING-000001", "conc_pct": 2.0}]
  },
  "history": [{"role": "user", "content": "건조한 피부용 세럼이에요"}],
  "previous_fact_ids": []
}
```

- 값이 없으면 `null` 이다. 추정해서 채우지 않는다.
- `history` 는 최근 몇 개만 보낸다 (개수 미정).
- "그 성분"·"그거"처럼 앞을 가리키는 질문은 `history` 에서 성분 이름이 마지막으로 나온 대화의 성분으로 본다. 그 대화에 성분이 여럿이거나 없으면 되묻는다.
- 더할 성분 추천: 목표 효능에 `좋아짐`·`일부 좋아짐` 카드가 있는 성분을 실험대 성분을 빼고 근거 논문 수 순으로 최대 3개 준다. 순서는 효능의 세기가 아니다. 규제는 아직 조회하지 않아 `확인 필요` 다. 후보가 없으면 `insufficient_evidence` 다.
- `project` 에는 지금 조건 버전의 `quantity`, `budget_10k_krw`, `volume_ml`, `launch_date` 도 보낸다.

### 마케팅 (`feature: marketing`, #279)

- "홍보 문구"처럼 글을 달라는 요청은 ⑦, 그 밖의 마케팅 요청은 ⑥이 OpenAI로 쓴다. ⑥은 판매 국가의 수출 실적·예측을 함께 넣고 `sources` 에 통계 출처(`source_code`, `name`, `reference_url`)를 담는다. 판매 비중은 넣지 않는다.
- `warnings` 에 "광고 표현 검사 전" 안내를 담는다 (TL-05 전).
- `usage` 는 `model`, `input_tokens`, `output_tokens`, `latency_ms` 다.
- 설정은 `OPENAI_API_KEY`, `OPENAI_MODEL`. 실패하면 `status: failed`, 오류 코드는 `not_configured` / `timeout` / `remote_error` / `bad_response` 다.

## 3. FastAPI → Django: 답변함

```json
{
  "run_id": "22222222-2222-4222-8222-222222222222",
  "status": "success",
  "result": {
    "answer_status": "answered",
    "answer": "보습 근거가 확인된 후보 1개를 제안해요. 적용 전에 확인해 주세요.",
    "sources": [{"fact_id": "F1", "card_no": "예시", "paper_id": "예시", "chunk_no": 0, "title": "예시", "year": 2020, "url": "예시"}],
    "used_fact_ids": ["F1"],
    "proposed_changes": [
      {
        "op": "add",
        "ingredient_id": "FC-ING-000002",
        "reason": "보습 관련 사람 연구 근거",
        "requires_approval": true,
        "regulation": {"decision": "확인 필요", "reasons": ["조항 없음"]}
      }
    ],
    "warnings": ["조합 근거가 없어 안전하다고 판단하지 않았어요."]
  },
  "trace": [
    {"actor": "orchestrator", "status": "success", "latency_ms": 10},
    {"actor": "ingredient", "status": "success", "latency_ms": 900}
  ],
  "usage": {"model": null, "adapter_version": null, "prompt_version": null, "tokens_in": null, "tokens_out": null},
  "error": null
}
```

## 4. FastAPI → Django: 근거 부족

실행은 성공이고 답변만 근거 부족이다. 모델은 부르지 않는다.

```json
{
  "run_id": "22222222-2222-4222-8222-222222222222",
  "status": "success",
  "result": {
    "answer_status": "insufficient_evidence",
    "answer": "이 조건에 맞는 확인된 근거를 찾지 못했어요.",
    "sources": [],
    "used_fact_ids": [],
    "proposed_changes": [],
    "warnings": []
  },
  "trace": [{"actor": "orchestrator", "status": "success", "latency_ms": 10}],
  "usage": null,
  "error": null
}
```

## 5. 실패

```json
{
  "run_id": "22222222-2222-4222-8222-222222222222",
  "status": "failed",
  "result": null,
  "trace": [],
  "usage": null,
  "error": {"code": "timeout", "message": "응답 시간이 초과됐어요."}
}
```

### 뼈대 단계 (#247)

성분 상담(되묻기·범위 밖·성분 설명·더할 성분 추천)과 마케팅 글은 실제 값이라 `"mock": false` 다. 그 밖의 Agent는 모의 값이라 `"mock": true` 이고, 규제 판정 값(`가능`·`확인 필요`·`금지`)은 #172 전의 임시 값이다.

## 6. Django → 화면

화면(`Lab.jsx`)은 `status`, `result`, `error`, `mock` 을 읽는다. Django 는 이 값과 `run_id` 를 전한다. `trace`·`usage` 와 실행 기록(`ai_runs`)은 아직 저장하지 않는다. 대화는 성공하고 모의 값이 아닐 때만 저장한다.

- 지금은 `feature: ingredient`(랩실)와 `marketing`(기획서 화면)을 받는다. 대화는 각각 `lab`·`document` 로 나눠 저장하고 직전 6개를 보낸다 (임시)
- 연산 서버에 닿지 못하면 502 와 `detail` 안내 문장을 돌려준다

- `status`: `pending` / `running` / `success` / `failed`
- `answer_status`: `answered` / `needs_clarification` / `insufficient_evidence` / `out_of_scope` / `held`
- `sources`: 답에 쓴 카드와 논문. `title`, `year`, `url`은 랩실 답변 아래 출처로 보여 준다.
- 카드를 읽지 못하면 "근거 없음"이 아니라 `status: failed`, 오류 코드 `data_unavailable`이다.
- `held`: 모델 답이 검사(형식·인용·잘림)에 걸려 보여 주지 않았다. 다시 생성하지 않고 정해진 안내 문장을 돌려준다.

## sLLM 호출

- 호출 코드는 `ml/sllm` 의 `acall_sllm(req, deadline_sec)` 이고, `req` 는 데이터 담당 함수가 만든 JSON 그대로 넘긴다
- 어댑터: 질문 이해 `fitch-understand`, 설명 `fitch-explain` (Qwen3 4B, vLLM·4비트). 제한 시간 10초·30초이며 전체 45초 안에서 남은 시간을 넘긴다
- 후보 성분은 코드가 고른다. 효능만 묻고 성분 이름이 없는 질문은 버튼 요청과 같은 길로 보낸다
- 성분이 2개이거나 카드 결과 항목이 합쳐 8개를 넘으면 요청을 나눠 동시에 부르고 답을 이어 붙인다. 일부만 성공하면 성공한 답에 경고를 붙인다

## 정해야 할 것

| 항목 | 누구와 |
|---|---|
| `regulation` 값 형식 (TL-04·05, #172) | 지인 |
| 실행 기록·중복 요청·사용 횟수 처리 위치 | 지인 |
| 제한 시간의 실측값 (1/4 연결 시험) | 성경 |
| 실험대가 바뀐 것을 알아내는 방법 (해시 또는 버전 번호) | 지인 |
| 직전 대화를 몇 개 보낼지 | 팀 |

시장·제조사·수출 예측 조회 값은 #238·#239 에서 정한 형식을 따른다.
