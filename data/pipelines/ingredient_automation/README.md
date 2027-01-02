# 성분·규제 파이프라인

수집(선택) → 전처리 → 검사 → 적재를 명령 하나로 실행한다. 구조는 `market_automation` 을 따른다.

```powershell
$env:DATABASE_URL = "postgresql://<계정>:<비밀번호>@<주소>/fitch"
python -m data.pipelines.ingredient_automation run --data-root <데이터 폴더>
python -m data.pipelines.ingredient_automation run --data-root <데이터 폴더> --collect mfds
python -m data.pipelines.ingredient_automation status
```

| 옵션 | 내용 |
|---|---|
| `--collect mfds trends` | 먼저 API 로 받는다. 키는 `DATA_GO_KR_SERVICE_KEY`, `SERPAPI_KEY` |
| `--check-only` | DB 에 넣지 않는다. **전처리 결과 파일은 바뀐다** |
| `--accept-decrease` | 건수 감소를 확인했을 때 |

종료 코드: 0 성공, 1 다시 실행하면 될 수 있는 실패, 2 사람이 확인해야 하는 실패.

## 자동과 반자동

| 원천 | 방식 | 주기 |
|---|---|---|
| 식약처 API | 자동 | 매월 10일 05:00 |
| Google Trends (SerpApi) | 자동 | 매주 월요일 06:30 |
| 성분사전, CosIng, 규제 원문, 광고 표현, Open Beauty Facts | 사람이 파일을 넣고 `run` | 바뀔 때 |

- 받다 만 수집 폴더에는 `_INCOMPLETE` 가 남고, 전처리는 그 폴더를 읽지 않는다. 같은 날 다시 실행하면 이어받는다.
- 검사에 걸리면 DB 는 바뀌지 않는다. 전처리 결과 파일은 확인할 수 있게 새 것이 남는다.
- 검사 기준은 [적재 문서](../ingredient_loading/README.md)에 있다.
- 실행 이력은 `pipeline_run` 에 남는다(`collect`, `preprocess`, `load`).

## 서버 배포 (2027-01-01 배포함)

파일은 `infra/pipeline/ingredient`, 서버의 데이터 폴더는 `/var/lib/fitch-pipeline/ingredient` 다. 코드는 시장 파이프라인과 같은 `/opt/fitch-pipeline` 을 쓴다(배포한 커밋 `1481f02`).

| 타이머 | 실행 (한국 시간) |
|---|---|
| `fitch-ingredient-trends.timer` | 매주 월요일 06:30 |
| `fitch-ingredient-mfds.timer` | 매월 10일 05:00 |

서버에서 확인한 것: 수집 없는 실행(5종 모두 같은 버전이라 건너뜀), `--collect mfds --check-only`. **Trends 수집은 서버에서 아직 실행하지 않았다.**

```bash
sudo bash /opt/fitch-pipeline/infra/pipeline/ingredient/pipeline.sh status
systemctl list-timers 'fitch-ingredient*' --no-pager
```

**실패 알림은 아직 없다.** 예약 실행 뒤 `status` 로 확인한다. 로그는 CloudWatch `/fitch/dev` 의 `ingredient-pipeline` 스트림에 남는다.

### 처음부터 다시 배포할 때

1. 지인 님과 서버 사용 조율 (메모리 제한 2GB)
2. 데이터 폴더를 압축해 파일 버킷(`/fitch/dev/db/BACKUP_BUCKET`)의 `pipeline-input/` 으로 옮기고, 서버에서 받아 `/var/lib/fitch-pipeline/ingredient` 에 푼다. `전처리/ingredient_id_registry.csv` 가 없으면 성분 번호가 새로 매겨지므로 반드시 함께 옮긴다. `.env` 는 옮기지 않는다
3. Parameter Store 에 `/fitch/dev/pipeline/MFDS_SERVICE_KEY`(식약처 인증키)와 `/fitch/dev/pipeline/SERPAPI_KEY` 추가, SerpApi 월 검색 한도 확인. 시장 파이프라인의 `DATA_GO_KR_SERVICE_KEY` 는 덮어쓰지 않는다
4. DB 를 백업하고 `pipeline.sh build` 뒤 `run --check-only` 로 확인한다
5. `systemd` 폴더의 파일 3개를 `/etc/systemd/system/` 에 복사하고 `daemon-reload` 뒤 두 타이머를 `enable --now` 한다
6. 옮길 때 쓴 압축 파일은 서버와 S3 에서 지운다
