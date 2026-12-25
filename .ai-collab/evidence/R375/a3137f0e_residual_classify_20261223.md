# R375 a3137f0e `환경의존성원장_전수` — 남은 179지점을 실제 소비 경로로 재분류 (2026-12-23)

- 도구: `a3137f0e_residual_classify_20261223.py` (읽기 전용) → `a3137f0e_residual_classify_20261223.json` (179지점·62파일 전체 행 + 이 PC 관측)
- 재현: `python -X utf8 .ai-collab/evidence/R375/a3137f0e_residual_classify_20261223.py <출력.json> [--observe]` (약 4분)
- 입력 재사용(새 원장 X): 578지점 원장 `a3137f0e_ext_ledger_20261215.json` · 12-17 정적 경로 `a3137f0e_static_reach_20261217.json` · 12-17 줄 판정 `a3137f0e_closure_classify_20261217.py`(FILES·NONEXEC·locate 를 import)
- 소비 경로 근거는 고정 커밋 `f7a8a095`(이 문서 작성 시 HEAD) blob 으로 읽는다. 줄 본문은 12-17 과 같은 `6f8a3447` blob.
- 생산 코드·원장 수정 0 · 커밋·push 안 함 · 구현자 자체 산출(독립 판정 아님).

## 1. 전후 숫자 [확인: 스크립트 실행 출력]

| 분류 | 뜻 | 지점 | 파일 |
|---|---|---:|---:|
| (a) 예약 작업 경로 | 예약 래퍼가 실행 + 저장소 안 등록 스크립트 고리를 PIN 판에서 글자로 다시 찾음 | 14 | 5 |
| (b) 대체된 훅 | settings.json·settings.template.json 등록 0 · retired-hooks.json 등재 · 대체 커밋 존재 | 5 | 3 |
| (e) 코드가 자동 실행 | 훅 등록(settings.json → 디스패처 → 모듈) 또는 감시기 고리 전부 확인 | 13 | 7 |
| (c) 사람 직접 실행 — 진입 문서에 실행 명령 있음 | guide.txt·CLAUDE.md·rules·commands·skills·plugins 문서에 인터프리터+이름 / 이름+인자 / 처리기 지정 | 34 | 10 |
| (f) 참조만 있음 — 진입점 미확인 | 진입 문서·코드에 이름은 있으나 «실행하라» 형태 안내를 못 찾음 (목록·변경 기록·제목·문자열) | 107 | 33 |
| (d) 진짜 고아 | 파일명·이름(확장자 뺀 것) 둘 다 저장소 참조 0 (증거 폴더·시험·사본·상태/로그 제외) | 6 | 4 |
| 합 | | **179** | **62** |

전: 179 = «정적 경로 없음» 한 덩어리 (12-17 줄 판정 해당 111 · 비해당 35 · 미확인 33).
후: 소비 경로가 코드·등록·문서 실행 안내로 증명된 것 **(a)+(b)+(e)+(c) = 66지점(25파일)** · 증명 못 한 것 **(f)+(d) = 113지점(37파일)**.

12-17 판정과의 교차 (`cross_consumer_x_1217`): (a) 해당 13·비해당 1 · (b) 미확인 2·비해당 3 · (e) 해당 13 · (c) 해당 27·비해당 3·미확인 4 · (f) 해당 58·비해당 26·미확인 23 · (d) 미확인 4·비해당 2.
- 12-17 에 «해당(사람이 직접 실행)» 으로 본 파일 중 33개가 이번 기준에서는 (f) 다. 12-17 은 «메인 가드 + guide.txt 언급» 을 진입점으로 셌고, 이번에는 **실행 명령 형태의 안내**만 셌기 때문이다. 기준을 엄하게 한 것이지 새 결함은 아니다.
- 12-17 «실행 경로 못 찾음» 중 `promote-experience.py` 는 (c) 로 올라갔다 — guide.txt:3176 (12-18 추가) 에 `promote-experience.py distill [--dry]` 실행 안내 [확인].

## 2. 분류별 핵심 근거

