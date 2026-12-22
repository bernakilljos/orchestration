# 4b7ec129 기준 1 — 전파 자산 인벤토리 vs merge-to-target / sync-plugins / health-check (2026-12-22 · 읽기 전용)

- 기준 HEAD(release SHA) `e2442ef098aff0a2b4d8adc189641fdf9bfe6a19` · 실행 15:05 · 소요 2분 51.7초(wall)
- 명령 [확인]: `python -X utf8 .ai-collab/evidence/R375/4b7ec129_propagation_inventory_20261222.py C:/pjt/orchestration_v1 > 4b7ec129_propagation_inventory_20261222.json`
- **전파·sync·health-check 를 실행하지 않았다.** 규칙은 두 스크립트의 최상위 상수를 AST 로 읽었고(import·실행 없음), kit 쪽은 HEAD blob(`git ls-tree`·`git cat-file --batch`), 대상 쪽은 파일 읽기만.
- 원본: `4b7ec129_propagation_inventory_20261222.json` (26,523B) · 스크립트 `4b7ec129_propagation_inventory_20261222.py`

## 1. 현재 전파 계약 (소스 근거) [확인]

| 규칙 | 값 | 위치 |
|---|---|---|
| 전파 트리 `TREES` (12개) | `.claude/rules`·`rules-ref`·`hooks`·`scripts`·`commands`·`skills`·`agents`·`plugins`·`.claude-plugin`·`.claude/config`·`setup/templates/vscode-settings.template.json`·`vscode-user-autodev.template.json` | merge-to-target.py:50 |
| 제외 폴더 `SKIP_PARTS` | `__pycache__`·`backups`·`state`·`logs`·`tasks`·`context-cache`·`learning`·`.pytest_cache`·`.mypy_cache`·`.ruff_cache` | :61 |
| 제외 확장자 `SKIP_SUFFIX` | `.pyc`·`.bak`·`.orig`·`.log` | :63 |
| 열거 기준 | 커밋 트리 목록(`_Snap.paths`) — 미커밋·미추적은 `kit-uncommitted` 보류 | :374-388 · :2593-2594 |
| 특수 경로 5 | `CLAUDE.md`·`guide.txt`(교체·대상 수정본 보존 :2694) · `.claude/settings.json`(병합 :657) · `.mcp.json`(없는 서버만 :2764) · `setup/templates/user_style_profile.md`(메모리·state 로 :2789) | 괄호 안 |
| 옮기는 env | `MCP_TIMEOUT` 1개 | :654 |
| 표시 버전·manifest 해시 | `_kit_manifest_hash`(스냅샷 경로→blob 의 sha256) · `_release_version` | :3346 · :3357 |
| plugins→.claude 생성 | `SUBDIRS=(commands, skills, agents)` · `RENAME_MAP` 23건 | sync-plugins.py:34 · :37 |
| health-check 의 전파 점검 | `check_propagation` = 로그 3개 중 7일 안에 고쳐진 것 ≥1 이면 통과 · `check_orphan` = `sync-plugins.py --check` · `check_drift` = `drift-detect.py scan` | health-check.py:192-202 · :146 · :76 |

## 2. HEAD 트리 7,829개 파일 분류 (합 7,829 · 미분류 0) [확인]

| 분류 | 파일 | bytes | 뜻 |
|---|---|---|---|
| 배포(TREES 안) | 1,837 | 13,170,463 | 대상 같은 상대경로로 감 |
| 특수 병합·복사 | 5 | 767,984 | §1 특수 경로 |
| 보호 제외(TREES 안인데 SKIP) | 2 | 2,513 | `.claude/scripts/logs/common.log`·`structured.log` |
| 계약 밖 | 5,985 | 269,549,315 | 전파 스크립트가 다루지 않음 |

- 배포 1,837 내역(트리): `.claude/scripts` 660 · `plugins` 576 · `.claude/commands` 189 · `.claude/hooks` 180 · `.claude/skills` 122 · `.claude/rules` 55 · `rules-ref` 22 · `agents` 19 · `config` 8 · `.claude-plugin` 4 · 템플릿 2
- 배포 1,837 내역(종류): 시험 322 · 스크립트 275 · 생성 command 189 · 훅 180 · plugin command 174 · 생성 skill 122 · plugin 기타 121 · plugin skill 101 · 규칙 77 · lib 63 · plugin 훅 62 · manifest 42 · plugin agent 41 · plugin 스크립트 25 · 생성 agent 19 · codex 14 · 설정 8 · 템플릿 2
- 계약 밖 5,985 내역: 문서 5,072(그중 `docs/screens` 4,979) · 검토 원장·증거 `.ai-collab` 765 · 런타임 기록(추적됨) 37 · 설치 모듈 24 · 설치기 9 · 워크플로 정의 9 · 템플릿 2 · 그 밖 67
- HEAD 에 없는 것: 스테이징 새 파일 4개(전부 `.claude/scripts/tests/` — 커밋 뒤 전파) · 미추적 81개 중 TREES 안 3개(`.claude/scripts/hs_err_pid9288.log`·`tests/.claude/state/*.txt` 2 — SKIP 규칙으로 안 감)

