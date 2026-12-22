# 0e8bed1d ORCH 단일 명칭 — 현재 판 실측 (2026-12-22 · 읽기 전용)

구현 커밋 (기존 · 위치와 SHA 연결만): 99c67c88 (ORCH 1차) · bd1fe163 · 30fbcefb · c9221b3c (3490ba71 정본 읽기) · 3e32198e (9bb9e8c3 · ENV_PENDING 6→0) · 단일 resolver `.claude/scripts/lib/orch_names.py`

| 확인 | 명령 | 결과 [확인] |
|---|---|---|
| 이행 대기 환경변수 | `python -X utf8 .claude/scripts/lib/orch_names.py` | product orch · display ORCH · env_prefix ORCH_ · ENV_PENDING `()` (orch_names.py:57) |
| 명칭 시험 | `pytest .claude/scripts/tests/test_orch_names_20261218.py` | 26 passed 9.73s |
| resolver 우회 직접 읽기 (Python · 시험 제외) | `grep -rnE "environ...ORCA_|getenv(ORCA_"` .claude/scripts·hooks·plugins | 4곳 — broker.py:49 · repair_sandbox.py:40 · state_db.py:27 · request-ledger.py:57 · 모두 orch_names import 실패 시 대체 경로이며 `ORCH_` 먼저 읽고 레거시 `ORCA_` 는 이행 호환 |
| 셸 스크립트 직접 읽기 | `grep -rnE '\$\{?ORCA_'` *.sh | 0건 |

유지한 제약: 감사 이력·repo·원격·원장 R/key·SHA 변경 없음 · 물리 rename 없음 · 일괄 치환 없음.
남은 것 [미확인]: 사용자 화면 문구(표시명) 전수 대조는 이번 실측 범위 밖.
