#!/usr/bin/env bash
# stop-six-guards.sh — Stop hook: 6 Guards 전수 검증 (하나라도 FAIL → exit 2 종료 차단).
#
# 근거: 2026-10-16 사용자 명시 "statusline 만 아니라 반복 지시를 Guard 로 시스템화".
# SoT: .claude/rules/six-guards.md
#
# 검증 순서:
# 1. Completion Guard — request-ledger gate (N/N 완료)
# 2. Verification Guard — standing-requirements gate (ACTIVE 요구사항 verify)
# 3. Verification Guard — golden-test (10/10 PASS 필요)
# 4. Scope Guard — git diff 범위 외 수정 체크 (skip for now · scope-lock 자체 있음)
# 5. Quality Guard — recurrence-tracker 3회+ 승격 알림 (block 안 함 · warn only)
# 6. Freeze Guard — Change Budget 안 (block 안 함 · warn only)
set -eu
[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

PY="$(command -v python 2>/dev/null)"
[ -n "$PY" ] || exit 0

ROOT="${CLAUDE_PROJECT_DIR:-$PWD}"
GCACHE="$ROOT/.claude/state/six-guards-golden.txt"

# R356: 골든 지문·시험 = 응답마다 약 1.2초 동기 대기 (11-23 실측 지문 0.4초 + 시험 0.8초) → 차단 플래그가 없으면(기본 경고 전용)
#   이 함수를 백그라운드로 돌려 캐시만 갱신하고, 이번 경고는 직전 결과로 낸다 (경고가 한 응답 늦을 수 있음 · 판정 기준은 그대로).
golden_refresh() {
  GFP="$( { git -C "$ROOT" rev-parse HEAD 2>/dev/null; git -C "$ROOT" diff HEAD -- . ':(exclude)*.log' ':(exclude)*.jpg' ':(exclude)*.jpeg' ':(exclude)*.png' ':(exclude)*.webp' ':(exclude)*.gif' 2>/dev/null; \
          git -C "$ROOT" ls-files --others --exclude-standard -z 2>/dev/null | (cd "$ROOT" && xargs -0 -r md5sum 2>/dev/null); grep -v '"last_verified_at"' "$ROOT/.claude/state/standing-requirements.json" 2>/dev/null; md5sum "$ROOT/.claude/settings.local.json" "$HOME/.claude/settings.json" 2>/dev/null; }         | md5sum 2>/dev/null | cut -c1-32)"   # 미추적 파일은 이름이 아니라 내용까지
  # R375 환경 묶음: git 이 아니면 위 지문이 늘 같은 값이라 코드가 바뀌어도 옛 골든 결과를 다시 썼다 → 골든 입력 파일의 크기·수정 시각으로
  if ! git -C "$ROOT" rev-parse HEAD >/dev/null 2>&1; then
    GFP="$(cd "$ROOT" && { find .claude/scripts .claude/hooks .claude/rules CLAUDE.md .claude/settings.json .claude/settings.local.json -type f ! -path '*/__pycache__/*' ! -name '*.log' -printf '%p %s %T@\n' 2>/dev/null | sort; } | md5sum | cut -c1-32)"
  fi
  GOLDEN_RESULT=""
  if [ -z "${SIX_GUARDS_GOLDEN_FORCE:-}" ] && [ -n "$GFP" ] && [ -f "$GCACHE" ] && [ "$(head -1 "$GCACHE")" = "$GFP" ]; then
    GOLDEN_RESULT="$(sed -n 2p "$GCACHE")"
  fi
  if [ -z "$GOLDEN_RESULT" ]; then
    GOLDEN_RESULT=$("$PY" -X utf8 "$ROOT/.claude/scripts/golden-test.py" 2>/dev/null | tail -3 | grep -oE "[0-9]+/[0-9]+" | head -1 || echo "")
    [ -n "$GFP" ] && [ -n "$GOLDEN_RESULT" ] && printf '%s\n%s\n' "$GFP" "$GOLDEN_RESULT" > "$GCACHE.tmp.$$" 2>/dev/null && mv -f "$GCACHE.tmp.$$" "$GCACHE" 2>/dev/null || true
  fi
}
if [ "${1:-}" = "--supervisor" ]; then
  # 로그 길이는 글자로 자른다 (cut 은 바이트로 잘라 한글이 깨진 채 기록됐다 · grep 의 .{0,600} 은 UTF-8 에서 17초 걸렸다)
  sup_cut() { local LC_ALL=C.UTF-8; printf '%s' "${1:0:600}"; }
  # 01-02: 12-30 에 뜬 이 백그라운드가 멈춰 이틀 반 넘게 남아 있었다 → 시간 상한. 작업 1개가 실행 180초 + 검증 120초까지 정상이라 여러 건이 이어져도 닿지 않게 6시간 (작업 중에 끊기면 실행 기록이 닫히지 않은 채 남는다 · 멈춤은 며칠 단위였다)
  #   (Windows 의 timeout.exe 는 다른 명령이라 --version 으로 가린다 · 없으면 종전대로 상한 없이)
  SUP_LIM="${SIX_GUARDS_SUPERVISOR_TIMEOUT_S:-21600}"; case "$SUP_LIM" in ""|*[!0-9]*) SUP_LIM=21600 ;; esac
  SUP_TO=""; timeout --version </dev/null >/dev/null 2>&1 && SUP_TO="timeout -k 5 $SUP_LIM"
  SUP_RC=0; SUP_OUT=$($SUP_TO "$PY" -X utf8 "$ROOT/.claude/scripts/lib/supervisor.py" advance-all 2>&1) || SUP_RC=$?
  # R795 (01-02): 종전엔 표준 오류를 버리고 파이프라인 실패를 무시해 실패가 어디에도 안 남았다 → 마지막 줄만 기록 (차단은 하지 않음 · 124·137 = 위 시간 상한)
  case "$SUP_RC" in 0|124|137) ;; *) echo "[$(date '+%F %T')] Supervisor 실패 rc=$SUP_RC · $(sup_cut "$(printf '%s\n' "$SUP_OUT" | tail -1)")" >> "$ROOT/.claude/logs/six-guards.log" 2>/dev/null || true ;; esac
  #   (길이는 글자로 자른다 · cut 은 바이트로 잘라 한글이 깨진 채 기록됐다)
  # 01-03: sandbox 를 못 만들어 건너뛴 목표는 종료 코드 0 이고 전환도 없어 아무 기록이 없었다 → supervisor 가 낸 한 줄을 그대로 기록
  SUP_SKIP=$(printf '%s\n' "$SUP_OUT" | grep -m1 -F '[supervisor] sandbox 사용 불가' || true)
  [ -n "$SUP_SKIP" ] && echo "[$(date '+%F %T')] $(sup_cut "$SUP_SKIP")" >> "$ROOT/.claude/logs/six-guards.log" 2>/dev/null
  SUP_ADV=$(printf '%s\n' "$SUP_OUT" | grep -oE '"(PENDING|PLANNING|RUNNING)":[[:space:]]*[1-9][0-9]*' | head -1 || true)
  [ -n "$SUP_ADV" ] && echo "[$(date '+%F %T')] Supervisor 자동 전환 $SUP_ADV" >> "$ROOT/.claude/logs/six-guards.log" 2>/dev/null
  exit 0
