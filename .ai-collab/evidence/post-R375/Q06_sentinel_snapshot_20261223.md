# Q06 (R796 Durable Execution) 단위 3 — cli_sentinel 재실행 · 스냅샷 같은 초 재현 (2026-12-23)

계획표: `.ai-collab/evidence/post-R375/Q01_Q13_reclass_20261223.md` 표 1 Q06 행 · 표 3 순서 3.

## 원 요구 (인용)
- 요청 `origin/main:.ai-collab/requests/R796.md`: «기존 멱등 키 공백 실제 호출부 확인, lease·중단·재시작·체크포인트 재현 및 중복 실행 방지» · «계층별 real-kill 기존 증거 부분 종결 요청. 최종 통합 E2E와 cli_sentinel 잔여를 분리하고 적격 독립 시험부터 진행.»
- 보고 `origin/main:.ai-collab/reports/R796.md` 남은 것: «선택: session snapshot 백업 이름 초 단위 — 같은 초 두 번 저장 = 같은 내용 덮어쓰기 [확인 부분 · 해로움 미실측]» · «cli_sentinel(7계층) 이번 재실행 안 함 [미실행]».
- 중복 확인: 멱등 키 300자는 df98fba4 에서 이미 고침(계획표 F10) → 손대지 않음. `git log --all --grep` 로 백업 이름 수정 이력 없음 [확인].

## ① cli_sentinel 7계층 재실행 [확인]
- 대상 판: HEAD 06d53202 · `lib/cli_sentinel.py` blob fa385d93 · 시험 blob 7dc17f99 (둘 다 미수정).
- 명령: `python -X utf8 -m pytest -v -p no:cacheprovider tests/test_cli_sentinel_r375_20261213.py tests/test_r375_996f_watchdog_fallback_flags_20261216.py`
- 결과: **20 passed in 6.16s** (cli_sentinel 17 — 종료 판정 6종·판독 불가·재개 정책·터미널 복구·장기 세션 미판정·비정상 종료 보존·정상 종료·다른 프로젝트 무시·pid 불명 보류·종료 코드 exit7/실제 kill(-1)·핸들 없음 / 연관 watchdog 3).
- 소스 변경 없음. 실제 운영 CLI 장애 주입은 하지 않음(격리 fixture 만).

## ② 스냅샷 백업 같은 초 덮어쓰기 — 재현됨 → 수정

### 재현 (수정 전 · 시간 조작 없음) [확인]
실제 프로세스 2개(세션 A·B 가정 · 내용이 서로 다름)를 동시에 실행, 격리 임시 cache:
```text
trial1: backups=['session-snapshot-20261223_132103.md'] sessions_in_backups=['A']
trial2: backups=['session-snapshot-20261223_132104.md'] sessions_in_backups=['A']
trial4: backups=['session-snapshot-20261223_132106.md'] sessions_in_backups=['B']
충돌(백업<2) 3/5
```

→ 해로움 실측: 같은 초 두 저장이면 **다른 세션의 스냅샷 백업 1개가 사라진다** (내용이 같은 덮어쓰기가 아님). 호출 경로 2곳: `.claude/hooks/stop-snapshot.sh:24` · `.claude/hooks/tool/periodic_snapshot.py` (plugins/exec_session_guard 원본 동일) — 한 프로젝트에 세션이 여러 개면 겹칠 수 있다.

### 변경
- `.claude/scripts/session-snapshot-save.py:158-160` — 백업 이름 `%Y%m%d_%H%M%S` → `%Y%m%d_%H%M%S_%f` + `_{pid}` (3줄 + 1줄 삭제). 정본 파일 `session-snapshot.md`·원자 쓰기·7개 상한·glob 은 그대로.
- 소비자 확인: 백업 이름을 읽는 곳은 이 파일의 7개 정리(glob `session-snapshot-*.md`)와 시험뿐 (resume-last-24h·recall-memory 는 정본 `session-snapshot.md` 만) [확인 grep]. plugins/·setup/ 사본 없음.
- 옛 초 단위 이름과 섞여도 이름 정렬 = 시간 순 (`_` > `.` 이라 같은 초면 새 이름이 뒤 = 더 최신) → 시험 2번으로 고정.

### 역검증 (새 시험 `tests/test_q06_snapshot_same_second_20261223.py` 3건)
- 수정 전 판(HEAD 판과 md5 bf15c470 동일 · 백업 scratchpad `bak/session-snapshot-save.py.pre`): **3 failed** — `assert 1 == 2`(백업 1개) · 같은 초 옛 백업 덮임 · 실제 동시 프로세스 백업 1개.
- 수정 후: **3 passed**. 실제 동시 재현 스크립트도 `충돌(백업<2) 0/5`, 5회 모두 A·B 두 세션 내용 보존.

### 기존 계약 시험 (수정 전후 같은 묶음)
`tests/test_r796_snapshot_real_kill_20261220.py`(3) · `tests/test_durable_residual_20261218.py`(15) · `tests/test_phase20_v10_safety.py::test_periodic_snapshot_real_detached_run_saves_and_logs`(1)
- 수정 전: **19 passed** · 수정 후: **19 passed** (+ 새 3 = 22 passed in 40.45s).

## 남은 것
- ③ 최종 통합 E2E (`test_q06_integration_e2e`) — 계획표 순서 12 (대 · 단독) · 이번 범위 밖 [미착수].
- 전체 회귀 게이트 미실행 (소스 1파일 3줄 + 새 시험 1파일 · 표적·계약 시험만) · 커밋·push 는 메인 몫.
- 운영 `.claude/context-cache/` 의 기존 초 단위 백업 7개는 그대로 (새 저장부터 새 이름 · 정리 순서 호환).
