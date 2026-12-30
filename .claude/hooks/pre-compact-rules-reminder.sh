#!/usr/bin/env bash
# pre-compact-rules-reminder.sh — compact 직전 핵심 규칙 systemMessage 주입
# 목적: compact 후에도 Claude가 규칙을 잊지 않도록
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

# 12-30 R799: 아래 7줄은 키트 저장소의 커밋 규칙 — plugins 폴더는 전파 대상에도 있어 대상에도 나왔다 → 정본 판정(paths.py is-kit)
#   1 = 키트 아님이 확인된 때만 건너뛴다 (파이썬 없음·판정 실패는 종전처럼 출력)
_R="${CLAUDE_PROJECT_DIR:-$PWD}"
_P="$(command -v python 2>/dev/null || command -v python3 2>/dev/null || true)"
IS_KIT=1
if [ -n "$_P" ] && [ -f "$_R/.claude/scripts/lib/paths.py" ]; then
  "$_P" -X utf8 "$_R/.claude/scripts/lib/paths.py" is-kit "$_R" >/dev/null 2>&1; [ $? -eq 1 ] && IS_KIT=0
fi

[ "$IS_KIT" = 1 ] && cat <<'RULES'

[RED] [COMPACT 직전 규칙 리마인드 — 절대 잊지 마]

1. git commit 시 guide.txt + CLAUDE.md + settings.json + BUILD.md 같이 stage
2. 플러그인/hook/스크립트 변경 -> 관련 문서 전부 같이 갱신
3. 도메인별 레퍼런스 X -> 공통 도구 보강
4. 사용자가 카테고리만 말하면 -> 알아서 세부 조사+추가
5. 매번 sync-plugins.sh + auto-update-stats.sh 실행
6. 물어보지 말고 바로 실행 (Zero-touch)
7. pre-commit-full-check.sh 가 차단하므로 guide.txt 빠뜨리면 commit 실패

RULES

# R375 개선 2 (2026-12-01): compact 뒤에는 위 고정 규칙만 다시 들어가 진행 중 요청의 원문·금지·완료조건·증거가 사라졌다 →
#   PostCompact 일 때만 원장 요약(request-ledger.py compact-brief · 정본 = 원장 · 3000자 상한)을 덧붙인다.
#   이 스크립트는 PreCompact·SubagentStart 에도 쓰이므로 입력의 hook_event_name 으로만 구분 (실패해도 규칙 출력은 그대로)
INPUT="$(cat 2>/dev/null || true)"
case "$INPUT" in
  *'"hook_event_name"'*'"PostCompact"'*)
    ROOT="${CLAUDE_PROJECT_DIR:-$PWD}"
    PY="$(command -v python 2>/dev/null || command -v python3 2>/dev/null)"
    if [ -n "$PY" ] && [ -f "$ROOT/.claude/scripts/request-ledger.py" ]; then
      "$PY" -X utf8 "$ROOT/.claude/scripts/request-ledger.py" compact-brief 2>/dev/null || true
      # 2026-12-14 유휴 동적 압축: 압축 직전 보존(state/compact-handoff.json · 6시간 이내)을 재조회 안내로 붙임
      [ -f "$ROOT/.claude/scripts/compact-policy.py" ] && "$PY" -X utf8 "$ROOT/.claude/scripts/compact-policy.py" brief 2>/dev/null || true
    fi
    ;;
esac

exit 0
