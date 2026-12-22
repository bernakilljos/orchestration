# 4b7ec129 — 개발자 담당 잔여 «전체 인벤토리 계약» 착수·표적 검증 (2026-12-22)

- 지시: reviews/R375.md:5027 («전체 인벤토리 계약 및 대상 예약 작업 결정 잔여로 전체 종결 보류») · :5031 («개발자 담당 잔여 인벤토리 계약 … 적격 작업부터 실제 착수/표적 검증/보고 · 예약 작업 전파는 분리 보류»)
- 원문 요구 = reviews/R375.md:3945 «정본 배포 계약 설계 및 구현» 1번 (state.json:3630 같은 문장 · runnable 8965 는 앞부분만 잘린 사본)
- 기준 HEAD `43623cc31a6a2d815d1523a605ddcb0e54dcc2c3` · 작업 트리 (스테이징 파일은 건드리지 않음) · **커밋·push 하지 않음**
- 앞선 증거: `4b7ec129_propagation_inventory_20261222.md`(HEAD e2442ef0 분류 7,829 · 대상 2곳 installed 1,837/1,837) · `4b7ec129_install_entry_20261222.md` · 커밋 3693c944 시험 3종

## 1. 원문 1번 «단일 정본 계약» 항목별 상태

| # | 요구 항목 | 상태 | 근거 (파일:줄 · 명령) | 시험 |
|---|---|---|---|---|
| 1a | git 추적 release SHA 기록 | 충족 [확인] | merge-to-target.py:2575-2586 provenance `head`·`version`·`kit_manifest_sha256`·`scope` · :3366 `_release_version` · :3407 versions 표 | 기존 계약 시험(3693c944 merge 40파일) |
| 1b | 산출물 hash | 충족(전파 경로) [확인] · 설치 EXE 패키지 hash 잔여 | :3355 `_kit_manifest_hash`(경로→blob sha256) · `files` 파일별 provenance :2586 · Inno 산출물 hash 기록 없음 | — |
| 1c | 경로·자산 종류 | 충족(증거 산출) [확인] | 인벤토리 증거 §2 (HEAD 7,829 · 미분류 0) — 단 kit 코드가 아니라 증거 스크립트 1회 산출 | — |
| 1d | 소유권(global/project/target/user)·설치 스코프·지원 OS/CLI/버전/역할·필수/선택·선행 의존성·마이그레이션/검증/복원 정책 열 | **잔여** [확인] | 해당 선언이 소스에 없음: `grep '"owner\|ownership\|os\|required\|optional\|restore\|migration"' merge-to-target.py` → `scope` 2곳(:2582·:3510 = 전파 대상 범위) 뿐 · plugin-schema.json properties = name·…·dependencies(plugins/mcp/env)·metadata(category·tags·author·created·updated·precedence·token_estimate) — OS/소유권/복원 없음 | — |
| 1e | import/동적 로딩·settings 실제 참조 발견 | 부분 충족 [확인] | test_propagation_reads_covered_20261222.py (`.claude/<이름>` 조립·문자 참조 + setup/docs/.ai-collab 참조 → TREES 또는 이유 있는 예외) · test_hook_reachable_imports_declared_20261222.py (훅 경유 import 선언) · 인벤토리 §4 settings 명령 55 → 파일 46 · 누락 0 | 위 2 파일 (3693c944) |
| 1f | 패키지 의존성·스크립트·스케줄러 발견 | 부분 [확인] | 의존성: hook_reachable_imports_declared · 스케줄러: OTHER_EXEMPT `setup/modules/register-official-features-task.ps1`(사유 기록) — 등록 실제 내용 대조는 하지 않음 | — |
| 1g | 새 파일이 배포/보호/비대상으로 분류 안 되거나 참조 자산이 빠지면 release 판정에서 검출 | 부분 [확인] | 참조 누락 = 위 시험(invariant · 회귀 게이트). **분류 누락**(참조 없는 새 최상위 경로가 암묵적으로 «비대상»)은 검출 장치 없음 — 비대상 목록에 이유가 선언돼 있지 않다 (§2 측정) | — |
| 1h | 수동 파일 목록·고정 경로만으로 전파 금지 | 충족 [확인] | TREES(:50) 폴더 단위 + 커밋 트리 열거(`_Snap.paths` :374-388) | — |
| 1i | 예외/보호 목록 이유 명시 | 충족(전파 경로) [확인] · **설치 진입점 3곳은 이번에 보완** | EXEMPT·OTHER_EXEMPT 이유 문자열 · 설치기 제외 목록은 정본과 어긋나 있었음 → §3 | 새 시험(§3) |
| 1j | 동적 로딩을 시험·실제 inventory 와 대조 | 부분 [확인] | 인벤토리 §6 대상 2곳 installed 대조 · loaded/executed 미확인 | — |
| 1k | 기존 정본·표준 동적 탐색 대체 금지 | 지킴 | 이번 수정은 설치기 제외 목록만 · 정본(merge-to-target SKIP_PARTS·SKIP_SUFFIX + .gitignore)을 시험이 읽어 대조 | — |