fi
if [ "${1:-}" = "--golden-refresh" ]; then
  LK="$ROOT/.claude/state/six-guards-golden.running"
  # 앞선 갱신이 2분 안에 시작돼 아직 도는 중이면 겹쳐 띄우지 않음
  if [ -f "$LK" ] && [ $(( $(date +%s) - $(stat -c %Y "$LK" 2>/dev/null || echo 0) )) -lt 120 ]; then exit 0; fi
  : > "$LK"; golden_refresh; rm -f "$LK"; exit 0
fi
FAIL_MSGS=""
FAIL_COUNT=0

# 1. Completion Guard
# 2026-11-02: stop-request-ledger-gate.sh 가 등록돼 있으면 그 hook 이 같은 gate 를 실행한다 (정본 1곳).
#   여기서 또 실행하면 같은 사유로 Stop 이 두 번 막히고 (R126 · 9회 연속), gate 의 stop_hook_active 루프 카운터도 두 번 센다.
# R363: Stop 훅이 tool-dispatch stop 1개로 묶이면 settings 에 전용 훅 이름이 없다 — 디스패처 등록 + 동기 표 등록도 «전용 훅이 담당» 으로 본다
#   (빠뜨리면 이 스크립트가 같은 gate 를 입력 없이 한 번 더 돌려, 백그라운드 작업 대기 중에도 Stop 을 반복 차단했다 · 11-23 실측)
_dedicated() { grep -q "$1" "$ROOT/.claude/settings.json" 2>/dev/null || { grep -q 'tool-dispatch.py\\" stop' "$ROOT/.claude/settings.json" 2>/dev/null && grep -q "\".claude/hooks/$1\"" "$ROOT/.claude/hooks/tool-dispatch.py" 2>/dev/null; }; }
if _dedicated stop-request-ledger-gate.sh; then
  :  # 전용 hook 이 담당
