# 논문 정기 작업 (#224)

전체 설계는 [논문 파이프라인 설계](../../../docs/architecture/paper-data-pipeline.md). **지금 구현한 것은 철회 확인뿐이다.**

## 철회 확인

```powershell
$env:DATABASE_URL = "postgresql://<계정>:<비밀번호>@<주소>/fitch"
python -m data.pipelines.paper_automation retractions --check-only
python -m data.pipelines.paper_automation retractions
```

| 옵션 | 내용 |
|---|---|
| `--check-only` | 대조만 하고 DB 를 바꾸지 않는다 |
| `--max 20` | 철회 표시가 이보다 많으면 아무것도 바꾸지 않고 멈춘다 |

- Europe PMC 와 Crossref 에 DOI 를 보낸다. 키는 필요 없다.
- 철회: `paper.review_status = 'retracted'`, 그 논문의 조각과 성분 연결 삭제. `paper` 행은 남긴다.
- 우려 표명·부분 철회: 출력만 하고 바꾸지 않는다.
- 찾은 논문이 90% 미만이면 바꾸지 않고 멈춘다.
- 반영하면 `pipeline_run`에 `paper_retraction` 이 남는다. 접속 계정은 `loader_app`(`fitch_loader`)이면 된다.
- 종료 코드: 0 성공, 1 다시 실행, 2 사람 확인.
- 잘못 지웠으면 `review_status`를 `auto`로 되돌리고 [적재기](../paper_loading/README.md)를 `--force`로 다시 실행한다.

아직 없는 것: 정기 실행, 실패 알림, 저장된 문서의 "철회된 논문" 표시.

## 테스트

```powershell
python -m pytest data/pipelines/paper_automation/tests -q
```
