# 996f622c 프로세스 실행 호출 전수 (정적 · 2026-12-20 · 코드 변경 없음)

범위: `.claude/scripts` `.claude/hooks` `plugins` `setup` 의 .py·.sh·.ps1·.bat·.cmd·.js·.vbs (tests·__pycache__ 제외) · 정규식 집계 [확인]

| 종류 | 호출 수 | 파일 수 |
|---|---|---|
| subprocess.run/call/check_* | 194 | 81 |
| Popen | 29 | 19 |
| os.system | 0 | 0 |
| shell=True | 10 | 6 (lib/real_repair_chain · repair_sandbox · runner · supervisor · watchdog_helpers · test-phase1-vertical-poc) |
| Start-Process | 26 | 16 |
| cmd /c·/k | 38 | 18 |
| `start "…"` (bat) | 11 | 10 |
| powershell 호출 | 223 | 78 |
| wscript/cscript | 61 | 12 |
| schtasks | 79 | 28 |
| node child_process/spawn | 30 | 22 |

## 숨김 없는 보이는 창 후보 (Start-Process·start 중 Hidden·/b·/min 없는 실제 실행 줄) [확인 · 각 줄 읽음]
| 위치 | 성격 | 판정 |
|---|---|---|
| `setup/setup.bat:64` Start-Process … -Verb RunAs | 설치 권한 상승(UAC) | 의도된 창 (승인 경로) |
| `setup/setup.bat:35` start "" Setup.exe | 사용자가 실행한 설치기 | 의도된 창 |
| `setup/scripts/claude-terminal.ps1:79` Start-Process -NoExit | 사용자 터미널 열기 | 의도된 창 |
| `.claude/scripts/broker-setup.ps1:258` runas.exe | 다른 계정 실행(사용자 입력 필요) | 의도된 창 |
| `.claude/scripts/{claude,codex,gemini,haiku}-auto.bat` start "Worker-%%i" | 워커 창 (평소 꺼짐 · 사용자 승인 뒤 `/orcauto-start`) | 의도된 창 · 자동 기동 아님 (execution-contract § 워커 기본 사용 안 함) |
| `setup/modules/05-services.bat:49·59` start "" wscript | wscript = 콘솔 없는 GUI 호스트 · VBS 가 Run 0(숨김) | 창 없음 [추정: VBS 본문의 숨김 인수 기준 · 실행 관측 아님] |
| `.claude/scripts/approval-gate.py:74` 등 4곳 | 정규식·문자열(실행 아님) | 해당 없음 |

- 결론: 자동 경로(훅·스케줄러·게이트)에서 숨김 없는 창을 여는 실행 줄 0건 [확인 · 정적] · 남은 보이는 창은 모두 사용자 조작·승인 경로
- 기존 차단 장치: `.claude/hooks/tool/block_visible_windows.py` (명령·실행 bat/ps1 파일 안까지 검사)
- shell=True 실행 줄 [확인]: real_repair_chain.py:65·153 · repair_sandbox.py:1649 (test_cmd) · supervisor.py:695·723 (verify_arg·cmd) · watchdog_helpers.py:120 · runner.py:394 (문자열 명령만 · 허용 목록 경유 1181) · test-phase1-vertical-poc.py:138 (시험 계약) — 인자 출처 = 작업 계약·설정의 시험/검증 명령 [추정: 사용자 직접 입력 유입 경로 미추적]
- 미확인: 실행 중 실제 창 관측(동적) · shell=True 인자의 외부 입력 유입 개별 추적 — 다음 단계
