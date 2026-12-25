#!/bin/bash
# orchestration_v1 -> orchestration_v1_team 동기화
# 사용: bash .claude/scripts/sync-to-team.sh
#
# 복사 대상 (인프라):
#   .claude/ (commands, skills, agents, hooks, scripts, rules, settings.json)
#   plugins/
#   .claude-plugin/
#   AGENTS.md, CLAUDE.md, GEMINI.md
#   guide.txt
#   install*.bat, install*.ps1
#   setup/
#
# 제외:
#   .git/, node_modules/, *.pptx, *.png (대용량)
#   docs/ini/ (PAT 등 시크릿)
#   .claude/state/, .claude/tasks/, .claude/context-cache/

set -e

SOURCE="$(cd "$(dirname "$0")/../.." && pwd)"
# R375 88차: 이 스크립트는 전파로 대상 프로젝트에도 복사되고 Stop 마다 돈다 — 대상에서 돌면 형제 폴더의 팀 저장소를
#   대상 내용으로 덮을 수 있었다 (git 없으면 HEAD 판정 불가 → 전체 복사). 전파받은 대상(= merge-to-target 기록 있음)이면 종료.
if [ -f "$SOURCE/.claude/state/kit-merge-manifest.json" ]; then
  exit 0
fi
TARGET="${1:-${SOURCE%/*}/orchestration_v1_team}"

if [ ! -d "$TARGET" ]; then
  echo "[ERROR] team 폴더 없음: $TARGET"
  echo "        먼저 폴더 생성: mkdir -p '$TARGET'"
  exit 1
fi

