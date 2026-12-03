#!/bin/bash
# user-prompt-git-fetch.sh — UserPromptSubmit 시 origin fetch + 자동 pull
# 왜: 세션 중간에 다른 세션/기기 push 가 쌓이면 사용자가 매번 "pull 받아봐" 재지시.
#     2026-10-15 자동 pull 승격 (B안) — history.md 자동 conflict 해결 포함.
# 10분 throttle · 백그라운드 · push 는 안 함.
# R375 79차 P0: 본문을 session-start-git-fetch.sh 하나로 (종전 두 복제본이 각자 throttle·같은 알림 파일 → 같은 작업 트리 동시
#   stash/rebase·알림 유실) — 이 훅은 주기·기록 위치만 정해 정본을 부른다 (작업 트리 잠금·스테이징 보호·알림 인계는 정본에서)

[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$PWD}"
GIT_FETCH_THROTTLE=600 \
GIT_FETCH_STAMP="$PROJECT_DIR/.claude/state/last-git-fetch-prompt" \
GIT_FETCH_LOG="$PROJECT_DIR/.claude/logs/user-prompt-fetch.log" \
GIT_FETCH_TAG=prompt \
  exec bash "$(dirname "$0")/session-start-git-fetch.sh"
