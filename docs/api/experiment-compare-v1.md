# A/B 실험 비교 계산 v1 (TL-14)

두 노트의 저장된 snapshot과 평가 수를 받아 성분 차이와 긍정 응답률을 계산한다. **저장하지 않는다.**
A/B 결과 저장(`lab_ab_tests`)과 소유권 확인은 Django 저장 API가 한다.

## 부르는 법 (Django)

```python
from ai_gateway.client import AiServerError, compare_experiments

result = compare_experiments(
    note_a.snapshot,
    note_b.snapshot,
    eval_total_a=1000,
    positive_a=30,
    eval_total_b=1000,
    positive_b=45,
)
```

- 내부 주소: `POST /internal/experiments/compare` (`X-Internal-Key` 필요)
- 평가 수는 0 이상의 정수이고 긍정 ≤ 전체다. 어기면 422이며 `AiServerError`가 난다.
  사용자에게 알려 줄 문구가 필요하면 저장 API에서 먼저 검사한다.
- snapshot에서 `bench`, `bench_ph`, `conditions`만 읽는다.

## 결과

```json
{
  "only_a": ["FC-ING-000003"],
  "only_b": ["FC-ING-000004"],
  "changed": [{"ingredient_id": "FC-ING-000001", "a_percent": 1.0, "b_percent": 1.5}],
  "ph_a": 5.5,
  "ph_b": 6.0,
  "a_rate_pct": 3.0,
  "b_rate_pct": 4.5,
  "difference_pp": 1.5,
  "comparable": true,
  "reason": null,
  "higher": "b",
  "warnings": []
}
```

| 값 | 뜻 |
|---|---|
| `only_a`, `only_b` | 한쪽 실험대에만 있는 성분 |
| `changed` | 양쪽에 있지만 함량이 다른 성분. `null`은 함량 미정 |
| `a_rate_pct`, `b_rate_pct` | 긍정 응답률(%). 소수 둘째 자리 반올림. 전체가 0명이면 `null` |
| `difference_pp` | 반올림한 응답률의 B − A (%p) |
| `comparable`, `reason` | 한쪽이라도 평가가 0명이면 `false`, `"no_evaluation"` |
| `higher` | `"a"`, `"b"`, `"tie"`, 비교 불가면 `null` |
| `warnings` | 두 snapshot의 개발 조건이 다를 때 안내 문구 |

## 하지 않는 것

- 어떤 성분 때문에 차이가 났는지, 통계적으로 의미가 있는지 판단하지 않는다.
- C 초안은 만들지 않는다(별도 작업). 동률이거나 비교할 수 없으면 자동으로 만들지 않는다.

## 정해야 할 것

- 평가 인원이 적을 때(0명 초과) "평가 부족"으로 볼 기준. 지금은 0명만 구분한다.
