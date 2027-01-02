# 논문 정기 작업 (#224)

전체 설계는 [논문 파이프라인 설계](../../../docs/architecture/paper-data-pipeline.md). **구현한 것은 철회 확인, 새 논문 검색, 선별이다.**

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

## 새 논문 검색과 선별

논문 표는 바꾸지 않고 작업 폴더에 목록을 남긴다. 검색식·낱말 CSV 는 저장소에 두지 않는다.

```powershell
python -m data.pipelines.paper_automation collect --queries <CSV 폴더> --work-dir <작업 폴더> --since 2026-12-11
python -m data.pipelines.paper_automation screen --work-dir <작업 폴더> --limit-usd 0.5          # 대상 수만
python -m data.pipelines.paper_automation screen --work-dir <작업 폴더> --limit-usd 0.5 --send   # 유료
```

- CSV 폴더: `search_groups.csv`(group, source, query. `Europe PMC` 행만 쓴다), `search_words.csv`(list_name, word), 있으면 `names_excluded.csv`(name).
- 색인일 기준으로 지난 성공일 14일 전부터 찾는다. 첫 실행은 `--since` 가 필요하다.
- DB 의 논문(철회 포함)과 이미 판단한 논문은 다시 보지 않는다.
- 규칙 선별: 철회·정정 글, CC BY·CC0 아님, 피부·효능 낱말 없음, 성분 이름 없음을 뺀다.
- 모델 선별은 `gpt-6-luna`. 상한에 닿으면 멈추고(종료 코드 2) 다음 실행에서 이어 간다. **실제 API 로는 아직 실행하지 않았다.**

아직 없는 것: 본문·번역·임베딩·적재, 정기 실행, 실패 알림, 저장된 문서의 "철회된 논문" 표시.

## 테스트

```powershell
python -m pytest data/pipelines/paper_automation/tests -q
```
