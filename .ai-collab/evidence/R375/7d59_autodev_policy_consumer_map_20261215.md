# 7d59cb7b — AUTO_DEV 정책 정본 ↔ capability·프로젝트 override ↔ 실제 소비 경로 대조 (2026-12-15 · 읽기 전용 · HEAD 1a473e93)

범위: 판정 2325 잔여 «capability/프로젝트 override 정본 및 실제 소비 경로 대조» · «실제 AUTO_DEV 실행경로 선택 연결». 신규 launcher·프로필·자원 엔진 금지 조건 그대로 (이번에 코드 변경 없음).

## 1. 정본 · 쓰는 곳 · 읽는 곳

| 층 | 정본 (저장소) | 쓰는 곳 (유일 writer) | 실제 소비자 | 적용 기록 (소유권) |
|---|---|---|---|---|
| 프로젝트 설정 | `setup/templates/vscode-settings.template.json` (36키 · `__PYTHON_PATH__` 자리표시) | `.claude/hooks/deploy-vscode-settings.sh:127` (SessionStart · `.claude/settings.json:85` → `plugins/exec_orch/hooks/` 원본) | VS Code 가 `.vscode/settings.json` 읽음 | `.claude/state/vscode-template-applied.json` (적용한 키·값) [확인 · 존재] |
| 사용자 AUTO_DEV 경량 프로필 | `setup/templates/vscode-user-autodev.template.json` (34키 · 탭 1·언어 서버 끔) | 같은 훅 `:136` (VS Code 사용자 폴더가 있을 때만 · 없으면 생성 안 함) | VS Code 기본 프로필 `%APPDATA%/Code/User/settings.json` · 다른 프로필은 영향 없음 | `%APPDATA%/Code/User/.orch-autodev-applied.json` [확인 · 존재] |
| 확장 필요 여부 (capability) | 정본 목록 **없음** — 확장 자신의 `package.json`(activationEvents·languages·의존) × 작업 폴더 `git ls-files` 확장자로 판정 (이름 하드코딩 X) | 쓰기 없음 (읽기만 · 끄기·삭제 X) | `.claude/scripts/health-check.py:261 check_vscode_extensions` → 필요 / 테마 / 항상 켜짐 / 미사용 후보 · 프로필별(`:219`) | — |
| 동적 값 | python 경로 = 이 PC `where python`(`:25-33`) | 같은 훅 | `python.defaultInterpreterPath` | 같은 기록 |
| 자원 기반 병렬도 | `.claude/config/sandbox-policy.json` + `lib/repair_sandbox.agent_counts_by_memory` (RAM·CPU 축) | — | 회귀 게이트 일꾼 수·서브에이전트 수 | 게이트 결과 파일 `workers` |

## 2. 프로젝트 override (사용자·PC 값 우선)
- 명시 override 파일 **없음** · 규칙으로 구현: 적용 기록에 있는 키 중 현재 값이 템플릿과 다르면 «사용자 값과 달라 보류»(`:102-106` · 덮지 않음) · 템플릿과 같은 키만 소유(`:103`) · 템플릿에서 빠진 키는 자기가 넣은 것만 제거.
- 즉 override = «그 PC 에서 바꾼 값» 이며 정본은 저장소 밖(각 PC settings.json). 버전은 git 이력(마지막 38b271c6)뿐 · 템플릿 안 버전 필드 없음.

## 3. 대조 결과 (잔여 기준별)

| 기준 | 판정 | 근거 |
|---|---|---|
| AUTO_DEV정책정본버전 — capability·override 정본·소비 경로 | **부분** | 정본·writer·소비자·소유 기록은 1:1 연결 [확인 · 위 표]. 다만 ① «필수 capability / 선택 확장» 을 적은 정본 목록이 없고 실사용 기반 판정만 있음 ② 프로젝트 override 는 파일이 아니라 «값이 다르면 보류» 규칙 ③ 템플릿 버전 = git 이력뿐 |
| 동적선택병렬도 — 실제 AUTO_DEV 실행경로 선택 연결 | **미연결 [확인]** | AUTO_DEV 프로필 적용은 «VS Code 사용자 폴더 존재» 만으로 결정 · OS 경로 후보 3종(`:131-133`)은 동적이지만 RAM·CPU·commit 은 이 경로에서 읽지 않음 (자원 축은 게이트·에이전트 수에만 연결). health-check 확장 판정 결과도 적용 경로에 쓰이지 않음 (보고만) |
| 확장OFF최소확장PowerShell비교 | [미측정] | ac9d67bc 와 같은 실측 · 유휴/격리 조건 필요 (게이트 실행 중이라 이번에 안 함) |

## 4. 남은 일 (신규 엔진 없이 · 판정 요청)
- 위 «부분»·«미연결» 을 사실로 인정할지, 아니면 기존 `sandbox-policy.json` 에 AUTO_DEV 적용 조건(예: 메모리 등급 B 이하에서만 경량 프로필 강제)을 넣는 최소 연결을 요구할지 — 결정 필요 항목이라 Claude 가 임의로 정책을 만들지 않음.
