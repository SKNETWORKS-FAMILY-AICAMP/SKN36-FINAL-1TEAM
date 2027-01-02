# Django 웹 서버

화면, 로그인, 권한과 **모든 저장**을 맡는다. 계산은 FastAPI(`backend/`)가 한다.

> 로컬은 기본으로 **DB 없이** 실행하고, 회원가입과 로그인은 준비 중이라고 안내한다. 서버는 공용 PostgreSQL에 연결한다([앱 연결](../docs/architecture/ec2-postgresql.md#앱-연결)). 전체 상태는 [dev2 서비스 기반 구조](../docs/architecture/dev2-service-foundation.md)에 있다.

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
| http://localhost:8080/health/ | Django 실행 확인 |

예전 `dev` 폴더에서 켠 컨테이너가 있으면 이름과 포트가 겹친다. 그 폴더에서 `docker compose down`을 먼저 실행한다. DB 볼륨은 남는다.

Django와 FastAPI의 연결, 참조 자료 상태는 아래 명령으로 확인한다.

```powershell
docker compose exec web python manage.py check_backend
```

### 로컬에서 DB에 연결하기

[refdata 안내](refdata/README.md)대로 로컬 DB `refdb`에 표를 만든 뒤 `.env`에 아래 값을 넣고 다시 켠다. 공용 DB 주소는 넣지 않는다.

```text
DJANGO_DATABASE_ENABLED=1
DATABASE_URL=postgresql://fitch:dev-only-refdb@refdb:5432/fitch
REFERENCE_DATABASE_URL=postgresql://fitch:dev-only-refdb@refdb:5432/fitch
```

```powershell
docker compose exec web python manage.py check_database
```

## 서버별 역할

```text
브라우저 → Nginx → Django(web/) ─→ FastAPI(backend/)   계산만
                        └→ PostgreSQL       모든 저장
```

| 서버 | 맡는 일 |
| --- | --- |
| Django | 로그인, 권한, 소유자 확인, 프로젝트 · 실험대 · 대화 · 노트 · 문서 · 실행 기록 저장 |
| FastAPI | Agent 실행, 규칙 판정, 검색 등 계산. **저장하지 않고** 결과만 돌려준다 |

2026-12-28 팀 결정이다.

| 폴더 | 내용 |
| --- | --- |
| `accounts` | 회원가입, 로그인, 로그아웃, 세션, 내 정보, 탈퇴 |
| `workspace` | 프로젝트, 개발 조건 버전, 실험대, 대화 조회 |
| `market` | 시장 인텔리전스 (Django 템플릿, 검색 노출용). 수치는 비어 있고, 새 시장 자료를 연결하면 채운다 |
| `ai_gateway` | FastAPI 호출, 실행 기록, 중복 실행 방지, 하루 횟수 |
| `../frontend/src` | 로그인 후 화면 (React) |

## 화면 권한

| | 시장 인텔리전스 | 워크스페이스 · 랩실 · 기획서 · 결과물 |
| --- | --- | --- |
| 게스트 | O | 로그인 화면으로 이동 (API는 401) |
| 회원 (DB 연결 뒤) | O | O |

로그인이나 회원가입을 마치면 항상 워크스페이스로 이동한다.

## API

| API | 비회원 | 회원 |
| --- | --- | --- |
| `GET · PATCH · DELETE /api/me/` | `401` | 내 정보 조회, 수정, 탈퇴 |
| `GET · POST /api/projects/`, `GET /api/projects/{id}/` | `401` | 내 프로젝트 목록, 생성, 조회 |
| `PUT /api/projects/{id}/conditions/` | `401` | 개발 조건의 새 버전 저장. 화면이 본 버전이 낡았으면 `409` |
| `GET · PUT /api/projects/{id}/bench/` | `401` | 실험대 성분 · 농도 · pH |
| `GET /api/projects/{id}/chat-messages/?channel=lab` | `401` | 저장한 대화 |
| `POST /api/projects/{id}/ai-runs/` | `401` | 성분 질문 실행. 같은 `request_id`는 다시 실행하지 않고, 하루 횟수를 넘으면 `429` |
| 아직 만들지 않은 주소 | `401` | `503` 준비 중 |

DB 없이 켜면 로그인할 수 없어 모두 `401`이다. 하루 횟수는 `config/settings.py`의 `AI_DAILY_LIMIT`이고, 실패한 실행은 세지 않는다.

기다리는 시간은 FastAPI 45초(예정), Django 50초, gunicorn · Nginx · CloudFront 60초다.

## 개발 규칙

- 프로젝트는 소유자 본인 것만 조회한다. 남의 프로젝트는 404로 답한다.
- API는 기본으로 로그인이 필요하다. 공개 API만 `permission_classes`를 따로 지정한다.
- FastAPI의 `/internal` 주소는 Django만 부른다. 이메일 같은 회원 정보는 보내지 않는다.
- React에서는 `src/shared/api/client.js`의 `api()`로 호출한다. 세션과 CSRF가 자동으로 처리된다.
- 비밀번호와 키는 `.env`에만 둔다. 새 항목은 `.env.example`에 이름만 추가한다.

## 테스트

```powershell
docker compose exec web python manage.py test
```

로그인 규칙은 메모리 SQLite로 따로 확인한다. 실제 DB에는 연결하지 않는다.

```powershell
docker compose exec -e DJANGO_DATABASE_ENABLED=1 -e DATABASE_URL=sqlite://:memory: web python manage.py test
```

## 서버에서 실행하기

[infra/aws/README.md](../infra/aws/README.md)를 따른다. 로그인 쿠키는 HTTPS에서만 동작하므로 CloudFront 주소로 접속해야 한다.