## 3. 분류되지 않은 틈 — 배포되는 코드가 가리키는데 배포되지 않는 kit 경로 [확인 · 하한]

방법: 배포 텍스트 1,837개(HEAD blob)에서 경로 모양 토큰을 뽑아 «배포 안 되는 HEAD 경로 5,987개» 와 **글자 그대로 일치**하는 것만 셈. 조립 경로(`ROOT / ".claude" / "workflows"`)·basename 참조·import 는 못 잡으므로 실제보다 적게 나온다.
결과: 참조된 미배포 경로 69개 · 그중 실행 코드(훅·스크립트·lib)가 가리키는 것 28개 (문서 11 · 그 밖 6 · 설치기 4 · 설치 모듈 3 · 런타임 기록 2 · 템플릿 1 · 워크플로 1).

대상에서 기능이 달라질 수 있는 것 (손으로 줄 확인):

| 미배포 경로 | 가리키는 배포 코드 | 영향 |
|---|---|---|
| `.claude/workflows/*.yaml` 8개 + README | `workflow-run.py:39` `WORKFLOWS = ROOT / ".claude" / "workflows"` (조립 경로 — 자동 집계엔 `06-verify.yaml` 1건만 잡힘) · `run-language-tests.sh` | `workflow-run.py` 는 대상에 가는데 정의 파일은 안 감 → 대상에서 워크플로 0개 [확인: `ls C:/IFRS_PJT/.claude/workflows`·`C:/ICMAI_PJT/.claude/workflows` 둘 다 없음] |
| `.claude/orca-workers-config.json` | `repair_sandbox.py:44`·`:423` · `claude-auto.bat`·`codex-auto.bat` 등 6개 | 워커 상한 설정이 대상에 없음 → 두 대상 모두 파일 없음 [확인: ls] · 코드 기본값으로 동작 [추정: 기본값 경로 미실행] |
| `.claude/design-baseline/statusline.json` | `merge-to-target.py:2933`·`:3077` · `pre-commit-full-check.sh` | 상태줄 기준선 — kit 쪽 렌더 판정용(`_kit_statusline_verdict`)이라 대상엔 없어도 되는 설계일 수 있음 [미확인] |
| `.claude/statusline.sh` | (settings 훅·상태줄 명령 55개 중 참조 0) | 현행 설정은 `scripts/statusline-wrapper.sh` 경유 — 구형 잔존 파일 [확인: 참조 0] |
| `requirements.txt` · `pyproject.toml` | `auto-install-deps.sh:61-65` (주석: «대상에는 kit requirements.txt 가 전파되지 않는다») | 의도된 미전파 — 대상에서 ORCH 의존성 설치 근거 파일이 없음 [확인: 주석 원문] |
| `setup/setup.bat`·`setup/modules/*`·`install.bat`·`install.sh`·`setup/setup.iss` | 훅 7개 등 | 설치 진입점 — 전파 계약이 아니라 별도 설치 경로. 두 경로의 파일 집합 대조는 이번에 하지 않음 [미확인] |
| `.claude/orphan-allow.txt` | `sync-plugins.py:97` | 대상에서 `--check` 시 허용 목록 없음 |

## 4. settings.json 훅·상태줄 [확인]

- `HEAD:.claude/settings.json` 명령 55개(SessionStart 27 · SessionEnd 10 · PostToolUseFailure 3 · 그 밖) → 가리키는 파일 46개(중복 제거) · **HEAD 에 없는 파일 0 · 배포 집합 밖 파일 0**
- `.claude/hooks/` 최상위 `.sh`/`.py` 95개 중 settings 가 직접 부르는 것 24개 (나머지 71개는 dispatch 경유·git 훅·미등록 — 구분은 하지 않음 [미확인])
- 최상위 키 10개(`autoMode`·`env`·`fallbackModel`·`hooks`·`keybindingFlavor`·`language`·`outputStyle`·`permissions`·`session`·`statusLine`) · env 키 6개 중 전파되는 것 1개(`MCP_TIMEOUT`) · `permissions.allow` 39 · `.mcp.json` 서버 0개

## 5. plugins 원본 ↔ .claude 생성물 (HEAD blob 비교) [확인 · 이름 대응은 근사]

- plugin 폴더 38 · `plugin.json` 38 · 원본 md: commands 174 · skills 101 · agents 41 (README 제외) / 생성물 md: commands 189 · skills 117 · agents 19
- 같은 blob 310쌍 · 다른 쌍 5 (`agent-04-architect.md` 는 4개 plugin 에 같은 이름 → 마지막 순서 것만 생성물과 같음 = 4건 · `_template/skills/skill-example.md` 1건) · 원본만 있고 생성물 없음 0
- 생성물만 있고 원본 없음 31 (commands 15 · 번호형 skill 16 — 번호형은 sync-plugins 가 orphan 경고에서 제외 `LEGACY_SKILL_PATTERNS` :63). 정본 판정은 `sync-plugins.py --check` 출력 — 이번엔 실행하지 않음 [미확인]

