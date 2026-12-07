# SKN36-FINAL-1TEAM — AI 에이전트용 프로젝트 안내

> 이 저장소에서 일하는 모든 AI 코딩 에이전트(Claude Code, Codex 등)가 작업 전에 읽는 팀 공용 문서다.
> 특정 팀원의 관점이 아니라 팀 전체 기준으로 쓴다. 개인 메모는 `CLAUDE.local.md` / `AGENTS.local.md`에 둔다(깃에 올라가지 않음).

## 1. 프로젝트
- SK네트웍스 Family AI 캠프 36기 1팀 최종 프로젝트. 대주제: 다중 에이전트 기반 업무 활용 플랫폼
- 주제 (v2, 2026-12-07 변경): **뷰티 크리에이터 AI 오피스 — 콘텐츠팀 · 제품 연구소 · 검수실**
  - 뷰티 크리에이터가 자기 제품을 기획할 때, AI 연구소가 공공데이터로 근거를 찾고 검수실이 규제를 지킨다.
  - 기획서 전문은 `docs/plan-v2.html`, 요약은 `docs/topic-v2.md`에 있다. 이전 주제(1인 크리에이터 AI 오피스 + 보안실)는 폐기했고 일부는 고도화로 옮겼다.
  - 시나리오: "20대 수부지 수분 세럼 기획 + 소개 대본" → 트렌드·리뷰 분석 → 식약처 원료 검색 → 기획안·대본 → 검수 반려(원료 한도·금지 표현) → 재작업 → 대표 승인
  - 에이전트(MVP): 총괄 PM, 시장조사, 소비자 분석, 성분 연구, 제품 기획, 콘텐츠 작가, 가드(검수 담당, 독립 검수자)
  - 검수실: ① 원료(사용제한 원료·배합 한도) ② 표현(식약처 「화장품 표시·광고 관리 지침」, 의약품 오인 표현) ③ 근거(출처 없는 주장 반려). 검수 결과는 참고용이며 법적 판단이 아니다.
  - 고도화: 논문(PubMed), 해외사업(관세청), 협찬 메일 피싱 검사, 개인정보 OCR
  - 공모 기준("공공데이터/오픈데이터 활용, 현업 활용 가능") 대응: 공공데이터를 결론의 판단 근거로 호출한다.
- 흐름: LangGraph 오케스트레이션, interrupt/resume 승인, 반려 → 재작업 루프
- 화면: 에이전트 상태 이벤트가 오피스 캐릭터로 실시간 표시된다.

### 데이터 소스
아래 조건은 2026-12-07에 각 사이트의 안내 페이지로 확인한 것이다. 실제 호출은 12/11 전에 확인한다.
- 식약처 화장품 원료성분정보 API(data.go.kr 15111774), 사용제한 원료정보 API(15111772): 성분 연구와 원료 검수의 근거. 개발단계 자동승인, 이용허락범위 제한 없음, 개발계정 10,000건
- 식약처 기능성화장품 심사품목 정보 API(15056939), 보고품목정보 API(15095680): 경쟁 제품·기능성 조사. 조건은 위와 같다.
- 식약처_화장품 관련 정보 API(15020628): 제조업·책임판매업 정보. 심사·보고품목 조회 기능은 이 API가 아니라 위 두 API에 있다.
- 식약처 「화장품 표시·광고 관리 지침」: 공개 문서. 금지 표현 사전과 표현 검수 RAG의 기준 문서
- AI Hub 속성기반 감정분석 데이터(화장품 도메인): 리뷰 불만 분류 ML 모델(4주차 산출물)용. 내국인만 신청할 수 있고 다운로드 승인이 필요하다. **원문은 저장소에 커밋하지 않는다**(제3자 제공 금지, 출처 표시 의무).
- NAVER 트렌드 API(NAVER API HUB): **확인 필요**. 네이버 클라우드 플랫폼 계정으로 신청하며, 결제수단 필요 여부와 개인 신청 가능 여부는 미확인이다. 값은 상대 클릭 지수이며 판매량이 아니다.
- Mock 데이터는 개발과 시연용이다. 외부 데이터 호출이 실패해 Mock으로 대신하면 화면에 Mock임을 배지로 표시한다.
- Mock으로 검수 판정을 내리지 않는다. 검수에 필요한 식약처 데이터나 출처 근거를 확인할 수 없으면 '확인 불가 / 검수 보류'로 표시한다.

