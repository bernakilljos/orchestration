# Q01 (R791) · 훅 자식 프로세스 창 숨김 누락 10곳 보완 (2026-12-14)

기존 `R376_R377_reverify_20261214.md` 결론 «실제 외부 프로그램 호출(git, bash) 은 모두 헬퍼 사용 · 미충족 위험 없음» 을 소스로 재확인 → **사실과 다름** [확인].
디스패처(tool-dispatch·prompt-dispatch)가 실제로 부르는 훅에서 외부 프로그램을 창 숨김 플래그 없이 띄우는 호출:

| 파일 | 줄(수정 전) | 프로그램 | 조치 |
|---|---|---|---|
| prompt/inject_compact_reminder.py | 178 | git status | `creationflags=_cf()` |
| tool/approval_gate_detect.py | 300·304·320 (kw dict) | git rev-parse ×3 | kw 에 creationflags |
| tool/approval_gate_detect.py | 644 · 672 · 674 · 688 | git rev-parse·symbolic-ref·remote -v·for-each-ref | creationflags |
| tool/approval_gate_detect.py | 846 | git rev-parse --show-toplevel | creationflags |
| tool/block_visible_windows.py | 217 | cygpath | creationflags |
| tool/session_write_guard.py | 146 | git status | creationflags |

- `_child_creationflags()` (파일 지역 · 기존 이름 규약) = 기존 정본 `_common.child_creationflags` 재사용 (콘솔 있는 부모 = 0 물려받음 → conhost 추가 생성 없음 · 콘솔 없는 부모 = CREATE_NO_WINDOW) · 헬퍼 못 불러오면 숨김.
- 위험: 콘솔 있는 부모(평소)에서는 원래도 창이 안 뜸 · 콘솔 없는 부모(R376 경로)에서 git/cygpath 가 새 콘솔 창을 만들 수 있었음 [추정 · 이번 세션 재현 안 함].
- 시험 `test_q01_hook_child_window_flags_20261214.py` (AST): 대상 5 파일 플래그 누락 0 (수정 전 FAIL → 후 PASS) · 역검증(누락 검출·kw 경유 통과) · 전체 훅 잔여 목록 출력 = 1 (`hooks/post_write_pycheck.py` 루트 옛 사본 · 디스패처 미등록 · 등록본 tool/post_write_pycheck.py 는 헬퍼 사용 → 범위 밖).
- 기존 훅 기능 시험(approval_gate_p0 · block_visible_windows_quoted · session_write_guard_r375) 결과는 커밋 메시지·보고서에 기록.
