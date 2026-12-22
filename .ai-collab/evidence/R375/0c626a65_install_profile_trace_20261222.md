# 0c626a65 (N1) 1단계 — 설치·launcher·VS Code 프로필·전파·설정 manifest 생산자→배포자→소비자 추적 (2026-12-22 · 읽기 전용)

- 범위: 원문(R375 91차 N1) 중 «기존 설치/launcher/VS Code 프로필/kit 전파/설정 manifest 및 실제 소비 경로 분석» 1단계만. 코드 수정·전파·시험 실행 없음 (grep/Read 만).
- 재사용한 기존 증거: `4b7ec129_propagation_inventory_20261222.md` (TREES 12개·SKIP·대상 2곳 installed 1,837/1,837) · `2f1a5cb7_file_inventory_20261222.md` — 중복 조사 안 함.
- 표기: [확인] = 파일:줄을 직접 읽음 · [추정] = 근거 있는 가설 · [미확인] = 안 봄.

## 1. 원문 기준 번호 목록 (0c626a65 · 줄 909-916)

| # | 기준 (요약) |
|---|---|
| 1 | 기존 설치/launcher/VS Code 프로필/kit 전파/설정 manifest·실제 소비 경로 분석 (**이번 범위**) |
| 1a | 모든 등록 PC 기본 AUTO_DEV: VS Code 경량 프로필(불필요 확장 기본 OFF · 실제 필수 의존성 동적 탐지) · Claude CLI · PowerShell 독립 실행 |
| 1b | 기존 Hook/MCP/MODS/statusline/polling/보고/검증/90차 웹 관제 유지 |
| 1c | 일반 개발 프로필은 기존 확장·설정 보존 · 필요 시 전환 · 자동 삭제/전역 비활성화 금지 · 활성 작업 중 강제 reload/종료 금지 · 반복 콘솔/팝업 P0 유지 |
| 2 | 공통 AUTO_DEV 정책 정본/버전/필수 capability/선택 확장/프로젝트 override 를 기존 설정 구조로 관리 · OS/도구/RAM/CPU 기반 동적 선택·병렬도 · 확장 전체 OFF/최소/PowerShell 동일 조건 비교 · 고정값 금지 |
| 3 | 대상 발견→호환/dirty/충돌 검사→dry-run diff→전파→수신 ACK→적용·실행 검증→보고 · 백업/복구/멱등 · 오프라인은 대기 |
| 4 | 90차 관제에 PC별 프로필/정책 버전/전파 대상/수신/적용/검증/실패/미수신·자원 표시 · 3대 증거 전 전체 완료 주장 금지 |

## 2. 자산별 생산자 → 배포자 → 소비자