# 2026-11-11 §79: Stop 훅(SYNC_IF_CHANGED=1)은 HEAD 가 바뀌었을 때만 복사
#   종전: 응답마다 kit 전체 robocopy 31.5초 (훅 제한 30초) · 커밋 안 된 편집 중간 상태까지 팀 폴더로 퍼짐 (C10 순서 위반)
#   직접 실행(bash sync-to-team.sh)은 종전대로 항상 복사
STAMP="$SOURCE/.claude/state/sync-to-team.last-head"
HEAD_NOW="$(git -C "$SOURCE" rev-parse HEAD 2>/dev/null || echo unknown)"
if [ "${SYNC_IF_CHANGED:-}" = "1" ] && [ "$HEAD_NOW" != "unknown" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$HEAD_NOW" ]; then
  echo "[SKIP] HEAD $HEAD_NOW 이미 동기화됨 (커밋이 바뀌면 다음 응답 끝에 복사)"
  exit 0
fi
trap '[ $? -eq 0 ] && [ "$HEAD_NOW" != "unknown" ] && printf "%s" "$HEAD_NOW" > "$STAMP"' EXIT
echo "=== sync $SOURCE -> $TARGET ==="

# 2026-12-01 R375 개선 20: Stop 훅에서 HEAD 가 바뀔 때마다 kit 전체 robocopy(+ 전체 .bat 정규화)라 p95 30.7초(훅 제한 30초) 실측 →
#   직전 동기화 커밋이 있으면 그 사이 «커밋된» 바뀐 파일만 커밋 판 그대로 복사(작업 트리 중간 편집 미전파 · 대상 삭제 X 동일)
#   · 제외 규칙·복사 범위는 전체 동기화와 같게 · 하나라도 실패하거나 판정 불가면 아래 전체 동기화로 (조용한 누락 X)
PREV="$(cat "$STAMP" 2>/dev/null)"
# 12-25 영역 2: 밀린 양이 훅 제한(30초)을 넘으면 매번 잘리고 표식은 성공 때만 갱신 → 472회 연속 TIMEOUT · 팀 폴더 하루+ 미동기
#   → 훅 실행은 예산(SYNC_BUDGET_SEC · 기본 20초 · 최소 1개는 복사) 안에서만 하고, 넘으면 «직전 표식 목표커밋 처리줄수» 를 .partial 에 저장 후
#     표식 불변으로 정상 종료 · 다음 실행은 같은 목표 커밋까지 이어서 → 끝나면 표식 = 그 목표 (그 뒤 커밋은 다음 실행 몫 = 항상 전진)
PART="$STAMP.partial"
DEST="$HEAD_NOW"; SKIP=0
if [ -f "$PART" ]; then
  read -r P_PREV P_DEST P_SKIP < "$PART" 2>/dev/null || true
  if [ "${P_PREV:-}" = "$PREV" ] && [ -n "${P_DEST:-}" ] && git -C "$SOURCE" cat-file -e "${P_DEST}^{commit}" 2>/dev/null \
      && [[ "${P_SKIP:-}" =~ ^[0-9]+$ ]]; then
    DEST="$P_DEST"; SKIP="$P_SKIP"
  fi
fi
BUDGET="${SYNC_BUDGET_SEC:-20}"
[[ "$BUDGET" =~ ^[0-9]+$ ]] || BUDGET=20
T0=$SECONDS
if [ "${SYNC_IF_CHANGED:-}" = "1" ] && [ -n "$PREV" ] && [ "$HEAD_NOW" != "unknown" ] \
    && git -C "$SOURCE" cat-file -e "${PREV}^{commit}" 2>/dev/null \
    && CHANGED="$(git -C "$SOURCE" diff --name-only --no-renames --diff-filter=ACMT "$PREV" "$DEST" 2>/dev/null)"; then
  N=0; IFAIL=0; I=0
  while IFS= read -r rel; do
    I=$((I+1))
    [ "$I" -le "$SKIP" ] && continue
    if [ "$N" -gt 0 ] && [ $((SECONDS - T0)) -ge "$BUDGET" ] && [ "$IFAIL" -eq 0 ]; then
      printf '%s %s %s\n' "$PREV" "$DEST" "$((I-1))" > "$PART.tmp" && mv -f "$PART.tmp" "$PART"
      trap - EXIT
      echo "[PART] 증분 동기화 ${N}개 · 예산 ${BUDGET}초 소진 · 진행 $((I-1))줄 저장 (${PREV:0:8}..${DEST:0:8} · 다음 실행이 이어서)"
      exit 0
    fi
    [ -z "$rel" ] && continue
    case "$rel" in
      .git/*|*/node_modules/*|*.pptx|*.png|docs/ini/*|.claude/state/*|.claude/tasks/locks/*|.claude/tasks/done/*|.claude/context-cache/*|.claude_backup_*/*|*/.is-kit-root) continue ;;
    esac
    case "$rel" in
      .claude/*|.claude-plugin/*|plugins/*|outputs/*|setup/*|AGENTS.md|CLAUDE.md|GEMINI.md|guide.txt|install*.bat|install*.ps1) ;;
      *) continue ;;
    esac
    mkdir -p "$(dirname "$TARGET/$rel")" || { IFAIL=1; continue; }
    if [[ "$rel" == *.bat ]]; then             # 전체 동기화와 같은 CRLF 계약
      git -C "$SOURCE" show "$DEST:$rel" 2>/dev/null | sed 's/\r*$/\r/' > "$TARGET/$rel.kitsync.tmp" \
        && mv -f "$TARGET/$rel.kitsync.tmp" "$TARGET/$rel" || IFAIL=1
    else
      git -C "$SOURCE" show "$DEST:$rel" > "$TARGET/$rel.kitsync.tmp" 2>/dev/null \
        && mv -f "$TARGET/$rel.kitsync.tmp" "$TARGET/$rel" || IFAIL=1
    fi
    N=$((N+1))
  done <<< "$CHANGED"
  if [ "$IFAIL" -eq 0 ]; then
    rm -f "$PART"
    echo "[OK] 증분 동기화 ${N}개 (${PREV:0:8}..${DEST:0:8} · 커밋 판 · 대상 삭제 X)"
    HEAD_NOW="$DEST"            # 표식 = 이번에 끝낸 목표 (trap 이 종료 때 기록) · 그 뒤 커밋은 다음 실행
    exit 0
  fi
  echo "[WARN] 증분 복사 일부 실패 — 전체 동기화로 진행"
fi
rm -f "$PART"                   # 전체 동기화(작업 트리 전부)는 이어 하기 진행과 무관

# rsync 있으면 우선
# 2026-10-26 fix (사용자 명시 defect #1): --delete-after 제거 (대상 파일 삭제 금지)
#   additive-only: 소스에 없는 파일은 target 에 보존 (운영 target 안전)
#   오류는 전파 (|| true 사용 X · set -e 가 잡음)
if command -v rsync >/dev/null 2>&1; then
  RSYNC="rsync -av"
  EXCL='--exclude=.git/ --exclude=node_modules/ --exclude=*.pptx --exclude=*.png --exclude=docs/ini/ --exclude=.claude/state/ --exclude=.claude/tasks/locks/ --exclude=.claude/tasks/done/ --exclude=.claude/context-cache/ --exclude=.claude_backup_*/'
  if $RSYNC $EXCL "$SOURCE/" "$TARGET/"; then
    echo "[OK] rsync 동기화 완료 (additive · 대상 파일 삭제 X)"
    exit 0
  else
    echo "[ERROR] rsync 실패 (exit $?) — 성공 처리 X"
    exit 2
  fi
fi

