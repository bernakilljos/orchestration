#!/usr/bin/env bash
# auto-update-stats.sh — CLAUDE.md AUTO-STATS 라인 자동 갱신
# Stop hook 또는 수동 호출
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../.." && pwd)}"
cd "$PROJECT_DIR" || exit 0

CLAUDE_MD="CLAUDE.md"
[ -f "$CLAUDE_MD" ] || exit 0

# 실제 카운트
# 2026-12-05 (lottoclaude 실측 · kit 정본 반영): 작업 트리(ls·find)로 세면 커밋 안 된 파일(전파만 된 스크립트 3개)까지 들어가
#   본 작업본 383 ≠ 격리 worktree(커밋 트리) 380 → 격리 게이트 사전 준비가 매번 «CLAUDE.md 동반 누락» 으로 멈췄다.
#   git 저장소면 인덱스(git ls-files = 커밋될 트리)를 기준으로 센다 · git 저장소가 아니면 종전 방식(ls·find) 그대로.
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  # R375 리뷰(2d347bf2): `git ls-files | wc -l` 은 git 실패가 마지막 wc 의 성공에 가려져 0 으로 집계될 수 있다
  #   → 목록을 먼저 변수로 받고(실패 = 비정상 종료 2 · CLAUDE.md 보존), 센 뒤 집계
  _gl() { local out; out=$(git ls-files -- "$@" 2>/dev/null) || return 1; printf '%s\n' "$out"; }
  _fail() { echo "[auto-stats] git ls-files 실패 — 집계 안 함 · CLAUDE.md 보존 (종료 2)" >&2; exit 2; }
  _PL=$(_gl plugins) || _fail
  _RL=$(_gl ':(glob).claude/rules/*.md') || _fail
  _HL=$(_gl 'plugins/*/hooks/*.sh') || _fail
  _SL=$(_gl ':(glob).claude/scripts/*.sh' ':(glob).claude/scripts/*.py') || _fail
  PLUGINS=$(printf '%s\n' "$_PL" | awk -F/ 'NF>2 && $2!="_template"{print $2}' | sort -u | grep -c .)
  RULES=$(printf '%s\n' "$_RL" | grep -c .)
  HOOKS=$(printf '%s\n' "$_HL" | grep -c .)
  SCRIPTS=$(printf '%s\n' "$_SL" | grep -c .)
else
  PLUGINS=$(ls -d plugins/*/ 2>/dev/null | grep -v _template | wc -l | tr -d ' ')
  RULES=$(ls .claude/rules/*.md 2>/dev/null | wc -l | tr -d ' ')
  HOOKS=$(find plugins -path "*/hooks/*.sh" -type f 2>/dev/null | wc -l | tr -d ' ')
  SCRIPTS=$(ls .claude/scripts/*.{sh,py} 2>/dev/null | wc -l | tr -d ' ')
fi
TODAY=$(date +%Y-%m-%d)

# 12-29: 상태를 보지 않고 전부 stable 로 적던 것 (experimental 4개) → plugin.json 의 status 로 나눈다
_EX='"status"[[:space:]]*:[[:space:]]*"experimental"'
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then      # 개수와 같은 기준(커밋될 내용)
  EXP=$(git grep --cached -lE "$_EX" -- 'plugins/*/plugin.json' 2>/dev/null); [ $? -le 1 ] || _fail      # 1 = 없음
  EXP=$(printf '%s\n' "$EXP" | grep -v '^plugins/_template/' | cut -d/ -f2 | sort -u | grep -c .)
else
  EXP=$(grep -lE "$_EX" plugins/[!_]*/plugin.json plugins/[!_]*/.claude-plugin/plugin.json 2>/dev/null | cut -d/ -f2 | sort -u | grep -c .)
fi
KIND="$PLUGINS stable + 0 spec-only"
[ "${EXP:-0}" -gt 0 ] && KIND="$((PLUGINS - EXP)) stable + $EXP experimental"
NEW_LINE="> **현재 상태** ($TODAY): plugins $KIND - rules $RULES - hooks $HOOKS - scripts $SCRIPTS"

# AUTO-STATS 태그 사이의 라인 교체
# 2026-11-18: 시작·끝 표시가 한 줄에 붙으면 sed 범위가 끝 표시를 못 찾아 파일 끝까지 모든 줄을 통계 줄로 덮었다
#   (병합 뒤 CLAUDE.md 2~9장 전부 소실 · 작업 트리 실측). 표시가 각자 한 줄씩 정확히 2개일 때만 갱신한다.
MARKS=$(grep -cE '^<!-- AUTO-STATS -->'$'\r''?$' "$CLAUDE_MD" 2>/dev/null)
if [ "$MARKS" != "2" ]; then
  echo "[auto-stats] skip — AUTO-STATS 표시가 각자 한 줄로 2개가 아님 ($MARKS) · CLAUDE.md 를 덮지 않음" >&2
  exit 0
fi
# --check (R351 F2 · 2026-11-20): 쓰지 않고 바뀔지만 판정 — exit 0 = 최신 · 1 = 갱신 필요 (커밋 훅은 읽기 전용으로 이것만 쓴다)
if [ "${1:-}" = "--check" ]; then
  CUR=$(sed -n '/<!-- AUTO-STATS -->/,/<!-- AUTO-STATS -->/{/<!-- AUTO-STATS -->/!p}' "$CLAUDE_MD" | tr -d '\r')
  [ "$CUR" = "$NEW_LINE" ] && exit 0
  exit 1
fi
sed -i "/<!-- AUTO-STATS -->/,/<!-- AUTO-STATS -->/{
  /<!-- AUTO-STATS -->/!{
    /<!-- AUTO-STATS -->/!s|.*|$NEW_LINE|
  }
}" "$CLAUDE_MD" 2>/dev/null

echo "[auto-stats] $NEW_LINE"