| 자산 | 생산자(만드는 곳) | 배포자(복사·적용) | 실제 소비자(읽는 곳) | 판정 |
|---|---|---|---|---|
| 프로젝트용 VS Code 템플릿 `setup/templates/vscode-settings.template.json` | kit 에 커밋된 정본 (`.gitignore:5` 가 «template 은 commit» 명시) | ① `merge-to-target.py:58` TREES 에 포함 → 대상 같은 경로 복사 ② `merge-to-target.py:3254 _merge_vscode_settings` 가 대상 `.vscode/settings.json` 에 빠진 키만 채움 (호출 :2814) ③ `setup/modules/03-settings.bat:68-86` 설치 때 `.vscode/settings.json` 생성·없는 키만 채움 | `deploy-vscode-settings.sh:30,41` (SessionStart 훅 · `.claude/settings.json:115`·`setup/templates/settings.template.json:110` 등록) · `web-control.py:431 _POLICY`/`:434 _fleet` (정책 판 = 이 파일의 마지막 커밋) | 배선됨 [확인] |
| 경량 프로필 템플릿 `setup/templates/vscode-user-autodev.template.json` (탭 1개·언어서버·Git/SVN·자동완성·`chat.disableAIFeatures` 끔 · 34개 키) | kit 정본 | TREES 로 대상에 복사 (`merge-to-target.py:61`). **설치 모듈(03-settings.bat)·`_merge_vscode_settings` 는 이 템플릿을 쓰지 않음** [확인: grep 0] | `deploy-vscode-settings.sh:123-137` — VS Code 기본 프로필 사용자 설정(`%APPDATA%\Code\User\settings.json`)에 «없는 키만/지난 적용값과 같은 키만» 갱신 · VS Code 없는 PC 는 건너뜀(생성 X) · 소유 기록 `.orch-autodev-applied.json` | 배선됨 · 단 SessionStart 훅 경로 하나뿐 [확인] |
| 소유 기록 `.claude/state/vscode-template-applied.json` (프로젝트 템플릿 적용값) | `deploy-vscode-settings.sh:94-106` | (`state` 는 SKIP_PARTS → 전파 안 됨 · PC마다 로컬) | 훅 자신(다음 실행 비교) · `web-control.py:437-446` 가 템플릿과 값 대조해 «정책과 같음/다름» | 배선됨 [확인] |
| 기본 프로필 소유 기록 `…\Code\User\.orch-autodev-applied.json` | 훅 :135 | — (사용자 PC 로컬) | 훅 자신뿐. **web-control `_fleet` 은 프로젝트 템플릿만 대조 — 경량 프로필(user-autodev) 적용 여부는 관제에 안 나옴** [확인: `_POLICY` 한 개] | 부분 배선 |
| AUTO_DEV 실행기 `setup/scripts/auto-dev-wrapper.bat` | kit (`setup/scripts/`) | `setup/modules/15-auto-dev.bat:31-37` 이 `<대상>/.claude/scripts/` 로 복사 + `schtasks` 4시간 `OrchestrationAutoDev` 등록(:46-53) + `.claude/auto-dev-enabled` 플래그 생성(:62) · 호출 `setup/setup.bat:287` — **TREES 밖(`setup/scripts`)이라 merge-to-target 전파 대상 아님** (4b7ec129 §3 과 같은 결론) | Windows 작업 스케줄러 → bat 자신 · 켬/끔 판정 = `auto-dev-enabled`·`orca-stopped`·`NO-SCHTASKS`(:19-24) · 자원 상한 = `repair_sandbox.py worker-cap claude`(:36 · 정본 `repair_sandbox.py:1939`) | 설치 경로로만 배포 · 전파 경로 없음 |
| 플래그 `.claude/auto-dev-enabled` | `15-auto-dev.bat:62` | — | `auto-dev-wrapper.bat:23` 한 곳 (guide.txt:1841·3096 설명) | 배선됨 (소비자 1) |
| PowerShell launcher `setup/scripts/claude-terminal.ps1` (claude·Git Bash·pwsh·wt 동적 탐지 · `-DryRun`) | kit (12-04 91차) | **없음** — setup.bat·모듈·iss·merge-to-target 어디에도 복사·바로가기·등록 없음 [확인: 범위 grep 은 자기 파일·시험·guide.txt:2871-2872 만 적중] | **소비자 = `tests/test_claude_terminal_launcher.py` 뿐** (시험 전용 · guide.txt:2872 «대상에 전파되지 않음» 명시) | **배선 없음 (A3)** — 사용자가 경로를 알고 직접 실행해야 함 |
| VS Code 확장 점검 `health-check.py vscode-ext` (`:230-300`) | kit (12-11) | TREES(.claude/scripts)로 전파 | 사람이 CLI 로 실행 (읽기만 · «끄기는 사용자» guide.txt:822) · 프로필별 `extensions.json` 판정(필요/항상 켜짐/테마/미사용 후보) | 판정기만 있음 · **끄는 쪽(적용) 소비자 없음** |
| 설치 진입점 `install.bat`/`install.sh`/`setup/setup.bat`/`setup.iss`/`modules/*` | kit | 설치 EXE(`setup/Output`)·`setup.bat:204-298` 모듈 순차 호출(01~17) | 설치 때 1회 | 전파 계약(TREES) 밖 — 파일 집합 대조는 아직 안 함 [미확인] |
| 전파 등록부 `.claude/state/merge-targets.txt` · 전파기 `merge-to-target.py` | kit | 대상 2곳(IFRS·ICMAI) installed 1,837/1,837 (4b7ec129 §6) | merge-to-target 자신 · web-control | 배선됨 |
| «AUTO_DEV 정책 manifest» (정본 버전·필수 capability·선택 확장·프로젝트 override) | **없음** | — | — | **없음** — 현재 «정책 버전» = 프로젝트 템플릿의 `git log -1` 해시 (`web-control.py:439`) |
| 「경량 모드 vs 일반 개발 프로필 전환」 장치 | **없음** | — | — | **없음** — 템플릿은 기본 프로필 사용자 설정을 직접 덮는 방식(없는 키만). 「일반개발」 같은 프로필 존재는 PC 사용자 몫 (guide.txt:2862 «확장 정리는 PC 사용자 몫») |
| 확장 기본 OFF·필수만 켜기 (경량 프로필 확장 정책) | **없음** | — | — | **없음** — 설정 키만 있음. 확장 enable/disable 코드 없음 (`--disable-extension`·`--profile` grep 0) · 판정기(vscode-ext)만 [확인] |
| 확장 전체OFF/최소/PowerShell 동일조건 비교 측정 | **없음** | — | — | **없음** — 측정 스크립트·증거 없음 |
| 대상 수신 ACK·PC별 적용 증거 | 일부 | `merge-to-target` provenance(`complete`·`mismatch 0` · 4b7ec129 §6) | web-control `_fleet`: 이 PC 만 실측 · «다른 PC» 는 `NORECV`(미수신) 고정 (`web-control.py:464-466`) | 이 PC 만 · 다른 PC 상태 전송 경로 없음 [확인] |

