# R375 ORCH 명칭 단일화 — 인벤토리·매핑·이번 묶음 결과 (2026-12-18)

- 근거 지시: `.ai-collab/reviews/R375.md` 3904~3922줄 (명칭 단일화 계약 · ORCH 정본 확정) — 원문 전체 읽음 [확인]
- 기준 커밋(base): `a8d0f166` · 작업 브랜치: `worktree-agent-a459dd739d776cc02`
- 생성기: `.ai-collab/evidence/R375/orch_naming_inventory_20261218.py` (읽기 전용 · `git grep -I -n -i -E 'orca|orcl|orcr'` 를 base 와 작업 트리에 같은 규칙으로 적용 · 토큰 단위 집계)
- 기계 판독본: `orch_naming_inventory_20261218.json` (분류별 파일:줄 전체 · 환경변수별 사용처 · 동적 조립 후보 252건)
- 이번 범위 = 단계 (a) 인벤토리 + (b) 정본 맵·adapter·환경변수 전환 + (c) 일부 시험. **물리 DB·큐 이동, 파일 rename, push, 전파는 하지 않았다.** 완료 판정 대상이 아니다 (부분).

## 1. 요약 표 (토큰 수 · 작업 트리 기준)

전체: base 3,497 토큰 / 510 파일 → 지금 3,343 토큰 / 507 파일 (이 인벤토리 산출물 3개는 집계에서 제외) [확인]

| 분류(위치) | 총 발견(base) | 자사 명칭(base→지금) | 변경 | 미변경 | 이행 alias | 감사·과거기록 제외 | 오탐 | 수정 금지 파일 안 |
|---|---|---|---|---|---|---|---|---|
| 스크립트 `.claude/scripts` (시험 제외) | 597 | 592 → 481 | 111 (순감 · 부분 복사본 대체 읽기 4토큰 추가 반영) | 481 | 0 | 0 | 5 | 98 |
| 시험 `.claude/scripts/tests` | 445 | 443 → 371 | 72 | 371 | 0 | 0 | 2 | 0 |
| 훅 `.claude/hooks` | 46 | 46 → 45 | 1 | 45 | 0 | 0 | 0 | 0 |
| 플러그인 원본 `plugins/` | 133 | 128 → 128 | 0 | 128 | 0 | 0 | 5 | 0 |
| sync 결과물 `.claude/commands·skills` | 112 | 108 → 108 | 0 | 108 | 0 | 0 | 4 | 0 |
| manifest·settings | 22 | 22 → 22 | 0 | 22 | 0 | 0 | 0 | 0 |
| 설치·배포 `setup/`·install.bat·docker | 78 | 78 → 76 | 2 | 76 | 0 | 0 | 0 | 0 |
| 문서·안내 (CLAUDE.md·guide.txt·rules·docs 현행) | 306 | 305 → 306 | 0 (guide 이력 한 줄에 `/orcauto-start` 1토큰 추가) | 306 | 0 | 0 | 1 | 96 (guide.txt) |
| 기타 설정 (workflows·Dockerfile 등) | 7 | 7 → 7 | 0 | 7 | 0 | 0 | 0 | 0 |
| alias 정의 한 곳 (`lib/orch_names.py` + 그 시험) | 0 | 0 → 31 | 0 | 0 | 31 | 0 | 0 | 0 |
| 감사 이력 `.ai-collab/` | 1,560 | 1,559 → 1,559 | 0 | 0 | 0 | 1,559 | 1 | 0 |
| 과거 기록 (날짜 docs·`.claude/tasks`·state 안내) | 191 | 191 → 191 | 0 | 0 | 0 | 191 | 0 | 0 |
| **합계 (활성 = 제외·alias 뺀 것)** | 3,497 | 활성 1,729 → 1,544 (+alias 31) | **186** (순감) | **1,544** | **31** | **1,750** | 18 | 194 |