### (a) 예약 작업 경로 5파일 + 이 PC 관측 [확인: 2026-12-23 11:17 Get-ScheduledTask · 래퍼 로그]
| 파일 | 고리 (PIN 판 행) | 이 PC 등록 | 실제 실행 |
|---|---|---|---|
| `nightly-optimize.py` | nightly-optimize.bat:33 → fix-s4u-task-actions.ps1:13 (작업 Orca_NightlyOptimize) | Ready · 마지막 12-23 03:00 결과 0 | **래퍼가 NO-SCHTASKS 킬스위치로 건너뜀** — 로그 «skipping» 7줄 · 마지막 실제 실행 12-16 03:00 «VACUUM + ANALYZE ok» |
| `orca-10min-loop.bat` | 19-orca-10min-loop.bat:55 schtasks /create | Ready · 12-23 11:10 결과 0 | **같은 킬스위치로 건너뜀** — «NO-SCHTASKS detected» 915줄 · 마지막 실제 실행 12-17 00:50 |
| `external-trends-sync.sh` | external-trends-sync.bat:34 → register-external-trends-task.ps1:18 | 등록 없음 | 실행 안 됨 |
| `hourly-report.sh` | hourly-report.bat:38 (등록 스크립트는 저장소에서 못 찾음) | 등록 없음 | 실행 안 됨 |
| `auto-dev-wrapper.bat` | 15-auto-dev.bat:31~32 복사 · :49 schtasks /create | 등록 없음 | 실행 안 됨 |
- 킬스위치 `~/.claude/NO-SCHTASKS` 존재 [확인] (12-17 00:59 생성) — CLAUDE.md § 3.7 의 «전체 차단 킬스위치» 대로 동작 중. 이 PC 에서 (a) 14지점의 줄은 12-17 이후 실행되지 않았다.
- 대체 경로: 두 래퍼 모두 킬스위치·Python 없음 시 로그 남기고 0 종료 (nightly-optimize.bat:12·27 · orca-10min-loop.bat:20·35).

### (b) 대체된 훅 3파일 [확인]
- `lookup-history.sh`·`suggest-skills.sh`: 87877439 (2026-10-12 «UserPromptSubmit 13개 → prompt-dispatch.py 1개») 가 settings.json 에서 제거 — 커밋 diff 의 `-` 줄로 확인. 대체 = prompt-dispatch.py:44·47 의 `lookup_history`·`suggest_skills` 모듈. 현재 `switch-prompt-hooks.py status` = merged. 되돌리기 예비 경로가 prompt-hooks-presets.json:53·74 에 의도적으로 남아 있다 (guide.txt:625 안내) → «실행 안 됨, 단 사용자가 separate 로 바꾸면 다시 실행».
- `hook-05-post-deploy.sh`: e6ef32b3 (2026-10-16 «Stop 의 hook-04/05 배포 hook 제거») · 이 커밋의 settings.json diff `-` 줄에서 제거 확인 · retired-hooks.json:124·139 · 현재 등록·프리셋 0 · 대체 모듈 없음 (커밋 설명: deploy.sh 가 직접 처리).

### (e) 코드가 자동 실행 7파일 [확인: 고리 글자]
smoke-test-screen.sh (post_edit_bg.py:8·80 → tool-dispatch.py:99 → settings.json) · hook-09-ocr-verify.sh (hook_09_ocr_verify.py:22 → tool-dispatch.py:87) · watchdog-start.bat (force-restart-stale-watchdog.sh:62 → settings.json:127) · lib/watchdog_helpers.py (watchdog.py:33 ← watchdog-start.bat:37) · codex/gemini/claude-auto.bat (watchdog_helpers.py:100·101·103).
- 워커 3개는 `.claude/orca-stopped` 존재 [확인] → 기본 꺼짐. 고리는 있으나 이 PC 에서 지금 돌지 않는다.

### (c) 사람 직접 실행 10파일
deploy.bat · kit-stats.py · lib/broker.py · migrate-approval-gate.py · notify.bat · promote-experience.py · stage1-agent-isolation-check.ps1 · workflow-test-repair.py · cleanup-on-demand.sh (cleanup.md 처리기) · bootstrap-vps.sh (원격 서버 절차). 각 파일의 실행 안내 원문 1줄은 JSON `files.<파일>.run_samples`.