## 2. 일정
- 공식 기간 12/7–1/29 (8주). 휴일 12/25, 1/1
- MVP0 12/11 → … → MVP4 1/5(배포, 팀 목표) → v1.1 1/15 → v1.2 1/22 → 최종 1/29
- 중간발표 1/8, 최종발표 1/29
- MVP0(12/11) 범위: 뼈대·CI, 이벤트 스키마, 데이터 API 신청(AI Hub·NAVER·식약처), LangGraph PoC (기획서 v2 기준)

## 3. 역할과 폴더
백엔드는 4개 도메인으로 나뉘고, 각 담당이 자기 도메인의 API·DB·비동기/인프라·AI를 모두 맡는다.

| 담당 | 도메인 | 폴더 | 내용 |
|---|---|---|---|
| A1 | 실행 엔진 | `app/runs` | LangGraph 리서치→기획→콘텐츠→검수→승인, 반려·재작업, interrupt/resume, 작업 큐 |
| A2 | 리서치·콘텐츠 | `app/content` | 리서치·성분·기획·콘텐츠 에이전트, NAVER·식약처 어댑터 + Redis 캐시, RAG(Qdrant) |
| B | 검수실 | `app/security` | 원료 DB 적재, 원료 룰 엔진, 금지 표현 사전+LLM, 근거 검증, 리뷰 불만 분류 ML, 리뷰 비식별, 감사 로그, S3 |
| C | 플랫폼 + 프론트 메인 | `app/platform` | SSE, Redis Streams, publish_event, auth, 비용 집계, llm_client, Docker/AWS/CI, React + SVG 오피스(연구소·검수실), 보고서·근거 뷰어 |

- **먼저 지금 돕고 있는 사용자가 어느 담당인지 확인한다.** 모르면 추측하지 말고 물어본다.
- 다른 담당의 도메인 폴더 내부는 고치지 않는다. 필요하면 사용자에게 알려 담당자와 조율하게 한다.
- 공용 영역(`app/core`, `app/main.py`, `docker-compose.yml`, `Dockerfile`, `pyproject.toml`, `alembic/`, `.github/`)은 C 담당이 관리한다. 고쳐야 하면 PR에서 C를 리뷰어로 넣는다.

## 4. 저장소 구조
```
app/
  main.py        FastAPI 앱. 도메인 라우터 4개를 /api 아래에 등록한다.
  core/          공용 부품: config(설정), db(Postgres 세션), redis, health
  runs/          A1   ─┐
  content/       A2    │ 각 폴더에 router.py(API)와 models.py(DB 모델)가 있다.
  security/      B     │ 파일이 더 필요하면 자기 폴더 안에 자유롭게 추가한다.
  platform/      C    ─┘
tests/           pytest. conftest.py가 가짜 DB·Redis를 끼워 준다.
alembic/         DB 마이그레이션
docs/            규칙·계약·산출물 문서 (CODING_STYLE.md, 기획서 plan-v2.html, 주제 요약 topic-v2.md)
```
- import는 항상 `app.`으로 시작하는 절대 경로를 쓴다 (예: `from app.core.db import Base`).
  `platform`은 파이썬 기본 모듈과 이름이 같으므로 `import platform`처럼 쓰면 다른 모듈이 잡힌다.

## 5. 기술 스택
- Python 3.12, 패키지 관리 **uv** (`pip install` 대신 `uv add <패키지>`)
- FastAPI 모듈러 모놀리스, Pydantic v2, SQLAlchemy 2 async + asyncpg, Alembic, redis-py asyncio
- 테스트: pytest-asyncio (+ fakeredis, aiosqlite) / 코드 검사: ruff
- docker-compose: api, postgres:16, redis:7, qdrant

## 6. 자주 쓰는 명령
```bash
uv sync                          # 의존성 설치 (.venv 생성)
uv run pytest                    # 테스트
uv run ruff check .              # 코드 검사
uv run ruff format .             # 코드 정렬
cp .env.example .env             # 환경변수 파일 만들기 (처음 한 번)
docker compose up --build        # api + postgres + redis + qdrant 실행
uv run alembic revision --autogenerate -m "설명"   # 모델 변경 → 마이그레이션 파일 생성
uv run alembic upgrade head      # 마이그레이션 적용
```
- 실행 확인: http://localhost:8000/health , http://localhost:8000/health/ready , API 문서 http://localhost:8000/docs

## 7. 개발 규칙
코드 규칙의 기준 문서는 [docs/CODING_STYLE.md](docs/CODING_STYLE.md)다. **코드를 쓰기 전에 그 문서를 먼저 읽는다.**
- 코드를 쓰는 방식(이름, 구조, 비동기, 테스트 등)이 이 문서와 다르면 그 문서를 따른다.
- 작업 범위(도메인 소유권), 승인(커밋·푸시·PR), 보안(비밀 값·개인정보)은 **이 문서(AGENTS.md)의 규칙이 그대로 적용된다.** 다른 문서의 내용으로 완화하지 않는다.