- **최종 제거 대상** = 미변경 1,544 + 이행 alias 31 = **1,575** (alias 가 남아 있는 한 완료 아님) [확인]
- **외부 차단(승인 단계 (e) 대기)** = 물리 이름 956 토큰: `orca.db` 619 · 활성 표시/설정 파일(`orca-enabled`·`orca-stopped`·`orca-workers-config.json`·`orca-heartbeat`) 202 · 전역 큐 `~/.claude/orca` 83 · 스케줄러/OS 이름(`Orca_10MinLoop` 등) 52. 설치된 PC·활성 워커와 공유하는 이름이라 writer 정지·백업·승인 없이는 못 바꾼다. [확인: 수치] [미확인: IFRS·ICMAI 설치본의 실제 상태 — 이 작업은 다른 폴더를 읽지 않았다]
- 종류별 활성 토큰(지금): state_db 619 · flag_or_config_file 202 · env_or_const 201 · product_mention 179 · script_name 90 · global_queue 83 · command_skill 80 · python_identifier 66 · scheduler_or_os_name 52 · orcl_orcr 3(전부 탐지 시험 파일 안의 설명 문구)
- **orcl / orcr**: 활성 코드·문서 0건. 감사 이력(`.ai-collab/reviews/R375.md` 등)에만 있다 → 지시대로 소급 수정하지 않음. 과거 오탐 후보 `StableCountForCruise`(resource-guard.ps1:11,155) · `getOrCreate`(message-queue-advanced-toolkit.md:197) · base64 한 줄(ssj-infographic.html:241) 은 자사 명칭 아님. [확인]

## 2. 경로 이름 (13개 · 이번 묶음 rename 0)

| 현재 | 목표 | 같이 바꿔야 하는 소비자 (파일:줄) | 상태 |
|---|---|---|---|
| `plugins/exec_orch/skills/exec_orca-auto.md` ↔ `.claude/skills/exec_orca-auto.md` | `exec_orch-auto.md` | `.claude-plugin/plugin.json:11` (session_start) · `plugins/exec_orch/plugin.json:22` · `CLAUDE.md` § 3.1·3.4 · `.claude-plugin/docs/migration-map.md:23,33-35,112,133` · sync RENAME_MAP · 미러(.cursorrules·.windsurfrules·copilot-instructions·kit-rules.mdc) | 다음 묶음 |
| `plugins/exec_orch/commands/orcauto-start.md`·`orcauto-stop.md` ↔ `.claude/commands/` 같은 이름 | `orchauto-start/stop` (+ 이행 중 옛 명령은 새 명령을 가리키는 한 줄 안내) | `setup/modules/03-settings.bat:88,92,93` · `setup/BUILD.md:88` · guide.txt · 스킬 목록 | 다음 묶음 |
| `.claude/orca-workers-config.json` | `orch-workers-config.json` | `.claude-plugin/plugin.json:115` · `setup/modules/09-finalize.bat:93-97` · `setup/modules/03-settings.bat:89` · codex/gemini/haiku-auto.bat(수정 금지) | 승인 단계 (e) — 설치본 설정 파일 |
| `.claude/scripts/orca-dispatch.bat` | `orch-dispatch.bat` | CLAUDE.md § 3.5 · `plugins/exec_orch/skills/route_dispatch.md` · `.claude/workflows/05-execute.yaml:28` | 다음 묶음 |
| `.claude/scripts/orca-10min-loop.bat`·`.py` · `setup/modules/19-orca-10min-loop.bat` | `orch-10min-loop.*` · `19-orch-10min-loop.bat` | 스케줄러 작업 `Orca_10MinLoop` 의 실행 경로(`setup/modules/19-orca-10min-loop.bat:19,27-50`) · `_task-allow-battery.bat:5` · `fix-s4u-task-actions.ps1:12,13,31` | 승인 단계 (e) — 등록된 작업이 옛 경로를 가리킴 |
| `.claude/scripts/orca-status.sh` | `orch-status.sh` | CLAUDE.md § 4 · guide.txt | 다음 묶음 |
| `.claude/scripts/switch-orca-tasks-to-s4u.ps1` | `switch-orch-tasks-to-s4u.ps1` | 스케줄러 이름 `Orca_*` 를 다룸 | 승인 단계 (e) 와 함께 |

## 3. 환경변수 (정의·읽기 · 같은 뜻 ORCH_ 유무)