### (f) 참조만 33파일 · (d) 고아 4파일
- (d): `inject-lecturer-intros.py` · `plugins/exec_scheduler/scripts/register-task.sh` · `plugins/mcp_social/scripts/check-mcp.sh` · `plugins/music_studio/scripts/check-tools.sh` — 이름 참조 0 [확인: git grep]. 쓰이지 않는다는 증명은 아니다(사람이 경로를 알고 직접 칠 수 있음).
- (f) 중 12-17 «실행 경로 못 찾음» 이던 것: audit-15-axes · expire-stale · final-verification · design.bat · web-cli-auto-bridge · promote-solutions · check-ffmpeg.sh · 10-video-restore.bat · 19-webtech-sync.bat. 이름은 guide.txt 변경 기록(예 3214·2417·3052)·plugins/design_video/SPEC.md·docs 감사 기록에만 있다.
- (f) 중 다른 도구가 하위 프로세스로 부르는 것: adaptive-measure.py·adaptive-schema-migrate.py ← adaptive-audit.py 문자열 참조 (12-17 은 adaptive-audit.py:175 실행 확인). 이번 스크립트는 코드 문자열 참조를 실행으로 세지 않아 (f) 에 남겼다 — 부모(adaptive-audit.py)도 (f).

## 3. 환경 가정 · 대체 경로 (179지점 · JSON `points[].env` · `fallback_near_line`)
| 가정 | 지점 |
|---|---:|
| DB 파일 존재·sqlite3 로 열림 | 110 |
| 외부 명령 PATH (curl·schtasks·ffmpeg 등) | 47 |
| AI 도구 CLI 설치·로그인 | 19 |
| 파이썬 패키지(anthropic·chromadb) | 3 |
| Windows 전용 명령 (schtasks·taskkill·tasklist·winget) | 17 |
| 파일 안에서 git 실행 | 22 |
| 파일 안에 HEAD 참조 | 18 |
| 하드 절대 경로 (`integrated-audit.py` 의 `C:/IFRS_PJT`·`C:/ICMAI_PJT`) | 6 |
셸: `.sh` = bash(Windows 는 Git Bash) · `.bat` = cmd.exe(Windows 전용) · `.ps1` = PowerShell · `.py` = Python 3 — 파일 확장자로 붙임.

줄 인근(앞 3줄~뒤 2줄) 보호·대체 흔적: 있음 93 · 없음 86. 분류별: (a) 12/14 · (b) 4/5 · (e) 13/13 · (c) 12/34 · (f) 48/107 · (d) 4/6.
- 이 «흔적» 은 12-17 의 GUARD 정규식(try·except·`||`·command -v·exists·timeout 등) 재사용이다. 보호가 충분하다는 판정이 아니다 [추정 수준].
- 원장 `alt` 칸(«ensure-state.sh 가 스키마 생성…» 등)은 종류별 공통 문구라 지점별 증거로 쓰지 않았다 (JSON 에 `ledger_alt_generic` 으로 원문만 보존).

## 4. 한계 (정직 표기)
1. **정적 + 1회 관측**이다. (a)(e) 도 «고리가 있다» 이지 그 줄이 실행됐다는 증명이 아니다. 실제 실행 관측은 (a) 2파일의 «킬스위치로 건너뜀» 뿐이고, 이는 오히려 **12-17 이후 실행 안 됨**의 증거다 [확인].
2. (c)/(f) 경계는 «실행 명령 형태» 정규식이다. 1차 실행에서 «재사용»·«실행 중인» 낱말 오탐(guide.txt:2417·3214)과 `powershell -NoProfile -ExecutionPolicy Bypass -File …`(guide.txt:518) 미탐을 확인해 고쳤다. 남은 오탐·미탐이 있을 수 있다 [미확인 — 33파일의 진입 문서 줄을 사람이 전부 읽지는 않음].
3. 파일명 같은 다른 파일(사본)은 참조에서 뺐다. 이름이 짧은 것(8자 미만)은 이름만으로 찾지 않았다.
4. PIN 판에서 12-17 줄 본문이 그대로인 지점 112 · 수정돼 같은 줄 없음 35 · 여러 곳 32 — 줄 단위 매핑이 흐린 67지점은 파일 단위 분류만 유효하다.
5. 이 PC 관측(예약 작업·킬스위치·워커 꺼짐)은 다른 PC 에 그대로 적용되지 않는다.
6. 시험 연결은 이번 범위가 아니다(새 시험 0 · pytest 실행 0).