## 2. 코드 없이 측정 (HEAD 43623cc3 · `git ls-files` · TREES/SKIP 를 AST 로 읽음) [확인]

- 추적 7,953 = 배포 1,883 · 보호(TREES 안 SKIP) 2 · TREES 밖 6,068
- TREES 밖 최상위 묶음(개수): `docs` 5,001(+따옴표 경로 71) · `.ai-collab` 853 · `setup` 34 · `.claude/tasks` 33 · `.github` 9 · `templates` 6 · `.codex` 3 · `.claude/learning` 2 · `.claude/state` 2 · `context` 2 · `.claude/{.is-kit-root, deploy-config.env.example, design-baseline, orca-workers-config.json, settings.json, statusline.sh}` 각 1 · 루트 파일 40여 개(install·status-push·dashboard·Dockerfile·AGENTS.md·GEMINI.md·requirements.txt·pyproject.toml 등)
- 이 중 «비대상 이유» 가 kit 어디에 선언된 것: `.claude/settings.json`·`orca-workers-config.json`·`design-baseline`·`deploy-config.env.example`(EXEMPT) · 특수 경로 5(CLAUDE.md·guide.txt·settings·.mcp.json·user_style_profile) · OTHER_EXEMPT 8. 나머지(예: `.claude/.is-kit-root`·`.claude/statusline.sh`·`.github`·`templates`·루트 설치기)는 «참조가 없어서» 비대상일 뿐 분류 선언이 없다 → 1g 잔여.

## 3. 설치 진입점 3곳 제외 목록이 정본보다 좁음 — 재현·수정 [확인]

정본 = merge-to-target.py:65 `SKIP_PARTS` · :67 `SKIP_SUFFIX` + `.gitignore` 의 `.claude/<파일>` 항목(:2 deploy-config.env · :49-51 orca-heartbeat/enabled/stopped · :80 settings.local.json · :86 scheduled_tasks.lock).

**재현 1 (작업 트리 실측 · setup.iss:106 Excludes 규칙을 Inno 문서 의미로 모의)**: `.claude` 47,753 파일 중 패키지에 들어가는데 정본이 막는 것 — `__pycache__` 1,124 · `tasks` 36(추적 33 · 미추적 handoff-log.md·handoff-r375-20261215.md·claude-wip-…patch) · nested `state` 6(`.claude/.claude/state`·`scripts/tests/.claude/state`) · `.pytest_cache` 5 · `learning` 2 · `.log` 1(`scripts/hs_err_pid9288.log`). 미추적·gitignore 파일 중 패키지행: `settings.local.json` · `deploy-config.env` · `orca-enabled` · `orca-stopped` · `orca-heartbeat` · `scheduled_tasks.lock` (내용은 읽지 않음 — 비밀 포함 여부 [미확인]).
- 모의 의미 근거: https://jrsoftware.org/ishelp/topic_filessection.htm (2026-12-22 본문 확인 · 7.x 판) — «앞에 `\` 있으면 경로 시작과 대조, 없으면 경로 끝과 대조» · `*` 가 `\` 를 넘는지는 문서에 없음 [미확인].

**재현 2 (실제 robocopy · 임시 트리 `scratchpad/rc_probe_1797951481` · 창 없음)**: HEAD 판 install.bat:165·01-core.bat:28 플래그 그대로 → 대상에 `deploy-config.env`·`settings.local.json`·`orca-enabled`·`tasks/handoff.md`·`learning/fp.json`·`hooks/__pycache__/*.pyc`·`scripts/.pytest_cache/v`·`scripts/x.log` 복사 (rc 1). 수정판 → `hooks/a.sh`·`rules/r.md`·`scripts/lib/m.py`·`settings.json` 만 (rc 1 = 복사 성공 · `if errorlevel 8` 판정 그대로).

**수정 (작업 트리 · 커밋 안 함)**
- `install.bat:165` · `setup/modules/01-core.bat:28` robocopy: `/XD` 에 `tasks learning __pycache__ .pytest_cache .mypy_cache .ruff_cache` · `/XF` 에 `*.pyc *.bak *.orig *.log settings.local.json deploy-config.env orca-enabled orca-stopped orca-heartbeat scheduled_tasks.lock` 추가 (다음 줄 `if errorlevel 8` 그대로)
- `setup/setup.iss:106` Excludes 에 `\tasks\*,\learning\*,__pycache__\*,.pytest_cache\*,.mypy_cache\*,.ruff_cache\*,*.pyc,*.bak,*.orig,*.log,\settings.local.json,\deploy-config.env,\orca-enabled,\orca-stopped,\orca-heartbeat,\scheduled_tasks.lock` 추가
- 새 시험 `.claude/scripts/tests/test_4b7ec129_installer_package_excludes_20261222.py` 5건 — 세 진입점 제외 목록 ⊇ 정본(AST·.gitignore 를 실행 때마다 읽음 → 정본에 새 항목이 생기면 자동 검출) · 역검증 1건(가짜 새 정본 항목 주입 → 검출)