## 6. 등록 대상 2곳의 실제 설치 상태 (파일 읽기만) [확인]

| 대상 | 기대(배포) | 설치·같음 | 다름 | 없음 | provenance |
|---|---|---|---|---|---|
| `C:\IFRS_PJT` | 1,837 | 1,837 | 0 | 0 | 2026-12-22T14:06:11 · 버전 2026.12.22.012 · head = kit HEAD · rc 0 · complete · mismatch 0 · recovery_pending 0 · 보류 kit-uncommitted 20 |
| `C:\ICMAI_PJT` | 1,837 | 1,837 | 0 | 0 | 2026-12-22T14:06:41 · 같은 버전·같은 manifest sha256 `659478602da9…` · 보류 20 |

- 비교 = 줄끝 통일 뒤 md5 (merge-to-target `norm` :262 과 같은 규칙) · 고정 파일(`kit-merge-pin.txt`) 두 대상 모두 없음
- 특수 경로: 두 대상 모두 `CLAUDE.md`·`guide.txt`·`settings.json`·`user_style_profile.md`·`.claude/state/orca.db` 있음 · `.mcp.json` 은 IFRS 있음 / ICMAI 없음 (kit 서버 0개라 추가할 것이 없는 경우와 맞음)
- 이것은 **installed(파일 있음·같음)** 까지다. loaded(대상 세션이 실제로 읽음)·executed·verified 는 확인하지 않았다 [미확인]. 등록부(`.claude/state/merge-targets.txt`)에 없는 프로젝트·다른 PC 는 세지 않았다.

## 7. 기준별 판정 (원문 «정본 배포 계약 설계 및 구현» 1~6)

| # | 요구(요약) | 상태 | 사유 |
|---|---|---|---|
| 1 | 전파 자산 인벤토리를 기존 manifest/merge-to-target/sync-plugins/health-check 와 연계 | **부분** | 충족: release SHA · 파일별 blob(JSON 은 집계만 · 스크립트가 HEAD blob 으로 산출) · 경로 · 자산 종류 · 배포/보호/계약 밖 분류(미분류 0) · 참조 누락 검출(§3) · 대상 2곳 expected/installed. 미충족: 소유권(global/project/target/user) · 지원 OS/CLI/버전/역할 · 필수/선택 · 선행 의존성 · 마이그레이션/검증/복원 정책 열 — 소스에 그런 선언이 없어 읽기 전용으로 채울 수 없음 · import/동적 로딩 closure 미산출(글자 일치 하한만) · «새 파일이 분류 안 되면 release 판정에서 검출» 하는 장치는 kit 에 없음(이번 스크립트는 증거용 1회 실행물) |
| 2 | 전체 적용 대상(설치 EXE·install.bat/sh·setup/modules·스케줄러·DB·MODS/MCP 등) 매핑 | 미충족 | 이번엔 merge-to-target 경로만. 설치기 경로 파일 집합·스케줄러·DB 스키마는 대조하지 않음. MODS: `~/.claude*/mods`·`.claude/mods`·`mods/` 폴더 없음 [확인] — 실제 MODS 위치는 식별 못 함 [미확인] |
| 3 | 절차(clean staging→dry-run→백업→원자 activate→실행 검증→ACK) | 판정 안 함 | 전파 실행 금지 범위. 기존 구현 흔적만 확인: 스냅샷 고정·백업·provenance·txn journal(:1650-1837) |
| 4 | DB(schema+seed 만·백업·integrity) | 판정 안 함 | 범위 밖 · 관찰: 두 대상에 `.claude/state/orca.db` 존재, SKIP_PARTS 의 `state` 로 kit DB 는 전파되지 않음 [확인] |
| 5 | 의존성·실행(interpreter·pip check·statusline 실렌더·스케줄러) | 미충족 | 실행 검증 항목 — 미실행 |
| 6 | 종결 보고(expected/packaged/installed/loaded/executed/verified) | 부분 | expected 1,837 · installed 1,837/1,837 ×2 · drift 0 · missing 0. packaged(설치 EXE 내용)·loaded·executed·verified = UNKNOWN |

## 8. 발견 (수정하지 않음 · 제안만)
1. `health-check.py:192-202` 의 «전파» 점검은 로그 파일 수정 시각만 본다 — 3개 중 2개(`sync-to-team.log`·`install-to-target.log`)는 현재 없음(`ls` 확인) · 전파 실패·누락을 잡지 못하는 구조.
2. `.claude/workflows/` 9개가 TREES 밖 — `workflow-run.py` 만 대상에 간다(§3 첫 줄). 오늘 미커밋 변경에 `.claude/workflows/*.yaml` 8개가 들어 있어 같이 볼 만하다.
3. 추적 중인 로그 2개(`.claude/scripts/logs/common.log`·`structured.log`)는 SKIP 으로 안 가는 것이 맞지만 추적 자체가 의도인지 [미확인].
