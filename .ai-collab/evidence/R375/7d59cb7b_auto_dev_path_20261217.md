# 7d59cb7b — AUTO_DEV 정책 소비 경로 대조 · 실행 경로 자원 상한 연결 (2026-12-17)

기준: 판정 `.ai-collab/reviews/R375.md` 2325줄 잔여 두 건 («AUTO_DEV정책정본버전» 의 capability·프로젝트 override 소비 경로 대조 · «동적선택병렬도» 의 실제 실행 경로 연결과 자원 조건별 선택 검증).
범위 밖: «확장OFF최소확장PowerShell비교» (유휴 실측 필요). 앞선 읽기 전용 대조 = `7d59_autodev_policy_consumer_map_20261215.md` (그때 «미연결 [확인]» 이던 것을 이번에 연결).
작업 기준 HEAD 18f3d07f · 변경은 작업 트리에만 (커밋·인덱스 변경 없음).

## 1. 정책 항목별 «정본 → 읽는 코드 → override → 시험»

| # | 정책 항목 | 정본 | 읽는 코드 (파일:줄) | override 방법 | 시험 | 상태 |
|---|---|---|---|---|---|---|
| 1 | 프로젝트 VS Code 설정 | `setup/templates/vscode-settings.template.json` | `plugins/exec_orch/hooks/deploy-vscode-settings.sh:127` (등록 `.claude/settings.json:115` · `setup/templates/settings.template.json:110`) → VS Code 가 `.vscode/settings.json` 읽음 | 그 PC 에서 값을 바꾸면 «보류» 로 남기고 덮지 않음 (`:102-106`) · 소유 기록 `.claude/state/vscode-template-applied.json` | `test_deploy_vscode_settings_autodev.py` 2건 | [확인] 연결됨 |
| 2 | 사용자 AUTO_DEV 경량 프로필 | `setup/templates/vscode-user-autodev.template.json` | 같은 훅 `:136` (VS Code 사용자 폴더가 있을 때만 · `:131-134` OS 별 후보 3곳) | 같은 보류 규칙 · 기록 `<VS Code 사용자 폴더>/.orch-autodev-applied.json` · 다른 프로필은 영향 없음 | 같은 시험 | [확인] 연결됨 |
| 3 | 동적 값 (python 경로) | 이 PC `where python` (`:25-33`) | 같은 훅 `:51` | PC 값이 정본 (자리표시 `__PYTHON_PATH__`) | 같은 시험 | [확인] |
| 4 | 필수 capability / 선택 확장 | 목록 파일 없음 — 확장 자신의 `package.json` × 작업 폴더 `git ls-files` 로 판정 | `.claude/scripts/health-check.py:261 check_vscode_extensions` (CLI `:468 vscode-ext`) | 프로젝트 파일 구성이 곧 override (예: pom.xml 추가 → Java 확장 «필요» 로 전환) | `test_r259_status_accuracy.py:85 test_0c62_…` | [확인] 읽기 전용 보고 · 적용 경로에는 쓰이지 않음 (끄기·삭제 코드 없음 = 의도) |
| 5 | 실행 도구 선택 (claude·Git Bash·셸·터미널) | 실행 시점 탐지 (목록 없음) | `setup/scripts/claude-terminal.ps1:31-45` | `CLAUDE_CODE_GIT_BASH_PATH` · `-Project` | `test_claude_terminal_launcher.py` 2건 | [확인] 연결됨 · 자원 축은 읽지 않음 (아래 4-3) |
| 6 | 자원 상한 표 (RAM·CPU) | `.claude/config/sandbox-policy.json` `agent_counts_by_memory` · `gate_cpu_target_pct` | `lib/repair_sandbox.py:416 agent_counts_by_memory` · `:488 cpu_cap` · `:399 worker_cap` · CLI `:1899 worker-cap` · `:1904 agent-counts` | 대상 프로젝트의 같은 파일 (스크립트 위치 기준 · `:31`) · 임계는 `ORCA_*` 환경 변수 (`:789-802`) | `test_agent_counts_by_memory.py` | [확인] |
| 7 | 모델별 워커 상한 | `.claude/orca-workers-config.json` `workers.<모델>` | `repair_sandbox.py:402-407` · `codex-auto.bat:38` · `gemini-auto.bat:38` | 대상 프로젝트의 같은 파일 | `test_worker_cap_is_min_of_config_and_ram` | [확인] |
| 8 | **AUTO_DEV 무인 실행 (4시간 예약)** | `setup/scripts/auto-dev-wrapper.bat` (배포 `setup/modules/15-auto-dev.bat:30-38`) | **수정 전: 6·7 을 읽지 않음** → 이번에 `auto-dev-wrapper.bat:19-32` 가 `repair_sandbox.py worker-cap claude` 호출 | 6·7 과 같음 (대상의 정책·설정 파일) | 신규 `test_7d59_autodev_wrapper_uses_worker_cap` 4건 · `test_7d59_worker_cap_claude_by_resource_state` | **이번에 연결** |
| 9 | AUTO_DEV 켬/끔 플래그 | `<대상>/.claude/auto-dev-enabled` (쓰는 곳 `15-auto-dev.bat:63` · `install-to.md:70`) | **읽는 곳 없음** — 래퍼는 플래그를 보지 않음 · 플래그를 읽는 `auto-dev-session-cron.sh`(`15-auto-dev.bat:68-88` 이 생성)는 settings 에 등록되지 않아 실행되지 않음 | 문서상 «rm 으로 비활성화» (`guide.txt:1838`) 이나 실제로는 효과 없음 | 없음 | **정본만 있고 소비자 없음 [확인]** (이번에 고치지 않음 · 4-1) |
| 10 | 예약 등록 차단 | `~/.claude/NO-SCHTASKS` | `15-auto-dev.bat:3` | 파일 유무 | 없음 [미확인] | [확인] 읽음 |
| 11 | 정책 버전 | git 이력 (템플릿 안 버전 필드 없음) | — | — | — | 종전과 같음 (판정에서 인정) |