elif "$PY" -X utf8 "$ROOT/.claude/scripts/request-ledger.py" gate </dev/null >/dev/null 2>&1; then
  :  # pass
else
  FAIL_COUNT=$((FAIL_COUNT + 1))
  FAIL_MSGS="${FAIL_MSGS}\n  ✗ Completion Guard: Request Ledger 미완료 (python request-ledger.py status)"
fi

# 2. Verification Guard — standing-requirements
# 2026-11-05: stop-standing-gate.sh 가 등록돼 있으면 그 hook 이 담당 (같은 조건 이중 차단·재진입 방지 · 1번과 같은 처리)
if _dedicated stop-standing-gate.sh; then
  :  # 전용 hook 이 담당
elif "$PY" -X utf8 "$ROOT/.claude/scripts/standing-requirements.py" gate </dev/null >/dev/null 2>&1; then
  :
else
  FAIL_COUNT=$((FAIL_COUNT + 1))
  FAIL_MSGS="${FAIL_MSGS}\n  ✗ Verification Guard: Standing Requirement verify 실패"
fi

# 3. Verification Guard — golden-test (warn only · block 하면 overload)
#   R313 (11-19 실측): 지문의 git diff 가 로컬 재압축 이미지 4,526장을 매 Stop 마다 읽어 1.72초 → 이미지 확장자 제외 0.12초 (골든 시험은 이미지를 읽지 않음 · html·md 는 유지)
# 사용자 명시 지시 시만 block
# §84 골든 테스트는 응답마다 3초 — 코드가 안 바뀌었으면 결과도 같다: HEAD + 작업 트리 변경 내용(로그 제외) 지문이
#   직전과 같을 때만 저장 결과 재사용 (git 무시 파일 중 골든 입력 = 기준 상태·local·전역 settings 포함 · 시험이 스스로 갈아 끼우는 ledger · 매 검사마다 바뀌는 last_verified_at 은 제외) · 하나라도 바뀌면 다시 실행 (SIX_GUARDS_GOLDEN_FORCE=1 이면 항상 실행)
if [ -f "$ROOT/.claude/state/golden-test.block-on-fail" ] || [ -n "${SIX_GUARDS_GOLDEN_FORCE:-}" ]; then
  golden_refresh                                     # 차단 플래그 = 종전대로 동기 실행 (차단 판정에 지금 결과가 필요)
else
  GOLDEN_RESULT="$(sed -n 2p "$GCACHE" 2>/dev/null || true)"   # R356: 직전 결과로 경고 · 갱신은 뒤에서
  nohup bash "$0" --golden-refresh >/dev/null 2>&1 &
fi
GOLDEN_PASS=$(echo "$GOLDEN_RESULT" | cut -d/ -f1)
GOLDEN_TOTAL=$(echo "$GOLDEN_RESULT" | cut -d/ -f2)
if [ -n "$GOLDEN_RESULT" ] && [ "$GOLDEN_PASS" != "$GOLDEN_TOTAL" ]; then
  # 2026-10-26: opt-in block (flag 있으면 차단 · default WARN · overload 방지)
  if [ -f "$ROOT/.claude/state/golden-test.block-on-fail" ]; then
    FAIL_COUNT=$((FAIL_COUNT + 1))
    FAIL_MSGS="${FAIL_MSGS}\n  ✗ Verification Guard: Golden Test $GOLDEN_RESULT (block-on-fail flag ON)"
  else
    echo "[six-guards] WARN · Golden Test $GOLDEN_RESULT (N/N 미달 · block 하려면 touch .claude/state/golden-test.block-on-fail)" >&2
  fi
fi

