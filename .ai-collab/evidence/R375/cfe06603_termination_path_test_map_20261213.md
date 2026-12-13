# R375 cfe06603 — 종료·timeout·취소·재시작·예외 경로 × 기존 시험 대조 (2026-12-13 23:5x · 읽기 전용)

12-13 remaining-12 판정 잔여 «종료·취소·재시작 경로 기존 시험 대조». 방법: `tests/test_*.py` 키워드 후보(아래 수) → 대표 시험 본문 Read 로 실제 검증 내용 확인. 키워드 수는 후보일 뿐 결론 아님.

| 영역 \ 경로 | timeout | 종료(kill·트리) | 취소(인터럽트) | 재시작·재개 | 예외 |
|---|---|---|---|---|---|
| 후보 파일 수: MCP | 7 | 4 | 3 | 2 | 7 |
| 후보 파일 수: headless Chrome | 2 | 1 | 1 | 1 | 1 |
| 후보 파일 수: Git | 35 | 23 | 8 | 13 | 25 |
| 후보 파일 수: 회귀 게이트 | 39 | 24 | 10 | 14 | 31 |
| 후보 파일 수: Hook | 54 | 29 | 10 | 18 | 32 |

## 본문 확인한 대표 시험 [확인]

| 경로 | 시험 | 실제로 검증하는 것 |
|---|---|---|
| MCP timeout·트리 종료 | `test_phase17_ops_fixes::test_cfe0_mcp_launch_timeout_kills_grandchild_tree` | npm.cmd→cmd→손자 ping 을 기한(2초)에 트리째 종료 · 손자 잔존 0 (실프로세스 조회) · 정상 경로 출력 유지 |
| Hook(Stop) timeout | `test_r363_stop_dispatcher_blocks_runs_async_and_kills_timeout` · `test_r375_stop_async_runs_even_if_dispatcher_killed_during_sync` | Stop 디스패처 시간 초과 종료 · 동기 단계 중 디스패처가 죽어도 비동기 단계 실행 |
| 회귀 게이트 timeout | `test_phase20_v10_safety::test_runner_timeout_kills_own_grandchild` · `test_regression_gate_timeout_default_and_env` | 시험 실행기 시간 초과 시 자기 손자까지 종료 · 기본값·환경 변수 |
| 프롬프트 훅 전체 기한 | `test_r375_prompt_stall_20261213` (6e2f883e 이전 05fee056) | 훅별 대기 = 남은 예산 · 필수 훅 실패 표시 |
| 다음 할 일 기록 강제 종료 | `test_next_actions_persistence::test_r375_8fed_real_process_killed_before_replace_resumes_exactly_once` | 실제 자식 프로세스 os._exit(교체 직전) → 다음 실행이 정확히 1번 이어받음 |
| CLI 세션 비정상 종료 | `test_cli_sentinel_r375_20261213` (b8e2e03f) | 실제 프로세스 종료 감지 · 살아 있는 장시간 세션 무개입 · pid 확인 불가 = 보류 · 중복 0 |
| fsync 실패 (이번 회차) | `test_next_actions_persistence::test_r375_0349_fsync_failure_never_replaces_and_keeps_intent` | 정본 교체 3경로 fsync 실패 = 교체 안 함·의도 보존 (게이트 중) |

## 공백 [확인]
- **headless Chrome**: 실제 런타임 사용처 = `capture-browser-errors.py` (나머지 10여 개는 문서·그림 빌더). `finally: browser.close()` 는 있으나 **이 스크립트를 실행하는 시험 0건** · `page.goto` 에만 timeout · `chromium.launch` 자체가 멈출 때 상한 없음 · 취소(Ctrl+C) 시 브라우저 잔존 여부 미측정. 결함 재현 전이라 수정하지 않음 (입증된 결함만 수정 원칙).
- MCP 재시작·취소: 후보 2~3 파일이 등록·설정 시험 위주 — MCP 서버가 도중에 죽은 뒤 재기동 경로의 실프로세스 시험 없음 [확인 · 후보 본문 대조].
- 이 표는 Claude 작성 · 독립 대조 전.
