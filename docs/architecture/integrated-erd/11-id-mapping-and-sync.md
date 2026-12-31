# 번호 연결과 적재·갱신·삭제·조회 흐름

> **통합 ERD v5, 2026-12-30.** PostgreSQL + pgvector 기준이다. 표 44개(참조 31 + 서비스 13)와 View 6개. 2026-12-31 공용 DB(기존 EC2)에 표를 만들고 성분·규제와 시장 데이터를 적재했다. 수출 예측 표(#219)는 아직 공용 DB에 없다. 논문은 적재 전이다. Neo4j는 고도화로 미뤘다.

## 같은 것을 가리키는 번호

| 번호 | 쓰는 표 |
|---|---|
| `ingredient_id` | ingredient, 별칭, 규제, paper_ingredient, bench_items |
| `paper_id` | paper, paper_ingredient, paper_chunk, ingredient_pair_evidence |
| `country_code`, `product_type_code` | 시장·상품 표, projects |

DB가 하나라서 외래 키로 막는다. 별도 동기화 작업은 없다. `chat_messages` 등의 근거 번호(JSON)는 외래 키가 없다.

## 적재

1. `pipeline_run`에 실행 기록을 만든다.
2. 부모 표부터 임시 표에 `COPY`한 뒤 UPSERT한다. 데이터 1종이 한 트랜잭션이다.
3. 논문은 `paper` → `paper_ingredient` → `paper_chunk` 순서다.
4. 조각은 논문 단위로 교체한다(기존 조각 삭제 후 새 조각 입력, 설계안).

## 갱신

- 원본 XML이 바뀐 논문: `source_sha256`이 다르면 그 논문의 조각을 다시 만든다.
- 임베딩 모델이 바뀌면: 전체 조각을 다시 임베딩한다. 차원이 바뀌면 마이그레이션이 필요하다.
- 합쳐진 성분: `ingredient_merge`에 남기고, 옛 번호를 쓰는 행(`bench_items` 등)을 먼저 옮긴다.
- 사라진 규제 조항: `is_current=false`로 바꾼다.

- 수출 예측: 고치지 않고 새 묶음을 더한다([23번 문서](23-export-forecast-contract.md)).

## 삭제

- 철회된 논문: `review_status=retracted`로 남기고 조각은 지운다(적재 코드가 한다).
- 논문 행을 지우면 조각은 함께 지워진다(`ON DELETE CASCADE`). 성분 연결이 있으면 먼저 지워야 한다.
- 탈퇴: Django가 회원의 프로젝트와 기록을 함께 지운다.

## 조회(논문 검색)

질문을 저장 때와 같은 모델·차원으로 임베딩한 뒤 가까운 조각을 찾는다. 아래 SQL은 빈 로컬 DB에서 실행되는 것만 확인했다. `:q`는 질문 벡터, `:ids`는 성분 번호 목록이다.

```sql
SELECT c.paper_id, p.title, c.text_ko, c.embedding <=> :q AS distance
FROM paper_chunk c
JOIN paper p USING (paper_id)
WHERE p.review_status <> 'retracted'
  AND c.embedding IS NOT NULL
  AND EXISTS (SELECT 1 FROM paper_ingredient i
              WHERE i.paper_id = c.paper_id AND i.ingredient_id = ANY (:ids))
ORDER BY distance
LIMIT 5;
```

성분 조건을 함께 걸면 HNSW 인덱스 결과가 요청보다 적게 나올 수 있다. 실제 데이터로 확인해야 한다.

## 검사

| 검사 | 기준 |
|---|---|
| 조각 없는 논문 | 대상 목록 안에서 0편 |
| 철회 논문의 조각 | 0개 |
| 임베딩 모델 | 한 가지 |
| 다시 적재 | 행 수가 그대로 |
