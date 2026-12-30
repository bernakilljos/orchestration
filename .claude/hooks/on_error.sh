#!/usr/bin/env bash
# on_error.sh — 에러 발생시 로그 저장 + 알림
# Windows Git Bash 호환
# Usage: bash .claude/hooks/on_error.sh "에러 메시지" [소스파일]

set -uo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$PROJECT_DIR"
# 12-26 설계 검증: python 이 없거나 python3 만 있는 PC 도 기록은 남긴다 (예전 판은 tr 만 써서 python 없이도 기록됐다)
PY=""
# 12-26 설계 검증 3차 D1: 있어도 실행이 안 되면(Windows Store 스텁 등) 없는 것으로 본다 (그대로 쓰면 기록이 «시각,,» 로 빔)
# 12-26 설계 검증 4차 D3: python 이 깨졌으면(스텁 등) python3 도 실행해 본다 — 둘 다 실행 안 되면 없는 것으로
# 12-26 설계 검증 5차 D6: command -v 는 PATH 첫 항목만 준다 → 스텁이 앞에 있으면 뒤의 정상 python 을 못 찾았다 · PATH 의 후보 전부를 실행해 본다
while IFS= read -r _p; do
  # 11차 결함 5: 실제로 쓰는 꼴(-X utf8 · json)로 탐침 — `-c ""` 만 통과하는 python2·스텁을 고르면 기록이 «시각,,» 로 빔
  # 12차 F9: 종료 코드만 보면 아무것도 안 하고 0 으로 끝나는 python 을 골라 기록이 빔 → 출력까지 대조
  # 13차 결함 5: 고정 글자 «ok» 대조는 printf ok 만 하는 가짜도 통과 → 매번 다른 수를 계산·JSON 으로 내게 해 대조
  _n=$((RANDOM + 1000))
  if [ -n "$_p" ] && [ "$("$_p" -X utf8 -c "import json, sys; sys.stdout.write(json.dumps([$_n * 7]))" 2>/dev/null)" = "[$((_n * 7))]" ]; then PY="$_p"; break; fi
done <<EOF_PY
$(type -aP python python3 py 2>/dev/null)
EOF_PY
# 가림 모듈 경로는 Windows 형식으로 넘긴다 (MSYS_NO_PATHCONV=1 이면 /c/... 를 python 이 못 읽어 기록이 통째로 생략되던 것)
LIBDIR="$PROJECT_DIR/.claude/scripts/lib"
if command -v cygpath >/dev/null 2>&1; then LIBDIR="$(cygpath -m "$LIBDIR")"; fi

# §78 실패 시도를 요청 추적에 (훅 입력 JSON = stdin · 인자로 부를 땐 stdin 이 터미널이라 건너뜀)
# 12-29 결함 점검: python 을 차례로 9번 띄워 PC 가 바쁠 때 훅 제한(10초)을 넘기고 실패 이력이 통째로 빠졌다
#   → 추적은 옆에서 돌리고, 읽기·판정·가림·자르기는 한 번에 한다
HOOK_IN=""
if [ ! -t 0 ]; then
  HOOK_IN="$(cat)"
  if [ -n "$PY" ]; then
    printf '%s' "$HOOK_IN" | "$PY" -X utf8 "$PROJECT_DIR/.claude/scripts/lib/trace.py" hook-failure >/dev/null 2>&1 &
  fi
