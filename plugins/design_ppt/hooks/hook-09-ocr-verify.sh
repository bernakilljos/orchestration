#!/usr/bin/env bash
# HOOK-09 — OCR Overflow Verify
#
# PostToolUse hook — Bash 명령에 산출물 빌드 스크립트 패턴이 포함되면 자동 검증.
# stdin 으로 hook input JSON 받음 (tool_input.command).
#
# 성능 (2026-09-02 A1.RMS-UPG 실측 · 2026-10-13 kit 역병합): 매 Bash 호출마다 돈다.
#   기존 구현은 cat + jq/grep + head + sed 파이프로 command 를 뽑아 그것만으로 2102ms 였다
#   (프로세스 생성 1회 300~500ms 환경). 대상이 아닌 명령은 서브프로세스 0개로 즉시 빠진다.
#
# 정확성 (같은 날 수정): jq 없는 환경의 fallback sed 's/.*:"\(.*\)"/\1/' 이 키 이름을 남겨
#   'command": "...' 가 됐고, 이어지는 패턴이 never match — jq 없는 PC 에서 검증이 한 번도 안 돌았다.

set -e

# read -d '' 는 EOF 에서 rc=1 — set -e 와 함께 쓰면 죽으므로 || true
read -r -d '' INPUT || true

# 1차 필터: bash 내장 글롭. 빌드·렌더 스크립트 호출이 아니면 즉시 종료.
# 59차 D10: 앞 단계도 대소문자 무관 · 61차 O2: ${INPUT,,} 는 bash 4 전용(macOS 기본 3.2 = bad substitution) → nocasematch(bash 3.1+)
shopt -s nocasematch
case "$INPUT" in
  *build-*|*generate-*|*render-*) ;;
  *) exit 0 ;;
esac

# command 값 추출 — 콜론 뒤 공백 유무 무관, 서브프로세스 0개
CMD="${INPUT#*\"command\":}"
CMD="${CMD#\"}"
CMD="${CMD# \"}"
# 12-26 56차 D1: JSON 안 이스케이프 따옴표(\") 에서 값이 끊겨 python "…\\build-a-ppt.py"·& "…python.exe" 꼴(PowerShell 흔한 형태)이
#   조용히 검증을 건너뛰던 것 → 값 끝(이스케이프 안 된 ") 전에 \" 를 공백으로 바꾼다 (파이썬 판정기 hook_09_ocr_verify 와 같은 결과)
CMD="${CMD//'\"'/ }"
CMD="${CMD%%\"*}"

# 산출물 빌드 패턴 매칭 (확장: build-*-doc / build-*-diagrams / generate-*-ppt / render-* / pdf)
# render-ssj.py 같은 직접 렌더 스크립트도 포함 · 정규식은 변수에 담아야 이스케이프가 산다
# 57차 결함 5: 판정기(hook_09_ocr_verify._base)는 소문자로 보는데 셸은 대소문자를 구분해 띄우고도 검증 0건 · 숫자 든 이름(build-q4-ppt.py)도 놓침
#   → 비교만 대소문자 무관(nocasematch·grep -i) · 경로 값은 원래대로 · 이름 칸에 숫자 허용
# (nocasematch 는 위에서 켬) 59차 D11: 명령 전체를 소문자로 바꾸면 경로까지 바뀌어 Linux 에서 폴더 판정이 틀림 → 비교만 대소문자 무관
BUILD_RE='(build|generate|render)-[a-z0-9-]+-(ppt|pptx|doc|diagrams|pdf|html)\.py|build-[a-z0-9-]+-doc\.py|render-[a-z0-9-]+\.py'
if [[ ! "$CMD" =~ $BUILD_RE ]]; then
  exit 0
fi

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"

