# 두 DB의 ID 연결과 동기화

> **통합 ERD 확정본 v4, 2026-12-30.** 나지인·박소희의 최신 전처리 결과와 검토 의견을 반영했다. 서비스 DB에는 아직 만들거나 적재하지 않았다. v3 DDL은 박소희가 임시 PostgreSQL 17에서 실행해 성공했고, v4에서 더한 `ingredient_merge` 표와 Cypher는 실행 전이다. Neo4j 부분은 강민지 확인 전이다.

## 결론

**PostgreSQL에 먼저 넣고, 배치 작업이 Neo4j를 맞춘다.** 두 DB에 동시에 쓰지 않는다.

| 방식 | 장점 | 단점 | 판단 |
|---|---|---|---|
| PostgreSQL → 배치 → Neo4j | 기준이 하나고 언제든 다시 만들 수 있다 | 잠깐 버전이 다를 수 있다 | **선택** |
| 두 DB에 동시에 쓰기 | 바로 반영된다 | 한쪽만 실패하면 어긋나고 기준이 없다 | 제외 |
| CDC나 메시지 브로커 | 실시간에 가깝다 | 주 1회 갱신에는 서버와 관리가 과하다 | 제외 |

## 같은 것을 가리키는 번호

| PostgreSQL | Neo4j |
|---|---|
| ingredient.ingredient_id | Ingredient.ingredient_id |
| paper.paper_id | Paper.paper_id |
| ingredient_pair_evidence.evidence_id | PAIR_EVIDENCE.evidence_id |

세 번호는 전처리에서 정해지고 다시 실행해도 같다. Neo4j 내부 번호는 저장하지 않는다. 두 DB 사이에는 FK가 없으므로 아래 검사로 대신한다.

## 동기화 순서

1. PostgreSQL 적재가 성공하면 `pipeline_run`에 `stage=graph_sync` 행을 만든다.
2. `paper.abstract_sha256`과 `Paper.abstract_sha256`을 비교해 새 논문과 바뀐 논문만 고른다.
3. 초록은 S3의 `paper.csv`에서 읽는다. 해시가 PostgreSQL과 다르면 멈춘다.
4. HTML 태그를 지우고 조각과 벡터를 먼저 다 만든다. 여기서 실패하면 Neo4j는 그대로다. 초록 15,602개 중 9,841개에 `<` 기호가 있어 태그 정리가 필요하다.
5. `GraphVersion`을 `updating`으로 바꾸고 나눠서 넣는다.
6. 개수와 번호를 검사하고, 통과하면 `ready`로 바꾼다.

## 검사

| 검사 | 기준 |
|---|---|
| 논문 수 | PostgreSQL에서 철회되지 않은 논문 수와 같다 |
| 성분 수 | paper_ingredient와 pair_evidence에 나온 성분 수와 같다 |
| 관계 수 | 두 표의 행 수와 같다(철회 논문 제외) |
| 조각 없는 논문 | 0편 |
| PostgreSQL에 없는 번호 | 0개 |
| 초록 해시 | 모두 같다 |

## 바뀌거나 사라진 자료

- **초록이 바뀐 논문:** 조각을 지우고 다시 만든다. 한 트랜잭션으로 처리한다.
- **철회된 논문:** PostgreSQL은 `review_status=retracted`로 남기고, Neo4j에서는 논문과 조각, 그 논문을 가리키는 PAIR_EVIDENCE를 지운다.
- **사라진 규제 조항:** `is_current=false`로 바꾼다. 그래프와는 관계없다.
- **합쳐진 성분:** PostgreSQL에서 옛 번호가 `ingredient_merge`로 옮겨지면, Neo4j에서는 옛 노드를 지우고 새 번호로 관계를 다시 만든다.
- **승인이 취소된 근거:** 두 DB에서 모두 지운다. 기록은 전처리 파일에 남는다.

## 실패와 버전 차이

- 실패한 묶음부터 다시 실행한다. `MERGE`와 해시 비교 덕분에 여러 번 실행해도 늘어나지 않는다.
- 재시도는 `attempt`를 올려 기록한다. 세 번 실패하면 멈추고 알린다.
- FastAPI는 `GraphVersion.graph_sync_run_id`가 PostgreSQL의 마지막 성공 실행과 같은지 본다.
- 상태가 `updating`이면 논문 검색만 "잠시 후 다시"로 안내한다. 성분, 규제, 시장 화면은 계속 동작한다.
- `ready`인데 번호가 다르면 이전 그래프로 답한다. 이때 논문 번호를 PostgreSQL에서 다시 확인하고, 없거나 철회된 논문은 뺀다.
- 그래프가 망가지면 비우고 PostgreSQL과 S3 파일로 다시 만든다.