# Fallback: robocopy (Windows)
if command -v robocopy >/dev/null 2>&1 || [ -f "/c/Windows/System32/Robocopy.exe" ]; then
  ROBO="/c/Windows/System32/Robocopy.exe"
  [ ! -f "$ROBO" ] && ROBO="robocopy"
  # 1) source 의 .bat CRLF 강제 정규화 (robocopy 가 main -> team 정확 복사)
  if command -v powershell.exe >/dev/null 2>&1 || [ -f "/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe" ]; then
    PS_SRC=$(cygpath -w "$SOURCE" 2>/dev/null || echo "$SOURCE")
    powershell.exe -NoProfile -Command "Get-ChildItem -Path '$PS_SRC' -Recurse -Include '*.bat' -ErrorAction SilentlyContinue | ForEach-Object { \$c = [IO.File]::ReadAllText(\$_.FullName); \$n = \$c -replace \"\`r\`n\",\"\`n\" -replace \"\`n\",\"\`r\`n\"; if (\$c -ne \$n) { [IO.File]::WriteAllText(\$_.FullName, \$n, (New-Object System.Text.UTF8Encoding \$false)) } }" >/dev/null 2>&1 || true
  fi

  # 2) robocopy — cmd 환경변수 전달 (backslash escape 안전)
  # 2026-10-26 fix (사용자 defect #1):
  #   /MIR → /E · 대상 파일 삭제 금지 (additive 복사만)
  #   || true 제거 · robocopy exit 8+ 는 실패 · 실패 시 성공 표시 X
  #   > /dev/null 2>&1 제거 · stderr 는 보존 (디버깅)
  SYNC_FAIL=0
  for sub in .claude .claude-plugin plugins outputs; do
    if [ -d "$SOURCE/$sub" ]; then
      SRC_WIN=$(cygpath -w "$SOURCE/$sub" 2>/dev/null || echo "$SOURCE/$sub")
      DST_WIN=$(cygpath -w "$TARGET/$sub" 2>/dev/null || echo "$TARGET/$sub")
      # 2026-10-26: robocopy exit 1~7 는 정상 · set -e 트립 방지용 || RC=$?
      RC=0
      RC_SRC="$SRC_WIN" RC_DST="$DST_WIN" cmd //c "robocopy %RC_SRC% %RC_DST% /E /IS /IT /XD .git node_modules state context-cache locks done /XF *.pptx *.png .is-kit-root /NFL /NDL /NJH /NJS /NP" > /dev/null || RC=$?
      # robocopy exit code: 0~7 = 성공·no change·copy OK · 8+ = 실패
      if [ "$RC" -ge 8 ]; then
        echo "[ERROR] robocopy $sub 실패 (exit $RC)"
        SYNC_FAIL=1
      fi
    fi
  done

  # 2-1) setup 폴더는 robocopy 가 timestamp 비교로 skip 하는 경우 발생 -> 개별 파일 강제 cp
  mkdir -p "$TARGET/setup/modules" 2>/dev/null
  for f in "$SOURCE"/setup/*.bat "$SOURCE"/setup/*.iss "$SOURCE"/setup/*.rtf; do
    [ -f "$f" ] && cp -f "$f" "$TARGET/setup/$(basename "$f")"
  done
  for f in "$SOURCE"/setup/modules/*.bat; do
    [ -f "$f" ] && cp -f "$f" "$TARGET/setup/modules/$(basename "$f")"
  done

  # 3) 루트 파일 강제 cp
  for f in AGENTS.md CLAUDE.md GEMINI.md guide.txt install.bat install_codex.bat install_codex.ps1 install_gemini.bat install_gemini.ps1; do
    [ -f "$SOURCE/$f" ] && cp -f "$SOURCE/$f" "$TARGET/$f"
  done

  # 4) setup.exe (GUI 마법사 — 다음다음 클릭 인스톨러)
  if [ -f "$SOURCE/setup/Output/OrchestrationKit-Setup.exe" ]; then
    mkdir -p "$TARGET/setup/Output"
    cp -f "$SOURCE/setup/Output/OrchestrationKit-Setup.exe" "$TARGET/setup/Output/OrchestrationKit-Setup.exe"
  fi

  # 2026-10-26 fix: 실패 1건이라도 있으면 성공 처리 X
  if [ "$SYNC_FAIL" -ne 0 ]; then
    echo "[ERROR] robocopy 일부 실패 — 성공 처리 X"
    exit 3
  fi
  echo "[OK] robocopy 동기화 완료 (additive · CRLF 정규화 + 강제 복사 · 대상 파일 삭제 X)"
  exit 0
fi

echo "[ERROR] rsync / robocopy 없음 — 수동 복사 필요"
exit 1