# 7. Supervisor Guard — 미완료 goal 자동 advance (2026-10-27 사용자 "10개 중 2개 멈추지 마" fix)
# supervisor.advance_all_pending() 호출 · PENDING→PLANNING→RUNNING 자동 진행 · 결과 로그만 (block 안 함)
# R356: 차단하지 않는 기록 전용 단계라 응답을 붙잡지 않게 뒤에서 실행 (11-23 실측 0.19초) · 결과는 .claude/logs/six-guards.log
nohup bash "$0" --supervisor >/dev/null 2>&1 &

# 8. RPA/Desktop UI Verification Guard (2026-10-27 P0-2 fix · screen-verify.md § RPA/C/S 반영)
# RPA/.vbs/desktop/winforms/wpf/sap 파일 수정 감지 시 smoke test 증거 요구
RPA_PATTERN='\.(rpa|vbs|xaml)$|/(rpa|RPA|SAP|desktop|winforms|wpf)/|_rpa\.|_desktop\.'
# R315 (11-19 실측): 작업 트리 diff 가 로컬 재압축 이미지 4,528장 때문에 462ms → 이미지 확장자 제외 106ms (이미지는 RPA 코드가 아님 · 추적 이미지 중 패턴 일치 0건 확인 · 위 R313 지문과 같은 제외)
RPA_IMG_X=(':(exclude)*.jpg' ':(exclude)*.jpeg' ':(exclude)*.png' ':(exclude)*.webp' ':(exclude)*.gif')
# R356: 스테이징·작업 트리 2번 → HEAD 대비 1번 (둘의 합집합과 같음 · git 기동 1회 절약 ≈0.1초)
if git -C "$ROOT" rev-parse HEAD >/dev/null 2>&1; then
  RPA_CHANGES=$(git -C "$ROOT" diff HEAD --name-only -- . "${RPA_IMG_X[@]}" 2>/dev/null | grep -E "$RPA_PATTERN" | head -5)
else   # R375 환경 묶음: git 이 아니면 변경이 늘 비어 증거 요구가 한 번도 안 걸렸다 → SVN 상태·편집 기록
  RPA_CHANGES=$("$PY" -X utf8 "$ROOT/.claude/scripts/lib/vcs_capability.py" changed "$ROOT" 2>/dev/null | grep -E "$RPA_PATTERN" | head -5)
fi
if [ -n "$RPA_CHANGES" ]; then
  # 자체 smoke test 증거 확인 — .claude/state/rpa-verify-*.flag or logs/rpa-smoke-test.log 최근 1h 내
  RPA_EVIDENCE=0
  if [ -f "$ROOT/.claude/logs/rpa-smoke-test.log" ]; then
    LOG_AGE=$(( $(date +%s) - $(stat -c %Y "$ROOT/.claude/logs/rpa-smoke-test.log" 2>/dev/null || echo 0) ))
    [ "$LOG_AGE" -lt 3600 ] && RPA_EVIDENCE=1
  fi
  # 12-22 결함 찾기 #6: `ls … | head -1 >/dev/null` 은 head 의 종료 코드라 늘 참이었음 → 실제 파일이 있을 때만
  if [ -n "$(ls "$ROOT/.claude/state/"rpa-verify-*.flag 2>/dev/null | head -1)" ]; then
    RPA_EVIDENCE=1
  fi
  if [ "$RPA_EVIDENCE" = "0" ]; then
    echo "[six-guards] WARN · RPA/Desktop UI 변경 감지 but smoke test 증거 없음 (.claude/state/rpa-verify-*.flag or .claude/logs/rpa-smoke-test.log < 1h)" >&2
    echo "  변경 파일: $(echo "$RPA_CHANGES" | head -3 | tr '\n' ' ')" >&2
    echo "  해결: smoke test 수행 후 touch .claude/state/rpa-verify-<slug>.flag" >&2
    # opt-in block
    if [ -f "$ROOT/.claude/state/rpa-verify.block-on-missing" ]; then
      FAIL_COUNT=$((FAIL_COUNT + 1))
      FAIL_MSGS="${FAIL_MSGS}\n  ✗ RPA Verification Guard: smoke test 증거 없음 (block flag ON)"
    fi
  fi
fi

# 4·5·6: warn-only — 참고용

if [ "$FAIL_COUNT" -gt 0 ]; then
  echo "[six-guards] $FAIL_COUNT Guard 미통과 · Stop 차단:" >&2
  printf '%b\n' "$FAIL_MSGS" >&2
  echo "→ 미완료 request 계속 실행 · ACTIVE standing requirement 복원 후 종료" >&2
  exit 2
fi

exit 0
