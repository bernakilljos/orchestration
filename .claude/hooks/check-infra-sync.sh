#!/usr/bin/env bash
# check-infra-sync.sh — Stop hook: plugins/hooks/scripts 변경 시 guide.txt-setup 갱신 여부 점검
# 목적: "매번 개선 시 install/setup/guide.txt 전수조사" 메모리 자동 강제
# R375 b21c 보완 (54dc28f8 판정): 프로젝트 폴더 접근 실패를 조용히 종료하지 않는다 — 진입점에서 미측정 표시
# (종전: plugins 검사가 접근 불가도 «하위 프로젝트» 로 보고 exit 0 · cd 실패도 exit 0 → 둘 다 «변경 없음» 과 구분 불가)
_CIS_DIR="${CLAUDE_PROJECT_DIR:-$PWD}"
if ! cd "$_CIS_DIR" 2>/dev/null; then
  echo "[check-infra-sync] [미측정] 프로젝트 폴더 접근 불가 — guide.txt-setup 갱신 여부를 확인하지 못함 (정상 아님)"
  exit 0
fi
# Sub-project guard (접근 가능한 폴더에 plugins 가 없음 = 해당 없음)
# 8701ada5 판정: [ -d ] 단일 검사는 목록 조회 실패(권한)와 부재를 섞는다 → 폴더 목록을 읽어 구분
if ! _CIS_ENTS="$(ls -A . 2>/dev/null)"; then
  echo "[check-infra-sync] [미측정] 프로젝트 폴더 목록 조회 실패 — plugins 유무를 확인하지 못함 (정상 아님)"
  exit 0
fi
printf '%s\n' "$_CIS_ENTS" | grep -qx 'plugins' || exit 0
[ -d plugins ] || { echo "[check-infra-sync] [미측정] plugins 항목은 있으나 폴더로 접근 불가 (정상 아님)"; exit 0; }

set -uo pipefail

PROJECT_DIR="$(pwd)"

# R375 b21c6162: Git 아닌 kit = 해당 없음 · Git 인데 diff 실패 = 미측정 (종전: 실패 출력 0줄을 «변경 없음» 으로 보고 조용히 통과)
# R375 b21c 보완 (6b482634 판정): rev-parse 실패 = NONE 이 아님 — 조상 폴더에 .git(폴더·파일)이 있으면 Git 저장소인데 못 읽은 것(UNKNOWN)
# R375 b21c 추가: git binary 불가 / cd 실패 / ancestor walk 중 접근 불가 → 모두 UNKNOWN 으로 분리
_vcs_state() {  # 출력: git · none · unknown
  # R375 b21c 2차 보완 (ebd05f41 판정): git 실행 불가·경로 접근 실패를 NONE 과 분리 · 실제 NONE(조상 어디에도 .git 없음 · 전부 조회 가능) 유지
  if command -v git >/dev/null 2>&1 && [ "$(git rev-parse --is-inside-work-tree 2>/dev/null)" = "true" ]; then echo git; return; fi
  [ -n "${GIT_DIR:-}" ] && { echo unknown; return; }
  local d ents; d="$(pwd -P 2>/dev/null || pwd)"
  while [ -n "$d" ]; do
    # [ -e "$d/.git" ] 는 부모를 못 읽을 때도 거짓 → 없음과 접근 불가가 섞임 · 부모 목록을 읽어 구분
    ents="$(ls -A "$d" 2>/dev/null)" || { echo unknown; return; }          # 목록 조회 실패 = 접근 불가
    printf '%s\n' "$ents" | grep -qx '\.git' && { echo unknown; return; }  # .git 있음 = Git 인데 못 읽음(git 없음·손상·권한)
    [ "$d" = "/" ] || [ "$d" = "$(dirname "$d")" ] && break
    d="$(dirname "$d")"
  done
  echo none
}
case "$(_vcs_state)" in
  git) ;;
  unknown) echo "[check-infra-sync] [미측정] Git 저장소(.git 있음)인데 git rev-parse 실패 — guide.txt-setup 갱신 여부를 확인하지 못함 (정상 아님)"; exit 0 ;;
  *) exit 0 ;;
esac
# 이번 세션에서 수정된 파일 (staged + unstaged)
if ! CHANGED=$(git diff --name-only HEAD 2>/dev/null && git diff --cached --name-only 2>/dev/null); then
  echo "[check-infra-sync] [미측정] git diff 실패 — guide.txt-setup 갱신 여부를 확인하지 못함 (정상 아님)"
  exit 0
fi

# plugins / hooks / scripts 변경 여부
INFRA_CHANGED=false
echo "$CHANGED" | grep -qE '^(plugins/|\.claude/hooks/|\.claude/scripts/)' && INFRA_CHANGED=true

if [ "$INFRA_CHANGED" = "false" ]; then
  exit 0  # 인프라 변경 없으면 skip
fi

# guide.txt / setup / CLAUDE.md 도 변경됐는지
GUIDE_UPDATED=false
echo "$CHANGED" | grep -qE '^(guide\.txt|setup/|CLAUDE\.md)' && GUIDE_UPDATED=true

if [ "$GUIDE_UPDATED" = "false" ]; then
  cat <<'MSG'

[WARN] [check-infra-sync] plugins/hooks/scripts 변경 감지 — guide.txt-setup 미갱신!

  배포용 솔루션 규칙: 기능 추가마다 install-setup-guide.txt 함께 갱신 필수.
  다음 세션에서 반드시 갱신:
  1. guide.txt § 6-12-17
  2. setup/modules/01-core.bat sanity check
  3. CLAUDE.md 상태 라인

MSG
fi

exit 0
