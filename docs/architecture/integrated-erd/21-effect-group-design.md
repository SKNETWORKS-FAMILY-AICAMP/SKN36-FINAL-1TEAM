# v5 초안: 효능과 성분 계열 규칙

> v4 에 효능과 계열 규칙을 더한 초안이다. 반영한 파일은 19번(DDL), 20번(Cypher), 이 문서다.
> 01~10번 문서와 그림은 아직 v4 그대로다. Neo4j 구성은 박소희가 정한다.

## 왜 더하나

v4 그래프는 승인된 조합 근거가 0건이면 성분끼리 이어지는 관계가 없어 논문 검색에만 쓸 수 있다.
효능과 계열을 더하면 다음 두 가지를 그래프로 따라갈 수 있다.

- 성분 → 효능 → 근거 논문
- 성분 → 계열 → 규칙 → 계열 → 성분

## 그래프

```mermaid
flowchart LR
  Paper -->|RETRIEVED_FOR| Ingredient
  Paper -->|HAS_CHUNK| PaperChunk
  Ingredient -->|HAS_EFFECT| Effect
  Ingredient -->|IN_GROUP| IngredientGroup
  IngredientGroup -->|RULE_CAUTION / RULE_SYNERGY| IngredientGroup
  Ingredient -.->|PAIR_EVIDENCE| Ingredient
  GraphVersion
```

| 추가 | 속성 | 원본 표 |
|---|---|---|
| Effect | effect_code | effect |
| IngredientGroup | group_code | ingredient_group |
| HAS_EFFECT | evidence_id, paper_id, has_human_terms, is_review | ingredient_effect_evidence |
| IN_GROUP | 없음 | ingredient_group_member |
| RULE_CAUTION, RULE_SYNERGY | rule_id, severity, grade | ingredient_group_rule |

근거 문장과 규칙 문구는 PostgreSQL 에만 두고 번호로 읽는다.
성분 노드는 논문 연결, 효능 근거, 계열 소속 중 하나라도 있는 성분을 만든다.

## 효능 코드

| 코드 | 이름 | 후보 문장에서 |
|---|---|---|
| pigmentation | 색소침착·미백 | 있음 |
| antioxidant | 항산화 | 있음 |
| inflammation | 염증 완화 | 있음 |
| acne | 여드름 | 있음 |
| wrinkles | 주름 | 있음 |
| hydration | 보습 | 있음 |
| barrier | 피부 장벽 | 있음 |

일본처럼 미백·주름 표현에 승인이 필요한 나라가 있으므로, 효능이 있다고 광고에 써도 된다는 뜻은 아니다.

## 승인 방법 (사람이 직접)

| 대상 | 파일 | 후보 | 승인할 때 확인 |
|---|---|---:|---|
| 계열 소속 | `ingredient_preprocessing/config/ingredient_group_candidates.csv` | 파일 참고 | 그 성분이 정말 그 계열인지. `ingredient_id` 가 빈 행은 승인하지 않는다 |
| 계열 규칙 | 데이터 폴더 `전처리/combo_rule_candidates.csv` | 18 | 문구와 출처. 양쪽 계열에 승인된 성분이 있어야 적재 |
| 효능 문장 | 데이터 폴더 `전처리/paper_efficacy_candidates.csv` | 541 | 그 성분을 시험해 좋아졌다는 결과인지 |

- `approve` 칸에 `Y` 또는 `N` 을 적는다. 비어 있으면 적재하지 않는다.
- 효능 후보에 코드가 여러 개인데 일부만 맞으면 `Y` 대신 맞는 코드만 적는다(`pigmentation|antioxidant`).
- 비교·대조 물질로만 나온 성분, 부정 결과, 다른 연구를 인용한 문장은 `N` 이다. `context_flags`, `negation_present` 열을 먼저 본다.
- 후보 문장에는 대조군으로만 언급된 성분이 섞여 있다(예: 코직산을 기준 물질로 쓴 문장). 일괄 승인하지 않는다.
- 계열 소속 목록은 AI 가 일반 지식으로 만든 초안이다. 정유는 대표 성분만 넣어 완전하지 않다.

## 조회

```cypher
// 원하는 효능의 성분과 근거 수
MATCH (i:Ingredient)-[x:HAS_EFFECT]->(:Effect {effect_code: $effect})
RETURN i.ingredient_id, count(DISTINCT x.paper_id) AS papers,
       count(DISTINCT CASE WHEN x.has_human_terms THEN x.paper_id END) AS human_papers
ORDER BY human_papers DESC, papers DESC LIMIT 20
```

```cypher
// 고른 성분끼리의 계열 규칙
MATCH (a:Ingredient)-[:IN_GROUP]->(ga)-[r:RULE_CAUTION|RULE_SYNERGY]->(gb)<-[:IN_GROUP]-(b:Ingredient)
WHERE a.ingredient_id IN $ids AND b.ingredient_id IN $ids AND a <> b
RETURN a.ingredient_id, b.ingredient_id, type(r), r.rule_id, r.severity, r.grade
```

결과가 없다는 것은 "그래프에 없음"이지 효과가 없거나 함께 써도 안전하다는 뜻이 아니다.

## 아직 없는 것

- 다섯 표의 적재 코드와 그래프 동기화 코드
- 효능 이름 합의(화면 표기)
