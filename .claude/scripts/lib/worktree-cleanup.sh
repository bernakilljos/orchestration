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
  _wt_stale_init_unlock "$repo" "$days"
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

# 12-25 후보 ④: 중단된 git worktree add 는 관리 폴더에 locked=«initializing» 을 남기고 작업 폴더가 없다 →
#   prune 이 잠긴 등록을 지우지 않아 영구 잔존 (kit 실측 5개 · 10-26~12-02).
#   잠금 사유가 정확히 «initializing» · 작업 폴더 없음 · 잠금 파일 days 일+ 일 때만 unlock (뒤이은 prune 이 등록 삭제).
#   사람이 건 잠금(다른 사유)·새 잠금(생성 중일 수 있음)·폴더 있는 등록은 그대로. 위치 제한 없음(폴더가 없으니 지울 작업물 없음).
_wt_stale_init_unlock() {
  local repo="$1" days="$2" common d reason gd wt mt now
  common="$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || return 0
  [ -d "$common/worktrees" ] || return 0
  now=$(date +%s)
  for d in "$common"/worktrees/*/; do
    d="${d%/}"
    [ -f "$d/locked" ] && [ -f "$d/gitdir" ] || continue
    reason="$(tr -d '\r\n' < "$d/locked")"
    [ "$reason" = "initializing" ] || continue
    gd="$(tr -d '\r\n' < "$d/gitdir")"
    # worktree.useRelativePaths 면 gitdir 은 관리 폴더 기준 상대 경로 — 작업 위치 기준으로 보면 «없음» 오판
    case "$gd" in /*|[A-Za-z]:/*|[A-Za-z]:\\*) ;; *) gd="$d/$gd" ;; esac
    wt="${gd%/.git}"
    [ -n "$wt" ] && [ ! -e "$wt" ] || continue
    mt=$(stat -c %Y "$d/locked" 2>/dev/null) || continue
    [ $(( (now - mt) / 86400 )) -ge "$days" ] || continue
    if [ "${WT_DRY:-}" = "1" ]; then
      echo "해제예정 중단된 생성 잠금 $wt"
    elif git -C "$repo" worktree unlock "$wt" 2>/dev/null; then
      echo "중단된 생성 잠금 해제 $wt"
    else
      echo "보존 잠금해제실패 $wt"
    fi
  done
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
    # 12-25 후보 ①: 변경이 전부 «추적 파일 삭제»(' D')뿐 = 중간에 멈춘 정리·희소 사본 — 영구 보존되던 것(p17-mem-* 12-06 · regress-base 12-22 실측)
    #   → 지운 파일을 커밋 내용으로 되살려(잃는 것 없음 · 이력에 있는 내용) 깨끗한 상태로 만든 뒤 아래 일반 경로(강제 없는 remove)로.
    #   스테이징·새 파일·수정이 한 줄이라도 있으면 종전대로 보존.
    if printf '%s\n' "$st" | grep -qv '^ D '; then
      echo "보존 미커밋변경 $p_m"; return 0
    fi
    if [ "${WT_DRY:-}" = "1" ]; then
      echo "제거예정(삭제만 · 복원 뒤) ${age}일 $p_m"; return 0
    fi
    git -C "$p" checkout -- . 2>/dev/null || { echo "보존 삭제복원실패 $p_m"; return 0; }
    st="$(git -C "$p" status --porcelain 2>/dev/null)"
    [ -z "$st" ] || { echo "보존 복원뒤변경 $p_m"; return 0; }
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