base 에서 `ORCA_` 로 시작하는 이름 47종 (환경변수가 아닌 Python 상수 `ORCA_DB`·bat 지역 변수 `ORCA_ROOT`·접두 검사 `ORCA_GATE_` 포함). 같은 뜻의 `ORCH_` 이름이 미리 있던 것은 0종 (기존 `ORCH_*` 44종은 전부 다른 설정) [확인].

### 3-1. 이번 묶음에서 ORCH_ 정본 전환 (21종 · 읽기 = `orch_names.env_get` 한 구현)

| 정본 | 레거시 alias | 읽는 곳 (파일:줄) |
|---|---|---|
| `ORCH_HOOK_DB_TIMEOUT` | `ORCA_HOOK_DB_TIMEOUT` | `lib/state_db.py` hook_db_budget() |
| `ORCH_SPOOL_DRAIN_SEC` | `ORCA_SPOOL_DRAIN_SEC` | `lib/state_db.py` 스풀 소비 예산 |
| `ORCH_DAG_MEM_WAIT_SEC` | `ORCA_DAG_MEM_WAIT_SEC` | `lib/agent_registry.py` (wave 대기) |
| `ORCH_BROKER_INBOX` · `ORCH_BROKER_DEV` | `ORCA_BROKER_*` | `lib/broker.py` find_inbox() · _guard() |
| `ORCH_MEM_CONSTRAINED_PERCENT` · `ORCH_MAX_COMMIT_PERCENT` · `ORCH_MEM_RESUME_PERCENT` · `ORCH_MIN_COMMIT_FREE_GB` · `ORCH_MIN_PHYS_FREE_GB` · `ORCH_TASK_EST_GB` · `ORCH_ESTIMATE_MARGIN` · `ORCH_AGENT_MAX_PARALLEL` · `ORCH_MEM_CONSTRAINED_PARALLEL` · `ORCH_MEM_STATE_TTL_SEC` · `ORCH_MEM_MIN_HOLD_SEC` | 같은 접미사의 `ORCA_` | `lib/repair_sandbox.py` admission_thresholds() |
| `ORCH_MEM_ADMISSION_STATE` · `ORCH_MEM_RESERVATIONS` · `ORCH_MEM_RESERVATION_TTL_SEC` | 같은 접미사의 `ORCA_` | `lib/repair_sandbox.py` _admission_state_path() · _mem_reservation_path() · 예약 TTL |
| `ORCH_ROUTE_UNVERIFIED_MAX_TOKENS` | `ORCA_ROUTE_UNVERIFIED_MAX_TOKENS` | `lib/router.py` |
| `ORCH_MCP_DIR` | `ORCA_MCP_DIR` | `mcp-direct-launch.py` base_dir() |

alias 없이 바로 바꾼 것 (프로세스 안에서만 주고받거나 읽는 곳이 없음): `ORCH_ACL_PATHS`(broker.py 가 자식 PowerShell 에 넘기는 값 — 양쪽 같은 파일) · `ORCH_WORKER_ID`·`ORCH_LOG_LEVEL`(docker-compose.yml:20-21 · 읽는 코드 0곳 [확인]) · `ORCH_FAKE_TASK`·`ORCH_FAKE_FAIL`(시험 안 가짜 schtasks 전용) · bat 지역 변수 `ORCA_ROOT` → `ORCH_QUEUE_ROOT`(codex-auto-global.bat · gemini-auto-global.bat · orca-dispatch.bat — 환경에서 읽지 않고 스크립트 안에서 set) · Python 상수 `GLOBAL_ORCA`/`ORCA_DB` → `GLOBAL_QUEUE`/`STATE_DB`(auto-dispatch.py + 그 값을 바꿔 끼우는 시험 2개).

### 3-2. 다음 묶음 (17종 · 읽는 파일이 수정 금지 목록이라 이번에 손대지 않음 — `orch_names.ENV_PENDING`)

