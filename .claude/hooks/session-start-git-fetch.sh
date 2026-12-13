#!/bin/bash
# session-start-git-fetch.sh — SessionStart 시 origin fetch + 자동 pull (user-prompt-git-fetch.sh 도 이 파일을 쓴다 · 정본 1곳)
# 왜: 다른 세션 (claude.ai web·다른 터미널·다른 기기) 에서 push 하면 이 세션은 모름.
#     "pull 받아봐" 재지시가 48h 안 5회+ 반복 → 자동 pull 로 승격 (2026-10-15).
# 동작:
#   - origin fetch (수초 · 백그라운드)
#   - behind > 0 → 자동 rebase pull (stash → rebase → pop)
#   - conflict 가 history.md 뿐이면 --theirs 로 자동 해결 (chore(auto) 자동 생성이라 손실 없음)
#   - 다른 파일 conflict 면 abort + 알림만 (사용자 결정)
# 안전장치: push 는 안 함. pull 만.
# R375 79차 P0 (2026-12-04):
#   ① 작업 트리 단위 상호 배제 — 두 훅(시작·프롬프트)의 별도 throttle 로는 같은 작업 트리 동시 stash/rebase 를 못 막았다 →
#      git 디렉터리의 auto-pull.lock (mkdir 원자 생성 · pid 기록 · 주인이 죽었을 때만 회수 · 12-11 cfe06603: 15분 회수 제거) · 잡혀 있으면 이번 회차 건너뜀
#   ② 사용자 변경 손실 0 — 스테이징된 변경이 있거나 merge·rebase·cherry-pick 진행 중이면 자동 pull 하지 않음 (종전 stash pop 에
#      --index 가 없어 스테이징이 풀렸다) · stash 는 이번 회차 메시지로 자기 것만 찾아 그 ref 를 --index 로 복원 · 복원 실패 = stash 보존 + 알림
#   ③ 알림 원자 인계 — 백그라운드는 알림을 이벤트마다 별도 파일(git-fetch-notice.d/*.txt · 임시 이름에 쓴 뒤 이름 바꿈)로 남기고,
#      소비자는 파일을 이름 바꿔 떼어 낸 뒤 출력·삭제 (종전: 같은 파일을 읽고 rm 하는 사이 append 된 새 알림 유실 가능)

[ -d "${CLAUDE_PROJECT_DIR:-$PWD}/plugins" ] || exit 0

PROJECT_DIR="${CLAUDE_PROJECT_DIR:-$PWD}"
THROTTLE="${GIT_FETCH_THROTTLE:-3600}"
STAMP="${GIT_FETCH_STAMP:-$PROJECT_DIR/.claude/state/last-git-fetch}"
LOG="${GIT_FETCH_LOG:-$PROJECT_DIR/.claude/logs/session-git-fetch.log}"
TAG="${GIT_FETCH_TAG:-}"
mkdir -p "$PROJECT_DIR/.claude/logs" "$PROJECT_DIR/.claude/state"