# 12-22 R375 결함: 검증 도구를 `$(… || true)` 로 돌리고 FAIL/WARN 글자만 찾아, 도구가 죽으면(ImportError 등) 아무 말 없이
#   통과로 끝났다 (B1 «검사 0건 = 통과 X») · docx-visual 은 도구가 죽어도 예전 실행의 _visual/page-*.png 를 «확인 의무» 로 안내했다
#   (재현: 12-01 PNG 를 오늘 결과처럼 안내). → 종료 코드를 받아, 판정 글자 없이 실패하면 «실행 실패 = 미측정» 을 알린다.
_run_check() {  # 사용: R="$(_run_check python 도구 인자…)" · 출력 마지막 줄 «__rc=N» = 종료 코드
  local out rc
  out="$("$@" 2>&1)" && rc=0 || rc=$?
  printf '%s\n__rc=%s' "$out" "$rc"
}
_check_rc() { printf '%s' "${1##*__rc=}"; }
_check_out() { printf '%s' "${1%$'\n'__rc=*}"; }
_crash_msg() {  # $1 = 이름 · $2 = _run_check 결과 · $3 = 판정 글자 정규식
  local rc out
  rc="$(_check_rc "$2")"; out="$(_check_out "$2")"
  if [ "$rc" != "0" ] && ! echo "$out" | grep -qE "$3"; then
    out="$(echo "$out" | tail -5 | sed 's/\\/\\\\/g; s/"/\\"/g' | tr '\n' ' ')"
    printf '{"systemMessage": "[hook-09 %s] 검증 도구 실행 실패 (rc=%s) — 미측정 · 결과 없음을 통과로 보지 않음: %s"}\n' "$1" "$rc" "$out"
  fi
}

# PPT 검증
VERIFY_PPT="$PROJECT_ROOT/.claude/scripts/verify-ppt-overflow.py"
# 일반 이미지 fit 검증 (PNG 비율 vs 페이지 비율)
VERIFY_FIT="$PROJECT_ROOT/.claude/scripts/verify-image-fit.py"

if [ -f "$VERIFY_FIT" ] && echo "$CMD" | grep -qiE '(build|generate|render)-[a-z0-9-]+-(diagrams|doc|html)\.py'; then
  _R="$(_run_check python "$VERIFY_FIT")"; FIT_RESULT="$(_check_out "$_R")"; _crash_msg fit "$_R" 'FAIL'
  if echo "$FIT_RESULT" | grep -q 'FAIL'; then
    cat <<EOF
{"systemMessage": "[hook-09 fit] 이미지 fit 검증 실패:\n$FIT_RESULT"}
EOF
  fi
fi

# PNG 흰 여백 자동 검출 — build-*-diagrams 또는 build-*-doc 호출 시
VERIFY_WS="$PROJECT_ROOT/.claude/scripts/verify-image-whitespace.py"
if [ -f "$VERIFY_WS" ] && echo "$CMD" | grep -qiE '(build|generate|render)-[a-z0-9-]+-(diagrams|doc|html)\.py|render-[a-z0-9-]+\.py'; then
  # render-*.py 는 출력 디렉토리 자동 감지 (스크립트와 같은 폴더의 *.jpg/*.png)
  RENDER_DIR="$(echo "$CMD" | grep -oiE '[^ ]*render-[a-z0-9-]+\.py' | head -1 | xargs dirname 2>/dev/null || echo '')"
  [ -z "$RENDER_DIR" ] && RENDER_DIR="$PROJECT_ROOT/docs/screens/arch-kor"
  WS_RESULT=""   # 볼 폴더가 없으면(기본 폴더를 쓰지 않는 프로젝트) 검사하지 않는다
  if [ -d "$RENDER_DIR" ]; then _R="$(_run_check python "$VERIFY_WS" "$RENDER_DIR")"; WS_RESULT="$(_check_out "$_R")"; _crash_msg whitespace "$_R" 'WARN|FAIL'; fi
  if echo "$WS_RESULT" | grep -q 'WARN'; then
    cat <<EOF
{"systemMessage": "[hook-09 whitespace] PNG 흰 여백 감지 (≥5%) — 사용자 'docx 안 이미지 여백' 호소 방지:\n$WS_RESULT"}
EOF
  fi