fi
# 12-26 결함 점검: PostToolUseFailure 등록은 인자 없이 부르므로 예전엔 전부 «Unknown error·unknown» 으로 쌓였다
#   → 인자가 없으면 훅 입력 JSON 의 tool_name·error 를 쓴다 (인자로 부르는 기존 사용법은 그대로)
# 12-26 결함 점검 영역 2: diff·cmp·grep 은 «다름·없음» 을 종료 코드 1 로 알린다 (오류 아님) → `diff A B && echo SAME` 류가 오류 이력에 잡음으로 쌓였다
#   첫 명령이 그 셋이고 뒤는 «&& echo/printf» 뿐이며 오류가 정확히 «Exit code 1» 일 때만 기록하지 않는다 (종료 코드 2 = 진짜 오류는 그대로 기록)
#   77차 R6-a·b: <( )·>( )·${ } 가 섞이면 다른 명령의 실패일 수 있어 기록한다 · 79차 R1-a: 셸 자신의 오류 줄(리다이렉션 실패)이 있어도 기록
# 12-26 설계 검증: 기록 전 비밀값 가림(trace.py 와 같은 redact.mask) → 그다음 글자 단위 자르기 · 줄바꿈 정리 (자른 뒤 가리면 경계에 걸린 비밀값 앞부분이 남는다)
#   csv 는 쉼표·큰따옴표를 바꿔 한 행 3칸을 지킨다 (짝 없는 " 하나가 뒤의 모든 행을 한 칸으로 삼키던 것)
#   가림 모듈을 못 읽거나 python 이 없으면 원문 대신 생략 표시 (가리지 못한 원문은 남기지 않는다)
#   5차 D7: 가림 정규식이 긴 본문에서 제곱으로 느려져(64KB 15초) 자를 길이 + 여유 3KB 까지만 가린다
# 들어가는 것(NUL 구분): 인자 개수 · 인자 1 · 인자 2 · 훅 입력 / 나오는 것(줄): 판정 · 출처 · 한 줄 오류 · python 판 · 오류 원문(여러 줄)
#   (인자를 python 인자로 넘기면 Git Bash 가 «/c/…» 꼴을 경로로 바꾼다 → 표준 입력으로)
CODE='import json, re, sys
sys.path.insert(0, sys.argv[1])
n, a1, a2, raw = sys.stdin.buffer.read().decode("utf-8", "replace").split("\0", 3)
try:
    d = json.loads(raw)
except Exception:
    d = {}
d = d if n == "0" and isinstance(d, dict) else {}
err = "" if d.get("error") is None else str(d["error"])
ti = d.get("tool_input")
cmd = str(ti.get("command") or "") if isinstance(ti, dict) else ""
if d.get("tool_name") == "Bash" and re.match(r"Exit code 1(?!\d)", err) and not re.search(r"[;|\n\x60]|\$[({]|[<>]\(", cmd) \
        and not re.search(r"(?m)^[ \t]*(?:(?:[A-Za-z]:)?[^\n:<>|]*[/\\])?(?:bash|sh)(?:\.exe)?: ", err):
    parts = [p.strip() for p in cmd.split("&&")]
    if re.match(r"(?:diff|cmp|grep|egrep|fgrep)\s", parts[0] + " ") and all(re.match(r"(?:echo|printf)(?:\s|$)", p) for p in parts[1:]):
        print("SKIP")
        sys.exit()
try:
    from redact import mask
except Exception:
    mask = None

def clean(t, size, one_line):
    t = t.replace("\0", "")[:size + 3072]
    try:
        t = mask(t)
    except Exception:
        t = "[비밀값 가림 모듈 불러오기 실패 · 원문 생략]" if t else t
    t = re.sub("\r*\n|\r", "\n", t)
    if one_line:
        t = t.replace("\n", " ").replace(",", ";").replace(chr(34), chr(39)).strip()
    return t[:size]

