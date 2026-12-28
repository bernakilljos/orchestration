#!/usr/bin/env bash
# block-version-suffix.sh — PreToolUse Write hook
# 목적: 산출물 파일명에 -v2, -v3, _v2 등 버전 접미사 추가 차단
# 규칙: feedback_no_version_suffix.md / CLAUDE.md § 7-14

set -uo pipefail

# stdin 에서 tool_input 읽기
INPUT=$(cat 2>/dev/null || echo '{}')

# file_path 추출 (간단 regex 파싱)
FILE_PATH=$(echo "$INPUT" | sed -n 's/.*"file_path"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -1)

# 파일 경로 없으면 skip
[ -z "$FILE_PATH" ] && exit 0

BASENAME=$(basename "$FILE_PATH" 2>/dev/null || echo "")

# 12-27: 시스템 임시 폴더 안의 일회성 파일은 산출물 아님 (scratchpad 커밋 메시지 txt 오탐 · 정본 tool/block_version_suffix.py _in_temp)
_TD="${TEMP:-${TMP:-}}"
if [ -n "$_TD" ]; then
  # 144차 D5: 파이썬 판(정본 paths · realpath)과 같은 판정 — Windows 에서만 대소문자 무시 · 8.3 짧은 이름은 긴 이름으로 ·
  #   /tmp 처럼 / 로 시작하는 file_path 는 Write 도구에선 현재 드라이브 루트(C:\tmp)라 임시 폴더로 바꾸지 않음
  _FP=$(printf '%s' "$FILE_PATH" | sed 's#\\\\#/#g; s#\\#/#g')
  _LC=0
  if command -v cygpath >/dev/null 2>&1; then
    _LC=1
    _TD=$(cygpath -m -l "$_TD" 2>/dev/null || printf '%s' "$_TD")
    case "$_FP" in
      [A-Za-z]:*) _FD=$(cygpath -m -l "$(dirname "$_FP")" 2>/dev/null) && [ -n "$_FD" ] && _FP="${_FD%/}/$(basename "$_FP")" ;;
    esac
  fi
  _norm() { if [ "$_LC" = 1 ]; then printf '%s' "$1" | sed 's#\\\\#/#g; s#\\#/#g' | tr '[:upper:]' '[:lower:]'; else printf '%s' "$1" | sed 's#\\\\#/#g; s#\\#/#g'; fi; }
  _F=$(_norm "$_FP"); _T=$(_norm "$_TD"); _T="${_T%/}/"
  # 143차: 임시 폴더가 2단 미만(드라이브·루트)이면 면제 없음 · .. 든 경로 X · 임시 폴더 아래 .git 있는 폴더(저장소 사본) 안이면 X
  _DEPTH=$(printf '%s' "$_T" | tr '/' '\n' | grep -v -e '^$' -e ':$' | wc -l)
  case "$_F" in
    *..*) ;;
    "$_T"*)
      if [ "$_DEPTH" -ge 2 ]; then
        _D=$(dirname "$_FP"); _GIT=0   # 대소문자 보존 (리눅스 .git 확인)
        while [ "${#_D}" -gt "${#_T}" ]; do
          [ -e "$_D/.git" ] && { _GIT=1; break; }
          _ND=$(dirname "$_D"); [ "$_ND" = "$_D" ] && break; _D="$_ND"
        done
        [ "$_GIT" = 0 ] && exit 0
      fi ;;
  esac
fi
[ -z "$BASENAME" ] && exit 0

# 버전 접미사 패턴 감지: -v2, -v3, _v2 등
# 단순 검색: -v[0-9], _v[0-9] 패턴
if echo "$BASENAME" | grep -i '\-v[0-9]\|_v[0-9]' > /dev/null 2>&1; then
  # 실제 산출물 확장자 확인 (docx/pptx/pdf/xlsx + 매뉴얼 md/txt/html/rst/adoc/ipynb)
  # 근거: 2026-08-12 사용자 지적 — "매뉴얼이든 뭐든 v20 까지 간다"
  if echo "$BASENAME" | grep -iE '\.(docx|pptx|pdf|xlsx|doc|ppt|md|txt|html|rst|adoc|ipynb)$' > /dev/null 2>&1; then
    cat <<'MSG'

[X] [BLOCK] 산출물 버전 접미사 감지!

  규칙: 빌드 결과물 (.docx/.pptx/.pdf 등) 에 -v2, -v3, _v2 자동 추가 금지

  금지:   report-v2.docx, slides_v3.pptx
  허용:   report.docx (원본 덮어쓰기), report.docx.bak (백업)

  방법:
  1. 파일 잠겨있으면 -> 사용자에게 알림 ("원본 닫아주세요")
  2. 파일 접근 가능하면 -> .bak 백업 후 원본 자리에 덮어쓰기
  3. 버전은 사용자 명시 요청 시만

  상세: .claude/rules/teaching-doc.md § 산출물 명명
         feedback_no_version_suffix.md

MSG
    exit 2  # block
  fi
fi

exit 0