fi

# docx 구조 검증 (paragraph 기반 — 빠른 1차) — build-*-doc.py 호출 시
VERIFY_DOCX="$PROJECT_ROOT/.claude/scripts/verify-docx-structure.py"
if [ -f "$VERIFY_DOCX" ] && echo "$CMD" | grep -qiE 'build-[a-z0-9-]+-doc\.py'; then
  _R="$(_run_check python "$VERIFY_DOCX")"; DOCX_RESULT="$(_check_out "$_R")"; _crash_msg docx-structure "$_R" 'FAIL'
  if echo "$DOCX_RESULT" | grep -q 'FAIL'; then
    cat <<EOF
{"systemMessage": "[hook-09 docx-structure] paragraph 구조 검증 실패:\n$DOCX_RESULT"}
EOF
  fi
fi

# docx 실제 페이지 검증 (Word COM — 진짜 빈 페이지-자투리 검출) — build-*-doc.py 호출 시
VERIFY_DOCX_PAGES="$PROJECT_ROOT/.claude/scripts/verify-docx-pages.py"
VERIFY_DOCX_VISUAL="$PROJECT_ROOT/.claude/scripts/verify-docx-visual.py"
if echo "$CMD" | grep -qiE 'build-[a-z0-9-]+-doc\.py'; then
  for docx in "$PROJECT_ROOT"/docs/*.docx "$PROJECT_ROOT"/docs/lecture/*.docx; do
    [ -f "$docx" ] || continue
    DOCX_BASE="$(basename "$docx")"
    # 1차: paragraph 페이지 검증
    if [ -f "$VERIFY_DOCX_PAGES" ]; then
      _R="$(_run_check python "$VERIFY_DOCX_PAGES" "$docx")"; PAGES_RESULT="$(_check_out "$_R")"; _crash_msg docx-pages "$_R" 'FAIL'
      if echo "$PAGES_RESULT" | grep -q 'FAIL'; then
        cat <<EOF
{"systemMessage": "[hook-09 docx-pages] 빈 페이지 검출:\n$PAGES_RESULT"}
EOF
      fi
    fi
    # 2차: docx -> PDF -> PNG visual export — Claude 가 Read tool 로 시각 확인 의무
    if [ -f "$VERIFY_DOCX_VISUAL" ]; then
      VISUAL_DIR="$(dirname "$docx")/_visual"
      _MARK="$(mktemp)"                          # 이번 실행 시작 시각 — 이보다 새 PNG 만 «이번 결과»
      _R="$(_run_check python "$VERIFY_DOCX_VISUAL" "$docx" "1,4,6,10,15,20")"; _crash_msg docx-visual "$_R" 'a^'  # 판정 글자 없음 = rc≠0 이면 항상 실패 알림
      VISUAL_PNGS=""
      if [ "$(_check_rc "$_R")" = "0" ] && [ -d "$VISUAL_DIR" ]; then
        VISUAL_PNGS="$(find "$VISUAL_DIR" -maxdepth 1 -name 'page-*.png' -newer "$_MARK" 2>/dev/null | sort | head -6 | sed 's|.*|  - &|')"
      fi
      rm -f "$_MARK"
      if [ -n "$VISUAL_PNGS" ]; then
        cat <<EOF
{"systemMessage": "[hook-09 docx-visual] docx 빌드 완료. 산출물 실제 출력 확인 의무 — Read tool 로 다음 PNG 시각 확인:\n$VISUAL_PNGS\n\n검증 항목: 이미지 잘림 / 글씨 가독성 (>=11pt) / 빈 공간 / 페이지 fit. PNG OCR 만 보지 말고 docx 안 실제 출력 봐야 함."}
EOF
      fi
    fi
  done
fi

# render-*.py / build-*.py / generate-*.py 전수검사 의무 알림 + 자동 coverage 검출
VERIFY_COVERAGE="$PROJECT_ROOT/.claude/scripts/verify-render-coverage.py"
if echo "$CMD" | grep -qiE '(render|build|generate)-[a-z0-9-]+\.py'; then
  # 스크립트 경로 추출 (render/build/generate 어느 패턴이든)
  SCRIPT_PATH="$(echo "$CMD" | grep -oiE '[^ ]*(render|build|generate)-[a-z0-9-]+\.py' | head -1)"
  RENDER_SCRIPT_DIR="$(dirname "$SCRIPT_PATH" 2>/dev/null || echo '.')"
  # 절대 경로 변환
  if [ -d "$RENDER_SCRIPT_DIR" ]; then
    RENDER_SCRIPT_DIR="$(cd "$RENDER_SCRIPT_DIR" && pwd)"
  fi

  # 자동 coverage 실행 — 빈 박스 검출
  if [ -f "$VERIFY_COVERAGE" ] && [ -d "$RENDER_SCRIPT_DIR" ]; then
    _R="$(PYTHONIOENCODING=utf-8 _run_check python "$VERIFY_COVERAGE" "$RENDER_SCRIPT_DIR")"; COV_RESULT="$(_check_out "$_R")"; _crash_msg coverage "$_R" '\[WARN\]'
    if echo "$COV_RESULT" | grep -q '\[WARN\]'; then
      # 자동 생성된 crop PNG 경로 추출
      CROP_PATHS="$(echo "$COV_RESULT" | grep -oE 'crop -> [^[:space:]]+' | sed 's|crop -> ||' | sed 's|.*|  - &|' | head -10)"
      cat <<EOF
{"systemMessage": "[hook-09 coverage] 렌더링 후 **콘텐츠 밀도 부족 영역** 자동 검출 (verify-render-coverage.py):\n\n$COV_RESULT\n\n-> 위 crop PNG 들을 Read tool 로 **반드시 시각 확인**.\n-> 진짜 빈 영역이면 콘텐츠 추가 (SVG-미니카드-아이콘-키워드).\n-> Read 안 하고 보고 = 전수조사 위반.\n\ncrop 파일:\n$CROP_PATHS"}
EOF
    fi
  fi

  # 전체 렌더링 결과물 목록 (검수 의무 알림)
  RENDER_JPGS="$(ls "$RENDER_SCRIPT_DIR"/*.jpg "$RENDER_SCRIPT_DIR"/*.png 2>/dev/null | grep -v '/_' | head -10 | sed 's|.*|  - &|')"
  if [ -n "$RENDER_JPGS" ] && ! echo "$COV_RESULT" | grep -q '\[WARN\]'; then
    cat <<EOF
{"systemMessage": "[hook-09 render] coverage PASS — 전수검사 의무:\n1. Read tool 로 출력 이미지 시각 검사\n2. crop 검증된 빈 영역 외 추가 점검\n3. 발견 시 콘텐츠 추가\n\n검사 대상:\n$RENDER_JPGS"}
EOF
  fi
fi

# pptx visual 검증 — build-*-ppt.py / build-*-pptx.py
VERIFY_PPT_VISUAL="$PROJECT_ROOT/.claude/scripts/verify-ppt-overflow.py"
if echo "$CMD" | grep -qiE 'build-[a-z0-9-]+-(ppt|pptx)\.py|generate-[a-z0-9-]+-ppt\.py'; then
  cat <<EOF
{"systemMessage": "[hook-09 pptx] pptx 빌드 감지. 산출물 실제 출력 확인 의무 — verify-ppt-overflow.py 결과 + 슬라이드 PNG export -> Read tool 로 시각 확인. PNG OCR ≠ pptx 안 실제 출력."}
EOF
fi

# Frontend 회귀 검증 — build-*-html / build-*-frontend / npm.*run.*(build|dev)
VERIFY_FRONTEND="$PROJECT_ROOT/.claude/scripts/verify-frontend.py"
if [ -f "$VERIFY_FRONTEND" ] && echo "$CMD" | grep -qiE 'build-[a-z0-9-]+-(html|frontend)\.py|npm[[:space:]]+run[[:space:]]+(build|dev)'; then
  cat <<EOF
{"systemMessage": "[hook-09 frontend] frontend 빌드 감지. verify-frontend.py 로 console error / pageerror / 4xx-5xx 자동 검증 권장:\n  python .claude/scripts/verify-frontend.py --dir <html-root>\n  python .claude/scripts/verify-frontend.py http://localhost:3000"}
EOF
fi

if [ ! -f "$VERIFY_PPT" ]; then
  exit 0
fi
VERIFY_SCRIPT="$VERIFY_PPT"

# 검증 실행
_R="$(_run_check python "$VERIFY_SCRIPT")"; RESULT="$(_check_out "$_R")"; _crash_msg "OCR Verify" "$_R" '\[!\]'

# suspects 발견 시 Claude 에게 알림 (systemMessage)
if echo "$RESULT" | grep -q '\[!\]'; then
  SUSPECTS="$(echo "$RESULT" | grep -E '^\s*-\s+slide-' | sed 's/^\s*//' | head -10)"
  cat <<EOF
{
  "systemMessage": "[hook-09 OCR Verify] PPT 렌더 후 잘림 의심 슬라이드 발견 — Read tool 로 직접 OCR 검증 권장:\n${SUSPECTS}\n\noverflow-report.md 참조"
}
EOF
fi