msg = clean(a1 or err.rstrip("\n") or "Unknown error", 1000, False).rstrip("\n")
out = ["OK", clean(a2 or str(d.get("tool_name") or "")[:80] or "unknown", 200, True), clean(msg, 200, True), "Python " + sys.version.split()[0], msg]
sys.stdout.buffer.write("\n".join(out).encode("utf-8", "replace"))'
GOT=""; SOURCE_FILE=""; SAFE_MSG=""; PY_VER="N/A"; ERROR_MSG=""
if [ -n "$PY" ]; then
  { IFS= read -r GOT; IFS= read -r SOURCE_FILE; IFS= read -r SAFE_MSG; IFS= read -r PY_VER; ERROR_MSG="$(cat)"; } < <(
    printf '%s\0%s\0%s\0%s' "$#" "${1:-}" "${2:-}" "$HOOK_IN" | "$PY" -X utf8 -c "$CODE" "$LIBDIR" 2>/dev/null | tr -d '\r')
  if [ "$GOT" = "SKIP" ]; then wait; exit 0; fi
fi
if [ "$GOT" != "OK" ]; then      # 원문은 가리지 못했으므로 남기지 않는다
  if [ -z "$PY" ]; then
    SOURCE_FILE="$(printf '%s' "${2:-unknown}" | tr -d '\r\n,"' | cut -c1-200)"
    ERROR_MSG="[python 없음 · 비밀값 가림 불가 · 원문 생략]"
  else
    SOURCE_FILE="unknown"
    ERROR_MSG="[기록 처리 실패 · 원문 생략]"
  fi
  SAFE_MSG="$ERROR_MSG"
  PY_VER="N/A"
fi

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
ERROR_LOG_DIR="$PROJECT_DIR/.claude/logs/errors"
mkdir -p "$ERROR_LOG_DIR"

# 1. 에러 로그 파일 저장 — 본문을 다 만든 뒤 임시 이름에 쓰고 이름 바꾸기
#    (예전: cat > 파일 이 먼저 파일을 비우고 본문을 펼쳐, 그 사이 강제 종료되면 0바이트 기록이 남았다)
ERROR_LOG="$ERROR_LOG_DIR/error_${TIMESTAMP}_$$.log"  # 같은 초 2건이 서로 덮지 않게 PID
LOG_BODY="$(cat << HEREDOC
=== ERROR LOG ===
Timestamp: $(date '+%Y-%m-%d %H:%M:%S')
Source: $SOURCE_FILE
Message: $ERROR_MSG
Working Dir: $(pwd)
Python: $PY_VER
=================

--- System Info ---
OS: $(uname -s 2>/dev/null || echo "Windows")
User: $(whoami 2>/dev/null || echo "unknown")

--- Recent Bash Commands (last 5) ---
$(tail -5 "$PROJECT_DIR/.claude/logs/bash_commands.log" 2>/dev/null || echo "N/A")
HEREDOC
)"
printf '%s\n' "$LOG_BODY" > "$ERROR_LOG.tmp" && mv -f "$ERROR_LOG.tmp" "$ERROR_LOG"

echo "[ERROR] 로그 저장: $ERROR_LOG"

# 2. 에러 요약을 통합 에러 히스토리에 추가
HISTORY="$ERROR_LOG_DIR/error_history.csv"
if [ ! -f "$HISTORY" ]; then
    echo "timestamp,source,message" > "$HISTORY"
fi
echo "${TIMESTAMP},${SOURCE_FILE},${SAFE_MSG}" >> "$HISTORY"

# 3. 에러 로그 정리 (100개 초과시 오래된 것 삭제 · 강제 종료로 남은 1시간 지난 임시 파일도)
find "$ERROR_LOG_DIR" -maxdepth 1 -name 'error_*.log.tmp' -mmin +60 -delete 2>/dev/null || true
ERROR_COUNT=$(ls -1 "$ERROR_LOG_DIR"/error_*.log 2>/dev/null | wc -l)
if [ "${ERROR_COUNT:-0}" -gt 100 ]; then
    ls -1t "$ERROR_LOG_DIR"/error_*.log | tail -n +101 | xargs rm -f
    echo "[INFO] 오래된 에러 로그 정리 (최근 100개 유지)"
fi

wait      # 옆에서 도는 추적 기록까지 끝낸다 (이력은 이미 저장됨)
echo "[INFO] 에러 처리 완료"