정본은 있는데 읽는 곳이 없는 항목: **9번 한 건**. 4번은 읽는 곳은 있으나 보고 전용이다.

## 2. 이번 변경 (최소)

- `setup/scripts/auto-dev-wrapper.bat` (+15 −2 · UTF-8·CRLF 유지): Claude CLI 확인 뒤·lock 생성 전에 `python -X utf8 "%SCRIPT_DIR%lib\repair_sandbox.py" worker-cap claude` 호출 (`codex-auto.bat:38` 과 같은 방식 · 새 엔진·설정 키 없음).
  - 값 0 (RAM 80%↑ 신규 실행 제한 구간) → 이번 회차 건너뜀 · lock 을 만들지 않음 · 로그에 사유.
  - 값 1 이상 → 종전대로 1회 실행 · 값은 콘솔에 표시.
  - 측정 불가 → `worker_cap` 이 보수적 1 과 사유(«물리 RAM 측정 불가 → 보수적 1개»)를 돌려줌 → 실행.
  - 값을 못 받음 (python·스크립트 없음) → 종전대로 1회 실행 + 로그 `resource cap unknown`.
  - `worker-cap` 의 사유(stderr)는 `auto-dev.log` 에 덧붙임. 로그 폴더 준비 2줄을 6단계에서 이 위치로 옮김 (경로 식 동일).
- `.claude/scripts/tests/test_agent_counts_by_memory.py` (+61): 위 시험 2종 추가 (기존 시험 변경 없음).

## 3. 실행 증거

### 3-1 수정 전 실패 → 후 통과
- 수정 전 (작업 트리 래퍼 = HEAD 내용): `pytest test_agent_counts_by_memory.py -k 7d59` → `FFFF.` (래퍼 4건 실패 · 함수 시험 1건 통과). `git show HEAD:setup/scripts/auto-dev-wrapper.bat | grep -c "worker-cap\|repair_sandbox"` = 0 [확인].
  - 한계: 이 실행은 시간 제한으로 끊겨 실패 상세 줄이 남지 않았다 (진행 표시 `FFFF.` 만 [확인]).
  - HEAD 판을 따로 꺼내 같은 조건으로 다시 돌리는 비교는 승인 게이트가 «claude -p 유료 호출» 로 막아 하지 않음 (요청 appr-4d1078ab613f 는 취소).
- 수정 후 같은 시험 5건 통과. 관련 3개 파일 직렬 실행: **66 passed in 31.28s** (`test_agent_counts_by_memory.py` 62 · `test_claude_terminal_launcher.py` 2 · `test_deploy_vscode_settings_autodev.py` 2).

### 3-2 자원 조건별 선택 (격리 실행 · 가짜 python·claude 를 PATH 맨 앞에 둠 · 실제 Claude·예약 작업 없음)

| 조건 | worker-cap 값 | Claude 실행 | 로그 |
|---|---|---|---|
| 여유 | 2 | 실행 | 사유 1줄 |
| 보수적 (측정 불가 때 값) | 1 | 실행 | 사유 1줄 |
| 부족 | 0 | **미실행** | 사유 + `auto-dev skipped: resource cap 0` |
| 값 못 받음 | (없음) | 실행 (종전 동작) | 오류 원문 + `resource cap unknown (worker-cap gave no value) - run once` |

