# Django 웹 서버

화면, 로그인, 권한과 **모든 저장**을 맡는다. 계산은 FastAPI(`backend/`)가 한다.

## 처음 실행하기

Docker Desktop을 켠 뒤 저장소 루트에서 실행한다. 두 번째부터는 아래 명령만 쓴다.

```powershell
Copy-Item .env.example .env
```

```powershell
docker compose up --build
```

| 주소 | 내용 |
| --- | --- |
| http://localhost:8080 | 서비스 |
| http://localhost:8080/admin/ | Django 관리자 |
| http://localhost:7474 | Neo4j 브라우저 (아이디 `neo4j`, 비밀번호는 `.env`의 `NEO4J_PASSWORD`) |

관리자 계정은 `docker compose exec web python manage.py createsuperuser`로 만든다. 로컬 DB는 내 컴퓨터 안의 PostgreSQL이라 공용 DB를 건드리지 않는다.

시장 화면의 숫자는 참조 DB에서 온다. `.env`의 `FITCH_DATABASE_URL`에 참조 DB 주소를 적어야 나오고, 비워 두면 "시장 자료를 불러오지 못했어요"라는 안내가 나온다. 다른 화면은 그대로 쓸 수 있다. DB를 준비하는 방법은 [시장 조회 API](../backend/app/domains/market/README.md)에 있다.

## 서버별 역할

```text
브라우저 → Nginx → Django(web/) ─→ PostgreSQL   모든 저장
                        └────────→ FastAPI(backend/)   계산만
```

| 서버 | 맡는 일 |
| --- | --- |
| Django | 로그인, 권한, 소유자 확인, 프로젝트 · 실험대 · 대화 · 노트 · 문서 · 실행 기록 저장 |
| FastAPI | Agent 실행, 규칙 판정, 검색 등 계산. **저장하지 않고** 결과만 돌려준다 |

2026-12-28 팀 결정이다. `backend/`의 `/projects` API는 아직 자체 SQLite에 저장하므로 후속 이슈에서 Django로 옮긴다. 외부에는 열려 있지 않다.

| 폴더 | 내용 |
| --- | --- |
| `accounts` | 회원가입, 로그인, 로그아웃, 세션, 내 정보, 탈퇴 |
| `market` | 시장 인텔리전스 (Django 템플릿, 검색 노출용). 수치는 시장 API(TL-06 · 07)에서 받아 10분 동안 기억한다 |
| `projects` | 프로젝트와 개발 조건 버전 |
| `ai_gateway` | FastAPI 호출과 실행 기록 |
| `../frontend/src` | 로그인 후 화면 (React) |

## 화면 권한

| | 시장 인텔리전스 | 워크스페이스 · 랩실 · 기획서 · 결과물 |
| --- | --- | --- |
| 게스트 | O | 로그인 화면으로 이동 (API는 401) |
| 회원 | O | O |

로그인이나 회원가입을 마치면 항상 워크스페이스로 이동한다.

## API

| API | 동작 |
| --- | --- |
| `GET · PATCH · DELETE /api/me/` | 내 정보 조회, 수정, 탈퇴 |
| `GET · POST /api/projects/` | 내 프로젝트 목록, 새 프로젝트(조건 버전 1) |
| `GET · PATCH · DELETE /api/projects/{id}/` | 조회, 이름 변경, 삭제 |
| `GET /api/projects/{id}/conditions/` | 조건 버전 이력 |
| `PUT /api/projects/{id}/conditions/` | 조건 전체 변경. 지난 버전으로 보내면 `409` |
| `GET · POST /api/projects/{id}/ai-runs/` | AI 실행 기록, 새 실행. 아래 규칙을 따른다 |

### AI 실행 규칙

화면이 요청마다 `request_id`(UUID)를 만들어 `feature`, `message`와 함께 보낸다. Django는 `pending` → `running` → `success` / `failed` 순서로 기록한다.

