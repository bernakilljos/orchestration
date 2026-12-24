#!/usr/bin/env bash
# kit 시험·게이트가 임시 폴더에 만든 git 작업 폴더(worktree) 중 3일+ · 잠금 없음 · 미커밋 변경 0 인 것만 git worktree remove
# (강제 옵션 없음 — 변경이 있으면 git 이 거부) · 폴더 없는 등록은 prune · 그 밖(사람이 만든 이름·잠금·변경 있음)은 기록만.
# 12-24 영역 4 실측: 등록 22개 · cleanup-pollution.sh 에 worktree 규칙 0줄 · 12-11 부터 쌓임.
# 사용: source 후 worktree_cleanup <저장소> [일수=3] [임시폴더=$TEMP] · 출력 한 줄 = «제거|보존 <사유> <경로>»

worktree_cleanup() {
  local repo="$1" days="${2:-3}" tmp="${3:-${TEMP:-${TMP:-/tmp}}}"
  [ -d "$repo/.git" ] || [ -f "$repo/.git" ] || return 0
  tmp="$(cygpath -m "$tmp" 2>/dev/null || printf '%s' "$tmp")"
  tmp="${tmp%/}"
  [ "${WT_DRY:-}" = "1" ] || git -C "$repo" worktree prune 2>/dev/null
  local now path="" locked="" line
  now=$(date +%s)
  # porcelain 묶음: worktree <경로> / HEAD / detached|branch / [locked 사유] / 빈 줄 (끝에 빈 줄 하나 더 붙여 마지막 묶음도 판정)
  while IFS= read -r line; do
    case "$line" in
      "worktree "*) path="${line#worktree }"; locked="" ;;
      locked*) locked=1 ;;
      "") [ -n "$path" ] && _wt_judge "$repo" "$path" "$locked" "$days" "$tmp" "$now"
          path="" locked="" ;;
    esac
  done < <(git -C "$repo" worktree list --porcelain 2>/dev/null; echo)
}

_wt_judge() {
  local repo="$1" p="$2" locked="$3" days="$4" tmp="$5" now="$6" rel age mt
  local p_m
  p_m="$(cygpath -m "$p" 2>/dev/null || printf '%s' "$p")"
  case "$p_m" in
    "$tmp"/*) rel="${p_m#"$tmp"/}" ;;
    *) return 0 ;;                                    # 임시 폴더 밖(본 저장소·.claude/worktrees·.repair-sandbox) = 대상 아님
  esac
  case "$rel" in
    orch-gate-*|regress-base-*/wt|orca-repair-sandbox-test/*) ;;
    *) echo "보존 이름(사람이 만든 것일 수 있음) $p_m"; return 0 ;;
  esac
  [ -n "$locked" ] && { echo "보존 잠금 $p_m"; return 0; }
  [ -d "$p" ] || return 0
  mt=$(stat -c %Y "$p" 2>/dev/null) || return 0
  age=$(( (now - mt) / 86400 ))
  [ "$age" -ge "$days" ] || { echo "보존 ${age}일 $p_m"; return 0; }
  local st
  st="$(git -C "$p" status --porcelain 2>/dev/null)" || { echo "보존 상태조회실패 $p_m"; return 0; }
  if [ -n "$st" ]; then
    echo "보존 미커밋변경 $p_m"; return 0
  fi
  # 강제 옵션이 없어도 git 은 무시 대상 파일(.gitignore)이 있는 폴더를 지운다 (12-24 재현: *.log 있는 작업 폴더 rc 0 · 폴더 삭제)
  #   → 시험 캐시(__pycache__·.pytest_cache)만 빼고 무시 대상 파일이 하나라도 있으면 보존
  if git -C "$p" status --porcelain --ignored 2>/dev/null | grep '^!! ' | grep -vqE '(^!! |/)(__pycache__|\.pytest_cache)(/|$)|\.pyc$'; then
    echo "보존 무시대상파일 $p_m"; return 0
  fi
  if [ "${WT_DRY:-}" = "1" ]; then
    echo "제거예정 ${age}일 $p_m"; return 0
  fi
  if git -C "$repo" worktree remove "$p" 2>/dev/null; then
    echo "제거 ${age}일 $p_m"
  else
    echo "보존 git거부 $p_m"
  fi
}
