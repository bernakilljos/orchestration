---
paths:
  - ".claude/scripts/cleanup*"
  - ".claude/config/retention*"
  - ".claude/logs/**"
---

# 오염 파일 정리 정책

> **목적**: Windows redirect 잔재 · 임시 파일 · nested 폴더 등 자동 정리
> **자동화**: SessionStart hook 으로 매 세션 시작 시 실행
> **스크립트**: `.claude/scripts/cleanup-pollution.sh`
> **로그**: `.claude/logs/cleanup-pollution.log`

---

## 자동 정리 대상

| 타입 | 패턴 | TTL | 이유 |
|---|---|---|---|
| **Windows nul redirect** | `nul`, `NUL` (파일) | 즉시 | `2>nul` (cmd 스타일) 이 bash 에서 실행되면 실제 파일 생성 |
| **nested `.claude/.claude/`** | 폴더 | 즉시 | `PROJECT_ROOT` 계산 버그 잔재 |
| **임시 파일** | `*.bak`, `*.orig`, `*.tmp`, `*.swp`, `*~` | 3일 | 편집기 자동 백업 · 원장·복구 경로(`.claude/state`·`.ai-collab`·`.claude/backups`·`.claude/logs`)와 approval·audit·ledger·recover 이름은 제외 (R375 c7b4 · state 의 `*.tmp` 는 state 정리 규칙이 별도 처리) |
| **작업 log** | `docs/screens/_*.log` | 3일 | 크롤링·분류 완료 후 잔재 |
| **시스템 log** | `.claude/logs/*.log` | 2달력월 (KST · 2026-12-05 R375 사용자 합의 26 · 종전 14일) | 일반 실행 로그만 · approval·audit·ledger·recover 이름 로그 제외 · 날짜 계산 실패 = 정리 안 함 |
| **완료 task** | `.claude/tasks/done/*` | 30일 | task-instruction 완료 후 |
| **tool result cache** | `~/.claude/projects/<proj>/tool-results/*` | 7일 | fetch_html·fetch_json 캐시 |
| **시험·게이트 작업 폴더** | 임시 폴더 아래 `orch-gate-*`·`regress-base-*/wt`·`orca-repair-sandbox-test/*` git worktree | 3일 | 잠금 없음·미커밋 변경 0 만 `git worktree remove`(강제 없음) · 변경이 추적 파일 삭제(` D`)뿐이면 커밋 내용으로 되살린 뒤 같은 방식으로 제거(12-25 · 반쯤 지운 사본 영구 보존 해소) · 폴더 없는 등록은 prune · 사람이 만든 이름·잠금·변경 있음은 보존 (12-24 · `lib/worktree-cleanup.sh`) |
| **빈 task 폴더** | `.claude/tasks/{done,locks,...}` (empty) | 즉시 | 잔존 빈 디렉토리 |

---

## `2>nul` 사용 금지

bash 환경에서 `2>nul` (Windows cmd 스타일) 실행 시 실제 `nul` 파일 생성.

| 환경 | 올바른 사용 |
|---|---|
| **bash (.md / .sh)** | `2>/dev/null` |
| **Windows cmd (.bat)** | `2>nul` (정상) |
| **PowerShell** | `2>$null` |

### 검증 grep
```bash
grep -rn ">nul\|2>nul" plugins/ .claude/
```

매치되면 → bash 환경 대상 파일이면 `2>/dev/null` 로 교체.

---

## 사용자 명시 지시 정리 (`/cleanup`)

자동 (SessionStart hook) 외에 사용자 지시 시만 발동.

```bash
/cleanup outputs              # 30일+ 빌드 산출물 → archive (dry-run)
/cleanup outputs --apply      # 실제 archive 이동
/cleanup docs                 # 90일+ docs/YYYY-MM-DD/ → archive
/cleanup screens              # 14일+ 분석 이미지
/cleanup state                # 30일+ state 캐시
/cleanup logs                 # 2달력월+ 일반 logs (KST · 자동 정리와 같은 기준)
/cleanup tasks                # 30일+ done tasks
/cleanup plugins              # spec-only 휴면 90일+ deprecated 후보
/cleanup all [--apply]        # 전체
```

- 자동 X (사용자 지시) — Zero-touch 5 알림 예외 우회
- archive 우선 (outputs·docs), 직접 삭제는 screens/state/logs/tasks
- 보호: `.claude/state/orca.db` · `.env` · `.git/` · `.claude-plugin/`
- 핸들러: `.claude/scripts/cleanup-on-demand.sh`
- 커맨드: `plugins/exec_orch/commands/cleanup.md`

---

## `PROJECT_ROOT` 계산 패턴

hook 스크립트는 `.claude/hooks/` 또는 `plugins/<name>/hooks/` 위치. PROJECT_ROOT 계산 시 깊이 주의.

| 위치 | 올바른 패턴 |
|---|---|
| `.claude/hooks/<script>.sh` | `cd "$(dirname "$0")/../.." && pwd` |
| `.claude/scripts/<script>.sh` | `cd "$(dirname "$0")/../.." && pwd` |
| `plugins/<name>/hooks/<script>.sh` | `cd "$(dirname "$0")/../../.." && pwd` |

### 흔한 실수
- `..` 1번만 — `.claude/` 디렉토리만 return → `LOG_DIR` 가 `.claude/.claude/logs/` 됨
- `realpath` 미지원 머신 → `cd ... && pwd` 사용

---

## 수동 실행

```bash
bash .claude/scripts/cleanup-pollution.sh
tail -20 .claude/logs/cleanup-pollution.log
```

---

## 강화 (5중 박기)

1. 스크립트: `.claude/scripts/cleanup-pollution.sh`
2. SessionStart hook: `.claude/settings.json`
3. 규칙 문서: 이 파일
4. CLAUDE.md § 7-22 금지
5. `plugins/exec_orch/hooks/hook-00-init.sh` 매 세션 출력

---

## 참조

- `.claude/rules/best-practices.md` § 멈춤 방지
- `.claude/rules/failure-mode.md` § 전수조사 위반 안티패턴
- 글로벌 CLAUDE.md § ② Zero-touch 자동화
