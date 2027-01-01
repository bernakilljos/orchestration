# setup.exe 빌드 방법

> **현행화 2026-05-07** — exec_remote (4주차 VPS) + mcp_collab Telegram 추가 반영. v1 vs team 분기 명문화.

---

## 0. 두 가지 설치 모드 (v1 vs team)

같은 `setup.exe` 가 ini 파일 존재 여부로 자동 분기합니다 (`setup.iss § HasExistingPat`):

| 모드 | 조건 | PAT 입력 페이지 |
|---|---|---|
| **v1 (main)** | `docs/ini/github.ini` 가 있고 `GITHUB_PAT=ghp_...` 또는 `GITHUB_PAT=github_pat_...` 라인 존재 | **자동 SKIP** (이미 있으니 묻지 않음) |
| **team** | ini 없거나 placeholder | **마법사에서 직접 입력 받음** → ini 자동 생성 |

> v1 = 본인 PC 재설치, team = 팀 신규 멤버 onboarding. 두 시나리오 모두 동일 setup.exe 로 동작.

---

## 1. Inno Setup 설치

```text
winget install JRSoftware.InnoSetup
```

또는 https://jrsoftware.org/isdl.php 에서 다운로드.

## 2. setup.exe 컴파일

### GUI
1. `setup.iss` 파일을 더블클릭 (Inno Setup Compiler 열림)
2. Build > Compile (Ctrl+F9)
3. `setup\Output\OrchestrationKit-Setup.exe` 생성

### CLI
```bat
"C:\Program Files (x86)\Inno Setup 6\iscc.exe" setup.iss
```

PATH 에 iscc 가 있으면:
```bat
iscc setup.iss
```

## 3. 결과물

```text
setup\Output\OrchestrationKit-Setup.exe
```

이 파일 하나만 배포. 더블클릭 시:
- 위자드 (한국어/영어 선택)
- 설치 경로 선택 (= 프로젝트 폴더, 기본 `%USERPROFILE%\pjt`)
- 모드 라디오 (Full / Codex 단독 / Gemini 단독 / 사용자 지정)
- **PAT 입력 페이지** (team 모드만, v1 모드는 자동 스킵)
- 프로그레스바 + 압축 해제 + 모듈 자동 실행
- 완료

## 4. 사일런트 설치 (자동화)

```bat
OrchestrationKit-Setup.exe /SILENT /DIR="C:\work\myproject"
```

완전 무음:
```bat
OrchestrationKit-Setup.exe /VERYSILENT /DIR="C:\work\myproject" /SUPPRESSMSGBOXES
```

## 5. setup.exe 없이 bat 으로 설치

```bat
cd setup
setup.bat C:\work\myproject
```

- bat 모드는 모든 모듈 (01~14) 순차 실행
- v1/team 분기는 `07-github.bat` 안에서 ini 존재 확인으로 처리

## 6. 모듈 구조 (현행)

`setup/modules/` 20개 모듈 (실행 순서):

