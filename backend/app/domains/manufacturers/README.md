# 제조사 추천 API (TL-09)

담당: 강민지. 관련 이슈: #77, #93 (요구사항 UI-32, UI-33, UI-16)

기획 조건으로 제조사 후보를 비교하고 문의 초안을 만든다. 비교는 규칙 코드가 하며, 공개되지 않은 값은 `확인 필요`로 돌려준다.

PostgreSQL의 `manufacturers` 표를 읽는다. 표 정의는 `data/pipelines/db_design/schema_spec.py`, 적재는 `data/pipelines/preprocessing/load_postgres.py`에 있다.

## 실행

참조 데이터가 적재된 PostgreSQL 주소를 `FITCH_DATABASE_URL`에 지정하고 저장소 맨 위 폴더에서 실행한다. 로컬 DB를 만드는 방법은 [전처리 README](../../../../data/pipelines/preprocessing/README.md)에 있다. `http://127.0.0.1:8004/docs`에서 직접 불러 볼 수 있다.

```powershell
$env:FITCH_DATABASE_URL = "postgresql://postgres:localtest@127.0.0.1:55432/fitch"
uv run --group backend uvicorn backend.app.domains.manufacturers.api:create_app --factory --host 127.0.0.1 --port 8004
```

DB 없이 형식만 볼 때는 가상 업체 샘플로 켠다. 가상 업체 9곳(제조사 7곳, 중개 업체 1곳, 확인 필요 1곳 · `data/fixtures/manufacturers/sample_manufacturers.json`)을 쓴다.

```powershell
uv run --group backend uvicorn backend.app.domains.manufacturers.api:create_sample_app --factory --host 127.0.0.1 --port 8004
```

- 응답의 `data_mode`는 실제 자료면 `recorded`, 가상 업체면 `sample`이다. 화면은 `sample`일 때 시연용이라고 표시한다.
- 서버를 켤 때 표를 한 번 읽는다. DB를 다시 적재하면 서버도 다시 켠다.
- `vendor_type` 열이 있는 DB가 필요하다. 이 열은 2026-12-23에 추가돼 `fitch_db_2026-12-22.dump`로 만든 DB에서는 `column "vendor_type" does not exist` 오류로 켜지지 않는다. 데이터 담당자(강민지)에게 `FITCH_DB덤프_2026-12-26_v6.zip`이나 그 뒤에 만든 파일을 받아 다시 만든다.
- DB 주소가 없거나, 표에 제조사가 없거나, 값의 형식이 맞지 않으면 서버가 켜지지 않는다. 샘플로 대신 켜지 않는다.
- 팀 공유용 DB(v6)는 업체명을 `제조사 A`처럼 가리고 문의 주소를 `비공개`로 바꾼 것이다. 이때 응답의 `official_inquiry_url`은 `null`이고, 화면은 문의 페이지 열기를 숨긴다. `비공개`가 아닌 잘못된 주소는 서버가 켜지지 않는다.
- 가리지 않은 DB를 쓰면 응답에 실제 업체명이 들어 있다. 문서·PR·시연 자료에 옮길 때는 이름을 가린다.

## API

| 주소 | 하는 일 |
|---|---|
| `POST /api/manufacturers/recommendations` | 조건 버전과 조건으로 제조사 목록(`candidates`)과 중개·협업 파트너 목록(`partners`) 만들기 |
| `POST /api/manufacturers/recommendations/review` | 추천을 만든 조건과 지금 조건을 비교해 재검토 여부와 바뀐 항목 돌려주기 |
| `POST /api/manufacturers/inquiry-drafts` | 고른 제조사나 파트너에 보낼 문의 제목·본문과 공식 문의 페이지 주소(가린 DB에서는 `null`) |

추천 요청 예시(조건 형식은 프로젝트 조건과 같다. 예산 단위는 만원):

```json
{
  "condition_version": 1,
  "conditions": {"market_country": "JP", "product_type": "세럼", "quantity": 500, "budget": 1000, "launch_date": "2027-06-01"}
}
```

재검토 요청은 `recommended`(추천을 만든 조건)와 `current`(지금 조건)에 위 형식을 각각 넣는다. 문의 초안 요청은 위 형식에 `manufacturer_id`와 `product_name`을 더한다.

## 비교 규칙

