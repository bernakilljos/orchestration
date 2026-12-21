#!/usr/bin/env bash
# ensure-state.sh — SessionStart (async) · 새 PC·새 clone 에서도 상태 저장소가 바로 동작하게
#   1) orca.db 스키마 (이력 테이블 포함) — 없으면 conversations 등 INSERT 가 조용히 실패
#   2) 하드코딩 감사 캐시 (.claude/state/hardcoded-audit.json) — 6시간 throttle
# orca.db·state/ 는 gitignore 라 git pull 로 안 온다 → pull 만으로 같은 환경이 되려면 여기서 생성.
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0
PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$PWD}"
LOG="$PROJECT_DIR/.claude/logs/ensure-state.log"
mkdir -p "$PROJECT_DIR/.claude/logs" "$PROJECT_DIR/.claude/state"
# python 자동 검색 - WindowsApps stub 회피 (Microsoft Store Install Manager 뜨는 문제 fix)
if [ -r "$PROJECT_DIR/.claude/hooks/find-python.sh" ]; then
  . "$PROJECT_DIR/.claude/hooks/find-python.sh"
  PY="${PYTHON:-}"
fi
[ -z "$PY" ] && PY="$(command -v python || command -v python3)"
[ -n "$PY" ] || exit 0
# 캐시 저장 - 모든 hook 이 참조
echo "$PY" > "$PROJECT_DIR/.claude/state/python-path.txt"
TS="$(date '+%Y-%m-%d %H:%M:%S')"

# Microsoft Store Install Manager 재발 방지 (2026-10-28 사용자 반복 지시)
# Windows App Execution Alias stub (python/python3) 매 세션 삭제 — Store 업데이트/재부팅으로 복구되면 또 뜸
# $PY 가 Python314 (실제) 로 확인된 상태에서만 삭제 (안전장치)
if [[ "$PY" != *WindowsApps* ]] && [ -n "$PY" ]; then
  for stub in "$LOCALAPPDATA/Microsoft/WindowsApps/python.exe" \
              "$LOCALAPPDATA/Microsoft/WindowsApps/python3.exe" \
              "/c/Users/$USER/AppData/Local/Microsoft/WindowsApps/python.exe" \
              "/c/Users/$USER/AppData/Local/Microsoft/WindowsApps/python3.exe"; do
    [ -L "$stub" ] && rm -f "$stub" 2>/dev/null && echo "[$TS] WindowsApps stub removed: $stub" >>"$LOG"
  done
fi

# 2026-12-14: 회귀 게이트 등이 orca.db 를 오래 잡으면 busy_timeout(5초) 안에 못 들어가 'database is locked' 로 FAIL 기록 (202회 중 1회 실측)
#   비동기 훅이라 기다려도 된다 → 잠김일 때만 최대 3회 (10·20초 간격) 다시 시도 · 다른 오류는 바로 FAIL
_schema_ok=""
for _try in 1 2 3; do
  _out="$( cd "$PROJECT_DIR/.claude/scripts/lib" && "$PY" -X utf8 -c "import state_db, supervisor, runner, self_healing; state_db.init_schema(); supervisor.ensure_schema(); runner._ensure_schema(); self_healing._ensure_heal_schema()" 2>&1 )" && { _schema_ok=1; break; }
  case "$_out" in *"database is locked"*) [ "$_try" -lt 3 ] && { echo "[$TS] schema 잠김 · ${_try}회 · 재시도" >>"$LOG"; sleep $((_try * 10)); continue; } ;; esac
  break
done
[ -n "$_out" ] && printf '%s\n' "$_out" >>"$LOG"
[ -n "$_schema_ok" ] && echo "[$TS] schema ok" >>"$LOG" || echo "[$TS] schema FAIL" >>"$LOG"

# R375 80차: 훅 기록 스풀 소비 보장 — 훅 경로는 남은 예산이 짧으면 재생을 건너뛰어 느린 기계에서 스풀이 영영 안 비워졌다 →
#   세션 시작(비동기)마다 큰 예산(ORCH_SPOOL_DRAIN_SEC · 기본 5초)으로 진행이 멈출 때까지 소비 · 결과는 로그에만
#   81차: 결과 상태를 그대로 기록 — empty·drained 만 정상 · stalled·budget·rounds·error 는 WARN 줄 (종전: error 도 종료 0 으로 묻혔다)
( cd "$PROJECT_DIR/.claude/scripts/lib" && "$PY" -X utf8 -c "import state_db, sys; r = state_db.spool_drain(state_db.get_db_path()); print('spool-drain', r); sys.exit(0 if r['status'] in ('empty', 'drained') or r['status'].startswith('skip') else 3)" ) >>"$LOG" 2>&1 || echo "[$TS] spool-drain WARN (상태가 정상 아님 — 위 줄 참고 · 데이터는 스풀에 보존)" >>"$LOG"

AUD="$PROJECT_DIR/.claude/state/hardcoded-audit.json"
if [ ! -f "$AUD" ] || [ $(( $(date +%s) - $(stat -c %Y "$AUD" 2>/dev/null || echo 0) )) -gt 21600 ]; then
  "$PY" -X utf8 "$PROJECT_DIR/.claude/scripts/audit-hardcoded.py" >>"$LOG" 2>&1 || true
fi
# 새 PC 재발 방지 검사 (DDL · state 생성기 hook 연결) — 결과는 로그에만
#   2026-12-04 85차: 종료 코드 2 = UNKNOWN (생성기 쓰기 대상을 정적으로 확정 못 함 · PASS 아님 · FAIL 과 구분해 기록)
"$PY" -X utf8 "$PROJECT_DIR/.claude/scripts/verify-fresh-clone.py" >>"$LOG" 2>&1
case $? in
  0) ;;
  2) echo "[$TS] verify-fresh-clone UNKNOWN" >>"$LOG" ;;
  *) echo "[$TS] verify-fresh-clone FAIL" >>"$LOG" ;;
esac
# R375 P0-CLI-RECOVERY (12-13): CLI 세션 감시 — 없으면 창 없이 분리 실행 (schtasks 아님 · 단일 인스턴스 · 세션 없으면 10분 뒤 스스로 종료)
#   끄기: .claude/external-watchdog-disabled (기존 외부 watchdog 과 같은 끄기 표지)
if [ ! -f "$PROJECT_DIR/.claude/external-watchdog-disabled" ]; then
  echo "[$TS] cli-sentinel $("$PY" -X utf8 "$PROJECT_DIR/.claude/scripts/external-watchdog.py" --ensure 2>&1 | tail -1)" >>"$LOG"
fi
# R375 e6c322c8: 활성 Hook load ACK — 이 훅이 실행됐다 = 이 세션이 지금 settings 의 훅을 실제로 불렀다 (설정 파일 존재와 구분)
#   settings hooks 해시·개수·세션 id·kit HEAD 만 기록(명령 원문·비밀 X) · 비교: python .claude/scripts/lib/hook_load_ack.py check
CLAUDE_PROJECT_DIR="$PROJECT_DIR" "$PY" -X utf8 "$PROJECT_DIR/.claude/scripts/lib/hook_load_ack.py" ack >>"$LOG" 2>&1 || echo "[$TS] hook-load-ack WARN" >>"$LOG"
exit 0