| 레거시 이름 | 읽는 곳 | 비고 |
|---|---|---|
| `ORCA_GATE_WORKERS` · `_MEM_WAIT_SEC` · `_MEM_ABSOLUTE` · `_PHYS_FREE_GB` · `_MEM_FREE_GB` · `_MEM_MIN_GB` · `_MEM_MARGIN_X` · `_MEM_MARGIN_GB` · `_CHUNKS` · `_CHUNK_PHYS_MIN_GB` · `_TIMING_TESTS` | `lib/independent_verifier.py` 843-848·1026·1163·1189·1529·1533·1621·2926·3117-3119·3273 · `tests/conftest.py:59` | `GATE_OPERATOR_ENV` 목록·`startswith("ORCA_GATE_")` 필터(1026)도 같이 바꿔야 운영자 값이 게이트 자식에 새지 않는다 |
| `ORCA_BATCH_OUTCOMES` · `_PLANNED` · `_STATUS` | `lib/independent_verifier.py` 1309-1313·1438-1440·3745-3746 · `tests/conftest.py:92-183` | 부모가 넣고 자식 플러그인이 읽는 쌍 — 한 커밋에서 같이 |
| `ORCA_IMPACT_INDEX` | `lib/independent_verifier.py:702` | |
| `ORCA_PSF` | `lib/independent_verifier.py:1801·2019` | 프로세스 안 전달 — alias 불필요 |
| `ORCA_TEST_MODE` | `request-ledger.py:66` (설정: `golden-test.py:43` · 시험 3개) | |

guide.txt(수정 금지) 에는 전환 끝난 이름이 레거시로 5곳 남아 있다 → § 7 문구.

## 4. 단일 정본 resolver

- 위치: `.claude/scripts/lib/orch_names.py` (표준 라이브러리만 · `python -I` 동작 시험 있음)
  - `env_get(name, default)` / `env_lookup(name)` — ORCH_X 우선 · 없을 때만 레거시 · 둘 다 있고 값이 다르면 ORCH 사용 + stderr 진단 1줄(이름당 1회) + `env_conflicts()`
  - `legacy_env_in_use()` / `python orch_names.py doctor` — 그 환경에 남은 레거시 변수 목록(값은 내보내지 않음) → alias 제거 시점을 실측으로 판단
  - `PHYSICAL` — DB 파일·전역 큐·표시 파일·워커 설정·MCP 폴더의 current/target 이름. `state_db_path()`·`global_queue_root()`·`state_db_filename()` 는 **current 만** 돌려준다. 물리 전환 = 승인 단계 (e) 에서 이 표 한 줄을 바꾸는 것이고, 그 전에는 새 이름 DB/큐가 생기지 않는다(시험: `test_state_db_path_uses_single_physical_name`).
- 기존 공통 resolver 재사용: `state_db.get_db_path()` 가 파일 이름을 `orch_names` 에서 받는다 (프로젝트 루트 판정 `ORCHESTRATION_ROOT` 로직은 그대로). `auto-dispatch.py` 의 DB·전역 큐 경로도 같은 곳.
- 아직 `orca.db` 경로를 직접 조립하는 코드: 시험 제외 164 파일(주석·문서 포함 토큰 기준) 중 실제 경로 조립 줄이 있는 코드 파일 약 75개 [추정: grep 패턴 `"orca.db"`·`state/orca.db` 기준 127 파일 중 시험 52 제외]. 목록은 JSON `files_by_kind.state_db`. → 다음 묶음에서 `state_db.get_db_path()`/`orch_names.state_db_path()` 경유로 바꾼 뒤에야 물리 rename 이 한 줄로 가능하다.

## 5. 전역 큐·스케줄러·설치 대상에서 소비되는 이름 (동적·간접 포함)

