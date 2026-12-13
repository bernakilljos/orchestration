#!/usr/bin/env bash
# pre-install-lock.sh — PreToolUse Bash hook
# 목적: install/sync-to-team/install-to 명령 감지 시 kit 편집 상태 검사
#       미완 상태 (uncommitted / edit-lock) 이면 block
# 근거: .claude/rules/install-order.md - feedback_install_order.md
set -e

INPUT="$(cat)"
if command -v jq >/dev/null 2>&1; then
  CMD="$(echo "$INPUT" | jq -r '.tool_input.command // ""' 2>/dev/null)"
else
  CMD="$(echo "$INPUT" | grep -oE '"command"[[:space:]]*:[[:space:]]*"[^"]*"' | head -1 | sed 's/.*: *"\(.*\)"$/\1/')"
fi

# install 트리거 패턴
TRIGGER='install\.bat|install_codex\.bat|install_gemini\.bat|sync-to-team\.sh|/install-to |install-to '
if ! echo "$CMD" | grep -qE "$TRIGGER"; then
  exit 0  # non-install -> pass
fi

PROJECT="${CLAUDE_PROJECT_DIR:-$(pwd)}"
BLOCK_REASON=""

# 1. kit-edit-lock 파일 존재?
LOCK_FILE="$PROJECT/.claude/state/kit-edit-lock"
if [ -f "$LOCK_FILE" ]; then
  BLOCK_REASON="kit-edit-lock 활성 ($(cat "$LOCK_FILE" 2>/dev/null | head -1))"
fi

# 2. git uncommitted 변경 있음?
# R375 b21c6162: Git 아닌 kit = 해당 없음(통과) · Git 인데 상태 조회 실패 = 미측정 → 정상으로 보지 않고 차단 (종전: 실패 출력 0줄을 «변경 0» 으로 셈)
# R375 b21c 보완 (6b482634 판정): rev-parse 실패 = NONE 이 아님 — 조상 폴더에 .git(폴더·파일)이 있으면 Git 저장소인데 못 읽은 것(UNKNOWN)
# R375 b21c 추가: git binary 불가 / cd 실패 / ancestor walk 중 접근 불가 → 모두 UNKNOWN 으로 분리
_vcs_state() {  # 출력: git · none · unknown
  # R375 b21c 2차 보완 (ebd05f41 판정): git 실행 불가·경로 접근 실패를 NONE 과 분리 · 실제 NONE(조상 어디에도 .git 없음 · 전부 조회 가능) 유지
  if command -v git >/dev/null 2>&1 && [ "$(git rev-parse --is-inside-work-tree 2>/dev/null)" = "true" ]; then echo git; return; fi
  [ -n "${GIT_DIR:-}" ] && { echo unknown; return; }
  local d ents; d="$(pwd -P 2>/dev/null || pwd)"
  while [ -n "$d" ]; do
    # [ -e "$d/.git" ] 는 부모를 못 읽을 때도 거짓 → 없음과 접근 불가가 섞임 · 부모 목록을 읽어 구분
    ents="$(ls -A "$d" 2>/dev/null)" || { echo unknown; return; }          # 목록 조회 실패 = 접근 불가
    printf '%s\n' "$ents" | grep -qx '\.git' && { echo unknown; return; }  # .git 있음 = Git 인데 못 읽음(git 없음·손상·권한)
    [ "$d" = "/" ] || [ "$d" = "$(dirname "$d")" ] && break
    d="$(dirname "$d")"
  done
  echo none
}
VCS=none
if [ -z "$BLOCK_REASON" ]; then
  if ! cd "$PROJECT" 2>/dev/null; then
    VCS=unknown; BLOCK_REASON="$PROJECT 접근 불가 — 미커밋 여부 미측정 (경로 없음·권한 · 정상으로 보지 않음)"
  else
    VCS="$(_vcs_state)"
    if [ "$VCS" = "unknown" ]; then
      if command -v git >/dev/null 2>&1; then BLOCK_REASON="Git 저장소(.git 있음) 또는 경로 조회 실패인데 git rev-parse 실패 — 미커밋 여부 미측정 (손상·권한 · 정상으로 보지 않음)"
      else BLOCK_REASON="Git 저장소(.git 있음) 또는 경로 조회 실패인데 git 명령을 찾을 수 없음 — 미커밋 여부 미측정 (정상으로 보지 않음)"; fi
    fi
  fi
fi
if [ -z "$BLOCK_REASON" ] && [ "$VCS" = "git" ]; then
  if ST="$(git status --porcelain 2>/dev/null)"; then
    UNCOMMIT="$(printf '%s' "$ST" | grep -c . | tr -d '[:space:]')"
    if [ "$UNCOMMIT" -gt 0 ] 2>/dev/null; then
      BLOCK_REASON="uncommitted 변경 $UNCOMMIT 건 (git status --porcelain)"
    fi
  else
    BLOCK_REASON="git status 실패 — 미커밋 여부 미측정 (정상으로 보지 않음)"
  fi
fi

if [ -n "$BLOCK_REASON" ]; then
  cat <<EOF
{"decision":"block","reason":"[install-order 위반] kit 편집 미완 상태에서 install 시도.\n원인: $BLOCK_REASON\n\n순서 (rules/install-order.md):\n  1) kit 편집 완료\n  2) git commit\n  3) sync-plugins (필요 시)\n  4) install / sync-to-team\n  5) 검증\n\n해제: git commit 후 재시도 또는 rm .claude/state/kit-edit-lock"}
EOF
  exit 0
fi

exit 0
