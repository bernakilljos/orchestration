# 6874944c · 8a749900 — 시험의 운영 상태 오염 원인·수정·분류 (2026-12-18)

## 판정 요약
- **원인 [확인]**: `tests/test_r338_background_wait.py`
  - 이 시험은 `rl.LEDGER`만 임시 폴더로 바꿉니다. 그런데 `request-ledger.py`의 상태 파일 경로 상수는 import할 때 이미 운영 경로로 정해져 있습니다. 그래서 시험이 운영 경로에 그대로 썼습니다.
  - 해당 상수: `DISPATCH_LOG`, `BACKUP`(prev.json), `LOCK`, `GATE_LOOP_FILE`(auto-continue·reentry 파일이 여기서 파생), review-ts-cache.
  - 회귀 게이트는 작업 폴더에서 시험을 돌리므로, 게이트를 돌릴 때마다 오염이 생겼습니다.
- **오염 경로 3가지 [확인]**:

| 운영 파일 | 증거 |
|---|---|
| `.claude/state/dispatch-log.jsonl` | 가짜 pause/resume. 게이트 1회당 약 72건, conftest 고정값 `commit 25.0% · 물리 None%` |
| `.claude/state/request-ledger.prev.json` | 12-18 14:27, 1건짜리 시험 원장으로 덮어써짐. 운영 원장 본체 660건은 무손상 |
| `.claude/state/auto-continue-s338-25ca1c885c.json` | 12-18 14:31 생성. 시험 세션 id `s338` |

- **writer 특정 방법 [확인]**: 격리 worktree(TEMP)의 `_dispatch_append`에 탐지 코드(PROBE)를 넣고 후보 시험을 돌렸습니다. 잡힌 기록 72건은 모두 r338에서 나왔습니다.
  - `test_ebd8_every_setting_combination_of_auto_continue`: 71건(576개 조합이 메모리 blocked/normal을 번갈아 감)
  - `test_memory_shortage_really_stops_auto_continue`: 1건
  - 같은 실행 동안 운영 로그 건수는 `1672 → 1672`로 변하지 않았습니다. 격리가 효과 있었다는 근거입니다.
- **화면 «HH:MM 부터 N분째»가 틀렸던 이유 [확인]**: `_note_dev_pause`는 로그의 마지막 memory 이벤트가 pause이면 그 시각을 중지 시작 시각으로 씁니다. 시험이 남긴 가짜 pause가 그 기준점이 됐습니다.

## 수정 (request-ledger.py)
1. `_sp(cur, default)`: 상태 파일 경로를 시험에서 따로 바꾸지 않았으면 현재 `LEDGER` 폴더를 따르게 했습니다. 시험이 monkeypatch로 직접 바꾼 값은 그대로 둡니다.
   - 대상: `_dlog()`, `_backup()`, `_lock()`, `_gate_loop_file`(auto·reentry가 파생), `_review_ts_cache_file`
2. 기존 원장 보호 함수 `_guard_operational(path)`를 재사용해 적용 범위를 넓혔습니다.
   - 시험 프로세스의 판별 기준은 `PYTEST_CURRENT_TEST` 또는 `ORCA_TEST_MODE`이고, 자식 프로세스에도 그대로 전달됩니다.
   - 이 프로세스가 TEMP 밖 상태 파일에 쓰려 하면 `LedgerError`를 냅니다. 조용히 쓰는 대신 실패로 드러나게 하는 fail-closed 방식입니다.
   - 적용한 쓰기: dispatch-log, stop-gate-loop(2곳), auto-continue, stop-loop 카운터, reentry, review-ts-cache
3. 8a749900 결함 A를 고쳤습니다.
   - 종전에는 막힌 원인과 관계없이 재개 조건을 «commit ≤ 75%» 하나로 표시했습니다.
   - 이제 `_pause_resume_cond`가 실제 원인별로 조건을 만듭니다: commit 초과, commit 여유, 물리 여유, RAM 표 신규 0 구간의 해제선(정책 `agent_counts_by_memory`에서 계산, 예: «물리 RAM <80% · 지금 82.4%»).
   - 물리 RAM 수치를 못 잰 경우 `None%` 대신 «미측정»으로 표시합니다.

## 역검증 [확인]
| 시험 | 수정 전 | 수정 후 |
|---|---|---|
| `test_r303_ledger_safety.py::test_6874944c_ledger_only_patch_keeps_side_files_in_tmp` | FAIL | PASS |
| `test_r303_ledger_safety.py::test_6874944c_state_write_outside_temp_fails_closed` | (수정 전 판에서 돌리면 운영 폴더에 파일이 생기므로 돌리지 않음) | PASS |
| `test_r375_stop_reentry_20261215.py::test_8a749900_resume_cond_*` (2건) | FAIL 2 | PASS |
| 기존 계약 `test_r303_ledger_safety.py` 전체 / `test_r375_stop_reentry_20261215.py` 전체 | — | 15 / 39 통과 |

- 운영 파일 해시는 수정·시험 전후가 같습니다: dispatch-log `8ae8e487…`, prev.json `51280f17…`.
- 회귀 게이트는 `gate-isolated`(TEMP worktree)로 돌립니다. 결과는 다음 보고에 붙입니다.

## 오염 분류 (운영 dispatch-log memory 이벤트 1,672건 · 읽기만 · 삭제·수정 없음)
| 분류 | 건수 | 판정 기준 |
|---|---:|---|
| test | 1,633 | pause의 detail이 conftest 고정값(`commit 25.0%` + `물리 None%`)과 일치, 또는 그런 test pause 뒤 2초 안에 나온 resume |
| real | 16 | 실제 수치가 기록된 pause(8건)와 그에 이어진 resume |
| unknown | 23 | 실제 훅이 시험의 가짜 pause를 닫은 resume. 쓴 주체는 실제 훅이지만 중지 시간은 가짜 기준점에서 계산됨 |

- 첫 real: 2026-12-15T06:58:07Z(commit 88.5%). 첫 test: 2026-12-15T07:50:33Z. 시험 기록이 몰린 구간은 33개입니다.
- 실제 중지 8구간(UTC): 12-15 06:58(2분), 12-16 22:39(42분), 12-17 00:02(0분), 12-18 00:22·00:24·00:30(1·4·8분, 물리 80% 이상 RAM 표 구간), 03:55(1분, commit 90.0%), 05:31(0분, 물리 80.0%)

## 보존 (P0 지시 «원본·해시·백업 보존»)
- 운영 파일은 수정·삭제하지 않았습니다. 사본과 해시는 세션 임시 폴더에 있습니다: `dispatch-log.snapshot-1438.jsonl`, `request-ledger.prev.snapshot-1515.json`, `state_hashes_1515.txt`
- 판정에 필요한 사용자 결정: 아래 정리는 모두 승인 대상이라 아직 실행하지 않았습니다.
  1. 운영 dispatch-log에서 test 1,633건 제거
  2. 오염된 prev.json을 현재 원장으로 다시 만들기
  3. `auto-continue-s338-*.json` 삭제

## 같은 종류 점검 범위
- 이번에 고친 범위: `request-ledger.py`의 import 시점 상태 경로 전부(5종)와 상태 쓰기 8곳
- 아직 보지 못한 범위 [미확인]: 다른 스크립트·훅의 import 시점 상태 경로. 격리 게이트 전후로 운영 `.claude/state` 목록을 비교해 새로 생긴 파일이 있는지 확인하는 것으로 대신합니다(다음 보고).