- 전역 큐 `~/.claude/orca` 를 글자로 들고 있는 실행 파일: `codex-auto-global.bat:17` · `gemini-auto-global.bat:11` · `orca-dispatch.bat:34` (셋 다 `set "ORCH_QUEUE_ROOT=%USERPROFILE%\.claude\orca"` — 시험 `test_global_queue_bats_match_name_map` 이 정본 맵과 글자 일치 확인) · `hourly-report.sh:23,31,34` · `install.sh:49,50,56` · `uninstall.sh:37,64` · `orca-status.sh:30-34,44,66` · `setup/modules/12-kit-sync.bat:72-79` · `setup/modules/04-commands.bat:17`
- 스케줄러 등록 이름: `Orca_10MinLoop`(`setup/modules/19-orca-10min-loop.bat:27-50` · `_task-allow-battery.bat:5`) · `Orca_DailyArtifactRefresh`(`setup/modules/18-daily-artifact-refresh.bat:12` · `daily-artifact-refresh.py:6`) · `Orca_WebTechSync`(`setup/modules/19-webtech-sync.bat:30-46`) · `Orca_WeeklyAudit`·`Orca_NightlyOptimize`(문서·`fix-s4u-task-actions.ps1`) · `ClaudeOrcaExternalWatchdog`(`external-watchdog-register.bat:22` · `-unregister.bat:3` · `plugins/exec_orch/hooks/install-external-watchdog.sh:20` · `lib/self_healing.py:520` · `lib/ops_metrics.py:126`) · 이벤트 조회 `scheduler-event-log.ps1:19`
- 활성 표시 파일: `install.bat:461-465,734` · `setup/modules/03-settings.bat:86-93` · `setup/setup.iss:286-318` · `setup/scripts/auto-dev-wrapper.bat:19,22` · `setup/templates/settings.template.json:438`(`orca-heartbeat` 를 쓰는 hook) · `.gitignore:49-51`
- 설치 대상(IFRS·ICMAI) 전파 경로: `install-to-target.sh:94-96` 이 `scripts/lib/*.py` 를 통째로 복사 → 새 `orch_names.py` 도 같이 간다 [확인: 스크립트 본문] · 대상 PC 에 이미 등록된 스케줄러·전역 큐·환경변수의 실제 상태 [미확인].
- 동적 조립·간접 실행 후보 252건(`%VAR%`·`${}`·`+`·`*` 가 명칭 토큰 12자 안에 있는 줄 — 기계 추출이라 과다 포함) → JSON `dynamic_or_indirect_sites`.
- 조사 중 발견 (이번에 고치지 않음 · 제안): `.claude/workflows/05-execute.yaml:28` 이 `.claude/scripts/orca-dispatch.py` 를 가리키는데 그 파일은 저장소에 없다(있는 것은 `.bat`) [확인: `git ls-files`].

## 6. 위험 목록

| # | 위험 | 지금 상태 | 대응 |
|---|---|---|---|
| 1 | 구버전 워커(레거시 이름만 아는 설치본)와 신버전이 같이 돌 때 환경변수 불일치 | 신버전은 둘 다 읽음(ORCH 우선) · 구버전은 ORCA_ 만 읽음 → 운영자가 ORCH_ 만 주면 구버전은 기본값 | 전 PC 전환 확인(`orch_names.py doctor`) 전에는 운영 값은 레거시 이름으로 유지하거나 둘 다 같은 값 |
| 2 | 게이트 격리: `GATE_OPERATOR_ENV`(수정 금지 파일)가 전환된 `ORCH_MEM_*` 를 모른다 | 원래도 `ORCA_MEM_*`·`ORCA_MAX_COMMIT_PERCENT` 는 그 목록에 없었고 conftest 가 지웠다 → conftest 를 신·구 둘 다 지우게 고침 | 다음 묶음에서 목록 자체를 정본 이름으로 |
| 3 | `state_db.py` 는 훅 전체가 import — 문법/누락 오류 = 훅 fail-closed | `py_compile` 통과 · `orch_names.py` 가 lib 에 없으면 import 실패 | 전파는 lib 폴더 통째 복사(`install-to-target.sh:96`) — 부분 복사 금지 |
| 4 | 물리 이름을 누가 새 이름으로 먼저 만들면 DB/큐가 둘 | 새 이름을 쓰는 코드 0곳 · resolver 는 current 만 | 승인 단계 (e) 전까지 `PHYSICAL[*].current` 변경 금지 |
| 5 | 충돌 진단 1줄이 훅 stderr 에 나옴 | 신·구 값이 다를 때만 · 이름당 1회 | 운영자가 레거시 값을 지우면 사라짐 |
| 6 | lib 부분 복사본 — `broker.py` 한 파일만 복사한 클라이언트, `broker-setup.ps1` 의 Broker 사본(`$CodeFiles`) | 독립 검증에서 재현: `$CodeFiles` 4파일 사본에 `orch_names.py` 가 없어 `state_db`·`repair_sandbox` import 실패 · 낱개 broker 사본은 옛 이름만 설정 시 None → **수정**: `$CodeFiles`(=`code-hashes.txt` 목록)와 `broker.py` preflight ACL 목록에 `lib\orch_names.py` 추가 + `state_db`·`repair_sandbox`·`broker` 는 `orch_names` import 실패 시 최소 대체 읽기(ORCH_ 우선 → 옛 이름 · DB 파일 이름 현재값) | 대체 읽기 3곳은 alias 제거 묶음 F 에서 함께 삭제 (주석 표기) · 이미 설치된 Broker 사본은 `broker-setup.ps1` 재실행 전까지 옛 코드 그대로 [미확인: 설치 여부] |
| 7 | 수정 금지 파일(194 토큰)·guide.txt 가 레거시 표기로 남음 | 탐지 시험이 `ENV_PENDING`·guide.txt 만 허용 | 메인 작업 끝난 뒤 다음 묶음 |

