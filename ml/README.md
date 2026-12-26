# 수출 예측 ML (T-07)

관세청 HS 3304991000(기초화장용 제품류) 국가별 월 수출액으로 **1·2·3개월 뒤 수출액**을 예측한다.
담당: 임성경. 결과는 TL-07(시장·예측 조회 API)로 넘긴다.

작업 과정과 결과 설명은 [WORKLOG.md](WORKLOG.md)에 단계별로 적는다.

Python 의존성은 저장소 루트의 [pyproject.toml](../pyproject.toml)과 [uv.lock](../uv.lock)에서 관리한다.
저장소 안 위치는 팀 폴더 구조가 정해지면 옮길 수 있다.

## 준비

1. 데이터 파일을 `ml/data/`에 둔다 (깃에 올라가지 않는다). 지금은 `FITCH_ML_데이터.zip`을 `ml/data/fitch_ml_data/`에 풀어 두었다.
   - 파일: `customs_3304991000_2023-2026_14countries.csv` (14개국 × 47개월 = 658행, 2023-01~2026-11)
   - 출처: 수집 데이터 통합본 HTML의 "CSV ↓" 버튼 (2026-12-17 기준)
   - 단위: 수출금액 천 달러
2. 저장소 루트에서 `uv sync`로 의존성을 설치한다.

아래 예측·검사 명령은 `ml/`에서 실행한다. uv는 상위 폴더의 프로젝트 설정을 사용한다.

## 실행 (1단계: 점검 · 탐색 분석 · 학습 표 · 기준선)

```bash
uv run python -m export_forecast.run --data data/fitch_ml_data/원본데이터/관세청/customs_3304991000_2023-2026_14countries.csv
```

- 기본 열 이름은 14개국 파일 기준(`iso3` / `기간` / `수출금액_천달러`)이다. 다른 파일이면 `--country-col`, `--month-col`, `--value-col`로 넘긴다.
- 월은 `2023-01`, `2023.01`, `2023/01`, `202301` 모두 읽는다. 숫자 안의 쉼표와 `총계` 행은 자동으로 처리한다.

결과는 `outputs/`에 저장된다 (깃 제외).

| 파일 | 내용 |
|---|---|
| `eda/exports_by_country.png` | 국가별 월 수출액 (알려진 이상값은 빨간 점) |
| `eda/country_share.*` | 국가별 비중 |
| `eda/growth_by_country.csv` | 국가별 월 로그 증가율 평균·표준편차 (출렁임) |
| `eda/seasonality.*` | 달별 평균 로그 증가율 |
| `training_table.csv` | 학습 표 (476행) |
| `baseline_scores.csv` | 기준선 3개의 WAPE·MAE·MAPE (롤링 검증 구간) |
| `baseline_wape_by_country.csv` | 기준선 × 국가별 WAPE |
| `run_record.json` | 실험 기록: 데이터 파일 해시, 기간, 분할, 결과 |

## 실행 (2단계: Ridge · LightGBM 비교)

```bash
uv run python -m export_forecast.run_models --data data/fitch_ml_data/원본데이터/관세청/customs_3304991000_2023-2026_14countries.csv
```

기준선 3개 + Ridge(alpha 0.1·1·10·100) + LightGBM(잎 7·15)을 같은 롤링 검증으로 비교한다.
결과는 `outputs/models/` (예측, 전체·국가별 WAPE, LightGBM 특징 중요도, 실행 기록).

## 실행 (3단계: 예측 기간 1~3개월 최종 테스트 · 재학습 · 미래 예측)

```bash
# 개발 구간 재현 확인만 (최종 테스트 구간은 보지 않음)
uv run python -m export_forecast.run_final --data <CSV> --dev-only
# 최종 테스트 1회 + 재학습 + 예측 (2026-12-19에 1회 실행함. 다시 돌리지 않는다)
uv run python -m export_forecast.run_final --data <CSV>
# 테스트 뒤 단계에서 실패했을 때만: 저장된 테스트 예측으로 이어서
uv run python -m export_forecast.run_final --data <CSV> --resume
```

