# 9bb9e8c3 — ORCA/ORCL/ORCR 자사 명칭 활성 코드 인벤토리 (2026-12-22 · 읽기 전용 · 코드 변경 없음)

- 원본 JSON: `9bb9e8c3_naming_inventory_20261222.json` (65,633B · 14:53 생성 — 중단된 앞 실행의 산출물을 그대로 재사용 · 다시 만들지 않음)
- 생성기 [확인]: `orch_naming_inventory_20261218.py` (199줄 · 12-18 게시본) — `python orch_naming_inventory_20261218.py <repo> 73e8981a <out.json>` · `git grep -I -n -i -E 'orca|orcl|orcr'` (작업 트리 + 새 파일 / base 73e8981a) · 토큰 단위 집계 · 분류 규칙은 스크립트 31-75줄
- 기준: base `73e8981a` (12-20 재집계와 같은 기준) → 작업 트리(14:53 · 미커밋 32개 포함) · 현재 HEAD `e2442ef0` · 로컬 `origin/main` = `88e5e94c` (`git status -sb`: behind 1 — 원격 최신은 이번에 조회하지 않음 [미확인])
- 한계: JSON 은 14:53 작업 트리 시점 — 그 뒤 바뀐 파일은 반영 안 됨. 분류는 경로·정규식 규칙이라 «실제로 실행되는지» 는 판정하지 않는다.

## 1. 총계 [확인 · JSON `totals`·`by_location`]

| 항목 | base 73e8981a | 지금 |
|---|---|---|
| orca/orcl/orcr 토큰 | 3,515 | 3,864 |
| 파일 | 526 | 535 |
| 활성 자사 명칭(감사·과거 기록 제외) | 1,606 (alias 정의 제외) | 1,490 (alias 정의 31 포함) |

지금 3,864 = 자사 명칭 3,845 + 오탐(다른 낱말) 19. 자사 명칭 3,845 = 활성 1,490 + 감사·백업 제외 2,355.

| 위치 | base 자사 | 지금 자사 | 변경(감소) | 미변경 | 이행용 alias | 감사·백업 제외 | 잠금 파일 안 |
|---|---|---|---|---|---|---|---|
| scripts | 495 | 439 | 56 | 439 | 0 | 0 | 65 |
| tests | 421 | 323 | 98 | 323 | 0 | 0 | 0 |
| docs_guides | 318 | 328 | 0 (+10) | 328 | 0 | 0 | 118 (guide.txt) |
| plugin_source | 128 | 128 | 0 | 128 | 0 | 0 | 0 |
| sync_result(.claude/commands·skills·agents) | 108 | 108 | 0 | 108 | 0 | 0 | 0 |
| setup_install | 62 | 62 | 0 | 62 | 0 | 0 | 0 |
| hooks | 45 | 45 | 0 | 45 | 0 | 0 | 0 |
| manifest_settings | 22 | 22 | 0 | 22 | 0 | 0 | 0 |
| other_config | 7 | 4 | 3 | 4 | 0 | 0 | 0 |
| alias_definition(orch_names.py·그 시험) | 31 | 31 | 0 | 0 | 31 | 0 | 0 |
| **활성 합** | — | **1,490** | **157** | **1,459** | **31** | — | 183 |
| audit_history(.ai-collab) | 1,668 | 2,163 | — | — | — | 2,163 | — |
| past_record(tasks·state·날짜 문서) | 191 | 192 | — | — | — | 192 | — |

- 원문 기준 4 의 건수: 총 발견 3,864 · 변경 157 · 미변경 1,459 · 이행용 alias 31 · **최종 제거 0** (활성 1,490 전부 남아 있음 = 최종 제거 대상) · 감사·백업 제외 2,355 · 외부 차단 건수는 JSON 에 없음 [미확인]
- 잠금 파일(다른 작업과 겹쳐 손대지 않는 9개) 안 활성 183: `guide.txt` 118 · `independent_verifier.py` 18 · `codex-auto.bat`·`gemini-auto.bat`·`haiku-auto.bat` 각 14 · `request-ledger.py` 3 · `task_state.py` 2

## 2. 종류별 (활성 1,490 · 합 일치) [확인 · JSON `active_by_kind`·`files_by_kind`]

