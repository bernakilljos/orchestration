# R375 3490ba71a3dcfe9f — 외부 차단 건수 · 최신 인벤토리 · 호출 위치 (12-23 · 읽기 전용)

리뷰 63d48c02 잔여: «외부 차단 건수, 직접/간접 실행과 최신 인벤토리, 물리 전환 승인 별도».
«외부 차단» 정의 (state.json 3490ba71 N3 «최종 수용 기준»): «제거가 실제 외부 설치/권한/활성 사용 때문에 차단되면 외부 차단 또는 부분 인정으로만 보고» = kit 저장소 밖이라 kit 변경만으로 못 바꾸는 구형 이름 의존.
최신 원격: HEAD = origin/main = 63d48c0247df563cbf6ba244f308f3246eb98f6d (`git ls-remote` 같은 값) · 작업 트리에 미커밋 변경 있음.

## 1. 최신 인벤토리 (기존 생성기 `orch_naming_inventory_20261218.py` 재실행 · base 73e8981a)

| 항목 | 12-22 (9bb9e8c3) | 12-23 | 증감 |
|---|---|---|---|
| 총 발견 | 3,864 | 4,452 | +588 (감사 이력 +543) |
| 파일 | 535 | 570 | +35 |
| 활성 자사 명칭 = 최종 제거 대상 | 1,490 | 1,535 | **+45** |
| 물리 이름 (전환 대기) | 981 | 1,007 | +26 |
| 이행용 alias | 31 | 31 | 0 |
| 동적·간접 지점 | 258 | 258 | 0 |

위치별: tests +31 · setup_install +11 · docs_guides +3. 활성이 줄지 않고 **늘었다** — 물리 전환 미실행 상태에서 12-22 이후 새 시험·설치 파일이 구형 이름을 더함 [확인 · 개별 파일 대조는 안 함].

## 2. 외부 차단 건수 (kit 밖 · 실측 명령)

| # | 항목 | 건수 | 근거 |
|---|---|---|---|
| a | Windows 작업 스케줄러 구형 이름 | 6 | `Get-ScheduledTask`: ClaudeOrcaExternalWatchdog · Orca_10MinLoop · Orca_NightlyOptimize · Orca_WeeklyAudit · Orca_DailyArtifactRefresh(Disabled) · Orca\ElevatedRunner — kit 의 orca-10min-loop.bat 등 · %ProgramData%\orca-elevated\elevated-runner.ps1 실행 |
| b | %ProgramData% orca 폴더 | 4 | orca-broker · orca-broker-io · orca-elevated · orca-elevated-io |
| c | %LOCALAPPDATA%\orca-mcp (실행 중 node 9개 사용) | 1 | `Win32_Process` 명령줄 |
| d | 사용자 전역 설정의 orca 문자열 | 2 파일 (7줄) | `~/.claude.json` 6줄 · 다른 계정 설정 1줄 · 전역 settings.json 0 |
| e | `~/.claude/orca` 전역 큐 폴더 | 0 | 없음 |
| f | 설치 대상 IFRS·ICMAI 실물 이름 | 각 3종 | `.claude/orca-enabled` · `orca-heartbeat` · `state/orca.db` |
| g | 설치 대상 `.claude` 본문 참조 (state·logs 제외) | IFRS 2,178줄/421파일 · ICMAI 2,611줄/435파일 | grep · 대상 settings.json 0 — 전파로 바뀌는 사본이라 «차단» 포함 여부는 검토자 판단 [추정] |
| h | 환경 변수 ORC[AHLR]_* | 0 | 프로세스·사용자·시스템 |
| i | 대상 경로를 가리키는 스케줄러 작업 | 0 | |

외부 차단 [확인]: 스케줄러 6 · %ProgramData% 4 · orca-mcp 1 · 전역 설정 2파일 · 설치 대상 2곳 × 3종 (g 별도).

## 3. alias 31 — 직접·간접 호출 위치 (git grep · import 가능 여부만)

- 31 = `lib/orch_names.py` 13 + `test_orch_names_20261218.py` 18 (생성기 토큰 수 재계산 일치).
- `python -I` 로 orch_names 로드 OK · `env_name('X')`=ORCH_X · `legacy_env_name('X')`=ORCA_X · `physical_name('state_db')`=orca.db · `mcp_dir_name()`=orca-mcp (동작 실행 안 함).
- 직접 import: 코드 65파일 · 시험 9파일. 예 `env_get` broker.py:57 · independent_verifier.py:731 · `legacy_env_name` gate_env_inputs.py:12 · `global_queue_root` auto-dispatch.py:24 · `mcp_dir_name` mcp-direct-launch.py:58 · `physical_name` repair_sandbox.py:130 · watchdog.py:125 · `legacy_env_in_use` 호출자 0 (doctor CLI 전용).
- 간접 (resolver 를 거치지 않고 구형 이름 직접): `orca.db` 506줄/171파일 · `.claude/orca` 204줄/56파일 · `ORCA_` 96줄/36파일 · `orca-stopped` 51줄/24 · `orca-workers-config.json` 44줄/22 · `exec_orca-auto` 40줄/20 · `orca-enabled` 37줄/22 · `orcauto-start` 27줄/15 · `orca-10min-loop.py` 15줄/6 · `orcauto-stop` 12줄/11 · `orca-status.sh` 11줄/8 · `orca-10min-loop.bat` 9줄/5 · `orca-mcp` 8줄/4 · `19-orca-10min-loop.bat` 8줄/2 · `switch-orca-tasks-to-s4u.ps1` 2줄/2 · `orca-dispatch.bat` 1줄/1.
- 지점별 실제 실행·resolver 경유 동작 검증 [미확인] · 물리 이름이 아직 current=orca 라 직접 쓰는 곳도 정상 동작 [추정].

## 판단
충족 추가: 외부 차단 건수 · 최신 인벤토리 · 최신 remote SHA · alias 호출 위치. 미충족: 물리 전환(사용자 승인 유지보수) · 지점별 동작 검증 · 3b·3c(구형 0건/ORCH 100%) — 활성 1,535 라 종결 불가.
