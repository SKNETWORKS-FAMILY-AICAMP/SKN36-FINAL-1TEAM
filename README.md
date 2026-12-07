# SKN36-FINAL-1TEAM

**뷰티 크리에이터 AI 오피스 — 콘텐츠팀 · 제품 연구소 · 검수실** (다중 에이전트 기반 업무 활용 플랫폼)

뷰티 크리에이터가 자기 제품을 기획할 때, AI 연구소가 공공데이터로 근거를 찾고 검수실이 규제를 지킨다.
(SK네트웍스 Family AI 캠프 36기 1팀 최종 프로젝트)

## 처음 실행하기

준비물: [uv](https://docs.astral.sh/uv/), Docker Desktop

```bash
cp .env.example .env          # 환경변수 파일 만들기 (.env 는 커밋 금지). PowerShell: Copy-Item .env.example .env
uv sync                       # 의존성 설치
docker compose up --build     # api + postgres + redis + qdrant 실행
```

- 상태 확인: http://localhost:8000/health/ready
- API 문서: http://localhost:8000/docs
- 포트가 이미 쓰이고 있다는 오류가 나면 `.env` 의 `*_PORT` 값을 바꾼다.

## 개발할 때

```bash
uv run pytest                 # 테스트
uv run ruff check .           # 코드 검사
uv run ruff format .          # 코드 정렬
```

## 폴더 구조

| 폴더 | 담당 | 내용 |
|---|---|---|
| `app/runs` | A1 | 실행 엔진 (LangGraph, 검수 반려·재작업, 승인/재개, 작업 큐) |
| `app/content` | A2 | 리서치·성분·기획·콘텐츠 에이전트, 외부 데이터 어댑터, RAG |
| `app/security` | B | 검수실 (원료·표현·근거 검수, 리뷰 불만 분류 모델) |
| `app/platform` | C | 이벤트/SSE, auth, 비용 집계, llm_client |
| `app/core` | C | 공용: 설정, DB, Redis, 상태 확인 |

- 깃 규칙: [docs/GITHUB_RULES.md](docs/GITHUB_RULES.md) (이슈 → 브랜치 → PR 흐름)
- 코드 규칙: [docs/CODING_STYLE.md](docs/CODING_STYLE.md) (초안 1.0)
- 프로젝트 맥락과 작업 규칙: [AGENTS.md](AGENTS.md) (AI 코딩 에이전트도 이 문서를 읽는다)
- 기획서: [docs/plan-v2.html](docs/plan-v2.html), 주제 요약: [docs/topic-v2.md](docs/topic-v2.md)