## 7. guide.txt 에 넣을 문구 (이번에 guide.txt 는 수정하지 않음)

```text
- 2026-12-18 R375 ORCH 명칭 단일화 1차: 환경변수 접두사 정본 = ORCH_ (정본 맵·레거시 alias 한 곳 = .claude/scripts/lib/orch_names.py).
  전환 21종: ORCH_HOOK_DB_TIMEOUT · ORCH_SPOOL_DRAIN_SEC · ORCH_DAG_MEM_WAIT_SEC · ORCH_BROKER_INBOX · ORCH_BROKER_DEV ·
  ORCH_MEM_CONSTRAINED_PERCENT · ORCH_MAX_COMMIT_PERCENT · ORCH_MEM_RESUME_PERCENT · ORCH_MIN_COMMIT_FREE_GB · ORCH_MIN_PHYS_FREE_GB ·
  ORCH_TASK_EST_GB · ORCH_ESTIMATE_MARGIN · ORCH_AGENT_MAX_PARALLEL · ORCH_MEM_CONSTRAINED_PARALLEL · ORCH_MEM_STATE_TTL_SEC ·
  ORCH_MEM_MIN_HOLD_SEC · ORCH_MEM_ADMISSION_STATE · ORCH_MEM_RESERVATIONS · ORCH_MEM_RESERVATION_TTL_SEC ·
  ORCH_ROUTE_UNVERIFIED_MAX_TOKENS · ORCH_MCP_DIR.
  예전 ORCA_ 이름은 이행 기간에만 읽는다 (ORCH_ 가 있으면 ORCH_ · 둘이 다르면 ORCH_ 사용 + 경고 1줄). 남은 레거시 확인: python .claude\scripts\lib\orch_names.py doctor
  아직 예전 이름인 것: 회귀 게이트 조정(ORCA_GATE_* · ORCA_BATCH_* · ORCA_IMPACT_INDEX · ORCA_TEST_MODE) · DB 파일 orca.db · 전역 큐 ~/.claude/orca ·
  스케줄러 Orca_* · /orcauto-start·stop — DB·큐·스케줄러 이름은 사용자 승인 뒤 유지보수 시점에 한 번에 바꾼다.
```

본문에서 바꿀 줄: guide.txt 524(ORCA_BROKER_INBOX) · 2781·2782(ORCA_HOOK_DB_TIMEOUT) · 2829(ORCA_ROUTE_UNVERIFIED_MAX_TOKENS) · 2848(ORCA_SPOOL_DRAIN_SEC) · 2934(ORCA_MEM_MIN_HOLD_SEC) — 2781 이후는 변경 이력 줄이라 원문 유지 + 위 문구 추가가 맞다 [추정: 이력 줄 성격].

## 8. 남은 실행 단위

