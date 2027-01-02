# 규제 판정(TL-04)과 광고 표현 검사(TL-05) v1

이슈: #172. 2027-01-03에 박소희 님과 형식을 확정했다. TL-04는 판정 함수·조회 API·"규제 판정" 탭까지 있고, Agent(`graph.py`)에는 아직 연결하지 않았다. TL-05는 형식만 정했다.

## TL-04 규제 판정

| 부르는 쪽 | 쓰는 것 |
|---|---|
| 화면 | `GET /api/projects/{id}/regulations/?ingredient_id=FC-ING-000044&ingredient_id=...` |
| Django | `GET /internal/regulations?country=FR&ingredient_id=...` (`X-Internal-Key`) |
| Agent | `check_regulations(conn, country, ingredient_ids)` (`backend/app/domains/regulations/check.py`) |

- 국가는 저장된 프로젝트 조건을 쓴다. 성분은 한 번에 100개까지다.
- 물어본 순서와 번호 그대로 돌려준다. 같은 번호를 두 번 보내면 한 번만 답한다.
- 읽기만 하고 저장하지 않는다.

```json
{
  "country_code": "FR",
  "items": [
    {
      "ingredient_id": "FC-ING-000044",
      "decision": "restricted",
      "limit_exceeded": null,
      "facts": [
        {
          "fact_id": "regulation:예시",
          "kind": "regulation",
          "value": "유럽연합 허용 목록(Annex V #3) · 최대 농도: 0,5 % (acid)",
          "source_ids": ["예시"],
          "as_of_date": "2026-12-17"
        }
      ],
      "reasons": ["한도 초과 여부는 확인하지 않았어요. 한도와 배합 농도를 직접 비교해 주세요."],
      "as_of_date": "2026-12-17"
    }
  ],
  "sources": [{"source_code": "예시", "name": "예시", "provider": "예시", "reference_url": null, "allow_display": null}]
}
```

| 칸 | 설명 |
|---|---|
| `decision` | 아래 네 값 중 하나 |
| `limit_exceeded` | 지금은 항상 `null`. 한도가 문장이라 비교하지 않았다는 뜻이다. **"초과 아님"으로 보여 주지 않는다** |
| `facts` | 출처가 있는 조항. `source_ids`는 `sources`의 `source_code`다 |
| `reasons` | 출처가 없는 사유 |
| `as_of_date` | 조항 중 가장 오래된 기준일. 기준일을 모르는 조항이 하나라도 있으면 `null`이다. 연도만 있는 자료도 있다 |

### 판정 규칙

한 성분에 조항이 여러 개일 수 있어 모두 본 뒤 하나로 정한다. 위에서부터 먼저 맞는 것을 쓴다.

| 조건 | `decision` | 화면 |
|---|---|---|
| 조항이 없음 | `needs_verification` (사유: 조항 없음) | 확인 필요 |
| 확정할 수 없는 조항(`needs_verification`)이 하나라도 있음 | `needs_verification` | 확인 필요 |
| 금지 조항과 제한·허용 조항이 함께 있음 | `needs_verification` | 확인 필요 |
| 모두 금지 조항 | `prohibited` | 사용 금지 |
| 제한 조항이 있음 | `restricted` | 사용 제한 |
| 모두 허용 목록 | `allowed` | 허용 목록 · 조건 확인 |

- 성분 번호를 찾지 못했거나 규제 자료가 없는 국가(한국 등)도 오류가 아니라 `needs_verification`과 사유로 답한다.
- 후보 추천에서는 `prohibited`만 뺀다. `restricted`와 `needs_verification`은 사유를 붙여 보여 준다.
- 제품 유형, 사용 부위, 씻어 내는지는 판정에 쓰지 않는다. 적용 범위가 적힌 조항은 `facts`에 그대로 보여 준다.
- 조건 원문(`conditions`)은 응답에 넣지 않고, 있으면 `reasons`에 알린다.
- `facts`에는 일본·아세안 자료의 한도와 적용 범위 표현이 들어 있다. 외부 모델(OpenAI)에 보내지 않는다.

### 오류

| 상황 | FastAPI | Django |
|---|---|---|
| 요청 값이 틀림 | 422 | 400 |
| 규제 자료를 읽지 못함 | 503 | 502와 `detail` 안내 문장 |

화면은 읽지 못한 경우를 "확인 필요" 배지로 보여 주지 않고 따로 안내한다.

## TL-05 광고 표현 검사 (구현 전)

별도 주소 없이 함수로 부른다. 검사 대상은 생성된 마케팅 문구이고, 사용자가 문구 검사를 부탁할 때도 같은 함수를 쓴다.

| 칸 | 설명 |
|---|---|
| `status` | 걸린 표현이 있으면 `confirmed`, 없으면 `needs_verification` |
| `matches` | 걸린 표현 목록. `expression`, `rule_id`, `kind`, `message`, `source_ids` |
| `reasons` | 출처가 없는 사유. 걸린 것이 없어도 "문제 없음"으로 보여 주지 않는다 |

## 테스트

```powershell
uv run --only-group backend-test --with pytest python -m pytest backend/tests/test_regulation_check.py -q
```

`FITCH_TEST_READER_URL`에 성분과 규제를 적재한 로컬 DB의 읽기 전용 주소를 넣으면 DB 테스트도 돈다.
