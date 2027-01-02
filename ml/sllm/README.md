# sLLM 호출 모듈

담당: 임성경. Orchestrator(FastAPI)가 데이터 담당 함수의 JSON을 그대로 넘기면, 학습한 어댑터를 vLLM으로 불러 검사한 뒤 응답 6키로 돌려준다.

```text
데이터 담당 JSON → dev2_adapter(검사 · 변환) → prompt-v5 메시지 → 태스크별 어댑터(vLLM) → 형식 · 인용 · 잘림 검사 → 응답 6키
```

## 부르는 법

```python
from sllm.service import acall_sllm, call_sllm

body = await acall_sllm(req, deadline_sec=20.0)  # FastAPI(async). 동기는 call_sllm(req)
```

- 패키지 이름은 `sllm`이고 `ml/`이 import 경로에 있어야 한다(저장소 pytest 설정과 같음).
- `deadline_sec`: 부르는 쪽의 남은 시간(초). 태스크 상한과 비교해 짧은 쪽을 쓴다.
- 서버 시작 때 `sllm.service.default_service()`를 한 번 불러 두면 환경 변수 빠짐을 첫 요청 전에 알 수 있다.
- 추가 패키지는 필요 없다(표준 라이브러리 `urllib`로 호출). torch · transformers 없이 import된다.

## 입력

```json
{"task": "ingredient_consult",
 "question": "성분A 보습 효과 있어?",
 "context": {"project": {"market_country": "US", "product_type": "serum"},
             "ingredient_candidates": [{"ingredient_id": "FC-ING-000001", "name": "성분A"}],
             "recent_ingredients": []},
 "facts": {"items": [{"fact_id": "F1", "kind": "literature", "value": "(근거 글)", "source_ids": ["예시"]}]}}
```

| 칸 | 처리 |
|---|---|
| `task` | `understand_question`(질문 이해), `ingredient_consult`(성분 상담), `combination_explain`(조합 설명), `experiment_note`(실험 노트) |
| `context.project.product_type` | dev2 코드(`serum` 등)를 학습한 한국어로 바꾼다(`trial_configs/dev2_product_types.json`). 표에 없는 코드는 입력 오류 |
| `context.project.market_country` | 학습한 15개국 코드가 아니면 입력 오류 |
| `facts` | 생성 태스크에서 키가 없거나 `null`이면 입력 오류. `{"items": []}`이면 근거 없음(아래) |
| `facts.items[].kind` | 학습 데이터의 6종(`vocab.FACT_KINDS`) 밖이면 멈추지 않고 경고 로그(개수만)를 남긴 뒤 그대로 넘긴다 |

서버만 보관하는 출처표(F번호 → 논문 번호)는 요청에 넣지 않는다. 부르는 쪽이 보관한다.

경고 로그 · 오류 메시지에는 요청에서 받은 값(질문 · 근거 글 · 코드 값)을 넣지 않고 칸 경로와 개수만 남긴다.

## 어댑터와 환경 변수

질문 이해는 `fitch-understand`, 나머지 세 태스크는 `fitch-explain` 어댑터를 쓴다. 이름은 vLLM에 `--lora-modules`로 등록한 이름이다. 서버에 없는 이름이면 실패(`remote_error`)하고 기본 모델로 바꾸지 않는다.

| 이름 | 필수 | 뜻 |
|---|---|---|
| `SLLM_BASE_URL` | 필수 | vLLM(OpenAI 호환) 주소, `/v1`까지 |
| `SLLM_API_KEY` | 필수 | vLLM 키 |
| `SLLM_UNDERSTAND_ADAPTER_VERSION` | 필수 | 배포한 질문 이해 어댑터 버전(응답 `adapter_version`) |
| `SLLM_EXPLAIN_ADAPTER_VERSION` | 필수 | 배포한 설명 어댑터 버전 |
| `SLLM_UNDERSTAND_MODEL` | 선택 | 기본 `fitch-understand` |
| `SLLM_EXPLAIN_MODEL` | 선택 | 기본 `fitch-explain` |
| `SLLM_UNDERSTAND_TIMEOUT_SEC` | 선택 | 기본 10 |
| `SLLM_EXPLAIN_TIMEOUT_SEC` | 선택 | 기본 30 |

값은 코드 · 문서 · 테스트 · 로그에 넣지 않는다. 키는 담당자에게 따로 받는다.

## 응답

필수 6키 `task, text, data, model, mode, latency_ms`와, 값이 있을 때만 `adapter_version`, `prompt_version`.

| 경우 | `data.status` | `text` | 모델 호출 |
|---|---|---|---|
| 정상(생성 태스크) | `ok` | 모델 답(`[F1]` 인용 포함) | 함 |
| 정상(질문 이해) | 없음. `data`가 이해 결과 6칸 | `null` | 함 |
| 근거 없음(`facts.items`가 빈 목록) | `insufficient_evidence` | 태스크별 정해진 문장 | 안 함 |
| 보류(형식 · 인용 · 잘림 검사에 걸림) | `held` + `hold_reason` | 정해진 문장(모델 글은 넣지 않음) | 함, 다시 생성하지 않음 |