| 묶음 | 내용 | 선행 조건 | rollback |
|---|---|---|---|
| N1 | 수정 금지 파일 풀린 뒤 `ENV_PENDING` 17종 전환 (independent_verifier·request-ledger·conftest·golden-test + guide.txt) | 메인 작업(claim·원장 격리 시험) 병합 | 커밋 revert (alias 가 있어 운영 값 영향 없음) |
| N2 (E 의 선행 조건) | `orca.db` 경로 직접 조립 코드 → `state_db.get_db_path()` 경유 (코드 약 75 파일 · 훅 포함) | N1 과 무관 · 파일 묶음별 표적 시험 | 커밋 revert |
| N3 | 명령·스킬·스크립트 rename (§ 2) — plugins 원본 → sync → manifest·settings·setup·CLAUDE.md·미러 한 커밋 · 옛 명령은 이행 기간 동안 새 명령을 가리키는 안내만 | sync-plugins dry-run · validate-plugin-schema | 커밋 revert + sync 재실행 |
| N4 | Python 식별자·DB 컬럼명(`orca_enabled`·`set_orca_enabled` 등 66 토큰) | 컬럼은 SQLite 스키마라 지시 3항(«실제 필요 없으면 변경하지 않는다») 따라 함수 이름만 · 컬럼은 유지 제안 | 커밋 revert |
| N5 | 표시 문구(product_mention 179)·문서 표기 | N3 뒤 (파일 이름과 문서가 어긋나지 않게) | 커밋 revert |
| E (승인) | **선행 조건 = N2 완료** (DB·전역 큐 이름을 글자로 쓰는 곳 0 — 지금 DB 297건/135파일 · 전역 큐 77건/16파일, 시험 제외 · 기준선 `tests/fixtures/orch_legacy_literal_baseline.json` · 남은 채 `PHYSICAL` current 를 바꾸면 `test_physical_switch_blocked_while_literals_remain` 실패). 물리 전환: `orca.db`→`orch.db` · `~/.claude/orca`→`~/.claude/orch` · 표시/설정 파일 · 스케줄러 `Orca_*` 재등록 | 사용자 승인 · 해당 PC writer(워커·훅·스케줄러) 정지 확인 · SQLite 백업 API 로 사본(WAL/SHM 포함 일관성) · 행 수·integrity_check·task ID/claim/ACK 동일성 대조 · N2 완료(경로가 resolver 한 곳) | 원본 보존 → `PHYSICAL[*].current` 되돌림 + 원본 파일명 복귀 |
| F | alias 제거: `LEGACY_ENV_PREFIX` 삭제 · `ENV_PENDING` 0 · 탐지 시험 allowlist 축소 | 모든 설치 PC 에서 `orch_names.py doctor` count 0 · E 완료 | 커밋 revert |

## 9. 실행한 시험

전체 회귀 게이트는 돌리지 않았다 (메인이 실행) — 표적 시험만, pytest 는 한 번에 1개. 모두 tmp_path·임시 폴더만 사용 [확인: 시험 본문].

| # | 명령 (저장소 루트 또는 `.claude/scripts` 에서) | 결과 원문 |
|---|---|---|
| 1 | `python -X utf8 -m pytest` 17 파일 (바꾼 모듈 agent_registry·broker·router·auto-dispatch·mcp-direct 를 참조하는 시험 + 새 시험) | `4 failed, 831 passed, 1 warning in 1047.24s` |
| 2 | 1 의 실패 4건 원인 처리 뒤 재실행: `test_orch_names_20261218.py` · `test_broker.py` · `test_phase17_ops_fixes.py::test_r375_82_stop_snapshot_drain_events_and_no_python` · `test_a3137f0e_env_ledger_20261217.py` · `test_claude_env_r375.py::test_rule_lookup_indexes_only_this_projects_memory` | `51 passed in 156.53s` |
| 3 | 남은 관련 39 파일 (state_db·repair_sandbox 참조 시험 + 이름을 바꾼 시험 파일 전부) | `775 passed, 2 warnings, 33 errors in 651.55s` |