# ★1 RAG index 자동 재빌드 — feedback/rule/skill md 변경 시
if echo "$CMD" | grep -qiE '(Write|Edit).*(memory/feedback_|\.claude/rules/|plugins/.*/skills/|CLAUDE\.md)'; then
  RAG_SCRIPT="$PROJECT_ROOT/.claude/scripts/rag-recall.py"
  if [ -f "$RAG_SCRIPT" ]; then
    (PYTHONIOENCODING=utf-8 python "$RAG_SCRIPT" --build >/dev/null 2>&1) &
  fi
fi

# ★2 Decision pattern alarm — 같은 키워드 1h 내 3회+ -> systemMessage
# DB 이름은 lib/orch_names.py 한 곳에서만 정한다 (4a1c8d29)
_DB_NAME="$(sed -n 's/^ *"state_db": *{"current": *"\([^"]*\)".*/\1/p' "$PROJECT_ROOT/.claude/scripts/lib/orch_names.py" 2>/dev/null || true)"      # 정본이 없는 곳에서도 훅이 멈추지 않게 (set -e)
ALARM_DB="$PROJECT_ROOT/.claude/state/${_DB_NAME:-orca.db}"
if [ -f "$ALARM_DB" ]; then
  ALARMS="$(PYTHONIOENCODING=utf-8 python -c "
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
db = Path(r'$ALARM_DB')
conn = sqlite3.connect(str(db))
try:
    cutoff = (datetime.utcnow() - timedelta(hours=1)).strftime('%Y-%m-%d %H:%M:%S')
    cur = conn.execute(\"SELECT keywords, COUNT(*) FROM decisions WHERE ts >= ? AND keywords != '' GROUP BY keywords HAVING COUNT(*) >= 3 LIMIT 3\", (cutoff,))
    for row in cur.fetchall():
        print(f'{row[0]}={row[1]}회')
except Exception:
    pass
conn.close()
" 2>/dev/null)"
  if [ -n "$ALARMS" ]; then
    ALARMS_FMT="$(echo "$ALARMS" | tr '\n' ' ')"
    cat <<EOF
{"systemMessage": "[WARN] [Decision Alarm] 같은 패턴 1시간 내 3회+: ${ALARMS_FMT}— 근본 원인 점검 필요"}
EOF
  fi
fi

exit 0