- `status=ok`는 인용 형식이 맞다는 뜻이지 근거 충실도를 검증했다는 뜻이 아니다.
- `hold_reason`: `json_parse`, `schema_validation`, `citation_missing`, `unknown_citation`, `citation_format`, `empty_output`, `incomplete_output`(512토큰 잘림 등).
- 입력 오류 · vLLM 오류 · 시간 초과는 예외 `sllm.schema.SllmError`(`e.code`: `invalid_request`, `input_too_long`, `remote_error`, `generate_failed`, `timeout`).
- 서비스는 greedy(temperature 0)라 같은 입력으로 다시 부르면 같은 답이 나오므로, 검사에 걸려도 다시 생성하지 않는다.

### 정해진 문장

| 경우 | 문장 | 상태 |
|---|---|---|
| 근거 없음 · 성분 상담 | 이 성분의 해당 효능은 아직 확인된 논문 근거를 찾지 못했어요. 효과가 없다는 뜻은 아니에요. | 합의(2027-01-02) |
| 근거 없음 · 조합 설명 | 조합 · 규제 판정 결과를 받지 못해서 설명할 수 없어요. | **임시, 지인 · 소희 확인 전** |
| 근거 없음 · 실험 노트 | 실험 노트를 만들 자료를 받지 못했어요. | **임시, 지인 · 소희 확인 전** |
| 보류 · 질문 이해 | 질문을 정확히 이해하지 못했어요. 성분 이름과 궁금한 점을 넣어 다시 물어봐 주세요. | **임시, 지인 · 소희 확인 전** |
| 보류 · 설명 | 답을 검사하는 중 문제가 있어 보여 드리지 않았어요. 근거 자료를 직접 확인해 주세요. | **임시, 지인 · 소희 확인 전** |

## 시간과 동시 호출

- 태스크 상한(질문 이해 10초 · 설명 30초)과 `deadline_sec` 중 짧은 쪽이 기한이다. 기한은 요청을 받은 순간부터 잰다(`acall_sllm`은 스레드에 넘기기 전). 스레드 대기 · 동시 호출 대기 · 모델 호출 · 검사가 같은 기한을 쓴다.
- 스레드가 시작될 때 이미 기한이 지났으면 모델을 부르지 않고 `timeout`. 검사 중에 기한이 지나면 보류가 아니라 `timeout`.
- `acall_sllm`은 기한 + 0.5초까지만 기다린다. 기다림을 멈춰도 이미 시작한 스레드는 끝날 때까지 돌고 그 결과는 버린다.
- 동시에 vLLM을 부르는 수는 프로세스당 4개까지다(`MAX_CONCURRENCY`). 자리를 기한 안에 못 얻으면 `timeout`.
- `urllib` 제한은 소켓 단위라 기한을 조금 넘길 수 있다. 기한 뒤에 끝난 답은 돌려주지 않고 `timeout`을 낸다.
- 어댑터마다 백엔드 객체를 따로 두고 요청마다 설정을 바꾸지 않으므로, 동시에 들어온 요청의 모델 이름 · 답이 섞이지 않는다(테스트 `test_two_ingredients_at_once_do_not_mix`).

## 프롬프트 고정

`prompts.py`는 main-v0.3 학습 번들에 들어간 파일과 글자까지 같아야 한다. `tests/test_sllm_prompts_pin.py`가 줄바꿈을 LF로 맞춘 sha256을 비교한다. 프롬프트를 바꾸면 재학습한 어댑터와 함께 해시를 바꾼다.

## 파일

| 파일 | 역할 |
|---|---|
| `service.py` | 호출 함수(`call_sllm` · `acall_sllm`), 태스크별 어댑터 · 제한 시간, 보류 응답 |
| `dev2_adapter.py` | 데이터 담당 JSON 검사 · 변환 |
| `vocab.py` | 학습한 나라 · 제품 유형 · kind 표 |
| `prompts.py` | 프롬프트(prompt-v5, 학습 때와 같은 파일) |
| `generate.py` | 한 번 실행(메시지 만들기 → 모델 호출 → 검사 → 응답) |
| `backends.py` | 모델 호출(remote = OpenAI 호환, mock, hf) |
| `schema.py` | 입력 모양 검사, 출력 검사, 응답 6키, 정해진 문장 |

학습 · 진단 · 보고 코드는 여기에 두지 않는다.

## 다음에 넣을 검사(PR ②)

- 질문 이해의 나라 값 검사: 부정 표현("일본 말고 미국"), 원산지와 판매국 구분, 여러 나라 반례를 보완한 뒤 넣는다.
- 질문에 없는 성분 번호 검사: 데이터 담당 성분 사전(이름 · 별칭) 연결과 보조 규칙 확인 뒤 넣는다.

## 테스트

저장소 루트에서:

```bash
uv run --group dev pytest ml/tests/test_sllm.py ml/tests/test_sllm_service.py ml/tests/test_sllm_dev2_adapter.py ml/tests/test_sllm_prompts_pin.py
uv run --group dev ruff check ml/sllm ml/tests && uv run --group dev ruff format --check ml/sllm ml/tests
```

테스트는 가짜 요청과 가짜 vLLM 응답만 쓴다(실제 카드 · 어댑터 · 키 없음).
