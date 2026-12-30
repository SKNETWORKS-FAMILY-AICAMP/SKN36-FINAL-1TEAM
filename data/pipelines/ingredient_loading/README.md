# 성분·규제·광고·Trends·참고 제품 적재

[전처리 결과](../ingredient_preprocessing/README.md)를 통합 ERD v5의 PostgreSQL 표에 넣는다. 논문(`paper`, `paper_ingredient`,
`paper_chunk`)은 논문 담당이 따로 적재한다.

## 실행

저장소 루트에서 실행한다. 먼저 [마이그레이션](../../../web/refdata/README.md)을 적용한다. 공통 표
(`country`, `product_type`, `jurisdiction`)의 값은 마이그레이션이 넣는다.

```powershell
pip install "psycopg[binary]>=3.2,<4"
```

```powershell
$env:DATABASE_URL = "postgresql://<사용자>:<비밀번호>@<호스트>:<포트>/<DB>"
```

```powershell
python -m data.pipelines.ingredient_loading.run_load --data-root $env:FITCH_INGREDIENT_ROOT
```

접속 계정은 `fitch_loader` 역할이면 된다. `--only ingredient regulation`처럼 골라 넣을 수 있다. 순서는
`ingredient` → `regulation` → `ad_rule` → `trend` → `reference_product`다.

## 동작

- 데이터 1종이 한 트랜잭션이다. 실패하면 그 데이터만 되돌리고 `pipeline_run`에 `failed`를 남긴다.
- 직전에 성공한 것과 입력 파일이 같으면 건너뛴다.
- 값이 바뀐 행만 고친다. 검색 관심도는 요청 묶음 단위로 교체한다.
- 사라진 규제 조항은 `is_current=false`, 승인이 취소된 광고 규칙은 삭제한다.
- 성분에 연결되지 않은 규제 조항은 넣지 않는다.
- `moisturizer`를 크림으로 볼지 합의 전이라 `product_type_code`를 비운다.
- 이용 허용 여부(`allow_*`)는 식약처 두 자료만 `true`이고 나머지는 NULL(미확인)이다.

## 확인한 결과 (2026-12-30, 로컬 pgvector PostgreSQL 17)

| 표 | 행 |
|---|---|
| ingredient / ingredient_merge / ingredient_alias | 26,616 / 17 / 11,059 |
| ingredient_regulation | 17,280 |
| ad_expression_rule | 89 |
| search_interest | 14,464 |
| reference_product / reference_product_ingredient | 337 / 8,716 |

## 아직 없는 것

- 이미 DB에 있는 성분을 나중에 합치는 처리(감지하면 멈춘다)
- 스케줄러·S3 연동(공통 파이프라인 담당과 규격 합의 전)

## 테스트

```powershell
python -m pytest data/pipelines/ingredient_loading/tests -q
```
