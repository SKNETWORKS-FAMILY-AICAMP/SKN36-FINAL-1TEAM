# 성분 상담 샘플 API (#21)

`POST /projects`로 일본용 세럼 프로젝트를 생성합니다.

```json
{
  "product_name": "시연용 시카 세럼",
  "conditions": {"market_country": "JP", "product_type": "세럼"}
}
```

응답의 `project_id`와 `condition_version`을 사용해 `POST /projects/{project_id}/lab/turns`에 질문을 보냅니다.

```json
{
  "request_id": "cica-first",
  "condition_version": 1,
  "message": "시카를 넣고 싶어요"
}
```

첫 응답의 주요 필드입니다. 아래 UUID는 예시이며 실행 시 새로 발급됩니다.

```json
{
  "project_id": "d963e929-7fe1-4ce7-9b1a-96f035a59415",
  "condition_version": 1,
  "execution_id": "7e2902bb-c42f-4ea9-bbba-9a9983f82268",
  "parent_execution_id": null,
  "request_id": "cica-first",
  "result": {
    "data_mode": "sample",
    "regulatory_status": "needs_verification",
    "answer": "[시연용 샘플] JP 판매용 세럼에서 병풀추출물 후보를 찾았어요. 어떤 목표 효능을 위해 넣으려는 건가요?",
    "consultation": {
      "intent": "recommendation",
      "candidate_ids": ["sample-centella-asiatica"],
      "tool_ids": ["TL-02"],
      "source_ids": [],
      "clarification": "병풀추출물 후보를 찾았어요. 어떤 목표 효능을 위해 넣으려는 건가요?"
    }
  }
}
```

같은 프로젝트와 조건 버전에서 새 `request_id`로 `진정 목적이에요`를 보내면 병풀추출물 후보가 유지되고 샘플 근거 도구 `TL-03`을 호출합니다. 이때 `source_ids`는 `["DEMO-04"]`이며 `parent_execution_id`는 첫 응답의 `execution_id`입니다. `그 성분 규제는?`은 샘플 규제 도구 `TL-04`로 분기해 `needs_verification`을 반환합니다. `GET /projects/{project_id}/lab/turns`에서 저장한 턴을 다시 조회할 수 있습니다.

근거가 제공된 경우 `result.consultation.source_ids`를 사용합니다. 되묻기 단계의 빈 배열은 근거 도구를 호출하기 전임을 나타내고, 샘플 규제 답변의 빈 배열은 원본 규제표를 확인해야 함을 나타냅니다. [실행 안내](../../backend/README.md)

## #023 추론 호출

`SLLM_GENERATE_URL`에 설정한 전체 주소로 `POST`합니다. `SLLM_SERVER_API_KEY`가 있으면 `Authorization: Bearer <키>` 헤더를 붙입니다. 주소가 비어 있으면 같은 계약을 쓰는 내장 목업을 실행합니다.

- 공통 요청은 `task`, `question`, `context`, `facts`를 전달합니다. `context`에는 `project`의 `market_country`·`product_type`, `ingredient_candidates`, `recent_ingredients`가 들어갑니다. 후보와 이전 성분은 각각 `ingredient_id`, `name`을 전달합니다.
- 규제 판정 도구(TL-04·TL-13)가 `as_of_date`(`YYYY-MM-DD`, 판정 기준일)를 돌려주면 생성 요청에도 같은 값을 넣습니다. 값이 없으면 요청에 이 칸을 넣지 않습니다. 현재 `ml/sllm` 서버는 모르는 요청 칸을 `422`로 거절하므로, 이 값을 쓰려면 서버가 먼저 받아야 합니다.
- 질문 이해의 `intent`는 `ingredient_info`, `combination_check`, `regulation_check`, `experiment_note`, `other`, `out_of_scope` 중 하나입니다. `out_of_scope`면 근거 조회와 답변 생성 없이 고정 안내문을 보여 주고, 직전 성분과 근거는 다음 질문에 이어집니다. 내장 목업은 날씨·맛집처럼 정해 둔 단어만 있는 질문을 `out_of_scope`로 처리하는 시연용 규칙을 씁니다.
- 응답에는 선택 칸 `adapter_version`, `prompt_version`을 넣을 수 있습니다. 비우거나 생략할 수 있고, 값이 있으면 호출 기록(`model_calls`)에 남습니다.
- `understand_question`의 `facts`는 `null`입니다. 생성 작업은 `facts.items`로 `fact_id`, `kind`, `value`, `source_ids`를 전달합니다.
- 성공 시 `task`, `text`, `data`, `model`, `mode`, `latency_ms`를 받고 응답을 검증합니다. 생성 응답의 `[fact_id]`는 전달한 근거 및 `data.used_fact_ids`와 대조하고 화면용 문장에서는 제거합니다. 근거 부족이면 고정 안내문을 반환합니다.
- 실제 호출 오류는 `{"error": {"code": ..., "message": ...}}` 형식으로 반환합니다. 추론 서버의 입력 거절은 `422`, 출력·연결 실패는 `502`, 시간 초과는 `504`입니다.
- `experiment_note`는 같은 프로젝트·조건의 직전 상담에서 사용한 근거를 이어받습니다. 생성 성공 후에는 응답의 `experiment_note.note_id`를 `GET /projects/{project_id}/lab/notes/{note_id}`에 사용합니다. 대화와 노트 초안은 함께 SQLite에 저장됩니다.