| 상황 | 응답 |
| --- | --- |
| 처음 온 번호 | 실행하고 `201` |
| 같은 번호, 실행 중 | 다시 실행하지 않고 `202` |
| 같은 번호, 완료 | 기존 결과를 `200`으로 |
| 실패 · 시간 초과 | `502`. 다시 할 때는 새 번호를 쓴다 |
| 하루 200회 초과 | `429` |

기다리는 시간은 FastAPI 45초(예정), Django 50초, gunicorn · Nginx · CloudFront 60초다. 60초가 지나도 끝나지 않은 실행은 다음에 조회하거나 요청할 때 `failed`로 바꾼다. 늦게 온 답은 저장하지 않는다.

하루 횟수는 `AiUsage`에 따로 세므로 프로젝트를 지워도 줄지 않는다.

FastAPI와 주고받는 형식은 #143에서 정한다. 단계별 기록(`parent_run_id`, `actor`)은 형식이 확정되면 추가한다.

### API 이름과 DB 이름

DB의 표 · 칸 이름과 저장하는 값은 ERD(`data/pipelines/db_design/schema_spec.py`)를 따른다. API 이름은 `backend/app/domains/projects/models.py`와 같게 두고 serializer에서 바꾼다.

| 표 | API → DB |
| --- | --- |
| `users` | `id` → `user_id`, `brand` → `brand_name`, `export_country` → `interest_countries`, `stage` → `business_stage` |
| `projects` | `product_name` → `title` |
| `project_versions` | `market_country` → `target_country`, `quantity` → `target_qty`, `budget` → `budget_10k_krw`(만원) |
| `ai_runs` | `id` → `run_id`, `result` → `output` |

값도 다르다. 국가는 `JP` → `JPN`, 제품 유형은 `세럼` → `serum`, 사업 단계는 `planning` → `예비 창업`으로 저장한다.

아직 ERD와 다른 부분:

- `project_versions.product_type`은 ERD에 없다. 지난 조건의 제품 유형을 잃지 않도록 남겼다.
- `ai_runs`의 `feature`, `message`는 ERD에 없다.
- ERD에만 있는 칸은 해당 기능을 만들 때 추가한다.
- `projects`, `project_versions`, `ai_runs`, `ai_usage`는 Django가 만든다. `fitch_schema_service.sql`에도 같은 표가 있으므로 같은 DB에 그대로 실행하지 않는다.

## 개발 규칙

- 프로젝트 데이터는 `Project.objects.owned_by(request.user)`로만 조회한다. 남의 프로젝트는 404가 된다.
- API는 기본으로 로그인이 필요하다. 공개 API만 `permission_classes`를 따로 지정한다.
- FastAPI의 `/internal` 주소는 Django만 부른다. 이메일 같은 회원 정보는 보내지 않는다.
- React에서는 `src/shared/api/client.js`의 `api()`로 호출한다. 세션과 CSRF가 자동으로 처리된다.
- 비밀번호와 키는 `.env`에만 둔다. 새 항목은 `.env.example`에 이름만 추가한다.

## 새 AI 기능 추가하기

연결 예시는 `POST /api/projects/{id}/ai-runs/`이고, 지금은 가짜 응답(`is_mock: true`)을 돌려준다.

1. `backend/app/api/internal.py`에서 주고받을 형식을 정하고 Agent를 연결한다.
2. `web/ai_gateway/views.py`가 보내는 값을 맞추고, 결과를 Django에서 저장한다.
3. `frontend/src/features`의 해당 화면에서 시연용 데이터를 API 호출로 바꾼다. 실험대(`projects/{id}/bench/`)와 랩실 대화(`projects/{id}/chat-messages/`)는 Django에 저장한다. 노트·문서는 아직 `frontend/src/shared/draft.js`에 모여 있다.

## 테스트

```powershell
docker compose exec web python manage.py test
```

모델을 바꾸면 `docker compose exec web python manage.py makemigrations`를 실행하고 생긴 파일을 함께 커밋한다.

## 서버에서 실행하기

[infra/aws/README.md](../infra/aws/README.md)를 따른다. 로그인 쿠키는 HTTPS에서만 동작하므로 CloudFront 주소로 접속해야 한다.
