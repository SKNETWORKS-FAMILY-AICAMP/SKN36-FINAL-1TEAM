# 인계 문서 (2027-01-01 기준) — 커밋하지 않는다

## 새 세션에서 지킬 것
- 사용자: 소희(GitHub `sohee0345`). 짧고 쉬운 한국어, 표 위주.
- 커밋·PR 에 **Claude 표시를 넣지 않는다.** 커밋·푸시는 말할 때만. PR 생성·병합은 소희가 직접.
- 저장소는 **공개**: 서버 ID, 버킷 이름, 계정 ID, 키, 데이터 파일을 올리지 않는다. 공용 DB·서버 작업은 소희가 실행.
- 기준 브랜치 `dev2`. 민지 브랜치 코드는 보지 않는다(소희가 받은 zip 은 읽어도 됨).
- 아래 미추적 파일은 커밋하지 않는다: `ingredient_group_candidates.csv`, `data-pipeline-draft.md`, `fitch-architecture-*`, `integrated-erd-v5/`, `21-effect-group-design.md`, `issue-200.md`, `issues-draft.md`, `paper-loader-backup.md`, 이 파일.

## 바로 이어서 할 일
1. **#224 2단계(검색·선별) 커밋**: 브랜치 `feat/224-paper-collect`, 아직 커밋 안 함.
   - 파일: `paper_automation/{collect.py,screen.py,tests/test_collect.py}` 새 파일, `README.md`·`__main__.py`·`retractions.py`, `docs/architecture/paper-data-pipeline.md` 수정
   - 테스트 통과. 실제 검색(2026-12-11~01-01): 받음 478 → 새 311 → 후보 93
   - **모델 선별(`screen --send`)은 실제 API 로 안 돌림** (최대 약 0.05달러, 소희가 키 넣고 실행)
   - 검색식 CSV 는 저장소에 없음(받은 zip 의 `설정_목록`). 올리려면 민지 허락 필요
2. #224 3단계(본문·번역·임베딩) → 4단계(성분 연결·검사·적재·예약). 설계는 `docs/architecture/paper-data-pipeline.md`

## PR (2027-01-01 확인 시 둘 다 `dev2` 에 병합 전, 원격 푸시는 완료)
| 브랜치 | 커밋 | 내용 |
|---|---|---|
| `docs/222-ingredient-deploy` | `a6e33c9` | 성분 파이프라인 배포 문서 |
| `feat/224-paper-retraction` | `65a6e30` | 철회 확인, 되살림 방지, 설계 문서 (2단계는 이 위에 쌓임) |

## 서버 (#222) — 배포 완료
- 성분 파이프라인 타이머: Trends 월 06:30, 식약처 매월 10일 05:00 (KST). 서버 코드 `1481f02`.
- **1월 4일 06:30 뒤** `pipeline.sh status` 로 Trends 수집 `success` 확인 (서버에서 처음 실행).
- 남음: 서버 `/var/tmp/ingredient-data.tar.gz` 와 S3 `pipeline-input/` 의 파일 삭제(안 했다면), 실패 알림, OBF 자동 내려받기, 규제·광고 변경 감지.

## 정리 카드 (민지 담당)
- 방식: AI API 초안 → 코드 검사 → AI 원문 대조 → 사람 검수 → 통과한 카드만 적재. 모델 `gpt-6.2-sol`, 한 번에 3달러 상한.
- 통과 3장(어류피부추출물, 바쿠치올, 레티놀 0.1%)은 원문 조각과 대조해 맞음 확인.
- SME 는 `FC-ING-011658 실리빈`(복합체 0.8%)으로 연결. 사이클로헥사펩타이드-9 는 성분표에 없음.
- 대기: 레티놀 0.002% 1편 재확인 → 3달러어치 실행 → 편당 비용 보고. 이미 쓴 카드 비용 2.74달러, 카드 예산 20달러(포함).
- `paper_card` 표 PR 은 민지. 조건: `paper_id` 는 DB 번호, `(paper_id, chunk_no)` 외래키 `ON DELETE CASCADE`, 검수자·검수일, 질문 벡터 `text-embedding-3-small` 512, 검색에서 `retracted` 제외.

## 예산·일정
- OpenAI API 총 300달러, 66달러 사용(번역·임베딩·청킹) → 234달러. **마감 2027-01-29.**
- 팀에 제안(확정 아님): 카드 20 / 새 논문 5 / 개발·시험 110 / 시연·평가 40 / 예비 59. 동물·세포 카드는 보류.

## 기타
- ERD 최신 zip: `Desktop\ERD\09_FITCH_통합_ERD_v5_2027-01-01.zip` (버전 v5, `dev2` 문서 그대로).
- Agent 명세 초안: `Desktop\FITCH\04. 개발\FITCH_Agent_명세_dev2.md`.
