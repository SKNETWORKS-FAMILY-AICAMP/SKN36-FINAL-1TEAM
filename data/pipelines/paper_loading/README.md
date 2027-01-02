# 논문 적재

논문 담당자가 전달한 파일을 통합 ERD v5의 `paper`, `paper_chunk`, `paper_ingredient`, `paper_card`에 넣는다. 수집, 선별, 번역, 임베딩은 전달 전에 끝나 있다.

## 실행

저장소 루트에서 실행한다. [마이그레이션](../../../web/refdata/README.md)이 `refdata.0006`까지 적용돼 있어야 한다. 공용 DB에 접속하는
방법은 [EC2 공용 PostgreSQL](../../../docs/architecture/ec2-postgresql.md)에 있다.

```powershell
pip install "psycopg[binary]>=3.2,<4"
```

```powershell
$env:DATABASE_URL = "postgresql://<사용자>:<비밀번호>@<호스트>:<포트>/<DB>"
```

```powershell
python -m data.pipelines.paper_loading.run_load --data-root <전달받은 폴더>
```

`--data-root`에는 `paper_2442.csv`, `paper_chunk.csv.gz`, `paper_ingredient.csv`가 있어야 한다. 성분(`ingredient`)이 먼저 적재돼 있어야 한다. 접속 계정은 `loader_app`(`fitch_loader` 역할)이면 된다.
덤프 파일과 `옮기기.sql`은 쓰지 않는다. 저장소에는 데이터를 넣지 않는다.

정리 카드(`paper_card`)는 따로 넣는다. 마이그레이션이 `refdata.0008`까지 적용돼 있고 논문 조각과 성분이 먼저 적재돼 있어야 한다. 폴더에는 `cards.csv`만 있으면 된다.

```powershell
python -m data.pipelines.paper_loading.run_load --data-root <cards.csv가 있는 폴더> --only paper_card
```

## 동작

- 데이터 1종이 한 트랜잭션이다. 실패하면 그 데이터만 되돌리고 `pipeline_run`에 `failed`를 남긴다.
- 직전에 성공한 것과 입력 파일이 같으면 건너뛴다. 값이 바뀐 행만 고친다.
- 성분 연결은 "논문에 그 성분 이름이 나온다"는 뜻이며 효능 근거가 아니다. `is_ambiguous_name`이 참이면 이름이 다른 뜻일 수 있다.
- 다시 전달받은 논문에서 사라진 조각과 성분 연결은 지운다. 전달 파일에 없는 논문은 그대로 둔다.
- `review_status`가 `retracted`인 논문은 다시 넣어도 되살리지 않는다([철회 확인](../paper_automation/README.md)).
- `cards.csv`는 쓸 카드 **전체**다. 파일에서 빠진 카드는 표에서도 지우므로 일부만 담은 파일을 넣지 않는다.
- `reviewed_by`는 `사람`(사람이 원문과 맞춰 봄)이나 `AI`(AI만 맞춰 봄)다. 이 칸이나 `reviewed_on`(맞춰 본 날)이 빈 카드가 하나라도 있으면 아무것도 넣지 않고 멈춘다.
- 같은 `card_no`가 두 번 있으면 겹친 번호를 알려 주고 멈춘다.
- 철회된 논문의 카드는 건너뛴다.
- 조각이 지워지면 그 조각의 카드도 함께 지워진다. 조각을 다시 나눴으면 카드를 다시 확인하고 조각 번호를 고친 뒤 넣는다. `cards.csv`가 그대로면 `--force`를 붙여야 다시 들어간다.
- 이용 허용 여부(`allow_*`)는 확인 전이라 비운다.

## 아직 없는 것

- 정기 실행

## 테스트

```powershell
python -m pytest data/pipelines/paper_loading/tests -q
```