## 5. 판정 요청 문구 (제안)
«a3137f0e `환경의존성원장_전수` — 12-17 잔여 179지점을 실제 소비 경로로 재분류: 예약 작업 14 · 대체된 훅 5 · 코드 자동 실행 13 · 사람 직접 실행(진입 문서 실행 안내) 34 = 경로 증명 66 / 참조만 107 · 고아 6 = 미증명 113. 이 PC 예약 작업 2개는 등록돼 있으나 NO-SCHTASKS 킬스위치로 12-17 이후 실행 안 됨(관측). 정적 분석이며 실행 사실 증거 아님. 잔여 113 을 남긴 채 부분 인정 여부 판정 요청.»

## 부록 A. 파일별 (62행)
| 파일 | 분류 | 12-17 실행 방식 | 12-17 해당/비해당/미확인 | 근거 | 보호 흔적 있음/지점 | 환경 가정 |
|---|---|---|---|---|---|---|
| `.claude/scripts/external-trends-sync.sh` | a | 예약 작업 래퍼가 실행 | 3/0/0 | external-trends-sync.bat:34 → register-external-trends-task.ps1:2,18 | 3/3 | HEAD=파일 안에 HEAD 참조 · git=파일 안에서 git 실행 · 셸=bash (Windows 는 Git Bash) · 외부 명령=curl PATH · 외부 명령=gh PATH |
| `.claude/scripts/hourly-report.sh` | a | 예약 작업 래퍼가 실행 | 3/0/0 | hourly-report.bat:38 | 3/3 | OS=Windows 전용 명령 · git=파일 안에서 git 실행 · 셸=bash (Windows 는 Git Bash) · 외부 명령=curl PATH · 외부 명령=tasklist PATH |
| `.claude/scripts/nightly-optimize.py` | a | 예약 작업 래퍼가 실행 | 5/0/0 | nightly-optimize.bat:2,32 → fix-s4u-task-actions.ps1:13 | 3/5 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/orca-10min-loop.bat` | a | 예약 작업으로 등록되는 래퍼 | 0/1/0 | 19-orca-10min-loop.bat:55,59 → 19-orca-10min-loop.bat:28 | 1/1 | DB=orca.db 존재·sqlite3 로 열림 · 셸=cmd.exe (Windows 전용) |
| `setup/scripts/auto-dev-wrapper.bat` | a | 예약 작업으로 등록되는 래퍼 | 2/0/0 | 15-auto-dev.bat:10,29 → 15-auto-dev.bat:49,52 | 2/2 | AI 도구=claude CLI 설치·로그인 · 셸=cmd.exe (Windows 전용) |
| `.claude/hooks/lookup-history.sh` | b | 대체된 훅 | 0/0/2 | settings 등록 0 · retired-hooks.json:14 · 대체 87877439(settings 에서 제거 확인) · 되돌리기 프리셋 [53] | 2/2 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 셸=bash (Windows 는 Git Bash) |
| `.claude/hooks/suggest-skills.sh` | b | 대체된 훅 | 0/1/0 | settings 등록 0 · retired-hooks.json:17 · 대체 87877439(settings 에서 제거 확인) · 되돌리기 프리셋 [74] | 0/1 | DB=orca.db 존재·sqlite3 로 열림 · 셸=bash (Windows 는 Git Bash) |
| `plugins/exec_orch/hooks/hook-05-post-deploy.sh` | b | 대체된 훅 | 0/2/0 | settings 등록 0 · retired-hooks.json:124,139 · 대체 e6ef32b3(settings 에서 제거 확인) · 되돌리기 프리셋 없음 | 2/2 | 셸=bash (Windows 는 Git Bash) · 외부 명령=curl PATH |
| `.claude/scripts/claude-auto.bat` | e | 감시기가 이름으로 실행(워커) | 3/0/0 | watchdog_helpers.py:103 | 3/3 | AI 도구=claude CLI 설치·로그인 · 셸=cmd.exe (Windows 전용) |
| `.claude/scripts/codex-auto.bat` | e | 감시기가 이름으로 실행(워커) | 1/0/0 | watchdog_helpers.py:100 | 1/1 | AI 도구=codex CLI 설치·로그인 · git=파일 안에서 git 실행 · 셸=cmd.exe (Windows 전용) |
| `.claude/scripts/gemini-auto.bat` | e | 감시기가 이름으로 실행(워커) | 3/0/0 | watchdog_helpers.py:101 | 3/3 | AI 도구=claude CLI 설치·로그인 · AI 도구=gemini CLI 설치·로그인 · 셸=cmd.exe (Windows 전용) |
| `.claude/scripts/lib/watchdog_helpers.py` | e | 감시기가 불러 씀 | 2/0/0 | watchdog.py:33 → watchdog-start.bat:37,51 → force-restart-stale-watchdog.sh:6,9 → settings.json:127 | 2/2 | OS=Windows 전용 명령 · 런타임=Python 3 · 외부 명령=taskkill PATH · 외부 명령=tasklist PATH |
| `.claude/scripts/smoke-test-screen.sh` | e | 훅이 실제로 띄움 | 1/0/0 | post_edit_bg.py:8,80 → tool-dispatch.py:99 → settings.json:240,252 | 1/1 | 셸=bash (Windows 는 Git Bash) · 외부 명령=curl PATH |
| `.claude/scripts/watchdog-start.bat` | e | 훅이 다시 띄움 | 1/0/0 | force-restart-stale-watchdog.sh:6,9 → settings.json:127 | 1/1 | OS=Windows 전용 명령 · 셸=cmd.exe (Windows 전용) · 외부 명령=tasklist PATH |
| `plugins/design_ppt/hooks/hook-09-ocr-verify.sh` | e | 훅이 같은 내용의 사본을 띄움 | 2/0/0 | hook_09_ocr_verify.py:1,22 → tool-dispatch.py:87 → settings.json:240,252 | 2/2 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 셸=bash (Windows 는 Git Bash) |
| `.claude/scripts/cleanup-on-demand.sh` | c | 명령 문서의 처리기 | 0/1/0 | .claude/commands/cleanup.md:32 ## 처리 매트릭스 (handler: `.claude/scripts/cleanup-on-demand.sh` | 0/1 | DB=orca.db 존재·sqlite3 로 열림 · git=파일 안에서 git 실행 · 셸=bash (Windows 는 Git Bash) |
| `.claude/scripts/deploy.bat` | c | 사람이 직접 실행 | 2/0/0 | .claude/hooks/hook-04-pre-deploy.md:34 echo Run: .claude\scripts\deploy.bat --confirmed | 1/2 | 셸=cmd.exe (Windows 전용) · 외부 명령=curl PATH · 외부 명령=npm PATH |
| `.claude/scripts/kit-stats.py` | c | 사람이 직접 실행 | 3/2/0 | guide.txt:2123 - python .claude/scripts/kit-stats.py [db/cost/hooks/sessions/solutions/fil | 2/5 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/lib/broker.py` | c | 사람이 직접 실행 + 별도 계정 사본 | 6/0/0 | guide.txt:524 Broker 요청 함 (1110)          Agent: python .claude\scripts\lib\broker.py subm | 0/6 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · HEAD=파일 안에 HEAD 참조 · 런타임=Python 3 |
| `.claude/scripts/migrate-approval-gate.py` | c | 사람이 직접 실행 | 1/0/0 | .claude/rules/approval-gate-rules.md:61 마이그레이션: `python .claude/scripts/migrate-approval-g | 1/1 | DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/notify.bat` | c | 사람이 직접 실행 | 2/0/0 | .claude/hooks/hook-05-post-deploy.md:51 .claude\scripts\notify.bat good "Deploy success: % | 0/2 | 셸=cmd.exe (Windows 전용) · 외부 명령=curl PATH |
| `.claude/scripts/promote-experience.py` | c | 실행 경로 못 찾음 | 0/0/4 | guide.txt:3176 - 2026-12-18 R375 Skill Distillation (d09a9756): `promote-experience.py dis | 0/4 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · HEAD=파일 안에 HEAD 참조 · 런타임=Python 3 |
| `.claude/scripts/stage1-agent-isolation-check.ps1` | c | 사람이 직접 실행 | 4/0/0 | guide.txt:518 Stage 1 격리 검사 (1109)       orca-agent 로 로그인 후 powershell -NoProfile -Executi | 1/4 | DB=orca.db 존재·sqlite3 로 열림 · DB=sessions.db 존재·sqlite3 로 열림 · 셸=PowerShell (Windows) · 외부 명령=gh PATH |
| `.claude/scripts/workflow-test-repair.py` | c | 사람이 직접 실행 | 2/0/0 | .claude/workflows/README.md:34 python .claude/scripts/workflow-test-repair.py | 1/2 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `plugins/exec_remote/scripts/bootstrap-vps.sh` | c | 명령 문서 절차(원격 서버에서 실행) | 7/0/0 | .claude/commands/exec_remote-deploy.md:20 scp plugins/exec_remote/scripts/bootstrap-vps.sh | 6/7 | AI 도구=claude CLI 설치·로그인 · 셸=bash (Windows 는 Git Bash) · 외부 명령=curl PATH · 외부 명령=node PATH · 외부 명령=npm PATH |
| `.claude/scripts/adaptive-audit.py` | f | 사람이 직접 실행 | 4/0/0 | 진입 문서 2 · 기록 문서 1 · 코드 문자열 3 · 예 guide.txt:2415 | 1/4 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/adaptive-measure.py` | f | 사람이 직접 실행 + 다른 도구가 하위 프로세스로 실행 | 3/1/0 | 진입 문서 1 · 기록 문서 2 · 코드 문자열 9 · 예 guide.txt:2412 | 2/4 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/adaptive-schema-migrate.py` | f | 사람이 직접 실행 | 2/1/0 | 진입 문서 1 · 기록 문서 3 · 코드 문자열 6 · 예 guide.txt:804 | 2/3 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/audit-15-axes.py` | f | 실행 경로 못 찾음 | 0/1/2 | 진입 문서 1 · 기록 문서 0 · 코드 문자열 0 · 예 guide.txt:3214 | 3/3 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/build-arch-lecture-doc.py` | f | 사람이 직접 실행(문서 생성) | 0/11/0 | 진입 문서 5 · 기록 문서 1 · 코드 문자열 4 · 예 .claude/skills/auto-layout-fit.md:18 | 0/11 | DB=orca.db 존재·sqlite3 로 열림 · git=파일 안에서 git 실행 · 런타임=Python 3 |
| `.claude/scripts/codex-auto-global.bat` | f | 사람이 직접 실행(워커) | 1/0/0 | 진입 문서 10 · 기록 문서 4 · 코드 문자열 4 · 예 guide.txt:284 | 1/1 | AI 도구=codex CLI 설치·로그인 · git=파일 안에서 git 실행 · 셸=cmd.exe (Windows 전용) |
| `.claude/scripts/design.bat` | f | 실행 경로 못 찾음 | 0/0/4 | 진입 문서 0 · 기록 문서 2 · 코드 문자열 0 | 0/4 | AI 도구=gemini CLI 설치·로그인 · 셸=cmd.exe (Windows 전용) |
| `.claude/scripts/expire-stale.py` | f | 실행 경로 못 찾음 | 0/0/3 | 진입 문서 1 · 기록 문서 0 · 코드 문자열 0 · 예 guide.txt:2417 | 0/3 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/external-watchdog-unregister.bat` | f | 사람이 직접 실행 | 1/0/0 | 진입 문서 0 · 기록 문서 0 · 코드 문자열 2 · 예 .claude/scripts/external-watchdog-register.bat:15 | 1/1 | OS=Windows 전용 명령 · 셸=cmd.exe (Windows 전용) · 외부 명령=schtasks PATH |
| `.claude/scripts/final-verification.py` | f | 실행 경로 못 찾음 | 0/1/2 | 진입 문서 1 · 기록 문서 0 · 코드 문자열 0 · 예 guide.txt:3214 | 1/3 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/gemini-auto-global.bat` | f | 사람이 직접 실행(워커) | 1/0/0 | 진입 문서 7 · 기록 문서 4 · 코드 문자열 3 · 예 .claude/skills/exec_orca-auto.md:65 | 1/1 | AI 도구=gemini CLI 설치·로그인 · 셸=cmd.exe (Windows 전용) |
| `.claude/scripts/hook-profile.py` | f | 사람이 직접 실행 | 4/2/0 | 진입 문서 6 · 기록 문서 0 · 코드 문자열 3 · 예 .claude/rules-ref/auto-optimization.md:6 | 5/6 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/hourglass-audit.py` | f | 사람이 직접 실행 | 1/1/0 | 진입 문서 2 · 기록 문서 2 · 코드 문자열 5 · 예 guide.txt:2390 | 0/2 | DB=orca.db 존재·sqlite3 로 열림 · git=파일 안에서 git 실행 · 런타임=Python 3 |
| `.claude/scripts/inject-experience.py` | f | 사람이 직접 실행 | 2/0/0 | 진입 문서 4 · 기록 문서 1 · 코드 문자열 4 · 예 guide.txt:786 | 0/2 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/install-tools.sh` | f | 사람이 직접 실행 | 4/1/0 | 진입 문서 1 · 기록 문서 0 · 코드 문자열 0 · 예 guide.txt:1950 | 5/5 | 셸=bash (Windows 는 Git Bash) · 외부 명령=ffmpeg PATH · 외부 명령=ollama PATH · 외부 명령=pip PATH · 외부 명령=playwright PATH · 외부 명령=tesseract PATH |
| `.claude/scripts/integrated-audit.py` | f | 사람이 직접 실행 | 5/1/0 | 진입 문서 3 · 기록 문서 3 · 코드 문자열 5 · 예 guide.txt:2416 | 4/6 | AI 도구=codex CLI 설치·로그인 · DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 경로=하드 절대 경로 있음 · 런타임=Python 3 |
| `.claude/scripts/learn-style.py` | f | 사람이 직접 실행(주 1회 예약은 «예정») | 2/0/0 | 진입 문서 5 · 기록 문서 0 · 코드 문자열 1 · 예 CLAUDE.md:109 | 1/2 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/learn-user-patterns.py` | f | 사람이 직접 실행 | 2/2/0 | 진입 문서 4 · 기록 문서 0 · 코드 문자열 1 · 예 .claude/commands/ai-system-stages.md:39 | 2/4 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/lib/platform_api.py` | f | 사람이 직접 실행 | 5/0/0 | 진입 문서 2 · 기록 문서 6 · 코드 문자열 3 · 예 guide.txt:2610 | 1/5 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/mark-applied.py` | f | 사람이 직접 실행 | 3/0/0 | 진입 문서 2 · 기록 문서 2 · 코드 문자열 10 · 예 guide.txt:2859 | 0/3 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/memory-candidate.py` | f | 사람이 직접 실행 | 2/2/0 | 진입 문서 2 · 기록 문서 0 · 코드 문자열 11 · 예 guide.txt:2555 | 2/4 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/monitor.bat` | f | 사람이 직접 실행 | 1/0/0 | 진입 문서 8 · 기록 문서 0 · 코드 문자열 0 · 예 .claude/hooks/hook-06-notify.md:40 | 0/1 | 셸=cmd.exe (Windows 전용) · 외부 명령=curl PATH |
| `.claude/scripts/promote-solutions.py` | f | 실행 경로 못 찾음 | 0/0/2 | 진입 문서 2 · 기록 문서 1 · 코드 문자열 1 · 예 guide.txt:804 | 1/2 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/quality-baseline.py` | f | 사람이 직접 실행 | 4/1/0 | 진입 문서 5 · 기록 문서 0 · 코드 문자열 1 · 예 guide.txt:2828 | 0/5 | DB=sessions.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · HEAD=파일 안에 HEAD 참조 · 런타임=Python 3 |
| `.claude/scripts/rag-graph.py` | f | 사람이 직접 실행 | 3/1/0 | 진입 문서 13 · 기록 문서 1 · 코드 문자열 4 · 예 guide.txt:1939 | 0/4 | DB=orca.db 존재·sqlite3 로 열림 · DB=sqlite 파일 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `.claude/scripts/rag-multimodal.py` | f | 사람이 직접 실행 | 2/0/0 | 진입 문서 3 · 기록 문서 0 · 코드 문자열 3 · 예 guide.txt:1940 | 0/2 | 런타임=Python 3 · 파이썬 패키지=chromadb |
| `.claude/scripts/render-motion.py` | f | 사람이 직접 실행 | 1/0/0 | 진입 문서 1 · 기록 문서 0 · 코드 문자열 0 · 예 guide.txt:2823 | 0/1 | 런타임=Python 3 · 외부 명령=ffmpeg PATH |
| `.claude/scripts/web-cli-auto-bridge.py` | f | 실행 경로 못 찾음 | 0/0/1 | 진입 문서 0 · 기록 문서 3 · 코드 문자열 0 | 1/1 | 런타임=Python 3 · 파이썬 패키지=anthropic |
| `plugins/design_video/scripts/check-ffmpeg.sh` | f | 실행 경로 못 찾음 | 0/0/2 | 진입 문서 1 · 기록 문서 0 · 코드 문자열 0 · 예 plugins/design_video/SPEC.md:12 | 2/2 | 셸=bash (Windows 는 Git Bash) · 외부 명령=ffmpeg PATH |
| `setup/modules/10-video-restore.bat` | f | 실행 경로 못 찾음 | 0/0/4 | 진입 문서 1 · 기록 문서 0 · 코드 문자열 0 · 예 plugins/design_video/SPEC.md:14 | 4/4 | OS=Windows 전용 명령 · 셸=cmd.exe (Windows 전용) · 외부 명령=ffmpeg PATH · 외부 명령=winget PATH |
| `setup/modules/18-daily-artifact-refresh.bat` | f | 사람이 직접 실행(설치 모듈) | 2/0/0 | 진입 문서 5 · 기록 문서 0 · 코드 문자열 1 · 예 .claude/rules-ref/artifact-freshness-check.md:61 | 2/2 | OS=Windows 전용 명령 · 셸=cmd.exe (Windows 전용) · 외부 명령=schtasks PATH |
| `setup/modules/19-orca-10min-loop.bat` | f | 사람이 직접 실행(설치 모듈) | 3/0/0 | 진입 문서 8 · 기록 문서 0 · 코드 문자열 0 · 예 guide.txt:622 | 3/3 | OS=Windows 전용 명령 · 셸=cmd.exe (Windows 전용) · 외부 명령=schtasks PATH |
| `setup/modules/19-webtech-sync.bat` | f | 실행 경로 못 찾음 | 0/0/3 | 진입 문서 1 · 기록 문서 0 · 코드 문자열 0 · 예 guide.txt:3052 | 3/3 | OS=Windows 전용 명령 · 셸=cmd.exe (Windows 전용) · 외부 명령=schtasks PATH |
| `.claude/scripts/inject-lecturer-intros.py` | d | 실행 경로 못 찾음 | 0/2/0 | 진입 문서 0 · 기록 문서 0 · 코드 문자열 0 | 0/2 | DB=orca.db 존재·sqlite3 로 열림 · 런타임=Python 3 |
| `plugins/exec_scheduler/scripts/register-task.sh` | d | 실행 경로 못 찾음 | 0/0/2 | 진입 문서 0 · 기록 문서 0 · 코드 문자열 0 | 2/2 | OS=Windows 전용 명령 · 셸=bash (Windows 는 Git Bash) · 외부 명령=schtasks PATH |
| `plugins/mcp_social/scripts/check-mcp.sh` | d | 실행 경로 못 찾음 | 0/0/1 | 진입 문서 0 · 기록 문서 0 · 코드 문자열 0 | 1/1 | AI 도구=claude CLI 설치·로그인 · 셸=bash (Windows 는 Git Bash) |
| `plugins/music_studio/scripts/check-tools.sh` | d | 실행 경로 못 찾음 | 0/0/1 | 진입 문서 0 · 기록 문서 0 · 코드 문자열 0 | 1/1 | 셸=bash (Windows 는 Git Bash) · 외부 명령=ffmpeg PATH |