| 종류 | 건 | 파일 | 원문 → 목표 (정본 `lib/orch_names.py:29-36` PHYSICAL · 없으면 [추정]) |
|---|---|---|---|
| state_db (`orca.db`) | 641 | 229 | `orca.db` → `orch.db` (PHYSICAL state_db) |
| flag_or_config_file | 210 | 58 | `orca-enabled`→`orch-enabled` · `orca-stopped`→`orch-stopped` · `orca-workers-config.json`→`orch-workers-config.json` · `orca-heartbeat`(PHYSICAL 에 없음 [추정 `orch-heartbeat`]) |
| product_mention(글 속 Orca) | 200 | 80 | 표기 ORCH |
| script_name | 108 | 43 | `orca-10min-loop.bat/.py`·`orca-dispatch.bat`·`orca-status.sh`·`switch-orca-tasks-to-s4u.ps1`·`19-orca-10min-loop.bat` → `orch-*` [추정 · 맵에 없음] |
| command_skill | 87 | 32 | `/orcauto-start`·`/orcauto-stop`·`exec_orca-auto` → [추정 · 맵에 없음] |
| python_identifier (`orca_`·`_orca`) | 76 | 25 | → `orch_` [추정] |
| global_queue (`~/.claude/orca`) | 76 | 21 | → `~/.claude/orch` (PHYSICAL global_queue) |
| scheduler_or_os_name | 54 | 23 | `Orca_10MinLoop`·`Orca_NightlyOptimize`·`Orca_WeeklyAudit`·`Orca_DailyArtifactRefresh`·`ClaudeOrcaExternalWatchdog` → [추정 · 맵에 없음] |
| env_or_const (`ORCA_*`) | 35 | 7 | `ORCA_X` → `ORCH_X` (`env_name` · ENV_MIGRATED 38개 · ENV_PENDING `()` :57) |
| orcl_orcr | 3 | 1 | `test_orch_names_20261218.py` 6·346·354 (오기 검출 시험 본문 — 활성 오기 0) |

물리 이름(Stage E 승인 대기 = state_db + global_queue + scheduler + flag) 981 / 1,490.

## 3. 환경변수 [확인]

- `ORCA_` 를 글자로 가진 활성 토큰 35건 · 파일 7개 · 이름 18종. 코드 쪽은 **접두사 대체 읽기 4곳뿐**: `lib/broker.py:49` · `lib/repair_sandbox.py:40` · `lib/state_db.py:27` · `request-ledger.py:57` (orch_names import 실패 시 대체 경로) + 정본 `orch_names.py:4·5·26·56` + 시험 1파일 2건. 개별 `ORCA_X` 이름 16종 24건 + 접두사 1건 = 25건은 전부 `guide.txt` (524·764·781·805·839·1603·1604·2783·2784·2830·2831·2850·2936·2981·3104·3134·3184·3203·3252) — 잠금 파일이라 미변경.
- 실제 환경: 현재 프로세스 `env | grep -i '^ORC[AHLR]_'` 0개 · 사용자/시스템 환경변수(`[Environment]::GetEnvironmentVariables`) `ORC[AHLR]_*` 0개 · `.claude/settings.json` 안 `orca` 0건 (`grep -c`)
- `python -X utf8 .claude/scripts/lib/orch_names.py` → product orch · display ORCH · env_prefix ORCH_ · legacy_env_prefix ORCA_

## 4. 경로·파일 이름 [확인]

- 이름에 orca 가 든 추적 파일 13개 (base 13 → 지금 13 + 증거 파일 1): `.claude/commands/orcauto-start.md`·`orcauto-stop.md` · `.claude/orca-workers-config.json` · `.claude/scripts/orca-10min-loop.bat`·`.py`·`orca-dispatch.bat`·`orca-status.sh`·`switch-orca-tasks-to-s4u.ps1` · `.claude/skills/exec_orca-auto.md` · `plugins/exec_orch/commands/orcauto-start.md`·`orcauto-stop.md` · `plugins/exec_orch/skills/exec_orca-auto.md` · `setup/modules/19-orca-10min-loop.bat`
- 이 PC 의 실물(읽기 조회): `.claude/orca-enabled`·`orca-heartbeat`(15:06 갱신 = 사용 중)·`orca-stopped`·`orca-workers-config.json` · `.claude/state/orca.db` 38,420,480B · `.claude/orch-*` 없음 · `~/.claude*/orca`·`orch` 폴더 없음 · `~/.claude/orca-10min-loop-wrapper.log` 있음
- 스케줄러(`Get-ScheduledTask` 이름·경로에 orca/orch): `\ClaudeOrcaExternalWatchdog`(Running) · `\Orca_10MinLoop`(Ready → `.claude\scripts\orca-10min-loop.bat`) · `\Orca_DailyArtifactRefresh`(Disabled) · `\Orca_NightlyOptimize`(Ready) · `\Orca_WeeklyAudit`(Ready) · `\Orca\ElevatedRunner`(Ready → `C:\ProgramData\orca-elevated\elevated-runner.ps1`) = 구형 이름 6개 · `\OrchestrationV1-OfficialFeaturesCheck` 1개
- 전파 대상 2곳(`C:\IFRS_PJT`·`C:\ICMAI_PJT`)에도 `.claude/state/orca.db` 있음 (4b7ec129 인벤토리 §6)

