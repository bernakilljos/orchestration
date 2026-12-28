# fc9d6559 — WSH 오류 팝업 긴급 지시 1~4 결과 (2026-12-27 20:3x~20:5x KST · 이 PC)

출처 지시: reviews/R375.md «[긴급 P0 · 2026-12-27] 기존 fc9d6559024bb150» (6a74194a) · 읽기 전용 수집 · 새 서비스 설치·오류 창 강제 유발 없음.

## 1. 지금 떠 있는 wscript·cscript (CIM Win32_Process · 20:3x)

| 항목 | 값 |
|---|---|
| wscript.exe·cscript.exe 프로세스 | **0개** [확인] |
| 창 제목에 «Script Host·스크립트» 가 든 창 | **0개** [확인] |
| 보안 로그 4688(프로세스 생성) 최근 12시간 wscript | 조회 결과 없음 — 감사 정책 꺼짐으로 [추정] (기록 자체 없음) |
| Sysmon | 설치 안 됨 [확인] (Microsoft-Windows-Sysmon/Operational 로그 없음) |

→ 사용자가 본 창은 이 수집 전에 이미 닫혔거나 프로세스가 끝남. 창별 시작 시각·부모는 **UNKNOWN** (재조회할 대상이 없음 · 프로세스 생성 기록도 없음).

## 2. 55baaf51 이 이 PC 실행 사본에 들어간 시각

- 키트 main reflog: `55baaf51 main@{2026-12-27 12:07:08 +0900}: commit` [확인] — 이 PC 에서 만든 커밋 (작업본에는 커밋 전부터 개발 중 판이 있었음)
- 창 시작 시각이 UNKNOWN 이라 «적용 전 잔류 / 적용 후 새 발생» 판정 = **UNKNOWN**

## 3. 닫은 창

- 닫은 수 **0** · 정상 보존 대상(아래 Run 등록 2개)도 현재 프로세스 없음(실행 직후 끝나는 런처라 상주하지 않음)

## 4. 이 PC 의 키트 사본 (install.bat 와 audit-install-dryrun.py 가 함께 있는 폴더 · 탐색 C:\pjt · %TEMP% · %USERPROFILE% · C:\IFRS_PJT · C:\ICMAI_PJT · 정션 건너뜀)

audit-install-dryrun.py 사본 270개 중 install.bat 이 같은 키트에 있는 것 **21개**:

| 사본 | HEAD | 감사기 sha256 앞 12 | 감사기 wscript/cscript 줄 |
|---|---|---|---|
| C:\pjt\orchestration_v1 (정본) | 42060285 | 5E1EA7D6FA4F (12-27 07:59) | 2 |
| C:\pjt\orchestration_v1_team | 7233b75 | 3FF24008653A (12-27 12:10) | 2 |
| .claude\worktrees\agent-a264f503… | 9ac55cae | 65ADACA4DE10 | **0** |
| .claude\worktrees\agent-a679aa86… | ee8f3cee | 65ADACA4DE10 | **0** |
| .claude\worktrees\agent-a71eefde… | 6a0b5263 | 65ADACA4DE10 | **0** |
| .claude\worktrees\agent-ad50da4c… | 88e5e94c | 65ADACA4DE10 | **0** |
| %TEMP% 아래 시험·역검증 사본 15개 (wt_mem·wt_rl·r375_bench5 cl0~2·scratchpad dv/v97 등) | 옛 판 | 65ADACA4DE10 등 | **0** |

- 옛 감사기(wscript 차단 패턴 없음)를 가진 사본 19개 · 이 사본에서 Claude 세션의 Stop 훅이 감사를 돌리면 wscript 가 실제로 실행될 수 있음 = **원인 후보 [추정]** (이번 창의 부모로 단정 안 함)
- b31 worktree·옛 사본은 읽기만 · 전파 갱신은 하지 않음

### 예약 작업·Run 등록 (읽기 전용)

| 대상 | 내용 |
|---|---|
| Orca_NightlyOptimize | Execute=C:\pjt\orchestration_v1\.claude\scripts\nightly-optimize.bat · 인자·작업 폴더 없음 · S4U · 매일 03:00 · 마지막 12-27 03:00 결과 0 · 다음 12-28 03:00 · VBS 경유 없음 |
| HKCU Run OrchestrationStatusPush | `wscript.exe "%USERPROFILE%\.claude\status-push-silent.vbs"` — 파일 있음(04-23) · 내용 = powershell 숨김 실행 · 대상 status-push.ps1 있음 |
| HKCU Run OrchestrationRemoteAgent | `wscript.exe "%USERPROFILE%\.claude\remote-agent-silent.vbs"` — 파일 있음 · 대상 remote-agent.ps1 있음 |
| run-hidden.vbs · run-watchdog-silent.vbs | %USERPROFILE%\.claude 에 없음 (Run 등록에도 없음) |
| 시작 폴더 | 비어 있음 |

- Run 등록 wscript 2개에 `//B //NoLogo` 없음 → 대상 파일이 빠지면 오류 창이 뜨는 꼴 (지금은 파일이 있어 정상) — 지시 5번 묶음에서 보완 대상

## 미확인

- 이번 창의 부모 프로세스·시작 시각 (기록 없음)
- 옛 사본에서 실제로 감사가 돈 시각 (훅 기록 대조는 다음 묶음)