| # | 모듈 | 역할 |
|---|---|---|
| 01 | core.bat | 폴더 구조 + .env 초기화 · `.claude` 복사는 개발 PC 실행 상태 제외(state·context-cache·worktrees·logs·backups·tasks·learning·캐시 폴더(__pycache__·.pytest_cache·.mypy_cache·.ruff_cache)·DB/WAL·*.pyc·*.bak·*.orig·*.log·settings.local.json·deploy-config.env·orca-enabled/stopped/heartbeat·scheduled_tasks.lock · setup.iss Excludes·install.bat 와 같음 · 12-23 R375 4b7ec129 merge-to-target SKIP_PARTS/SKIP_SUFFIX 와 정렬) + robocopy rc≥8 또는 음수(충돌)면 실패 반환 · plugins/ 사후 검증 = robocopy /L 로 원본과 크기·시각 다른 파일·누락 대조 → 재시도 뒤에도 다르면 rc 1 (12-19 1a4f9ad8 · 종전 개수 비교·WARN 만) · kit 복사 4곳(.claude·.claude-plugin·plugins 2) /IS /IT /IM = 크기·시각 같고 내용만 다른 대상 파일도 원본으로 덮어씀 (12-21 1a4f9ad8 잔여) (2026-12-19 R375 01f4a79d · install.bat 도 같음 · install.bat·setup.iss 새 설치도 워커 기본 꺼짐 595db1d2) · CLAUDE.md 는 대상에 없을 때만 복사 · 있으면 [KEEP] 대상 고유본 보존 (2026-12-19 R375 01f4a79d · install.sh·install.bat 같음) · 새 대상에 까는 원본 = `setup/templates/target-CLAUDE.md` (대상 전용 짧은 지침 · 없으면 키트 CLAUDE.md · 12-26 R1149 항목 4 · install.sh·install.bat 같음) · 복사 뒤 키트 전용 규칙(scope: kit) 사본 정리 = `target_scope.py prune-kit-rules <키트> <대상>` (키트 판과 바이트가 같은 것만 · 실패해도 설치 계속 · 같은 명령이 방금 복사한 settings.json 에서 키트 전용 시작 훅 11개도 뺀다 = `.claude/scripts/kit-only-hooks.json` · 12-29 R1149 항목 5) · 긴 경로: git `core.longpaths=true` + 레지스트리 LongPathsEnabled 확인(꺼져 있으면 관리자 권한으로 켬 · 실패는 경고만) · find·reg 뒤 `if errorlevel` 대신 `||`·`&&` (12-24 R375 B3 · bat-lint B1~B7 위반 0) |
| 02 | defender.bat | Windows Defender 예외 |
| 03 | settings.bat | 사용자 설정 bypassPermissions — 계정 폴더마다(%USERPROFILE%\.claude · CLAUDE_CONFIG_DIR · settings.json/.credentials.json 있는 .claude-* · 2026-12-22: 기본값은 사용자 설정에서만 적용되고 프로젝트 설정은 무시됨) + `.claude/settings.json` (bypassPermissions 강제) + `.vscode/settings.json` 자동 배포 (interpreter 동적 검색, file watcher exclude · 이미 있으면 없는 키만 채움 = 사용자 값 보존 · 2026-12-11 R375 0c626a65) · 전역 명령 원본 = 루트 `.claude/commands` (2026-11-10 §71: 종전 `setup\.claude\commands` 는 없는 폴더라 매번 SKIP → 전역 명령 옛 사본 고착) · 워커(codex·gemini) 자동 시작 기본 꺼짐 = `.claude/orca-stopped` (2026-12-11 사용자 결정 · 이미 orca-enabled 인 대상은 유지 · 필요 시 /orcauto-start) |
| 04 | commands.bat | 글로벌 명령어 (codex-a, gemini-a) |
| 05 | services.bat | status-push, remote-agent (등록·시작은 공통 `_svc-start.ps1`) |
| 06 | prereqs.bat | Node.js / Claude Code / Cloudflared |
| 07 | github.bat | Git 초기화 + PAT 등록 (v1/team 자동 분기) |
| 08 | plugins.bat | Claude 플러그인 (community + superpowers) |
| 09 | finalize.bat | 마무리 — claude 자동 실행 default Y (5초 timeout, zero-touch) · AI 명칭 안내의 워커 기본 수 = codex 2 · gemini 1 · claude 2 (`.claude/orca-workers-config.json` 과 같게 · 12-27 · 종전 안내 4·2·3 은 설정과 달랐음) |
| 10 | video-restore.bat | 비디오 도구 복원 |
| 11 | media-enhance.bat | 미디어 의존성 |
| 12 | kit-sync.bat | sync-plugins.sh 실행 · 종료 코드 0 성공/1 실패/2 필수 누락(bash·sync 스크립트 없음) · sync 가 확인할 것(직접 고친 파일·원본 없는 파일)만 남기고 끝까지 돌면 [WARN] 뒤 계속 · 출력 파일이 안 생기면 실패 · 전역 큐·설정 만들지 않음 (경로 정본 `orch_names.global_queue_root`) (2026-12-18 R375 7fae0f83 A) |
| 13 | init-state-db.bat | SQLite 통합 상태 DB 초기화 · 종료 코드 0 성공/1 실패/2 필수 누락 · 블록 안 echo 괄호 rc 255 결함·`if errorlevel 0` 항상 참 결함 수정 (2026-12-18 R375 7fae0f83 A) |
| 14 | mcp-figma.bat | ClaudeTalkToFigma MCP 등록 |
| 15 | auto-dev.bat | 24/7 자동 개발 에이전트 (Task Scheduler 4h + auto-dev flag) · SessionStart 안내 훅은 파일만 만들고 등록하지 않음 · `~/.claude/NO-SCHTASKS` 있으면 즉시 skip |
| 16 | mcp-headroom-claude-mem.bat | task-observer 스킬 설치 (Headroom 과 claude-mem 설치는 2027-01-01 제거, 파일 이름만 남음) |
| 17 | community-standards.bat | 커뮤니티 표준 kit 통합 |
| 18 | daily-artifact-refresh.bat | (본체 기본 꺼짐 · 2026-12-10 · `ORCH_ARTIFACT_REFRESH=1` 일 때만 문서를 바꿈) Task Scheduler `Orca_DailyArtifactRefresh` 매일 04:00 · OVERDUE 산출물 (강의 docx·pptx·md·README) 자동 refresh · `~/.claude/NO-SCHTASKS` honor (2026-09-16 신설) |
| 19 | webtech-sync.bat | Task Scheduler Orca_WebTechSync 일요일 05:00 · Java/.NET/Python/Node LTS 등 최신 버전 자동 fetch · WebSearch 능동 반영 (2026-10-13 신설) |
| 19 | orca-10min-loop.bat | Task Scheduler `Orca_10MinLoop` 10분 주기 메모리 조회·회복·확보 (RAM 임계·claude 프로세스 수·orca.db VACUUM·cleanup 재발동) · `~/.claude/NO-SCHTASKS` honor (2026-10-12 신설) · 같은 이름이어도 옛 실행 경로면 재등록 · 등록 뒤 재조회·후처리 rc 확인 · wrapper·vbs 없음 = 2 (2026-12-18 R375 7fae0f83 A) · 배터리/StartWhenAvailable 설정을 기존 작업에도 매번 적용하고 `_task-allow-battery.bat` 결과(0 적용·1 설정 실패·2 사후 조회 불일치·3 작업 없음)가 0 아니면 rc 1 (2026-12-19 R375 65272410) · 현재 작업 판정 = `_task-run-hidden.ps1 -Expect`(Action 1개·실행 파일/감싼 vbs+wrapper 정확 일치·10분 트리거 · 종전 작업 정보 부분 문자열 검색 폐기) · 종료 코드 비교 4곳을 «0 일 때만 성공» 으로 — `if errorlevel 1` 은 음수 종료 코드(검사기·schtasks 비정상 종료)를 성공으로 세어 옛 작업을 두고도 0 «ready» 가 됐다 · 등록 뒤 확인 실패 줄에 `check rc=` (2026-12-22 R375 65272410) |
| 20 | defender-test-exclusion.bat | (2026-12-14 R824) 회귀 시험 경로만 Windows Defender 실시간 검사 제외 · 경로 정본 = `gate-isolated.py --scan-paths` (게이트 격리 폴더 · pytest 임시만 · 저장소 전체·TEMP 전체 거부 — R375 리뷰 bd1da889) · 사용자 별도 승인 표식 `%USERPROFILE%\.claude\DEFENDER-TEST-EXCLUSION-APPROVED` 없으면 UAC 없이 건너뜀 · 승인 기록에 경로를 한 줄씩 적어야 하고 ps1 직접 호출도 승인 기록 없으면 거부·기록에 없는 경로는 전체 거부(재승인) · 이미 있던 사용자 예외는 지우지 않고 스크립트가 새로 추가한 경로(ADDNEW)만 원복 · Claude 실행은 approval-gate(/approve) (R375 리뷰 e9b87861) · Defender 가 주 백신이 아니거나 이미 같은 경로면 UAC 없이 건너뜀 · 넓은 경로(드라이브·사용자 폴더 전체 등) 거부 · `NO-DEFENDER-EXCLUSION` 있으면 skip · 원복 `defender-test-exclusion.ps1 -Action Remove` · 설치 순서 미연결(효과 실측 후 연결) |
| (공통) | _task-run-hidden.ps1 | (2026-12-15 R375 996f) 예약 작업 등록 뒤 호출 — 작업 동작을 공통 `.claude/scripts/run-hidden.vbs`(숨김 실행·종료 코드 전달)로 감쌈 · 15·18·19(2)·register-official-features 가 사용 · 주기·계정·권한 유지 · 중복 감싸기 X · `-Revert` 롤백 · `~/.claude/NO-SCHTASKS` 면 변경 없음 · (12-19 65272410) 옛 run-hidden.vbs 경로로 감싼 작업은 지금 vbs 로 다시 감쌈 · `-Expect <wrapper> [-ExpectInterval]` 읽기 전용 정확 대조(rc 0 일치·6 불일치) · (12-19 c2dcf188) 활성 트리거 정확히 1개·간격 일치 · wscript 는 맨이름 또는 시스템 폴더만 · `-ExpectHidden` 이면 직접 wrapper 실행 불일치(19 가 등록 뒤 확인에 사용) |
| (공통) | _svc-start.ps1 | (2026-12-28 R375 fc9d6559) 로그온 자동 시작 등록과 첫 실행을 한 곳에서 함 · install 과 05 가 사용 · 스크립트 파일이 없으면 등록도 시작도 하지 않고 rc 2 (종전: 빈 경로가 wscript 로 넘어가 오류 창) · 등록·시작 실패 rc 1 · 시작 결과가 서비스가 계속 도는 것까지 보장하지는 않음 · (12-29) 서비스 ps1 이 없거나 시작 프로그램(wscript)이 30초 안에 끝나지 않으면 실패(서비스 자체가 떴는지는 확인하지 않음) · 05 는 등록·시작 실패를 종료 코드 1 로 알림 · 시작 전에 «-File 경로» 꼴로 도는 같은 서비스의 앞 실행을 끝냄(끝내지 못하거나 찾은 실행을 열 수 없으면 시작하지 않고 rc 1 · 끝낸 뒤 시작이 실패하면 다음 로그온까지 서비스가 없음) · 재시작 모드는 실패하면 «재시작 실패» 와 rc 1 · setup.iss 가 05 에 넘기는 경로는 그대로 둠(12-29 사용자 지시 · AppData 라서 setup.exe 설치에서는 이 서비스가 실제로 돌지 않아도 성공(rc 0)으로 알릴 수 있고, install.bat 로 먼저 설치한 PC 에서는 이미 도는 것을 찾지 못해 둘이 돌 수 있음) · 이 스크립트는 -NoExit 로 띄운 창과 다른 사용자의 실행분을 끝내지 않고, -f·-Command 꼴로 띄운 것과 관리자 권한이라 명령줄이 보이지 않는 것은 찾지 못함 → 이런 것이 있으면 둘이 돌 수 있음 · -NoExit 없이 손으로 띄운 같은 스크립트는 끝냄(install.bat·update-remote.bat 의 종료 줄과 sync-status-service.ps1 은 구분하지 않음) |
| (공통) | 예약 작업 등록 | (2026-12-17 R375 5b3bc151) 15·18·19-webtech·external-watchdog-register 는 새 등록이 성공하기 전에 기존 예약 작업을 지우지 않음 — 등록 실패 시 기존 작업 보존 · 15 의 문법 오류(설치가 중간에 끊기던 것) 수정 |
| (공통) | 설치 결과 안내 | (2026-12-17 R375 a3137f0e) 06·09 는 설치 명령이 실패하면 성공으로 알리지 않음 · 17·09 는 npm 설치본(claude.cmd)에서도 뒤 항목까지 실행(`call`) · 15 의 등록 후처리(배터리·숨김)는 등록 성공 때만 · 시험 test_high_risk_points_20261217.py (가짜 명령) |
| 01 | core.bat 명령 이름 | (2027-01-01) 플러그인 명령을 `.claude/commands` 로 펼칠 때 이름을 동기화 정본(sync-plugins.py RENAME_MAP)과 맞춤 · 종전에는 exec_remote 의 setup·ssh·deploy·mobile·tmux 가 접두사 없이 하나씩 더 생김 · 시험 test_1a4f9ad8_plugins_copy_verify_20261219.py |
| (공통) | 10·11 설치 결과 표시 | (2027-01-01) 10-video-restore·11-media-enhance 는 설치 명령이 실패하면 `[OK]` 대신 `[WARN]` 을 출력 · 7곳 · 나머지 단계는 계속 진행 · 시험 test_setup_negative_rc_20261222.py |
| (공통) | 설치 본체·01·03·04·05·08·15 결과 표시와 설정 파일 | (2027-01-01) 복사·git·npm·winget 이 실패하면 성공 표시 대신 `[WARN]` 을 출력 (15 는 rc 1) · 04 와 설치 본체의 전역 명령은 지난 설치 파일이 남아 있어도 이번 복사 결과로 판정 · 04 의 .bat 줄바꿈 정리도 하나라도 못 고치면 `[WARN]` · 설정 JSON 을 고치는 줄(설치 본체·03·09)은 UTF-8 로 읽어 한글 값을 보존하고, 읽지 못하는 JSON 은 비우지 않고 그대로 둠 · 시험 test_setup_negative_rc_20261222.py |
| (공통) | 음수 종료 코드 | (2026-12-22 R375) `if errorlevel 1` 은 «rc ≥ 1» 이라 충돌한 외부 프로그램의 음수 rc(-1·0xC0000005 등)를 성공으로 봄 (Microsoft `if` 문서) → 외부 명령(reg·powershell·schtasks·winget·pip·python·git·npm·npx·claude·wscript·다른 배치 call) 뒤 판정 40곳을 0 과 정확히 비교 (`if not "!errorlevel!"=="0"` · 지연 확장 없는 18·20 은 `%errorlevel%`) · robocopy(01·install.bat) 는 기존 `if errorlevel 8` 블록 뒤에 음수 판정 블록을 따로 둠 (기존 계약 유지) · 0/1/2 만 돌려주는 where·findstr·choice·pushd·copy·start 뒤는 그대로 · 19-orca-10min-loop 는 별도 수정 · 시험 test_setup_negative_rc_20261222.py |
| (공통) | bash 찾기 | (2026-12-18 R375 a3137f0e) 12(kit sync)와 매일 09시 공식 기능 점검은 PATH 에 bash 가 없으면 Git 설치 폴더에서 찾음 — 예약 실행 환경에는 Git\cmd 만 있어 매일 실패하던 것 · 시험 test_bash_lookup_without_path_20261218.py · PATH 에서 찾을 때 System32·WindowsApps 의 WSL 안내용 bash.exe 는 제외 |
| (공통) | 후처리 결과 확인 | (2026-12-23 R375 65272410) 15·18·19-webtech 는 배터리/StartWhenAvailable·숨김 실행 후처리 rc 가 0 이 아니면 rc 1 (종전 무시하고 0 · 15 는 «Auto-Dev OK» 배너 안 냄) · register-official-features-task.ps1 은 같은 이름 작업도 `_task-run-hidden.ps1 -Expect` 로 지금 wrapper 를 실행할 때만 유지(rc 6 = 다른 명령 → 재등록 · 그 밖 rc = 손대지 않고 실패로 셈) · 등록·후처리 실패가 하나라도 있으면 rc 1 (종전 항상 0) · `~/.claude/NO-SCHTASKS` 를 스크립트 안에서도 확인 |
| (공통) | cp65001 자기 재실행 | (2026-12-23 chcp) `chcp 65001` 뒤 한글 줄이 있는 bat 은 cp949 로 시작한 cmd 가 다음 줄 위치를 잘못 읽음 → 첫머리 4줄 블록(`[orch-cp65001-relaunch]` 표식 · `ORCH_CP65001=1` 로 65001 cmd 에서 자기 재실행 · rc 전달)을 setup.bat·install-from-git.bat·modules 20개·scripts/auto-dev-wrapper.bat 에 같은 글자로 (18·`_task-allow-battery.bat` 는 chcp·한글 줄이 없어 해당 없음) · 시험 `test_bat_cp65001_relaunch_20261223.py` |