## 3. 배선 없음 목록 (A3)

1. `setup/scripts/claude-terminal.ps1` — 소비자는 시험 1개뿐. 설치·전파·바로가기·문서 진입점 없음.
2. `setup/scripts/auto-dev-wrapper.bat` + `OrchestrationAutoDev` 작업 — 설치 모듈로만 가고 **전파 경로 없음** → 이미 설치된 대상은 kit 에서 wrapper 가 바뀌어도 갱신 안 됨 [추정: 대상의 wrapper 판 대조는 안 했음 · 15-auto-dev 재실행 때만 갱신].
3. `vscode-user-autodev.template.json` 적용 결과(기본 프로필 반영 여부) — 관제 소비자 없음 (`_POLICY` 는 프로젝트 템플릿만).
4. `health-check.py vscode-ext` 의 판정 — 적용(끄기) 소비자 없음 · 판정만.
5. AUTO_DEV 정책 manifest(버전·capability·선택 확장·override) — 생산자도 소비자도 없음.
6. 다른 PC 상태 — 보내는 생산자 없음 (`web-control.py:464` 고정 «미수신»).

## 4. 기준별 이미 충족 / 미충족 (1단계 = 분석 기준)

| 기준 | 상태 | 근거 |
|---|---|---|
| 1 분석(자산·배포·소비 경로) | **충족 (이 문서)** | §2 · 설치 모듈 순서·전파 계약·소비자 파일:줄 |
| 1a VS Code 경량 프로필(설정) | 충족(설정 키) | `vscode-user-autodev.template.json` → 훅 적용 · 시험 `test_deploy_vscode_settings_autodev.py` 존재 |
| 1a 확장 기본 OFF·필수 동적 탐지 | **미충족** | 판정만(vscode-ext) · 끄기·필수 의존 보호 적용 코드 없음 |
| 1a Claude CLI·PowerShell 독립 실행 | 부분 | launcher 코드 있음 · 배선 없음(§3-1) |
| 1b 기존 Hook/statusline/관제 유지 | [미확인] | 이번 단계에서 회귀 안 돌림 (CPU 고부하 중) |
| 1c 기존 사용자 값 보존·자동삭제 금지·강제 reload 금지 | 충족(설정) | 훅 소유 기록 방식(:62-74)·`03-settings.bat` 없는 키만 · 확장은 건드리지 않음 |
| 2 정책 정본/버전/capability/override | **미충족** | manifest 없음(§2 «없음») · 버전 = 템플릿 커밋 해시 |
| 2 동적 선택·병렬도 | 부분 | `worker-cap`·`agent_counts_by_memory` (RAM 표) · 경량/일반/PowerShell 비교 측정 없음 |
| 3 전파 절차(dry-run·ACK·적용 검증) | 부분 | merge-to-target 에 snapshot·dry-run·백업·provenance 있음(4b7ec129 §7-3) · «대상 적용 실행 검증(경량 프로필 반영)» 없음 · wrapper 전파 없음 |
| 4 관제 PC별 표시 | 부분 | 이 PC 만 · 다른 PC `NORECV` |

