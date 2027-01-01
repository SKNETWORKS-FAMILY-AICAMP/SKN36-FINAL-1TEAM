# dev2 서비스 기반 구조

이슈 #202. 예전 `dev`의 화면과 실행 환경만 골라 `dev2`로 옮겼다. **DB, 데이터, AI는 연결하지 않았다.**

- 기준: `dev2` `30b7db9`, 참고: `dev` `61d0028` (Django·Docker·배포 파일은 `d7c3c5b`, 화면은 `dev` 최신)
- `dev`를 merge하지 않았고, 마이그레이션도 없다.

## 구조

```mermaid
flowchart LR
  B[브라우저] --> CF[CloudFront] --> N[Nginx] --> W[Django: 화면·로그인·저장]
  W -->|X-Internal-Key| F[FastAPI: 계산]
  W -.준비 중.-> PG[(새 PostgreSQL + pgvector)]
  F -.준비 중.-> PG
  F -.준비 중.-> AI[sLLM · Agent · RAG · Rule Engine]
```

점선은 아직 없는 연결이며, 방식도 확정되지 않았다. 데이터베이스는 **PostgreSQL + pgvector로 확정했고 Neo4j는 쓰지 않는다**(2026-12-30 팀 결정). CloudFront는 AWS에서만 쓴다.

| 구성 | 역할 |
|---|---|
| Nginx | 외부 요청을 Django로만 보낸다. AWS에서는 CloudFront를 거치지 않은 요청을 403으로 막는다 |
| Django (`web/`) | 시장 화면과 로그인 화면(템플릿), 권한 확인, 앞으로의 모든 저장 |
| React (`frontend/`) | 로그인 뒤 `/app` 화면. 빌드 결과를 Django가 정적 파일로 제공한다 |
| FastAPI (`backend/`) | 계산 전용. 외부에 포트를 열지 않고, 저장하지 않는다 |

## 상태 확인

| 확인 | 뜻 |
|---|---|
| Django `/health/`, FastAPI `/health` | 서버가 켜져 있다. 데이터 준비와는 관계없다 |
| FastAPI `/internal/status` | `data_ready`는 참조 DB에 접속되고 자료가 있는지 알려 준다. AI 기능의 준비 여부는 아니다. 내부 키가 필요하다 |
| `python manage.py check_backend` | Django에서 FastAPI까지의 연결, 키, 준비 상태를 한 번에 확인한다 |

## 지금 되는 것과 안 되는 것

| 기능 | 지금 | 연결한 뒤 |
|---|---|---|
| 시장 인텔리전스 | 지도, 국가·제품 선택, 화면 틀. 수치는 "연동 준비 중" | 수치, 그래프, 추천 |
| 로그인, 회원가입 | 화면만 열린다. 제출하면 503 | 회원 표가 생기면 사용 |
| 워크스페이스, 랩실, 기획서, 결과물, 캘린더, 레이더 | 로그인이 필요해 볼 수 없다 (API 401) | 프로젝트 저장 API와 새 자료를 연결하면 사용 |
| AI 실행 | FastAPI가 503으로 답한다. 가짜 답은 없다 | Agent 연결 |
| 관리자 화면 | 꺼짐 (404) | DB를 켜면 열린다 |

노트와 문서는 예전처럼 브라우저에만 저장된다.

## 환경변수

| 이름 | 필요 | 설명 |
|---|---|---|
| `DJANGO_SECRET_KEY`, `INTERNAL_API_KEY` | 필수 | 서버에서는 `dev-only`로 시작하는 값을 거부한다 |
| `DJANGO_ALLOWED_HOSTS` | 서버 필수 | 접속 주소 |
| `DJANGO_CSRF_TRUSTED_ORIGINS`, `ORIGIN_VERIFY` | AWS 필수 | `fitch-dev` 스택이 만든다 |
| `HTTP_PORT` | 선택 | 로컬 기본 8080 |
| `DJANGO_DATABASE_ENABLED` | 서버는 `deploy.sh`가 켠다. 로컬은 선택 | `1`이면 `DATABASE_URL`로 회원·저장 DB에 연결한다. 비어 있으면 DB 없이 실행한다 |
| `REFERENCE_DATABASE_URL` | 서버는 `deploy.sh`가 만든다. 로컬은 선택 | FastAPI가 참조 자료를 읽는 주소(읽기 전용) |

실행 방법은 [web/README.md](../../web/README.md), AWS는 [infra/aws/README.md](../../infra/aws/README.md)를 따른다.

## 옮긴 것

| 영역 | 처리 |
|---|---|
| `web/static/{css,img,js}`, `web/templates` | 디자인과 이미지는 그대로. 시장 템플릿은 자료가 없을 때의 안내를 추가 |
| `web/config`, `web/accounts` | DB 스위치 추가, `projects`·관리자 분리. 로그인·CSRF·쿠키 규칙은 유지 |
| `web/market` | 지도·국가·숫자 표기만 유지. 시연 수치와 계산 제거, 제품은 세럼·토너·크림 3종 |
| `web/ai_gateway` | FastAPI 호출만 유지, 연결 확인 명령 추가 |
| `backend/app/main.py`, `api/internal.py` | 앱 시작, 상태 확인, 내부 인증만 남겨 다시 작성 |
| `frontend` | 화면과 동작 유지. 성분·행사·제조사·판매·수출 시연 자료 제거 |
| Docker, Nginx, `infra/aws` | PostgreSQL·Neo4j 컨테이너와 자동 migrate 제거. CloudFormation과 Nginx 파일은 그대로 |