setup.bat 은 단계별 종료 코드를 로그·요약에 남기고 실패 수를 종료 코드로 돌려준다(종전 항상 0). 한글이 든 모듈은 첫머리 `chcp 65001 >nul` (2026-12-18 R375 7fae0f83 A).

> 2026-12-27 (설계 검증 103·104차): 모듈 03·04·05·09·12·13·15 는 설치 경로를 PowerShell 명령 문자열에 끼워 넣지 않고 `$env:TARGET` 으로 넘기며, 출력 줄은 `!TARGET!` 로 씀 — 경로에 `&`·`'`·`$( )` 가 있어도 명령·코드로 실행되지 않음.

## 7. 설치 후 4주차로 가는 길

setup 끝나면 사용자에게 Claude 가 안내해야 할 다음 단계:

```text
1주차 완료 (MCP 기초)        → /plug_all 로 추가 카테고리
2주차 완료 (CLAUDE.md)        → 자동
3주차 (Telegram 알림)         → /mcp_collab-install
4주차 (VPS 24/7 원격)         → /exec_remote-setup     신규
```

## 8. 현행화 체크리스트

`setup.iss` / `setup-info.rtf` / 본 BUILD.md 수정 시 함께 갱신할 곳:

- [ ] `setup.iss` § `MyAppVersion` 버전 bump
- [ ] `setup-info.rtf` 플러그인 카운트 (현재 15 stable + 7 spec-only)
- [ ] `CLAUDE.md` § 1 — 플러그인 카운트
- [ ] `docs/2026-MM-DD/` 변경 노트
- [ ] `BUILD.md` § 6 모듈 표
