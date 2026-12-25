# dc667bef 1항 — ICMAI «Bypass 중 Dangerous rm 확인» 발생 계층 구분 (2026-12-18 · 분석 단계)

기준: kit HEAD 7fae0f83 (dc667bef 포함). 이번 문서는 1항(계층 구분)만 다룬다. 2~4항(생성물 정리 소유권 검증·반례 격리 시험·구현)은 미착수.

## 1. ORCH 승인 게이트가 제기한 확인인가 — 아니다 [확인]
`approval-gate.py detect` (정본 패턴) 에 보고된 명령 형태를 그대로 넣은 결과 (스크립트: scratchpad detect_cases.py · 출력 원문 요약):

| 명령 | ORCH 판정 |
|---|---|
| `rm -f after/*` | 위험 아님 (null) |
| `rm -f after/a.png after/b.png` | 위험 아님 (null) |
| `rm -rf after/` · `rm -rf after` | data_loss (`rm -r — 폴더 삭제`) |
| `taskkill /F /PID 1234` | 위험 아님 (null) |
| `Remove-Item -Recurse -Force after` | data_loss |

→ 화면의 «rm -f 상대경로 after/*» 는 ORCH 패턴에 걸리지 않는다. 같은 화면의 «Dangerous rm» 확인은 ORCH 가 아니라 Claude Code 자체 안전 확인으로 판단한다. 단, 실제 ICMAI 세션의 Hook 이벤트 기록·permission_mode 원본은 아직 대조하지 않았다 [미확인] — 화면만으로 확정하지 않음.
(별도: 이 세션에서 `cd <대상> && … ; rm -f after/* ; python …` 형태는 ORCH 의 «작업 위치 변경 + 상대 경로 스크립트 = 실행 내용 확정 불가» 규칙으로 차단됨 — 이것은 승인 요청이 아니라 절대 경로 재실행 안내다.)

## 2. 공식 문서 원문 (2026-12-18 조회)
- https://code.claude.com/docs/en/permission-modes — "Claude Code doesn't auto-approve the following in any mode, including `bypassPermissions`" 목록에 "Recognized `rm` and `rmdir` critical-path removals" · "Deny rules block in every mode, including `bypassPermissions`."
- https://code.claude.com/docs/en/hooks — PreToolUse 공통 입력 `permission_mode` ("default"·"plan"·"acceptEdits"·"auto"·"dontAsk"·"bypassPermissions") · "`"allow"` skips the permission prompt, except for actions no mode auto-approves" · "Deny and ask rules are still evaluated regardless of what the hook returns."
- https://code.claude.com/docs/en/permissions — "In `bypassPermissions` mode, Claude Code skips permission prompts, including for writes to protected paths such as `.git` and `.claude`."

→ 결론: bypass 에서도 Claude Code 가 «critical-path rm» 으로 인식한 삭제는 어떤 모드·Hook allow 로도 자동 승인되지 않는다. 지시 3항대로 ORCH 는 이 확인을 우회하지 않는다(자동 Yes·명령 은닉·다른 실행기 우회 금지). «critical path» 의 정확한 정의(작업 폴더 상대 glob 포함 여부)는 원문에서 확인 못함 [미확인].

## 3. 계층 표 (구분 기준)
| 계층 | 판단 주체 | 근거 | bypass/(승인어)로 풀림 |
|---|---|---|---|
| ORCH 승인 게이트 | `approval_gate_detect.py` · `approval-gate.py` | 정본 패턴 + routine_kind(임시 폴더 삭제·일반 push) | 일반 작업만 (사용자 직접 지시 OR bypass) · 위험 명령은 /approve·(승인어) |
| Claude Code 자체 확인 | Claude Code | permission-modes «no mode auto-approves» | 안 풀림 (공식) |
| Deny/managed 정책 | settings deny · 관리 정책 | permission-modes | 안 풀림 |
| OS 권한 | Windows ACL·UAC | OS | 안 풀림 |
| Stop 계약 시험·SVN 승인 | request-ledger Stop · SVN 정책 | execution-contract | 별개 (삭제 확인과 무관) |

## 남은 일 (2~4항 · 미착수)
- 사용자 지정 생성물(예: 캡처 run 폴더) 정리를 «정상 삭제» 로 처리할 때의 소유권·정본 경로·목록 검증 설계 (현재 routine_kind 는 %TEMP%/claude 아래만 일반 작업).
- 실제 ICMAI 세션 Hook 로그·permission_mode 원본 대조.
- 반례 격리 시험(일반 정리/사용자 지시/(승인어)/부모·자식 bypass/deny/불명확 대상/경로 탈출/동시 실행/실패 후 재개).