## 옮기지 않은 것

| 대상 | 이유 |
|---|---|
| `data/**`, `backend/app/ai/{ontology,retrieval}`, `domains/{ingredients,manufacturers,market,radar}`, `api/reference.py`, `core/{reference_db,tool_threads}.py` | 예전 수집·전처리·조회·RAG 구현 |
| Django 마이그레이션, `web/config/fields.py`, `web/market/{data,source}.py` | 예전 DB 구조와 시연 수치 |
| `backend/app/ai/{agents,tools,workflows}`, `sllm_*.py`, `api/router.py`, `core/{database,team_api}.py`, `domains/{experiments,projects}` | 보류. 다른 담당자의 코드이고 SQLite·예전 자료와 묶여 있다 |
| `web/projects`, `web/ai_gateway/{models,views,urls}.py` | 보류. 서비스 표가 정해진 뒤 연결한다 |
| `ml/**`, 팀 공용 문서 | 보류. 담당자와 팀이 정한다 |

## 보호한 자료

`data/pipelines` 121개, `docs/data` 22개, `docs/architecture/integrated-erd` 26개와 `data`의 `.gitkeep` 2개, `pyproject.toml`, `uv.lock`, `.python-version`, `.gitignore`까지 175개 파일의 해시가 #202를 마칠 때 `30b7db9`와 같았다. 이후 #204에서 `pyproject.toml`과 `uv.lock`만 바꿨다. 서비스는 이 파일들을 읽지 않고, Docker 이미지에도 `data`와 `docs`를 넣지 않는다.

## 앞으로 연결할 자리

아래는 코드 위치만 적은 것이다. 표, 칸, API 형식은 정하지 않았다.

| 할 일 | 위치 |
|---|---|
| 회원 표 | `web/accounts/models.py`. 표 정의와 마이그레이션은 #200에서 추가했다. 아직 DB에 연결하지 않았다 |
| 프로젝트·실험대·대화 API | `web/config/urls.py`의 `api/projects/` 자리(지금 503) |
| 시장 수치 | `web/market/analysis.py`의 `dashboard()`, `web/market/views.py`의 `result` |
| 성분, 행사, 제조사, 레이더, 수출 | `frontend/src/features` 아래 `ingredients.js`, `events.js`, `Makers.jsx`, `scenarios.js`, `exports.js` |
| PostgreSQL 조회, pgvector 검색, Agent | `backend/app`. PostgreSQL은 `core/database.py`의 `reference_db()`로 읽는다. 연결은 서버가 켜질 때가 아니라 요청을 처리할 때 한다 |

## AWS 배포

- 2026-12-30 AWS에 배포했다(#204). 결과와 롤백 방법은 [dev2 AWS 배포](dev2-aws-deployment.md)에 있다.
- 로그인은 DB를 연결한 버전을 배포하면 열린다. 프로젝트 저장 API는 아직 없다.
- 새 공용 DB는 EC2의 PostgreSQL이다([EC2 공용 PostgreSQL](ec2-postgresql.md)). Supabase는 쓰지 않는다. 앱 연결 코드는 준비했고 서버에는 아직 배포하지 않았다([앱 연결](ec2-postgresql.md#앱-연결)).

## 확인 결과 (2026-12-30)

| 항목 | 결과 |
|---|---|
| Django 테스트 | PASS. DB 끔 30개 중 18개 실행, DB 켬(메모리 SQLite) 24개 실행. 나머지는 다른 모드용이라 건너뜀 |
| FastAPI 테스트 | PASS 9개 |
| Ruff, Django check, React 빌드 | PASS |
| Docker 운영·개발 구성 실행 | PASS. DB 관련 환경변수 없음, migrate 실행 없음 |
| 화면 | PASS. 데스크톱과 모바일(375px), JavaScript 오류와 깨진 이미지 없음 |
| 로그인 뒤 React 화면 | PASS(대체 확인). 저장소 밖 시험 서버가 API 응답을 대신했다. 실제 로그인으로는 확인하지 못했다 |
| 배포 스크립트 | 문법과 설정 읽기만 PASS. 이후 예행연습은 [dev2 AWS 배포](dev2-aws-deployment.md)에 있다 |
| AWS, CloudFront 실제 상태 | #204에서 확인. [dev2 AWS 배포](dev2-aws-deployment.md) 참고 |
| React lint | NOT RUN. 프로젝트에 설정이 없다 |

## 남은 일

- `neo4j` 패키지는 #204에서 `pyproject.toml`과 `uv.lock`에서 뺐다. 지금 쓰지 않는 `onnxruntime`, `tokenizers`는 임베딩 방식이 정해질 때 함께 정리한다.
- #200과 `web/manage.py`, `web/config/__init__.py`, `web/config/settings.py`, `.env.example`이 겹친다. 나중에 합치는 쪽이 충돌을 풀고 DB 스위치를 유지한다.