모든 경우 종료 코드 0 · python 이 받은 인자에 `…\scripts\lib\repair_sandbox.py worker-cap claude` 포함 [확인].

### 3-3 같은 정본 함수의 조건별 값 (kit 실제 설정·정책 · `test_7d59_worker_cap_claude_by_resource_state`)
RAM 30%·CPU 5% = 설정값(2) · RAM 85% = 0 · RAM 30%·CPU 99% = 1 · 측정 불가 = 1 + 사유 «측정 불가» · CPU 만 측정 불가 = 구간 최소값.

### 3-4 이 PC 실측 (실제 CLI · 같은 날 두 시점)
- 10:04 `worker-cap claude` → **2** («설정 2 · 물리 RAM 67.4% · 구간 <70% 기준 1~2 · CPU 부하 59% → 최대 2»)
- 10:26 (회귀 게이트 실행 중) → **1** («물리 RAM 76.1% · 구간 <80% 기준 1~1 · CPU 부하 99% → 여유 상한 0 → 최대 1»)
- 실제 부하에 따라 값이 달라짐 [확인]. 0 구간(RAM 80%↑)은 이 PC 에서 실측하지 못함 → 격리 시험으로만 확인 [미확인: 실기 0 구간].

## 4. 고치지 않고 남긴 것 (판정·결정 필요)

1. **플래그 소비자 없음 (표 9번)**: 래퍼가 `auto-dev-enabled` 를 읽지 않아 «rm 으로 비활성화» 가 동작하지 않는다. 고치면 예약 실행의 운영 동작이 바뀌므로 (헌장 C1) 이번에 손대지 않음. 고칠 경우 래퍼에 `if not exist "%SCRIPT_DIR%..\auto-dev-enabled" exit /b 0` 한 줄.
2. **래퍼 프로젝트 경로 [확인]**: `auto-dev-wrapper.bat:9` 는 «2단계 위» 주석과 달리 1단계만 올라간다. 설치 위치(`<대상>\.claude\scripts\`)에서는 `PROJECT_DIR = <대상>\.claude` 가 되어 lock·로그가 `<대상>\.claude\.claude\…` 를 가리키고 Claude 가 `.claude` 폴더에서 실행된다 (격리 실행에서 로그가 `t\.claude\.claude\logs\auto-dev.log` 에 생김). 이번 연결은 `%SCRIPT_DIR%lib\` 기준이라 영향받지 않는다. 고치면 무인 실행 위치가 바뀌므로 결정 필요.
3. **대화형 실행기**: `claude-terminal.ps1` 은 자원 값을 읽지 않는다. 사용자가 직접 여는 1개 창이라 차단하지 않았다. 세션 안 병렬도는 규칙(`execution-contract.md` § 7 · `agent-counts`)과 `memory_admission` 강제(run_dag·broker)가 맡는다.
4. **세션 안 병렬도 전달**: 래퍼는 Claude 를 1개만 띄우므로 상한 값은 «실행/건너뜀» 에만 쓰인다. 값을 프롬프트·환경 변수로 넘기는 배선은 읽는 곳이 없어 넣지 않음.
5. `claude-auto.bat:34` · `haiku-auto.bat:21` 은 설정 수만 읽고 `worker-cap` 은 부르지 않는다 (AUTO_DEV 경로 밖 · 제안만).
6. 이 PC 는 `~/.claude/NO-SCHTASKS` 가 있고 `OrchestrationAutoDev` 예약이 없다 (`schtasks /query` = 찾을 수 없음) → 예약 작업으로 도는 실기 실행 증거는 없음 [미확인]. 래퍼가 배포된 대상은 이 PC 에서 `calc` 1곳 (이번 변경 전 사본 · 전파 안 함).
7. 래퍼가 `claude` 를 `call` 없이 부른다 → `claude.cmd`(npm 설치)가 먼저 잡히는 PC 에서는 뒤 단계(lock 해제·완료 로그)가 실행되지 않을 수 있음 [추정 · 이 PC 는 `claude.exe` 가 먼저].

## 5. 게이트 전에 돌릴 기존 시험
`test_agent_counts_by_memory.py` · `test_claude_terminal_launcher.py` · `test_deploy_vscode_settings_autodev.py` · `test_r259_status_accuracy.py::test_0c62_vscode_extension_need_from_package_metadata` · `test_r824_defender_scan_paths_20261214.py` (setup/scripts 를 훑는 시험). 뒤 두 개도 이번에 직렬 실행: 11 passed in 43.27s.
