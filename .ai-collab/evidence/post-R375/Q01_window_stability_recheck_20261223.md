# Q01 (R791) · 창 안정성 기존 시험 재실행 + 같은 유형 누락 1건 (2026-12-23)

지시 R791 «창 안정성 기존 6시험 증거 우선 종결 요청 · 접근 가능한 실측만» 대응.

## 1. 기존 창 안정성 시험 재실행 (현재 main · 이 PC)

| 시험 파일 | 대상 |
|---|---|
| test_q01_hook_child_window_flags_20261214.py | 훅 5파일 자식 호출 창 숨김 플래그 (AST) |
| test_block_visible_windows_quoted.py | 보이는 창 차단 훅 |
| test_approval_gate_p0.py | 승인 게이트 (git 자식 호출 포함) |
| test_session_write_guard_r375*.py | 쓰기 보호 훅 (git status 자식 호출) |

결과: **290 passed** (58.9초) [확인 · 실행 출력].
`test_r325_ai_collab.py::test_r377_every_subprocess_run_hides_console_from_consoleless_parent` (R377 · ai-collab-report 의 모든 subprocess 호출 창 숨김) 은 아래 2절.

## 2. 같은 유형 누락 1건 발견·수정

- 12-22 197f1da1② 로 추가된 `ai-collab-report.py` `_closure_signal` 의 `subprocess.run` 에 `creationflags` 없음 → test_r377 **실패** [확인 · 1 failed] (12-23 계약 시험 71파일 실행 중 발견).
- 위험: ai-collab-report 는 loop-runner(pythonw · 콘솔 없음)에서도 실행 → 종결 신호 기록 때 새 콘솔 창 [추정 · R377 과 같은 경로 · 이번에 화면 재현 안 함].
- 수정: `creationflags=_child_creationflags()` (기존 정본 헬퍼 재사용) → test_r377 **pass** + 분리한 종결 신호 시험 pass.
- 12-14 Q01 AST 시험은 훅 5파일만 검사 → ai-collab-report 는 test_r377 이 따로 검사 (이번 실패도 그 시험이 잡음 · 검사 공백 아님).
- 코드 반영 = 다음 게이트 묶음 (현재 gate118 묶음과 분리).

## 3. 분리·미측정 (지시대로)

- MCP/worker 지연 표본 · 3PC 외부 실측 = 외부 차단 분리 (이 PC 만 접근 가능).
- 순간 창 화면 캡처 재현 = 미측정 (이번은 시험·소스 근거만).
