# 서비스 표 (v4.1에 추가, 2026-12-30 팀 합의)

2026-12-29 담당자별 ERD에서 화면에 꼭 필요한 13개를 가져왔다. 참조 데이터(30개 표)와 달리 Django 모델이 원본이다(`web/accounts`, `web/workspace`).

```mermaid
erDiagram
  users ||--o{ projects : user_id
  users ||--o{ ai_usage : user_id
  users |o--o{ ai_runs : user_id
  projects ||--o{ project_versions : project_id
  projects ||--o{ bench_items : project_id
  projects ||--o{ chat_messages : project_id
  projects |o--o{ ai_runs : project_id
  projects ||--o{ note_folders : project_id
  projects ||--o{ lab_notes : project_id
  projects ||--o{ lab_ab_tests : project_id
  projects ||--o{ documents : project_id
  projects ||--o{ saved_documents : project_id
  lab_notes ||--o{ lab_ab_tests : "note_a, note_b"
  documents |o--o{ saved_documents : "product_doc, marketing_doc"
  documents ||--o{ manufacturer_matches : document_id
  ingredient ||--o{ bench_items : ingredient_id
  country ||--o{ projects : target_country
  product_type ||--o{ projects : product_type
  manufacturer ||--o{ manufacturer_matches : manufacturer_id
```

| 표 | 한 행 |
| --- | --- |
| `users` | 회원 1명 (번호는 UUID) |
| `ai_usage` | 회원의 하루 AI 사용 횟수 |
| `projects`, `project_versions` | 프로젝트, 조건 버전 |
| `bench_items` | 실험대의 성분 1개 |
| `chat_messages`, `ai_runs` | 대화 1건, Agent 실행 1건 |
| `note_folders`, `lab_notes`, `lab_ab_tests` | 노트 폴더, 실험 노트, A/B 비교 |
| `documents`, `saved_documents` | 기획서 작업본, 저장한 문서 |
| `manufacturer_matches` | 제조사 추천·문의 초안 |

## 이전 ERD에서 바꾼 것

| 항목 | 이전 | 지금 |
| --- | --- | --- |
| 성분 번호 | `ING…` | `FC-ING-000000` |
| 국가 | 3자리로 저장 | 2자리(`country.country_code`) |
| 제품 유형 | 4종 | 세럼, 토너, 크림 |
| 글자 배열 칸(`TEXT[]`) | 배열 | JSON 목록 (SQLite 테스트에서도 동작) |
| 회원 칸 | `brand_name`, `interest_countries`, `business_stage` | 기존 코드의 `brand`, `export_country`, `stage` |
| 연결 칸 이름 | `user_id` 등 | 같음. `final_note_id`, `run_id` 등 |

`used_fact_ids`, `source_ids`의 근거 번호를 `paper_chunk` 기준으로 어떻게 쓸지는 RAG 구현 때 정한다.

## AI 중복 실행 방지

예전 서비스와 같은 방식이다. 화면이 요청마다 `request_id`(UUID)를 만든다.

- **DB:** `ai_runs`에서 같은 프로젝트의 같은 `request_id`는 한 번만 저장된다.
- **Django(`web/ai_gateway/runs.py`):** 실행 전에 같은 번호를 찾아, 있으면 FastAPI를 부르지 않고 기존 실행을 돌려준다. 실패한 뒤 다시 할 때는 새 번호를 쓴다.
- Agent의 하위 실행(`parent_run_id`가 있는 행)은 `request_id`를 비운다.
- 프로젝트가 없는 게스트 요청은 DB가 막지 않는다.

## 코드에서 지켜야 하는 것 (DB가 막지 않음)

- 대화를 지우면 그 대화의 `ai_runs`에서 `input`, `output`, `validation_result`를 비운다.
- 문서는 문서마다 최근 10개 버전과 확정본을 남긴다.
- 삭제 규칙(탈퇴 시 함께 삭제 등)은 Django가 처리한다. SQL로 직접 지우면 적용되지 않는다.
- 성분이 합쳐지면 `bench_items`의 번호를 먼저 옮겨야 옛 성분을 지울 수 있다.
- 탈퇴 말고 프로젝트만 지워도 `ai_runs` 줄은 남는다.