## 5. 직접/간접 호출 [부분]

- 동적·간접 지점(변수·`%VAR%`·`${}`·문자열 조립 근처 · 시험 제외) 258건 — JSON `dynamic_or_indirect_sites` 에 `파일:줄:토큰` 전부. 예: `hooks/hooks.json:35` `.claude/orca-heartbeat` · `hooks/hook-09-ocr-verify.sh:186` `$PROJECT_ROOT/.claude/state/orca.db` · `scripts/broker-setup.ps1:5` `%ProgramData%\orca-broker`
- 이것은 **위치 목록**이다. 각 지점이 실제로 실행되는지·resolver(`orch_names`) 를 거치는지의 호출 검증은 하지 않았다 [미확인] (기존 부분 증거: `0e8bed1d_orch_status_20261222.md` — 셸 `${ORCA_` 직접 읽기 0건 · Python 직접 읽기 4곳)

## 6. 원문 기준별 판정

| # | 요구(요약) | 상태 | 근거·사유 |
|---|---|---|---|
| 1 | 활성 코드·호출부·명령·스킬·배치/Python/Bash/PS·변수·환경변수·설정 키/파일·manifest·템플릿·Hook·스케줄러·UI·안내·설치본·DB·큐/락/로그/상태 경로를 ORCH 로 전환 | 미충족 | 활성 1,490건 남음(§1). 전환된 것 = 환경변수 읽기(ENV_PENDING 0)와 scripts·tests 154건 감소뿐 |
| 2 | 이행 안전 계약(단일 resolver·alias 한 곳·DB 백업/WAL) | 판정 안 함 | 인벤토리 범위 밖 · 관찰: alias 정의는 `orch_names.py` 한 곳(31건) |
| 3a | 모든 실제 사용 환경에서 ORCH 경로 정상 | 미충족 | 물리 이름이 아직 전부 orca(§4) — ORCH 경로 자체가 없음 |
| 3b | 구형 명칭 활성 실행 경로·호출·환경변수/설정·스케줄러·플러그인·alias/fallback **0건** | 미충족 | 활성 1,490 · 스케줄러 구형 이름 6 · 대체 읽기 4곳 · alias 31 |
| 3c | 현행 소스/구성 이름 ORCH 100% | 미충족 | orca 이름 추적 파일 13개 · PHYSICAL 6종 전부 current=orca |
| 3d | 단일 논리 DB/큐 · 중복/누락 task 0 | 판정 안 함 | DB 내용을 열지 않음 · 관찰: `orch.db` 없음 = 이중 DB 는 아님 [확인: `.claude/orch-*`·state 조회] |
| 3e | 설치 버전별 전환·롤백 시험·원격 검증 | 미충족 | 미실행 |
| 4 | 단계 보고: 원문/목표 mapping · 총 발견/변경/미변경/alias/최종 제거/외부 차단/감사 제외 건수와 근거 · 직접/간접 호출 검증 · 최신 remote SHA | **부분** | 충족: 건수 7종 중 6종(§1) · 종류별 mapping(§2 · 일부 목표 이름은 정본 맵에 없어 [추정]) · 파일:줄 근거(JSON). 미충족: 외부 차단 건수 · 호출 **검증**(§5 는 위치만) · 최신 remote SHA(조회 안 함) |

판정: 인벤토리(기준 4 의 집계·mapping 부분)만 충족 — key 전체는 3b·3c 가 0건/100% 를 요구하므로 종결 불가. 12-20 대비 활성 1,672 → 1,490 (−182) · 물리 이름 961 → 981 (+20) · 동적 지점 268 → 258.