| 항목 | 규칙 |
|---|---|
| 추천 대상 | `candidates`에는 `vendor_type`이 `제조사`인 곳만 넣는다. `중개·협업`은 `partners`에 따로 넣고, `확인 필요`·`제조업 아님`은 넣지 않는다 |
| 파트너 (`partners`) | 비교 항목과 순서는 제조사와 같다. 직접 만들지 않을 수 있다는 이유와 `실제로 생산하는 제조사` 확인 항목을 더한다. 화면에서도 제조사와 구역을 나누고 제조사라고 부르지 않는다 |
| 확인 전 MOQ | `moq_condition`이 `[MOQ는 확인 전 공개값]`으로 시작하면 수량과 관계없이 `확인 필요`로 두고 이유에 알린다 |
| MOQ (`moq_status`) | 희망 수량이 공개 MOQ 이상이면 `충족`, 적으면 `미충족`, 둘 중 하나라도 없으면 `확인 필요`. 공식 페이지의 MOQ가 서로 다른 곳(`MOQ 확인 필요`로 시작)은 공개하지 않은 곳과 `reasons`로 구분한다 |
| MOQ 적용 조건 | `moq_condition`에 용량(ml)이 있으면 희망 수량이 `public_moq`(공개된 가장 작은 수량) 이상이어도 `확인 필요`. 그보다 적으면 모든 용량의 MOQ를 공개한 곳(`용량별`로 시작)은 `미충족`, 일부 용량만 공개한 곳은 `확인 필요`로 두되 순서를 맨 뒤로 보낸다. 표에 용량별 MOQ 자료를 따로 넣지 않으므로, 희망 용량에 맞는 수량을 확인하라고 `reasons`에 알린다. 용기·처방 등 다른 조건은 판정을 바꾸지 않고 `reasons`와 `items_to_confirm`에 알린다 |
| MOQ의 제형 | `moq_condition`이 `토너·앰플·세럼 기준`처럼 제형으로 시작하고 고른 제품 유형이 거기에 없으면, 그 MOQ는 다른 제형의 수량이므로 `확인 필요`로 두고 이유에 알린다. 희망 수량이 그 MOQ보다 적은 곳은 순서를 맨 뒤로 보낸다 |
| 판매 국가 | 서비스 대상 15개국만 받는다. 다른 국가는 422다 |
| 제품 유형 | 공개된 가능 제형에 같은 이름이 있으면 `확인`, 없으면 `확인 필요`. 공개한 제형에 없는 곳과 제형을 공개하지 않은 곳은 `reasons`와 응답의 `formulations`(공개하지 않으면 `null`)로 구분한다. '토너패드'는 토너로 보지 않는다. 세럼은 자료에서 에센스·앰플만 적힌 곳도 포함하므로 `reasons`에 '세럼(에센스·앰플 포함)'으로 적는다 |
| 제조업 등록·CGMP | 식약처 명단에서 확인된 곳만 `확인`. 나머지는 '없음'이 아니라 `확인 필요` |
| 단가·납기 | 공개 자료가 없어 항상 `확인 필요`. 예산·출시일은 순서에 쓰지 않고 문의 초안과 확인 항목에 넣는다 |
| 순서 (제안) | 희망 수량이 공개된 가장 작은 수량보다 적은 곳은 맨 뒤. 나머지는 제품 유형 확인 → MOQ 충족 → 공개 MOQ나 소량 생산 안내 있음 → CGMP 확인 → 공개 MOQ가 작은 곳 순 |

- MOQ 미충족인 곳도 빼지 않고 뒤에 보여 준다.
- 소량 생산 안내만 있고 MOQ 숫자가 없는 곳은 `충족`으로 보지 않고 `확인 필요`로 둔다. 응답의 `small_batch_notice`가 `true`이며, 화면은 `moq_condition` 문구를 해석하지 않고 이 값을 쓴다.
- `moq_condition` 앞의 내부 메모(`[… false는 모름]`, `[MOQ는 확인 전 공개값]`)는 빼고 돌려준다.
- 판매 국가는 제조사별 수출 자료가 없어 비교하지 않고 문의 초안에서 물어본다.

## 재검토와 갱신

- 조건 값이 하나라도 바뀌면 `needs_review`가 `true`이고, `changed_items`에 바뀐 항목의 전후 값이 있다.
- 버전만 오르고 값이 같으면(바꿨다가 되돌린 경우) 재검토가 필요 없다고 본다.
- 갱신은 사용자가 요청할 때 새 조건 버전으로 추천을 다시 부른다. 자동으로 다시 만들지 않는다.
- 조건 버전이 거꾸로 가거나, 같은 버전인데 조건이 다르면 422다.

## 문의 초안

- 파트너에게 보내는 초안에는 실제로 생산하는 제조사를 묻는 질문을 맨 앞에 더한다.
- 비어 있는 조건은 `미정`으로 적는다. 전화·이메일은 돌려주지 않으며 발송하거나 발송 여부를 기록하지 않는다.
- 복사, 문의 페이지 열기, 메일 앱 열기는 화면에서 한다. 메일 앱은 받는 사람을 비워 둔다.

## 남은 일

- `small_batch_notice`는 표의 `moq_condition`이 `소량 안내 있음`으로 시작하는지로 정한다. 전처리 문구가 바뀌면 값이 달라지므로 실데이터 테스트로 확인한다. 표에 전용 열을 둘지는 ERD를 확정할 때 정한다.
- 추천·초안 저장(`manufacturer_matches`)과 기준 문서 연결: 서비스 표 ERD가 확정된 뒤 문서 저장 담당과 형식을 맞춘다. 지금은 저장하지 않는다.
- 희망 성분과 추가 요구사항은 프로젝트 조건에 칸이 없어 초안에 넣지 않았다.

## 검증

```powershell
uv run --group backend-test pytest backend/tests/test_manufacturer_api.py
uv run ruff check backend
uv run ruff format --check backend
```