- 테스트 전에 `settings.json`(데이터 해시, 기간, 채택 규칙)을 먼저 쓴다. 이 파일이 있으면 테스트는 다시 돌지 않는다. 출력 폴더를 바꿔 다시 돌리는 것도 금지한다.
- 결과는 `outputs/final/`: `test_scores.csv`(기간 × 방법별 WAPE·MAE·MAPE·bias), `test_wape_by_country.csv`, `test_wape_by_month.csv`, `test_predictions.csv`, `forecast_tl07.csv`(TL-07 7열), `forecast_detail.csv`(+ `horizon`, `origin_month`), `run_record.json`
- 결과 요약: 최종 테스트에서 Ridge가 1~3개월 모두 3개월 평균에 져서 **3개월 평균으로 서비스**한다 (WORKLOG [9]).

## 실행 (4단계: 후보 모델 비교 · 과거 데이터 확장)

```bash
# 2018~2022 연도별 파일을 기존 14개국 파일에 붙이기 (원본은 그대로, 합본은 가공데이터에)
uv run python -m export_forecast.merge_history \
  --base data/fitch_ml_data/원본데이터/관세청/customs_3304991000_2023-2026_14countries.csv \
  --yearly-dir data/fitch_ml_data/원본데이터/관세청 --years 2018 2019 2020 2021 2022 \
  --out data/fitch_ml_data/가공데이터/관세청/customs_3304991000_2018-2026_14countries.csv

# 후보 비교 (Ridge · CatBoost · Theta [+ LightGBM] vs 기준선 3개, 개발 구간만)
uv run python -m export_forecast.run_compare --data <CSV> --first-month 2018-01 \
  --candidates ridge_a1 catboost_d4 theta lgbm_l15 --experiment <이름> --out outputs/<폴더>
```

- 후보·규칙은 실행 전에 `settings.json`에 쓰고, 같은 폴더로 다시 돌리면 거부한다.
- 채택 규칙: 가장 좋은 기준선보다 WAPE 1%p 이상 낮고 앞·뒤 6개월 모두 우세하면 **잠정 후보**. 서비스는 바꾸지 않고 새 실적으로 확인한다 (WORKLOG [10]·[11]).
- 2018~2022 자료는 `data/fetch_customs_2018_2022.py`(공공데이터포털 API, 인증키는 환경변수 `CUSTOMS_KEY`)로 받았다. `data/` 아래라 깃에는 올라가지 않는다.

## 실행 (5단계: 계절·성장 기준선 · 예측 구간)

```bash
# seas_ma3 · yoy_growth vs 3개월 평균 (2026-12-19에 1회 실행함, outputs/seasonal)
uv run python -m export_forecast.run_seasonal --data <2018~2026 합본 CSV> --out outputs/<폴더>
```

- 규칙(14개국·미국 제외 WAPE 모두 MA3보다 1%p 넘게 나쁘지 않으면 채택)은 실행 전에 `settings.json`에 쓴다. 다시 돌리면 거부한다.
- 고른 방식의 개발 구간 상대오차 10·90% 분위수로 80% 예측 구간을 만들고, 기준월 예측을 확장 TL-07 제안 파일(`forecast_tl07_extended.csv`)로 저장한다. 기존 7열 파일은 건드리지 않는다.
- 2026-06~11은 결정을 저장한 뒤 참고로만 채점한다. 결과는 WORKLOG [12].

## 실행 (6단계: 추세를 뺀 계절 지수 후보 A·B·C)

```bash
# seas_cma · seas_half · seas_shape vs 3개월 평균 (2026-12-19에 1회 실행함, outputs/seasonal_v2)
uv run python -m export_forecast.run_seasonal_v2 --data <2018~2026 합본 CSV> --out outputs/<폴더>
```

- 계절 지수 = 그 달 ÷ 중심 2x12 이동평균(기준월 6개월 전까지). 규칙·순서·보호 장치는 5단계와 같다. 결과는 WORKLOG [13].

## 실행 (7~8단계: 미국 혼합 후보 · 나라별 예측 범위)

```bash
uv run python -m export_forecast.run_hybrid --data <2018~2026 합본 CSV>     # WORKLOG [15]
uv run python -m export_forecast.run_intervals --data <2018~2026 합본 CSV>  # WORKLOG [16]
```

