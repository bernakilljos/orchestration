#!/usr/bin/env bash
# Codex / Gemini 호출 전후를 비교해 그 사이 바뀐 파일만 커밋하고, 바뀐 것이 없으면 거짓 완료로 기록한다.
# 사용:
#   pre  <task-slug>     -> 호출 직전 작업 폴더 상태 저장
#   post <task-slug>     -> 호출 뒤 비교 → 그 사이 바뀐 파일만 커밋 (pre 때 이미 미커밋이던 파일을 작업이 건드렸으면 그 파일은 커밋하지 않고 unclear)
# 결과(<slug>.status): ok · halluc(변경 0) · unclear(사람이 확인할 것이 남음) · commit-failed · no-pre  (ok·halluc 만 종료 코드 0)
# 한계: 폴더 전체를 비교하므로 pre 와 post 사이에 다른 작업이 바꾼 파일도 함께 커밋된다 — 같은 폴더에서 동시에 쓰지 않는다. ignore 된 결과물은 보지 않는다.
# 12-29: 종전엔 커밋이 거부돼도 ok 로 적었고, git add -A 로 다른 작업의 파일까지 스테이징했다.
set -u
cd "$(dirname "$0")/../../.." || exit 1   # plugins/exec_orch/hooks -> repo root

MODE="${1:-}"
SLUG="${2:-unknown}"
STATE_DIR=".claude/state/codex-verify"
case "$SLUG" in
  ""|.*|*/*|*\\*) echo "[VERIFY] [FAIL] 작업 이름에 / \\ 나 맨 앞 점은 쓸 수 없음: ${SLUG}"; exit 1 ;;
esac
mkdir -p "$STATE_DIR"

finish() {   # 상태 · 종료 코드 · 안내
  echo "$1" > "$STATE_DIR/${SLUG}.status" || { echo "[VERIFY] [FAIL] ${SLUG}: 결과($1)를 기록하지 못함"; exit 1; }
  # 끝난 기록은 다시 쓰지 않는다 — 남기면 post 를 한 번 더 부를 때 그 뒤의 무관한 변경이 이 작업으로 커밋된다
  case "$1" in ok|halluc|unclear) rm -f "$STATE_DIR/${SLUG}.pre_tree" "$STATE_DIR/${SLUG}.pre_state" "$STATE_DIR/${SLUG}.pre_head" ;; esac
  echo "[VERIFY] $3"
  exit "$2"
}

# 작업 폴더 전체(추적 안 된 파일 포함 · ignore 제외)를 비교용 임시 색인으로 묶어 tree 번호를 낸다 — 실제 색인은 건드리지 않고, 이 색인으로 커밋하지 않음
# 병합·되돌리기·리베이스 도중인가 — 이때 커밋하면 사용자가 하던 병합이 이 작업 이름으로 확정된다
in_progress() {
  for r in MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD; do git rev-parse -q --verify "$r" >/dev/null 2>&1 && return 0; done
  [ -d "$(git rev-parse --git-path rebase-merge)" ] || [ -d "$(git rev-parse --git-path rebase-apply)" ]
}

# 내용(tree)이 같아도 달라지는 것 — 하위 모듈 안의 변경, 실행 권한
state_id() ( set -o pipefail; git status --porcelain=v2 -z --ignore-submodules=none 2>/dev/null | git hash-object --stdin 2>/dev/null )

snapshot() (
  idx="$(mktemp)" || exit 1
  trap 'rm -f "$idx" "$idx.lock"' EXIT
  cp -p "$(git rev-parse --git-path index)" "$idx" 2>/dev/null || rm -f "$idx"      # 실제 색인의 파일 시각을 써서 안 바뀐 파일을 다시 읽지 않음 · -p: 색인 시각까지 옮겨야 같은 초에 고친 파일을 git 이 다시 확인한다
  export GIT_INDEX_FILE="$idx"
  { [ -f "$idx" ] || git read-tree HEAD 2>/dev/null; } && { git check-ignore -q "$STATE_DIR" 2>/dev/null && git add -A . 2>/dev/null || git add -A -- . ":(exclude)$STATE_DIR" 2>/dev/null; } &&
    git write-tree 2>/dev/null
)

if [ "$MODE" = "pre" ]; then
  rm -f "$STATE_DIR/${SLUG}.pre_tree" "$STATE_DIR/${SLUG}.pre_state" "$STATE_DIR/${SLUG}.pre_head" "$STATE_DIR/${SLUG}.status"
  TREE="$(snapshot)" && [ -n "$TREE" ] || finish no-pre 1 "[FAIL] ${SLUG}: 호출 전 상태를 저장하지 못함"
  { state_id > "$STATE_DIR/${SLUG}.pre_state" && git rev-parse -q --verify HEAD > "$STATE_DIR/${SLUG}.pre_head" && echo "$TREE" > "$STATE_DIR/${SLUG}.pre_tree"; } ||
    finish no-pre 1 "[FAIL] ${SLUG}: 호출 전 상태를 저장하지 못함"
  exit 0
fi

if [ "$MODE" = "post" ]; then
  PRE="$(cat "$STATE_DIR/${SLUG}.pre_tree" 2>/dev/null)"
  PRE_HEAD="$(cat "$STATE_DIR/${SLUG}.pre_head" 2>/dev/null)"
  { [ -n "$PRE" ] && [ -n "$PRE_HEAD" ] && git cat-file -e "$PRE" 2>/dev/null && git cat-file -e "$PRE_HEAD" 2>/dev/null; } ||
    finish no-pre 1 "[FAIL] ${SLUG}: 호출 전 기록(pre)이 없어 무엇이 바뀌었는지 알 수 없음 — 커밋하지 않음"
  POST="$(snapshot)" && [ -n "$POST" ] || finish commit-failed 1 "[FAIL] ${SLUG}: 호출 뒤 상태를 읽지 못함 — 커밋하지 않음"
  in_progress && finish commit-failed 1 "[FAIL] ${SLUG}: 병합·되돌리기·리베이스가 진행 중 — 끝낸 뒤 post 를 다시 실행"
  if [ "$PRE" = "$POST" ]; then
    [ "$(state_id)" = "$(cat "$STATE_DIR/${SLUG}.pre_state" 2>/dev/null)" ] ||
      finish unclear 1 "[FAIL] ${SLUG}: 파일 내용은 같지만 git 상태가 달라짐(하위 모듈·실행 권한·스테이징) — git status 로 직접 확인"
    # 빈 커밋은 스테이징된 것이 없을 때만 (있으면 남의 스테이징이 이 이름으로 커밋된다)
    git diff --cached --quiet 2>/dev/null && git commit --allow-empty -m "codex: ${SLUG} [HALLUCINATION] no changes" >/dev/null 2>&1
    finish halluc 0 "[HALLUCINATION] ${SLUG}: changed=0 (codex 보고 거짓 가능성)"
  fi
  git merge-base --is-ancestor "$PRE_HEAD" HEAD 2>/dev/null ||
    finish unclear 1 "[FAIL] ${SLUG}: 호출 전 커밋($(printf '%.8s' "$PRE_HEAD"))이 지금 이력에 없음(reset·amend·브랜치 이동) — 커밋하지 않음, git reflog 로 직접 확인"
  STAT="$(git diff --stat "$PRE" "$POST" | tail -1)"
  LIST="$(mktemp)"
  MIXED="$(mktemp)"
  trap 'rm -f "$LIST" "$MIXED"' EXIT
  # 그 사이 바뀌었고 아직 커밋되지 않은 파일 (Codex 가 스스로 커밋한 것은 빠진다)
  set -o pipefail
  LC_ALL=C comm -z -12 <(git diff --relative --name-only --no-renames -z "$PRE" "$POST" | LC_ALL=C sort -z) \
    <(git diff --relative --name-only --no-renames -z HEAD "$POST" | LC_ALL=C sort -z) > "$LIST" || finish commit-failed 1 "[FAIL] ${SLUG}: 바뀐 파일 목록을 만들지 못함 — 커밋하지 않음"
  # pre 때 이미 미커밋이던 파일을 작업이 고치거나 지우거나 되돌림 = 사용자가 하던 일과 섞였다 → 커밋에서 빼고 알린다
  LC_ALL=C comm -z -12 <(git diff --relative --name-only --no-renames -z "$PRE_HEAD" "$PRE" | LC_ALL=C sort -z) \
    <(git diff --relative --name-only --no-renames -z "$PRE" "$POST" | LC_ALL=C sort -z) > "$MIXED" || finish commit-failed 1 "[FAIL] ${SLUG}: 섞인 파일을 확인하지 못함 — 커밋하지 않음"
  if [ -s "$MIXED" ]; then
    PICK="$(mktemp)"
    LC_ALL=C comm -z -23 "$LIST" "$MIXED" > "$PICK" && mv -f "$PICK" "$LIST" ||
      finish commit-failed 1 "[FAIL] ${SLUG}: 섞인 파일을 커밋 목록에서 빼지 못함 — 커밋하지 않음"
  elif [ ! -s "$LIST" ] && [ "$(git rev-parse -q --verify HEAD)" = "$PRE_HEAD" ]; then
    finish unclear 1 "[FAIL] ${SLUG}: 바뀐 것은 있으나 커밋할 파일이 없음 — git status 로 직접 확인"
  fi
  if [ -s "$LIST" ]; then
    # 파일이 같은 이름의 폴더로 바뀐 경로는 commit 이 받지 않는다 — 폴더 안의 새 파일을 커밋하면 옛 파일은 함께 빠진다
    PICK="$(mktemp)"
    while IFS= read -r -d '' f; do
      if [ -L "$f" ] || [ ! -d "$f" ] || [ -e "$f/.git" ]; then printf '%s\0' "$f"; fi
    done < "$LIST" > "$PICK"
    mv -f "$PICK" "$LIST"
    [ -s "$LIST" ] || finish commit-failed 1 "[FAIL] ${SLUG}: 파일이 빈 폴더로 바뀜 — 커밋할 파일이 없어 직접 확인 필요"
    # 색인에 없는 새 파일만 이름을 올린다(add -N) — 내용은 commit --only 가 작업 폴더에서 읽고, 커밋이 거부되면 이름만 도로 내려 남는 스테이징이 없다
    ADD="$(mktemp)"
    trap 'rm -f "$LIST" "$MIXED" "$ADD"' EXIT
    LC_ALL=C comm -z -23 "$LIST" <(git ls-files -z | LC_ALL=C sort -z -u) | while IFS= read -r -d '' f; do
      if [ -L "$f" ] || [ -f "$f" ] || [ -e "$f/.git" ]; then printf '%s\0' "$f"; fi
    done > "$ADD"
    OUT="$({ [ ! -s "$ADD" ] || git --literal-pathspecs add -N --pathspec-from-file="$ADD" --pathspec-file-nul; } 2>&1 &&
      git --literal-pathspecs commit --only --pathspec-from-file="$LIST" --pathspec-file-nul -m "codex: ${SLUG} [auto-verify]

Actual changes:
${STAT}
" 2>&1)" || {
      [ ! -s "$ADD" ] || git --literal-pathspecs reset -q --pathspec-from-file="$ADD" --pathspec-file-nul >/dev/null 2>&1
      finish commit-failed 1 "[FAIL] ${SLUG}: 변경은 있으나 커밋되지 않음 — $(printf '%s' "$OUT" | tail -3 | tr '\n' ' ')"
    }
  fi
  [ ! -s "$MIXED" ] ||
    finish unclear 1 "[FAIL] ${SLUG}: 작업 전부터 미커밋이던 파일을 작업이 바꿈 — 여기서는 커밋하지 않음(작업이 스스로 커밋했을 수 있음), 직접 확인: $(tr '\0' ' ' < "$MIXED" | cut -c1-300)"
  finish ok 0 "[OK] ${SLUG}: ${STAT}"
fi

echo "[VERIFY] mode required: pre|post"
exit 1