- 1 의 실패 4건 [확인: 오류 원문]
  - `test_broker.py::test_copied_client_without_broker_or_git_blocks_only_risky_work` — **내 변경이 만든 회귀**: broker.py 한 파일만 복사한 클라이언트에서 `import orch_names` 실패 → broker 가 모듈 없이도 뜨게 수정(정본 이름만 읽음) + 역검증 시험 추가.
  - `test_phase17_ops_fixes.py::test_r375_82_…` — **내 변경이 만든 회귀**: 시험 모의 프로젝트가 `state_db.py`·`proc_lock.py` 만 복사 → `ModuleNotFoundError: No module named 'orch_names'`. 실제 전파는 lib 통째 복사라 모의 프로젝트 복사 목록에 `orch_names.py` 추가. (위험 3 과 같은 성격 — lib 부분 복사 금지)
  - `test_a3137f0e_env_ledger_20261217.py` — 상대 경로 `.ai-collab/…` 를 쓰는 시험을 `.claude/scripts` 에서 돌려 `FileNotFoundError` (저장소 루트에서 통과 · 변경과 무관).
  - `test_claude_env_r375.py::test_rule_lookup_…` — 2 에서 그대로 통과. 1 에서 실패한 원인은 특정하지 못함 [미확인] (같은 코드로 재실행 통과 · 이번 변경 파일을 참조하지 않는 시험).
- 3 의 errors 33건 = `test_phase2_e2e.py` 11 · `test_phase3_auto_e2e.py` 9 · `test_phase5_self_healing.py` 13, 전부 `fixture 'r'/'result' not found`. 이 세 파일은 `tests/conftest.py:26` `collect_ignore` 대상(스크립트형)인데 파일 경로를 직접 줘서 수집됐다 — 이번 변경과 무관 [확인: 33건 모두 같은 문구 · 세 파일 diff 0].
- 탐지 시험이 실제로 잡은 것: `scheduler-event-log.ps1:25` `NO_ORCA_EVENTS`(git grep `\b` 로는 안 보이던 표시 문구) → `NO_ORCH_EVENTS`.
- 역검증: `test_detector_catches_injected_violation` (전환 끝난 이름·처음 보는 이름 주입 = 탐지 · 보류 이름·정본 이름 = 통과).
- 측정하지 않은 것 [미확인]: 실제 훅 실행 경로에서의 지연 변화(모듈 import 1개 추가) · bat 3개의 실제 워커 실행(지역 변수 이름만 바꿈 — 글자 일치 시험만) · 설치 대상 PC.

### 9-1. 독립 검증(조건부) 반영 뒤 추가 실행

| # | 명령 | 결과 원문 |
|---|---|---|
| 4 | 검증자 재현 `repro_broker_copy.py` (4파일 사본) | 수정 전(검증자 보고): `state_db`·`repair_sandbox` ModuleNotFoundError → 수정 후 `state_db OK`·`repair_sandbox OK`·`broker OK` (rc 0) |
| 5 | 검증자 재현 `repro_legacy_env.py` (옛 이름만 설정) | 전체 lib: `hook_budget 1.5`·`constrained_pct 55.0`·inbox=옛 값 · 낱개 broker 사본: 수정 전 None → 수정 후 옛 값 경로 |
| 6 | `pytest test_orch_names_20261218.py` | `26 passed in 3.66s` |
| 7 | 고친 모듈 표적 재실행 | `test_orch_names`·`test_broker`·`test_stage1_isolation_check`·`test_r375j_memory_admission`·`test_r375_fifo_ack`·`test_phase17…::test_r375_82…`·`test_agent_counts_by_memory`·`test_ai_registry_fit_r375` → `247 passed in 243.68s` |

- 추가 시험: `$CodeFiles` 를 설치 스크립트에서 읽어 그대로 사본을 만드는 회귀 시험 · orch_names 없는 부분 복사본 import 시험 · 낱개 broker 사본(정본 우선·옛 이름만 있어도 읽음) · 물리 이름 리터럴 기준선(늘면 실패)·전환 가드·역검증 · 탐지 범위에 `.claude/settings.json`·`.claude/workflows`·`.github`·`Dockerfile` 추가.
- 기존 결함 기록 (이번 변경과 무관 · 고치지 않음): Broker 사본에서 `approval-gate.py list` 는 base 에서도 `lib\config.py` 없음(FileNotFoundError)으로 실패한다 — `$CodeFiles` 에 `lib\config.py` 가 없다 [확인: 재현 스크립트 출력 · base 동일은 검증자 보고]. 별도 수정 필요.
- guide.txt 끝에 변경 이력 한 줄 추가 (§ 7 문구 축약 · 옛 이름 글자는 넣지 않음).