**시험**
- 새 시험: 수정 전 `3 failed, 2 passed` (install.bat·01-core·iss 3곳 누락 목록 출력) → 수정 후 `5 passed`
- 기존 계약(설치기 줄을 읽는 시험 6파일 · `test_aa60968e` 1건 deselect = DB 초기화 시험 · 이번 줄과 무관): 수정 전 `120 passed, 1 deselected (240.9s)` → 수정 후 같은 6파일 + 새 시험 `125 passed, 1 deselected (153.7s)` (= 기존 120 그대로 통과 + 새 5)
- 명령: `cd .claude/scripts && python -X utf8 -m pytest -q -p no:cacheprovider tests/test_01f4a79d_install_sh_copy_20261219.py tests/test_1a4f9ad8_residual_20261222.py tests/test_1a4f9ad8_plugins_copy_verify_20261219.py tests/test_orch_names_20261218.py tests/test_propagation_reads_covered_20261222.py tests/test_setup_module_rc_20261218.py [tests/test_4b7ec129_installer_package_excludes_20261222.py] -k "not test_aa60968e"`
- 수정 전 판 백업: `scratchpad/4b7ec129_bak/*.HEAD` (git HEAD blob) · `*.wt` (수정 직전 작업 트리 = HEAD 와 같음)

## 4. 잔여·차단·재개 조건

| 잔여 | 상태 | 차단 사유 / 재개 조건 |
|---|---|---|
| 1d 자산별 소유권·스코프·OS/CLI/버전·필수/선택·선행 의존·마이그레이션/검증/복원 정책 열 | 잔여 | 정책 값은 소스에 선언이 없어 읽기 전용으로 채우면 추측이 된다. 재개: 기존 정본(merge-to-target TREES 또는 plugin-schema metadata) 중 어느 쪽에 열을 둘지 결정 후 폴더 단위 기본값 + 예외로 추가 (새 저장소 신설 X) |
| 1g 분류 누락 검출(참조 없는 새 최상위 경로) | 잔여 | 비대상 이유 선언 목록이 없음. 재개: EXEMPT/OTHER_EXEMPT 와 같은 방식으로 «비대상 + 이유» 를 시험 정본에 두고 `git ls-files` 최상위 묶음이 전부 분류됐는지 invariant 로 대조 — 이번엔 범위(코드 보완 최소)상 측정 목록만 남김 |
| 설치 EXE 실제 패키지 내용·hash | 미확인 | ISCC 컴파일·패키지 전개를 하지 않음 (회귀 게이트 진행 중 · 무거운 작업 금지). 재개: 게이트 뒤 임시 출력 폴더로 컴파일 → 패키지 파일 목록과 §3 기대 대조 · Inno `*` 의 `\` 넘김 의미도 이때 실측 |
| nested `.claude/.claude/state`·`scripts/tests/.claude/state` 의 iss 포함 | 잔여 [추정 위험 낮음] | `.gitignore:167` `.claude/*/.claude/` 는 와일드카드라 새 시험 파서 밖. robocopy `/XD state` 는 이름 일치라 막음 [확인: 재현 2 의 `state/orca.db` 미복사] · iss `\state\*` 는 루트만 |
| 예약 작업(schtasks) 대상 전파 — `setup/modules/register-official-features-task.ps1` | **분리 보류 (사용자 결정)** | 대상 PC 예약 작업 등록 = 시스템 변경(승인 범주). 현재 OTHER_EXEMPT 사유 기록(test_propagation_reads_covered) · 대상 훅 `auto-register-scheduled-tasks.sh:23` 은 ps1 없음 WARN 만. 재개 조건: 사용자가 대상별 예약 작업 전파 여부를 명시 → 전파 시 TREES 추가 + NO-SCHTASKS 킬스위치·중복 등록 검사 시험, 거부 시 예외 사유 «사용자 결정: 전파 안 함» 으로 확정 |
| health-check 전파 점검이 로그 mtime 만 봄 (health-check.py:192-202) | 발견 (수정 안 함) | 3개 중 `sync-to-team.log`·`install-to-target.log` 없음 [확인: ls .claude/logs] · provenance(`merge-to-target-runs.jsonl`) 대조로 바꾸는 것은 범위 밖 제안 |
| loaded/executed/verified (대상 세션) | 미확인 | 이번 범위 아님 — e6c322c8 쪽 대상 PC 실측과 같은 차단 |
