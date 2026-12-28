# 성분 관계 조회 (TL-16)

`ingredient_graph.py`의 `IngredientGraph(driver).find(query)`가 Neo4j에서 관계를 찾아 `relations`를 돌려준다. 입력과 출력은 `lab_tools.py`의 `EvidenceQuery`, `GraphRelation`이다. 규제(TL-04)와 조합(TL-13)에만 넘기고 일반 상담에는 쓰지 않는다.

| `kind` | `path` | `rule_ids` | `source_ids` |
|---|---|---|---|
| `efficacy` | 성분 → 효능 | 없음 | 논문 번호 최대 3개. 앞선 근거(`evidence_rank` 1·2)가 없으면 효능을 정한 기준 이름 |
| `group` | 성분 → 성분 그룹 | `G-AHA` 등 | 규칙 번호 |
| `conflict` · `synergy` | 성분 → 그룹 → 그룹 → 성분 | `X02` 등 | 규칙 번호 |
| `paper_synergy` | 성분 → 성분 | 없음 | 논문 번호 |
| `regulation` | 성분 → 규제 번호 → 관할 | 없음 | `sources`의 번호 |

- **판정하지 않는다.** 규제 한도·조건은 `reg_id`로, 규칙의 문구·심각도·근거 등급은 `rule_id`로 PostgreSQL 원본 표에서 읽어 판단한다.
- **관계가 없어도 안전하거나 허용된다는 뜻이 아니다.** 성분에 연결되지 않은 규제가 있으므로 "확인 필요"로 답한다.
- 성분이나 국가가 그래프에 없으면 `GraphDataMissing`으로 멈춘다. 빈 결과가 "충돌 없음"으로 읽히지 않게 한다.
- `paper_synergy`에는 세포 시험이 많다. 사람 피부에서 확인한 효과로 말하지 않는다.

## API

`POST /api/ingredients/relations` — 요청은 `EvidenceQuery`, 응답은 `{"relations": [...]}`이다.

| 상황 | 응답 |
|---|---|
| 관계를 찾음, 또는 관계가 없음 | `200` (없으면 빈 목록) |
| 성분이나 국가가 그래프에 없음 | `404` |
| 요청 형식이 다름 | `422` |
| Neo4j 연결이 끊기거나 조회가 오래 걸림 | `500`. 끊기면 약 3초 다시 시도한 뒤 답한다 |

저장소 루트에서 실행한다. `NEO4J_URI`, `NEO4J_USER`, `NEO4J_PASSWORD`가 필요하고, 하나라도 없거나 연결되지 않으면 서버가 켜지지 않는다. 필요한 관계가 통째로 빠진(적재가 덜 된) Neo4j에서도 켜지지 않는다.

```bash
uv run --group backend --with "neo4j>=5.26,<6" uvicorn backend.app.ai.ontology.api:create_app --factory --host 127.0.0.1 --port 8005
```

랩실 서버에는 `FITCH_TL16_URL=http://127.0.0.1:8005/api/ingredients/relations`를 넣는다. 공통 앱에서 쓰는 방법은 [백엔드 README](../../../README.md)의 "참조 자료 API"에 있다. 따로 켜면 부르는 쪽을 확인하지 않으므로 외부에 열지 않는다.
