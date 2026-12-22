# R375 bcb8413c — 설치판 실제 사용 경로 대조 (2026-12-22 · 읽기 전용 · 코드/대상 변경 없음)

범위: 검토 잔여 «설치판 실제 사용 경로 전부 대조» (원문 기준 7 이 가리키는 작은 파일·SQLite FTS5·git 유지보수 관련 코드). 국내 사례·기준 1~6·8 은 범위 밖 [미확인].
대상: C:\IFRS_PJT · C:\ICMAI_PJT (읽기만). 해시 = sha256 앞 16자 · kit 기준은 git HEAD blob (작업본은 미커밋 편집·줄바꿈 변환으로 다를 수 있음).
측정 시 RAM 사용률 72% (80% 미만 · pytest 미실행).

## 표

| 기능 | kit 파일:줄 | IFRS 설치본 | ICMAI 설치본 | 실제 호출 진입점 (설치판) | 실행 확인 |
|---|---|---|---|---|---|
| 개선 DB + FTS5 검색 | `.claude/scripts/lib/improvement_db.py:66` (fts5 가상 테이블) · 312-314 (삭제·삽입 동기화) · 1174-1233 (MATCH·bm25) | 일치 0f5674d3 | 일치 0f5674d3 | `settings.json:255` → `hooks/prompt-dispatch.py` → `inject-experience` (`hooks/prompt/inject_experience.py:185` import) · `scripts/learning-report.py:175` · `scripts/lib/runner.py` | ICMAI 에서 `improvement_db.py --help` 실행 성공 (rc 0 · 쓰기 없음) |
| 독립 검증기 (이력 읽기 · syntax-gate) | `.claude/scripts/lib/independent_verifier.py` | **kit 작업본과 불일치** (설치 65e57a9d · 작업본 fb9b35fe) · 설치본 = git 3693c944 (2026-12-22 22:46) 와 해시 동일 = kit HEAD 와 동일 | 일치 (설치 65e57a9d) | `hooks/tool/pre_commit_full_check.py:120,153` (syntax-gate) · `hooks/pre-commit-full-check.sh` | IFRS 에서 `--help` 실행 → 「invalid goal_id: --help」 (인자 파서가 --help 미지원 · 정상 동작 아님 · 오류만 출력 · 쓰기 없음) |
| 상태줄 컨텍스트 (작은 JSON glob·load) | `.claude/scripts/statusline_context.py:1056` (glob) | 일치 0bca8865 | 일치 0bca8865 | `settings.json:54` → `scripts/statusline-wrapper.sh` (kit·IFRS·ICMAI 동일 719b39f7) | 미실행 (stdin 입력 필요 · 재현은 e6c322c8 증거 소관) |
| 상태 DB | `.claude/scripts/lib/state_db.py` | 일치 eb5dc124 | 일치 eb5dc124 | 훅·스크립트 공통 import | 미실행 |
| broker 미러 gc (`git gc --quiet --prune=now`) | `.claude/scripts/lib/broker.py:594-634` (메모리 80% 이상 미룸 · 하루 1회 stamp) | 일치 b709b334 | 일치 b709b334 | 설치 settings.json 에 broker 등록 0건 · 호출은 broker 수동/브로커 루프 (`broker.py:501`) | 미실행 (gc 는 쓰기) |
| 훅 디스패처 / 경험 주입 | `hooks/prompt-dispatch.py` · `hooks/prompt/inject_experience.py` | 설치본 = 12-14 db3a2099 판 · kit HEAD blob 과 동일 | 동일 | `settings.json:255` | 미실행 |
| learning-report · runner | `scripts/learning-report.py` · `scripts/lib/runner.py` | 일치 | 일치 | CLI 직접 호출 | 미실행 |

## 확인된 사실
- 설치본(IFRS·ICMAI 양쪽)은 서로 동일하고, kit git HEAD 의 blob 과 동일하다 [확인 · 해시]. kit 작업본 불일치 파일 (independent_verifier·inject_experience·prompt-dispatch) 은 미커밋 편집 또는 줄바꿈 변환 차이 [추정].
- 설치판에서 FTS5 를 실제 쓰는 경로는 매 프롬프트 `prompt-dispatch → inject_experience → improvement_db.search` 단일 경로 [확인 · grep].
- improvement_db FTS 는 외부 콘텐츠(content=) 방식이 아님 (설치본 동일) → 기존 증거 «동기화 책임 문제 없음» 유지.
- git 유지보수: 설치본에서 `git maintenance` 호출은 없고, `git gc` 는 broker.py 한 곳 (`--prune=now` · 메모리 80% 미만 조건) · 대상 PC 의 settings.json 은 broker 를 등록하지 않음 [확인].
- C:\IFRS_PJT 는 git 저장소가 아니다 (`fatal: not a git repository`) → 설치본의 커밋 이력 조회 불가 · 대조는 kit 쪽 해시로만 수행.

## 미확인·한계
- 설치본 실행은 `--help` 수준만 (IFRS independent_verifier 는 --help 미지원 오류). 상태줄·FTS 검색 실제 응답은 쓰기·입력이 필요해 실행하지 않음 [미확인].
- 대상 PC 의 broker 실행 여부(프로세스·작업 스케줄러) 미조사 [미확인].
- 전역 ~/.claude 설정 경로는 금지 범위라 미조사.