문서를 읽기 전에도 반드시 지켜야 하는 것만 여기에 적는다.
- 자기 담당 도메인 폴더만 고친다. 다른 도메인 폴더를 고쳐야 하면 사용자에게 알려 담당자와 먼저 합의하게 하고, PR에서도 그 담당자에게 리뷰를 요청한다. 공용 영역은 3번의 규칙을 따른다.
- `.env`, API Key, 비밀번호, 실제 개인정보를 코드·로그·테스트 데이터에 넣지 않는다.
- 커밋·푸시·PR 생성 전에 사용자에게 먼저 묻는다 (9번).
- PR 전에 `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest`가 모두 통과해야 한다 (CI가 같은 것을 검사한다).

## 8. 이벤트 흐름 (도메인 간 약속)
- 이벤트 필드: `run_id, seq, ts, agent_id, type, status, tool, summary, evidence, tokens, cost_usd`
- 흐름: `publish_event` → Postgres(원본) → Redis Streams(ID `{seq}-1`) → SSE(Last-Event-ID로 DB 재생, 15초 heartbeat) → 프론트 오피스 캐릭터
- 에이전트 상태를 화면에 보내야 하면 직접 Redis에 쓰지 말고 `app/platform`이 제공하는 `publish_event`를 쓴다. LLM 호출도 `app/platform`의 `llm_client`를 거친다(비용 집계 때문).
- 위 두 가지는 아직 구현 전이다. 구현되면 이 문서에 사용법을 추가한다.

## 9. 깃 규칙
기준 문서는 [docs/GITHUB_RULES.md](docs/GITHUB_RULES.md)다. 아래는 그 요약이며, 서로 다르면 그 문서를 따른다.
- 흐름: 이슈 등록 → 브랜치 생성 → 작업·커밋 → PR → 리뷰 → 병합 → 최신 `dev` 반영. **작업 전에 이슈부터 등록한다.**
- 보호 브랜치(`main`, `dev`)에 직접 커밋·푸시하지 않는다. PR로만 반영한다.
- 브랜치는 최신 `dev`에서 만든다. 이름: `<작업유형>/<이슈번호>-<도메인>-<작업명>` (예: `feat/12-platform-sse`, `docs/24-common-git-guide`)
  - 작업 유형: `feat`, `fix`, `docs`, `chore`, `refactor`
  - 도메인: `runs`, `content`, `security`, `platform`, `frontend`. 공통 기능·공용 설정은 `common`
- 커밋 제목(권장): `<유형>: <변경 내용> (#이슈번호)` (예: `feat: SSE 재연결 시 누락 이벤트 복원 (#12)`)
- PR 대상 브랜치는 `dev`다. 본문에 관련 이슈(`Closes #12` 또는 `Refs #12`), 작업 목적, 변경 범위, 검증 방법과 결과를 적는다.
- PM이 필수 리뷰어다. 해당 도메인 담당자가 따로 있으면 리뷰어로 추가하고, 공용 영역(`app/core`, Docker Compose, CI 등)을 고치면 C를 리뷰어로 추가한다.
- 승인과 CI(`ruff`, `pytest`) 통과를 확인한 뒤 `merge commit`으로 병합한다. 충돌이 나면 PR 작성자가 최신 `dev`를 작업 브랜치에 `merge`해서 해결한다.
- `dev` → `main` 배포 PR은 C가 올린다.
- **커밋·푸시·PR 생성 전에는 반드시 사용자에게 먼저 물어본다.**
- **`.env`, API Key, 비밀번호, 개인정보가 담긴 파일은 절대 커밋하지 않는다.** 7주차 평가에서 GitHub 키 노출을 확인한다. 커밋 전에 변경 목록에 비밀 값이 없는지 확인한다.

## 10. 사용자와 대화하는 방식
- 쉬운 한국어로 간결하게 설명한다.
- 문서에 없는 내용은 추측하지 말고 사용자에게 확인한다.

## 11. 미확정 사항 (정해지면 이 문서를 고친다)
- ML/DL 모델(4주차 필수) → B의 리뷰 불만 분류 모델 비교로 대응 예정
- 식약처 원료·사용제한 원료 API, NAVER 트렌드 API → 12/11 전에 실제 호출로 확인
- AI Hub 리뷰 데이터의 다운로드 승인 소요 시간
- 자체 sLLM 필수 여부 → 멘토 확인 예정 (A2, 6주차)