NOTICE="$PROJECT_DIR/.claude/state/git-fetch-notice.txt"          # 옛 단일 파일 (호환 · 소비만)
NOTICE_D="$PROJECT_DIR/.claude/state/git-fetch-notice.d"
_consume() {   # $1 = 알림 파일 — 떼어 낸 뒤 출력 (떼어 내기 실패 = 다른 쪽이 쓰는 중 → 다음 회차)
  local f="$1" t="$1.taking.$$"
  [ -s "$f" ] || return 0
  mv -f "$f" "$t" 2>/dev/null || return 0
  while IFS= read -r _line || [ -n "$_line" ]; do printf '%s\n' "$_line"; done < "$t"
  rm -f "$t"
}
_consume "$NOTICE"
if [ -d "$NOTICE_D" ]; then
  for _f in "$NOTICE_D"/*.txt; do [ -e "$_f" ] && _consume "$_f"; done
fi

NOW=$(date +%s)
if [ -f "$STAMP" ]; then
  LAST=$(cat "$STAMP" 2>/dev/null || echo 0)
  case "$LAST" in ''|*[!0-9]*) LAST=0 ;; esac
  AGE=$((NOW - LAST))
  if [ "$AGE" -lt "$THROTTLE" ]; then
    exit 0
  fi
fi

cd "$PROJECT_DIR" 2>/dev/null || exit 0

# 백그라운드 (세션 시작 지연 X)
(
  TS=$(date '+%Y-%m-%d %H:%M:%S')
  _NSEQ=0
  _notice() {   # 알림 1건 = 파일 1개 (임시 이름 → 이름 바꿈 · 소비자와 경합 없음 · 회차 안 순번으로 서로 덮지 않음)
    mkdir -p "$NOTICE_D" 2>/dev/null
    _NSEQ=$((_NSEQ + 1))
    local name="$NOW-$BASHPID-$_NSEQ"
    local tmp="$NOTICE_D/.$name.tmp"
    printf '%s\n' "$@" > "$tmp" && mv -f "$tmp" "$NOTICE_D/$name.txt"
  }
  GITDIR=$(git rev-parse --absolute-git-dir 2>/dev/null) || exit 0
  LOCK="$GITDIR/auto-pull.lock"
  if ! mkdir "$LOCK" 2>/dev/null; then
    OWNER=$(cat "$LOCK/pid" 2>/dev/null)
    LAGE=$(( NOW - $(stat -c %Y "$LOCK" 2>/dev/null || echo "$NOW") ))
    # R375 cfe06603 (12-11): 종전 «15분 지나면 회수» 는 주인이 살아 있어도(fetch 가 멈춘 채) 잠금을 뺏어 같은 작업 트리에서
    #   stash·rebase 가 동시에 돌 수 있었다 → 주인이 죽었을 때만 회수 · pid 를 쓰기 전에 죽은 경우(pid 없음)만 나이로 판단(60초)
    if { [ -n "$OWNER" ] && ! kill -0 "$OWNER" 2>/dev/null; } || { [ -z "$OWNER" ] && [ "$LAGE" -gt 60 ]; }; then
      rm -rf "$LOCK" 2>/dev/null
      mkdir "$LOCK" 2>/dev/null || { echo "[$TS] SKIP_LOCKED${TAG:+ $TAG} 다른 자동 pull 진행 중" >> "$LOG"; exit 0; }
    else
      echo "[$TS] SKIP_LOCKED${TAG:+ $TAG} 다른 자동 pull 진행 중 (pid ${OWNER:-?})" >> "$LOG"
      exit 0
    fi
  fi
  echo "$BASHPID" > "$LOCK/pid" 2>/dev/null
  trap '[ "$(cat "$LOCK/pid" 2>/dev/null)" = "$BASHPID" ] && rm -rf "$LOCK" 2>/dev/null' EXIT   # 자기 잠금만 지움 (cfe06603)
  # 네트워크 정지 대비 (cfe06603): 인증 창 대기 X · 1분 동안 초당 1KB 미만이면 git 이 스스로 중단 (rebase 도중 강제 종료하지 않게 kill 대신 이 방식)
  export GIT_TERMINAL_PROMPT=0
  NETCFG="-c http.lowSpeedLimit=1000 -c http.lowSpeedTime=60"

  # R589 리뷰 1번 (11-25): fetch 실패·브랜치 미확인·역사 불일치를 «뒤처짐 0 = 정상 무변경» 과 구별해 기록한다
  if ! timeout 180 git $NETCFG fetch origin 2>/dev/null; then
    echo "[$TS] FETCH_FAIL${TAG:+ $TAG} origin fetch 실패 — 비교 안 함 (다음 주기 재시도)" >> "$LOG"
    exit 0
  fi
  echo "$NOW" > "$STAMP"
  # 원격 기본 브랜치 = origin/HEAD 만 (main·master 추측 X · 없으면 BLOCKED · lottoclaude 는 master 라 main 고정으로는 늘 0 이었다)
  REF=$(git symbolic-ref -q --short refs/remotes/origin/HEAD 2>/dev/null)
  if [ -z "$REF" ] || ! git rev-parse -q --verify "$REF^{commit}" >/dev/null 2>&1; then
    echo "[$TS] BLOCKED 원격 기본 브랜치 미확인 (origin/HEAD 없음 · git remote set-head origin -a) — 자동 pull 안 함" >> "$LOG"
    exit 0
  fi
  #   공통 조상이 없으면(로컬 역사가 다시 쓰인 저장소) 자동 pull 하지 않는다 — 남의 역사를 끌어오면 작업 트리가 깨진다
  if ! git merge-base HEAD "$REF" >/dev/null 2>&1; then
    echo "[$TS] SKIP_UNRELATED HEAD 와 $REF 공통 조상 없음 — 자동 pull 안 함" >> "$LOG"
    exit 0
  fi
  BEHIND=$(git rev-list --count HEAD.."$REF" 2>/dev/null || echo 0)
  AHEAD=$(git rev-list --count "$REF"..HEAD 2>/dev/null || echo 0)

  if [ "$BEHIND" -eq 0 ]; then
    exit 0
  fi

  # ② 진행 중 작업·스테이징 보호 — 자동 pull 하지 않고 알림만
  for _st in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-merge rebase-apply; do
    if [ -e "$GITDIR/$_st" ]; then
      echo "[$TS] SKIP_IN_PROGRESS${TAG:+ $TAG} $_st 진행 중 · behind=$BEHIND" >> "$LOG"
      _notice "" "[GIT] ($TS) 원격에 새 커밋 $BEHIND건 · 진행 중 작업($_st)이 있어 자동 pull 안 함"
      exit 0
    fi
  done
  if ! git diff --cached --quiet 2>/dev/null; then
    echo "[$TS] SKIP_STAGED${TAG:+ $TAG} 스테이징된 변경 있음 · behind=$BEHIND" >> "$LOG"
    _notice "" "[GIT] ($TS) 원격에 새 커밋 $BEHIND건 · 스테이징된 변경이 있어 자동 pull 안 함 (커밋 후 다음 주기에)"
    exit 0
  fi

  # ③ 미커밋 변경 파일을 원격도 바꿨으면 자동 pull 하지 않는다 (2026-12-05 R375 · 04:01 실측: guide.txt 겹침으로
  #    stash pop 실패 → 작업 트리가 변경 없는 새 HEAD 로 남아 진행 중 세션의 수정·시험 대상이 통째로 사라짐 · 보관은 유지됐지만 세션은 모름)
  #    R375 리뷰(cb70a05a 검토): 줄 파싱(cut/sed ' -> ')은 rename 원본 누락·이름에 ' -> ' 포함·따옴표 처리·조회 실패=빈 출력 문제
  #    → NUL 구분(-z)으로 양쪽 경로(rename 은 새·원래 이름 둘 다) · 원격 쪽 --no-renames(지운 원래 이름도 포함) · 조회 실패 = pull 안 함
  _ovf="$GITDIR/auto-pull-overlap.$BASHPID"
  if ! git status --porcelain=v1 -z --untracked-files=all > "$_ovf.st" 2>/dev/null \
     || ! git diff --name-only --no-renames -z HEAD "$REF" > "$_ovf.up" 2>/dev/null; then
    rm -f "$_ovf.st" "$_ovf.up"
    echo "[$TS] SKIP_QUERY_FAIL${TAG:+ $TAG} 미커밋·원격 변경 목록 조회 실패 · behind=$BEHIND — 자동 pull 안 함" >> "$LOG"
    _notice "" "[GIT] ($TS) 원격에 새 커밋 $BEHIND건 · 변경 목록 조회 실패로 자동 pull 안 함"
    exit 0
  fi
  declare -A _UP=()
  while IFS= read -r -d '' _p; do _UP["$_p"]=1; done < "$_ovf.up"
  _ov=""
  _next_is_orig=0
  while IFS= read -r -d '' _rec; do
    if [ "$_next_is_orig" = 1 ]; then _p="$_rec"; _next_is_orig=0
    else
      _p="${_rec:3}"
      case "${_rec:0:1}${_rec:1:1}" in R*|C*|?R|?C) _next_is_orig=1 ;; esac
    fi
    if [ -n "$_p" ] && [ -n "${_UP[$_p]:-}" ]; then _ov="$_ov$_p "; fi
  done < "$_ovf.st"
  rm -f "$_ovf.st" "$_ovf.up"
  _ov=$(printf '%s' "$_ov" | cut -c1-300)
  if [ -n "$_ov" ]; then
    echo "[$TS] SKIP_OVERLAP${TAG:+ $TAG} 미커밋 변경과 원격 변경이 같은 파일 ($_ov) · behind=$BEHIND — 자동 pull 안 함" >> "$LOG"
    _notice "" "[GIT] ($TS) 원격에 새 커밋 $BEHIND건 · 미커밋 변경 파일($_ov)을 원격도 바꿔 자동 pull 안 함 (커밋 후 병합)"
    exit 0
  fi

  # 자동 pull 시도 (B안 승격)
  STASH_MSG="auto-pull${TAG:+-$TAG}-$NOW-$BASHPID"
  STASH_REF=""
  if [ -n "$(git status --porcelain 2>/dev/null)" ]; then
    if git stash push -u -m "$STASH_MSG" >/dev/null 2>&1; then
      # 이번 회차 메시지로 자기 stash 만 찾는다 (다른 stash 를 꺼내지 않게)
      STASH_REF=$(git stash list --format='%gd %gs' 2>/dev/null | awk -v m="$STASH_MSG" 'index($0, m) {print $1; exit}')
      if [ -z "$STASH_REF" ]; then
        echo "[$TS] STASH_UNKNOWN${TAG:+ $TAG} stash 는 됐으나 ref 확인 불가 — pull 안 함" >> "$LOG"
        _notice "" "[GIT] ($TS) 자동 pull 중단 — 임시 보관(stash '$STASH_MSG') ref 확인 불가 · git stash list 로 확인"
        exit 0
      fi
    else
      echo "[$TS] STASH_FAIL${TAG:+ $TAG} 변경 임시 보관 실패 — pull 안 함" >> "$LOG"
      exit 0
    fi
  fi

  if git $NETCFG pull --rebase origin "${REF#origin/}" >/dev/null 2>&1; then
    PULL_RC=0
  else
    # conflict 또는 rebase 실패
    PULL_RC=1
    # history.md 만 conflict 면 --theirs 로 자동 해결 (chore 자동 생성 손실 없음)
    CONFLICTS=$(git diff --name-only --diff-filter=U 2>/dev/null)
    if [ "$CONFLICTS" = "docs/deploy-history/history.md" ]; then
      git checkout --theirs docs/deploy-history/history.md 2>/dev/null
      git add docs/deploy-history/history.md 2>/dev/null
      if git rebase --continue >/dev/null 2>&1; then
        PULL_RC=0
      else
        git rebase --abort 2>/dev/null
      fi
    else
      # 다른 파일 conflict → abort + 알림만
      git rebase --abort 2>/dev/null
    fi
  fi

  # stash 복원 — 자기 ref 를 --index 로 (스테이징까지 원래대로) · 실패 = 보관 유지 + 알림 (자동 버리기 X)
  RESTORE=""
  if [ -n "$STASH_REF" ]; then
    if git stash pop --index "$STASH_REF" >/dev/null 2>&1; then
      RESTORE="ok"
    else
      git reset -q --merge 2>/dev/null
      RESTORE="kept"
      echo "[$TS] RESTORE_FAIL${TAG:+ $TAG} 임시 보관 복원 실패 — $STASH_REF ($STASH_MSG) 보관 유지" >> "$LOG"
      _notice "" "[GIT] ($TS) 자동 pull 뒤 변경 복원 실패 — 임시 보관 '$STASH_MSG' 그대로 둠 (git stash list · git stash pop --index 로 복원)"
    fi
  fi

  if [ "$PULL_RC" -eq 0 ]; then
    echo "[$TS] auto-pulled${TAG:+ $TAG} behind=$BEHIND ahead=$AHEAD${RESTORE:+ restore=$RESTORE}" >> "$LOG"
    _notice "" "[GIT] ($TS) 다른 세션 push $BEHIND건 자동 pull 완료${TAG:+ ($TAG)}" "$(git log --oneline -"$BEHIND" 2>/dev/null | sed 's/^/  - /')"
  else
    echo "[$TS] auto-pull FAILED${TAG:+ $TAG} behind=$BEHIND (conflict beyond history.md)" >> "$LOG"
    _notice "" "[GIT] ($TS) 자동 pull 실패 (history.md 외 conflict) · behind=$BEHIND · 수동 pull 필요"
  fi
) </dev/null >/dev/null 2>&1 &

exit 0