## 5. 다음 개발 후보 (최소 변경 · 새 파일 최대 2)

1. [작음] `web-control.py:_fleet` 에 user-autodev 템플릿 대조 1건 추가 — `.orch-autodev-applied.json` 과 `vscode-user-autodev.template.json` 값 비교 (읽기만 · 새 수집 없음 · A5 재사용).
2. [작음] `claude-terminal.ps1` 소비 경로 1곳 — 15-auto-dev 또는 03-settings 에서 대상 `.claude/scripts/` 로 복사 + guide 진입 문구 (전파는 TREES 밖이므로 설치 모듈 경유가 최소) — 또는 TREES 에 `setup/scripts/` 두 파일 추가 (경로 1줄) 로 wrapper·launcher 전파를 한 번에 해결 (영향: 대상 `setup/scripts/` 폴더 생성 — 판단 필요).
3. [중] AUTO_DEV 정책 manifest: 새 파일 대신 `vscode-user-autodev.template.json` 에 `_policy_version`/`_required_capabilities` 같은 «`_` 접두 메타키» 로 기존 구조 안에 두기 (web-control 이 `_` 접두 키는 이미 제외 :443 · 훅 `sync` 는 메타키를 설정에 쓰지 않도록 제외 처리 필요 — 훅 수정 + 역검증).
4. [중] 확장 정책은 «끄기» 자동화 금지 원칙(1c) 유지 → vscode-ext 판정을 «경량 프로필 권장 목록» 출력(읽기)으로 연결하고 적용은 사용자 승인 후 `code --profile … --disable-extension` — 이번 범위 밖 · 후속 단계(2·4).
5. [중] 비교 측정(확장 전체OFF/최소/PowerShell)은 별도 단계 — CPU 여유 있을 때 (현재 게이트 고부하).

## 6. Claude 판정

- 1단계 분석 기준은 충족. 기존 구현은 **설정 레벨의 경량 프로필(템플릿 2종 → 훅 → 소유 기록 → 관제 일부)** 까지 실존하고 시험도 있다. 신규 개발이 필요한 부분은 «확장 OFF·정책 manifest·launcher 배선·wrapper 전파·비교 측정·다른 PC 수신» 이며 전부 «없음/배선 없음» 으로 증명됨.
- 같은 기능 재개발 금지: 훅(`deploy-vscode-settings.sh`)·`_merge_vscode_settings`·`health-check vscode-ext`·`web-control._fleet` 를 확장하는 최소 변경으로 간다 (후보 1·2·3).
- 이번 문서는 읽기 전용 분석이며 [미확인] 항목(설치 모듈 파일 집합 대조·대상의 wrapper 판·MODS 위치·회귀)은 후속 단계로 남긴다. 3대 PC 증거가 없으므로 N1 전체 완료 주장 금지.
