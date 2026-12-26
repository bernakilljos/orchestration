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
HOOK_IN=""
if [ ! -t 0 ]; then
  HOOK_IN="$(cat)"
  if [ -n "$PY" ]; then
    printf '%s' "$HOOK_IN" | "$PY" -X utf8 "$PROJECT_DIR/.claude/scripts/lib/trace.py" hook-failure >/dev/null 2>&1 || true
  fi
fi
# 12-26 결함 점검: PostToolUseFailure 등록은 인자 없이 부르므로 예전엔 전부 «Unknown error·unknown» 으로 쌓였다
#   → 인자가 없으면 훅 입력 JSON 의 tool_name·error 를 쓴다 (인자로 부르는 기존 사용법은 그대로)
#   오류 원문은 여기서 자르지 않는다 — 자른 뒤 가리면 경계에 걸린 비밀값 앞부분이 가림 규칙(20자+)을 벗어나 남는다
HOOK_TOOL=""; HOOK_ERR=""
if [ -n "$HOOK_IN" ] && [ $# -eq 0 ] && [ -n "$PY" ]; then
  HOOK_TOOL="$(printf '%s' "$HOOK_IN" | "$PY" -X utf8 -c "import json,sys
try: d=json.load(sys.stdin)
except Exception: d={}
d=d if isinstance(d, dict) else {}
sys.stdout.buffer.write(str(d.get('tool_name') or '')[:80].encode('utf-8', 'replace'))" 2>/dev/null)"
  HOOK_ERR="$(printf '%s' "$HOOK_IN" | "$PY" -X utf8 -c "import json,sys
try: d=json.load(sys.stdin)
except Exception: d={}
d=d if isinstance(d, dict) else {}
e=d.get('error')
sys.stdout.buffer.write(str(e if e is not None else '').encode('utf-8', 'replace'))" 2>/dev/null)"
  # 12-26 결함 점검 영역 2: diff·cmp·grep 은 «다름·없음» 을 종료 코드 1 로 알린다 (오류 아님) → `diff A B && echo SAME` 류가 오류 이력에 잡음으로 쌓였다
  #   77차 R6-a·b: <( )·>( )·${ } 가 섞이면 다른 명령의 실패일 수 있어 기록한다
  #   첫 명령이 그 셋이고 뒤는 «&& echo/printf» 뿐이며 오류가 정확히 «Exit code 1» 일 때만 기록하지 않는다 (종료 코드 2 = 진짜 오류는 그대로 기록)
  if [ -n "$HOOK_TOOL" ] && printf '%s' "$HOOK_IN" | "$PY" -X utf8 -c "import json, re, sys
try: d = json.load(sys.stdin)
except Exception: sys.exit(1)
d = d if isinstance(d, dict) else {}
cmd = str((d.get('tool_input') or {}).get('command') or '') if isinstance(d.get('tool_input'), dict) else ''
err = str(d.get('error') or '')
if d.get('tool_name') != 'Bash' or not re.match(r'Exit code 1(?!\d)', err) or re.search(r'[;|\n\x60]|\\\$[({]|[<>]\(', cmd) \
        or re.search(r'(?m)^[ \t]*(?:(?:[A-Za-z]:)?[^\n:<>|]*[/\\\\])?(?:bash|sh)(?:\.exe)?: ', err):
    sys.exit(1)   # 79차 R1-a: 셸 자신의 오류 줄(리다이렉션 실패 «bash: x: No such file»)이 있으면 diff·grep 의 다름이 아니다
parts = [p.strip() for p in cmd.split('&&')]
ok = re.match(r'(?:diff|cmp|grep|egrep|fgrep)\s', parts[0] + ' ') and all(re.match(r'(?:echo|printf)(?:\s|$)', p) for p in parts[1:])
sys.exit(0 if ok else 1)" 2>/dev/null; then
    exit 0
  fi
fi
# 12-26 설계 검증: 기록 전 비밀값 가림(trace.py 와 같은 redact.mask) → 그다음 글자 단위 자르기 · 줄바꿈 정리
#   csv 는 쉼표·큰따옴표를 바꿔 한 행 3칸을 지킨다 (짝 없는 " 하나가 뒤의 모든 행을 한 칸으로 삼키던 것)
#   가림 모듈을 못 읽거나 python 이 없으면 원문 대신 생략 표시 (가리지 못한 원문은 남기지 않는다)
_clean() {  # $1 = 최대 글자 · $2 = csv(한 줄) | log(줄바꿈 유지) · $3 = name(비밀값 없는 이름 · python 없을 때 그대로) · stdin = 원문
  if [ -z "$PY" ]; then
    if [ "${3:-}" = "name" ]; then
      tr -d '\r\n,"' | cut -c1-"$1"
    else
      cat >/dev/null
      printf '%s' "[python 없음 · 비밀값 가림 불가 · 원문 생략]"
    fi
    return 0
  fi
  "$PY" -X utf8 -c "import re, sys
sys.path.insert(0, sys.argv[3])
t = sys.stdin.buffer.read().decode('utf-8', 'replace')
t = t[:int(sys.argv[1]) + 3072]   # 12-26 설계 검증 5차 D7: 가림 정규식이 긴 본문에서 제곱으로 느려져(64KB 15초) 훅 시간을 넘김 → 자를 길이 + 여유 3KB 까지만 가림 (경계 비밀값은 여유 안에서 가려짐)
try:
    from redact import mask
    t = mask(t)
except Exception:
    t = '[비밀값 가림 모듈 불러오기 실패 · 원문 생략]' if t else t
t = re.sub('\r*\n|\r', '\n', t)
if sys.argv[2] == 'csv':
    t = t.replace('\n', ' ').replace(',', ';').replace(chr(34), chr(39)).strip()
sys.stdout.buffer.write(t[:int(sys.argv[1])].encode('utf-8', 'replace'))" "$1" "$2" "$LIBDIR" 2>/dev/null
}

TIMESTAMP=$(date +%Y%m%d_%H%M%S)
ERROR_MSG="$(printf '%s' "${1:-${HOOK_ERR:-Unknown error}}" | _clean 1000 log)"
SOURCE_FILE="$(printf '%s' "${2:-${HOOK_TOOL:-unknown}}" | _clean 200 csv name)"
ERROR_LOG_DIR="$PROJECT_DIR/.claude/logs/errors"
mkdir -p "$ERROR_LOG_DIR"

# 1. 에러 로그 파일 저장 — 본문을 다 만든 뒤 임시 이름에 쓰고 이름 바꾸기
#    (예전: cat > 파일 이 먼저 파일을 비우고 본문을 펼쳐, 그 사이 강제 종료되면 0바이트 기록이 남았다)
ERROR_LOG="$ERROR_LOG_DIR/error_${TIMESTAMP}_$$.log"  # 같은 초 2건이 서로 덮지 않게 PID
PY_VER="N/A"
if [ -n "$PY" ]; then PY_VER="$("$PY" --version 2>&1 || echo "N/A")"; fi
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
SAFE_MSG="$(printf '%s' "$ERROR_MSG" | _clean 200 csv)"
echo "${TIMESTAMP},${SOURCE_FILE},${SAFE_MSG}" >> "$HISTORY"

# 3. 에러 로그 정리 (100개 초과시 오래된 것 삭제 · 강제 종료로 남은 1시간 지난 임시 파일도)
find "$ERROR_LOG_DIR" -maxdepth 1 -name 'error_*.log.tmp' -mmin +60 -delete 2>/dev/null || true
ERROR_COUNT=$(ls -1 "$ERROR_LOG_DIR"/error_*.log 2>/dev/null | wc -l)
if [ "${ERROR_COUNT:-0}" -gt 100 ]; then
    ls -1t "$ERROR_LOG_DIR"/error_*.log | tail -n +101 | xargs rm -f
    echo "[INFO] 오래된 에러 로그 정리 (최근 100개 유지)"
fi

echo "[INFO] 에러 처리 완료"