## 매달: 새 실적 확인 (WORKLOG [14])

```bash
# 새 달 자료로 합본을 갱신한 뒤, 실적을 보기 전에 새 기준월 예측을 동결
uv run python -m export_forecast.track freeze --data <합본 CSV>
# 지난 예측을 채점 (판정 근거만 출력, 교체는 사람이 결정)
uv run python -m export_forecast.track score --data <합본 CSV>
```

- 동결 파일·판정 규칙(`outputs/tracking/rules.json`)은 다시 쓰지 않는다. 기준월은 14개국이 모두 있는 마지막 달.
- 채점 전에 동결 폴더의 해시(`manifest.json`)를 검사하고, 실적을 본 뒤 만든 예측·입력 자료가 다른 예측은 뺀다. 해시 목록이 없는 옛 폴더는 `track seal`로 먼저 봉인한다.
- 새 방법은 기존 파일을 두고 추가 등록으로 동결한다. v2: 미국 혼합 `hybrid_usa_cma`(WORKLOG [15]), v3: 가중 이동평균 `wma_3` = 0.5·y[o] + 0.3·y[o-1] + 0.2·y[o-2](WORKLOG [21]). 기본 `--registry all`이 v1과 추가 등록을 함께 동결한다. 이미 동결한 기준월에 새 등록만 더할 때는 `--registry v3`처럼 그 버전만 지정한다.

## sLLM: 베이스 모델 응답 연결 (WBS #018·#023, WORKLOG [18]~[20]·[22]·[31]·[34])

학습 전 Qwen이 질문 + context/facts를 받아 답을 돌려주게 연결하는 코드(`sllm/`)다. 입출력은 팀 계약
`backend/app/ai/sllm_contract.py`의 #114 반영판(`4ce06eb`, PR #120)에 맞춘 **임시 형식**(`temp-3`)이다.
응답에 선택 칸 `prompt_version`이 붙어서, 모르는 응답 칸을 거절하는 #114 전 계약과는 함께 쓰지 못한다. 반대로 옛 서버(temp-2)는
날짜가 든 요청을 422로 거절하므로, 백엔드와 추론 서버는 맞는 판끼리 함께 확인한 뒤 연결한다.
D-19·나지인님 스키마가 정해지면 다시 맞춘다. 연결 확인용이며 답 품질·근거 충실도는 검증하지 않는다.
WBS #018의 연결 구현과 #023의 베이스 응답·형식 전달을 준비하는 코드다. 합성 세트 기록은 공식 평가용
응답 전달 완료를 뜻하지 않는다.

아래 sLLM 명령은 **저장소 루트에서** 실행한다. `--directory ml`로 모듈 실행 위치만
`ml/`로 바꾸며, 의존성과 잠금 파일은 루트 설정을 사용한다.

```bash
# 목업: 모델 없이 (torch 필요 없음)
uv run --directory ml python -m sllm.generate --task understand_question --question "..." --context context.json
# 이 PC에서 실제 모델 (CPU): sllm-cpu 그룹 설치 후
uv sync --group sllm-cpu
uv run --directory ml --group sllm-cpu python -m sllm.generate --task ingredient_consult --question "..." \
    --facts facts.json --backend hf
# 로컬 연결 시험용 추론 API (운영 서버 아님). 인증은 같은 PC(루프백 주소)에서만 끌 수 있다
uv run --directory ml python -m sllm.server --backend mock --port 8765 --allow-no-auth
# 인증을 켠 서버: 백엔드 → 이 서버 키를 환경 변수로 준다. ...은 16자 이상 실제 난수 키로 바꾼다(파일에 적지 않는다)
export SLLM_SERVER_API_KEY=...
# 실제 모델 서버: hf는 시작할 때 항상 모델을 미리 불러온다(첫 요청 로드 시간만 줄고 생성 시간은 그대로)
uv run --directory ml --group sllm-cpu python -m sllm.server --backend hf
# 인증을 켠 서버 호출(서버를 켠 채 다른 터미널에서): 요청마다 Bearer 헤더를 보낸다
curl -H "Authorization: Bearer $SLLM_SERVER_API_KEY" -H "Content-Type: application/json" \
    -d @request.json http://127.0.0.1:8765/generate
# #023 베이스 응답 기록: 고정 질문 세트(합성) 9개를 질문마다 별도 프로세스로, JSONL로 남김
uv run --directory ml --group sllm-cpu python -m sllm.run_base --backend hf --timeout 900 --max-time 600
```

- 함수: `generate(task, question, *, context=None, facts=None, as_of_date=None)` → 필수 6키 `{"task", "text", "data", "model", "mode", "latency_ms"}` + 값이 있을 때만 선택 키(`prompt_version`, `adapter_version`)
- 태스크
  - `understand_question`: question + context, facts는 null. `text=null`, `data` = `intent`, `ingredient_ids`, `country`, `concentrations`, `needs_clarification`, `clarifying_question`. `intent`는 `ingredient_info`·`combination_check`·`regulation_check`·`experiment_note`·`other`·`out_of_scope`(#114, 범위 밖 질문) 중 하나다. `prompt-v3`(기본)는 글자 그대로 고정이라 `out_of_scope`를 안내하지 않고, `prompt-v4`(초안)에만 들어간다
  - `ingredient_consult` · `combination_explain` · `experiment_note`: question + facts. `text` = 답·초안, `data` = `status`(`ok` / `insufficient_evidence`), `used_fact_ids`
- context(팀 계약): null 또는 `{"project": {"market_country", "product_type"}, "ingredient_candidates": [{"ingredient_id", "name"}], "recent_ingredients": [...]}`. 객체로 오면 세 키와 `market_country`·`product_type`이 모두 있어야 한다(생성 태스크도 모양을 검사). 고를 수 있는 성분 ID = 후보 ∪ 직전 대화 참조 성분. 후보 밖 ID를 내면 형식 실패(몰래 지우지 않음)
- facts(D-19 전, 팀 계약): `{"items": [{"fact_id", "kind", "value"(문자열), "source_ids": [...]}]}`
- as_of_date(선택, 팀 계약 #114): 규제 판정 기준일 `YYYY-MM-DD`. 없음과 null은 같고, 실제 있는 날짜가 아니면 모델을 부르기 전에 422(`invalid_request`)다. 날짜를 모델 입력에 넣는 것은 `prompt-v4` 생성 태스크에서만이고, 이때 "규제 판정을 설명할 때 그 날짜 기준 사전 검토임을 밝히되, 날짜로 판정을 새로 만들거나 바꾸지 않는다"는 규칙을 더한다. 질문 이해와 `prompt-v3`는 받아도 입력에 넣지 않는다(기본 서버가 v3라, 거절하면 백엔드의 규제 질문이 깨진다). 받은 값과 실제 사용 여부는 실행 기록의 `as_of_date`·`as_of_date_used`에 남는다. 팀 백엔드는 규칙 도구(TL-04·TL-13)가 날짜를 돌려줄 때만 보낸다
- 응답 선택 키(팀 계약 #114): 값이 있을 때만 넣고 null은 보내지 않는다. `prompt_version`은 실제로 프롬프트를 만들어 모델을 부른 답(outcome `generated`)에만 붙는다(목업·`code_insufficient`에는 없고, 형식 복구가 있어도 처음 버전). `adapter_version`은 `mode=finetuned` 백엔드에 실제 설정값이 있을 때만 붙어서 지금은 항상 없다. 팀 백엔드는 이 값을 호출 기록(`model_calls`)에 남긴다
- 검사
  - 질문 이해: 허용 키 6개, 후보 안의 ID, `country`는 대문자 2글자 국가 코드(`US`, `JP`) 또는 null, 함량(`ingredient_id`가 `ingredient_ids` 안, 0~100 숫자, 단위 `%`), `needs_clarification`(true/false)과 `clarifying_question`의 짝
  - 나라 우선순위는 팀 확인 규칙([20]): 질문에 나라가 있으면 그 나라, 없으면 `project.market_country`를 쓴다(`prompt-v3`)
  - 생성 태스크: 본문의 `[fact_id]` 표시에서 `used_fact_ids`를 만든다. 받지 않은 id 인용은 `unknown_citation`, 인용도 `[근거 부족]` 표시도 없으면 `citation_missing`(근거 부족으로 바꾸지 않음). facts가 비면 모델을 부르지 않고 `insufficient_evidence`
  - **status=ok는 인용 형식이 맞다는 뜻이지 근거 검증 통과가 아니다.** 설명이 사실과 맞는지는 별도 검증(나지인님)
- mode: `mock`(목업 백엔드), `base`(학습 전 모델). `finetuned`는 #036에서 실제 학습 모델·어댑터를 불러올 때만 쓴다
- 근거 표시 `[fact_id]`는 응답 `text`에 남긴다. 팀 클라이언트가 `used_fact_ids`와 대조한 뒤 화면 문장에서 지운다(먼저 지우면 `status=ok`가 거부된다). 근거 부족이면 팀 쪽이 고정 안내문을 보여 준다
- 오류(팀 문서와 같음): 함수는 `SllmError(code)`, 서버는 `{"error": {"code", "message"}}` — 422 잘못된 요청·입력 길이 초과, 502 모델 응답·형식 실패, 504 시간 초과, 500 그 밖의 서버 오류. 메시지에 질문·사실·키·내부 예외를 넣지 않는다. 서버만 쓰는 코드: 401 인증 실패(`unauthorized`), 503 대기 자리 없음(`busy`), 408 본문 읽기 시간 초과, 400·411·413 본문 길이 문제, 404 없는 경로
- 백엔드
  - `mock`: 받은 후보·사실에 맞춘 고정 답(문장 앞에 `(목업)`). 같은 검사를 통과한다
  - `hf`: transformers로 직접 생성. 기본 `Qwen/Qwen3-0.6B`, revision 고정(`backends.REVISIONS`), CPU float32, greedy, thinking 끔. **greedy는 연결 시험용 고정 설정이며 Qwen 공식 권장 설정이 아니다.** 모델 로드·생성은 한 번에 하나씩
  - `remote`: OpenAI 호환 `/chat/completions` 서버(RunPod에 vLLM 등). 환경 변수 `SLLM_BASE_URL`(`/v1`까지 포함), `SLLM_MODEL`, `SLLM_API_KEY`(파일에 적지 않는다), `SLLM_TEMPLATE_KWARGS=1`(vLLM처럼 `chat_template_kwargs`를 받는 서버에서만)
- 실제 백엔드가 실패해도 mock으로 바꾸지 않는다. 종료 사유가 `stop`이 아니면 답을 완성본으로 쓰지 않는다(`incomplete_output`). 입력이 상한을 넘으면 자르지 않고 `input_too_long`
- 서버(`sllm/server.py`)는 표준 라이브러리 시험용이다. 팀 확인에 따라 별도 추론 서버의 `POST /generate`를 유지하며, 랩실 백엔드는 `SLLM_GENERATE_URL`로 호출한다. RunPod 배포 상세는 별도 확인한다. 클라이언트가 기다리다 끊어도 이미 시작한 모델 계산은 멈추지 않는다(`max_time`은 보조 제한)
  - 인증(WORKLOG [31]): `Authorization: Bearer <키>`. 키는 환경 변수 `SLLM_SERVER_API_KEY`(백엔드 → 이 서버)이고, remote 백엔드가 vLLM에 보내는 `SLLM_API_KEY`와 다른 키다. 키가 없으면 서버가 시작하지 않는다. `--allow-no-auth`는 실제로 묶인 주소가 루프백일 때만 허용하므로, RunPod처럼 바깥에서 받는 주소(`--host 0.0.0.0` 등)에는 키가 꼭 필요하다
  - `GET /health`: 인증을 켠 서버는 키 없는 요청에 `status`만, 올바른 키면 `backend`·`mode`도 준다. 루프백 무인증 시험에서는 키 없이도 `backend`·`mode`를 준다
  - 시간: 요청 헤더를 받은 직후부터 전체 15초(`--deadline-sec`)다. 본문 읽기·대기·첫 생성·JSON 형식 복구·최종 검사가 모두 들어간다. 헤더를 받기 전 시간과 네트워크 전송 지연은 들어가지 않으며, 클라이언트가 15초 안에 응답을 받는다는 보장은 아니다. 본문을 기한 안에 다 못 받으면 408, 생성이 안 끝나면 504를 먼저 돌려준다. 이미 시작한 계산은 강제로 멈추지 못해 끝날 때까지 자리를 차지하므로 다음 요청이 기다리거나 503을 받을 수 있다. remote timeout은 소켓 단위라 총시간을 보장하지 않는다
  - 동시 처리: 생성 1건 + 대기 2건(`--max-waiting`). 넘치면 503 `busy`로 바로 거절한다
  - JSON 1회 복구: 질문 이해 JSON의 파싱·형식 실패만 `repair-v1` 지시로 한 번 다시 부른다. 값·내용 문제가 있거나 남은 시간이 3초(`--repair-min-sec`, 어림값) 미만이면 복구하지 않는다. 응답 모양(필수 6키 + 선택 키)은 그대로이고 복구 여부는 실행 기록에만 남는다
  - 프롬프트 버전: `--prompt-version`으로 서버마다 고른다(기본 `prompt-v3`, 모르는 버전은 거부, 시작 줄에 표시). 12/26 전에는 인자만 받고 실제 실행에 넘기지 않았다
- 실행 기록(`run_base` JSONL)에만 남기는 값: `revision`, `finish_reason`, `model_invoked`(모델을 실제로 불렀는지), `outcome`(generated / code_insufficient / mock / failed), 원시 생성문, 오류 코드, `load_sec`·`generate_sec`(hf), `request_sec`(remote), `as_of_date`(받은 날짜)·`as_of_date_used`(모델 입력에 넣었는지). 성공한 사례만 고르지 않는다
- **CPU·GPU 설치 분리**: CPU torch는 `sllm-cpu` 그룹에서만 PyTorch CPU 저장소로 받는다(`tool.uv.sources`). GPU(CUDA) 학습·실행용 그룹은 #036에서 따로 만들고 `sllm-cpu`와 함께 설치되지 않게 충돌을 선언한다. 운영체제가 아니라 그룹으로 구분한다
- 모델 파일은 Hugging Face 캐시(저장소 밖)에 받는다. 커밋하지 않는다
- **팀 계약 검사**(`tests/test_sllm_team_contract.py`): 팀 요청 → 우리 서버(mock) → 팀 검증기. 팀 코드(`backend`)·pydantic이 없으면 건너뛴다. 통합 완료 판정에서는 최신 dev를 반영한 루트 환경에서 `FITCH_REQUIRE_TEAM_CONTRACT=1`로 실행하고, `ml/tests`와 `backend/tests`를 모두 돌린다
- **#114 반영 검사**(`tests/test_sllm_contract_114.py`): 의도 6개·`as_of_date`·응답 선택 키·서버 `--prompt-version` 연결을 가짜 모델로 본다. 팀 검증기 시험은 #114가 들어간 팀 계약이 있을 때만 돌고, `FITCH_REQUIRE_TEAM_CONTRACT=1`이면 #114 전 계약(PR #120이 dev에 들어가기 전)에서 건너뛰지 않고 실패한다
- **팀 HTTP 검사**(`tests/test_sllm_team_http.py`): 팀 `SllmClient(HttpInference)` → 실제 HTTP → 우리 서버(mock·가짜 백엔드) → 팀 검증기. 오류 경로(422, 서버가 보낸 504, 클라이언트 대기 초과, 서버 형식 실패 502, 서버 꺼짐)도 본다. 건너뛰기 규칙은 팀 계약 검사와 같다. 실제 Qwen 호출 기록은 WORKLOG [22]
- **평가 담당 전달(#023)**: 고정 세트 · 응답 형식 · 기록 필드 · 결과는 [sllm/HANDOFF_T04.md](sllm/HANDOFF_T04.md). 기록 파일은 `outputs/sllm/handoff_t04_20261222/`(깃 제외)
- **대기 시간**: 서버 전체 기한은 15초다. 팀 클라이언트 대기(`SLLM_TIMEOUT_SECONDS`, 지금 기본 15초)는 서버보다 2초 긴 17초로 바꾸기로 박소희님과 합의했다(12/25, 백엔드 반영 전. #114·PR #120에도 들어 있지 않다). CPU 실제 모델 응답은 로드 포함 약 18~49초였으므로(WORKLOG [19]) RunPod GPU에서 15초 안에 들어오는지 다시 잰다. 모델을 미리 불러와도 15초 안 응답을 보장하지 않는다

팀 코드와 함께 검사할 때는 **저장소 루트에서** 다음을 실행한다(PowerShell). CPU 모델 그룹을
설치하거나 실제 모델을 호출할 필요는 없다.

```powershell
$env:FITCH_REQUIRE_TEAM_CONTRACT = '1'
uv run --group backend-test pytest ml/tests backend/tests
uv run ruff check ml backend
uv run ruff format --check ml backend
```

## 설계

- **학습 표**: 한 행 = (국가, 예측 대상 월 T). 특징은 T보다 앞선 달의 값만 쓴다.
  - 지연값 1·2·3·6·12개월, 이동평균 3·6개월, 전년 대비(직전 달 기준), 달, 국가
  - 나라별 금액 차이가 커서 특징은 `lag_1` 대비 로그 비율로 넣는다.
  - 전년 대비에 13개월 전 값이 필요해 국가마다 앞 13개월이 빠진다 → 14 × 34 = 476행
- **목표**: 다음 달 로그 증가율 `log(y[T] / y[T-1])`. 예측 금액은 `lag_1 × exp(예측)`으로 되돌린다.
- **예측 기간 1~3개월** (`horizon.py`): 한 행 = (국가, 기준월 o, 기간 h). 특징은 o까지, 목표는 `log(y[o+h] / y[o])`, 달 특징은 맞힐 달 기준. 맞힐 달 m을 평가할 때 학습은 맞힐 달이 m-h 이하인 행만 쓴다. 기간마다 모델을 따로 둔다(직접 예측).
- **분할** (시간순):
  - 최종 테스트: 마지막 6개월 (2026-06~11, 84행). 모델을 다 고른 뒤 **한 번만** 쓴다. 1단계에서는 떼어 두기만 한다.
  - 롤링 검증: 개발 구간의 마지막 12개월(2025-06~2026-05)을 한 달씩, 학습은 그보다 앞선 모든 달
- **기준선**: 전년 동월(`lag_12`), 직전 달(`lag_1`), 최근 3개월 평균(`ma_3`). 5단계에서 계절 보정 3개월 평균(`seas_ma3`)·작년 같은 달 × 최근 성장률(`yoy_growth`) 추가(`seasonal.py`)
- **지표**: 수출액 기준 WAPE(메인), MAE, MAPE. 전체와 국가별(미국이 약 48%)
- 이상값(ESP 2024-01, IDN 2024-01~03, ITA 2024-08)은 지우지 않는다.

## 테스트

실제 데이터 없이 가짜 데이터로 돈다.

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
```

## 다음 단계

1. ~~Ridge · LightGBM 비교~~ (12/19 완료)
2. ~~최종 테스트 1회 → 재학습 → 예측~~ (12/19 완료, 3개월 평균으로 서비스)
3. TL-07 형식(`country, month, actual, pred, model_version, base_period, created_at`)으로 전달 · 형식 확인
4. ~~계절·성장 기준선, 예측 구간~~ (12/19 완료, MA3 유지 · 구간은 제안 파일)
5. ~~추세를 뺀 계절 지수 후보~~ (12/19 완료, B seas_half 잠정 선택 · 서비스는 MA3)
6. ~~새 실적 확인 도구, 미국 혼합 후보, 나라별 범위~~ (12/19 완료)
7. 고도화: 최근 몇 년 오차로 범위, 환율 · Trends 특징을 같은 롤링 검증으로 비교

## 미정

- (확정) 예측 기간 1~3개월 모두 제공 — 기획서·요구사항정의서 기준. 방식은 기간별 모델(직접 예측)
- TL-07에 `horizon`·`origin_month` 열을 더할지, `base_period`의 뜻
- 최종 테스트 6개월 분할 (제안값)
