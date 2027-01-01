#!/usr/bin/env bash
# 오염 파일 자동 정리 — Windows redirect 잔재 + nested 폴더 + 3일+ 임시
# 호출: SessionStart hook 또는 cron 또는 수동
# 로그: .claude/logs/cleanup-pollution.log
set -e

PROJECT_ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
LOG_DIR="$PROJECT_ROOT/.claude/logs"
LOG="$LOG_DIR/cleanup-pollution.log"
mkdir -p "$LOG_DIR"
# 12-24: 마지막 실행 표식 — Stop 경로(auto-save-next-actions.sh)가 24시간 넘게 정리가 없을 때만 1번 띄우는 기준
#   (compact 로만 이어지는 세션은 SessionStart 정리 묶음 startup|resume|clear 가 안 돈다 · 12-22 13:29 뒤 0회 실측)
: > "$PROJECT_ROOT/.claude/state/cleanup-pollution.stamp" 2>/dev/null || true

NOW="$(date '+%Y-%m-%d %H:%M:%S')"
REMOVED=0

log() {
  echo "[$NOW] $1" >> "$LOG"
  REMOVED=$((REMOVED + 1))
}

# 1. nul/NUL 파일 (Windows `2>nul` 잔재) — 즉시 삭제
for f in "$PROJECT_ROOT/nul" "$PROJECT_ROOT/NUL"; do
  if [ -f "$f" ]; then
    rm -f "$f" && log "nul redirect: $f"
  fi
done
# 하위 디렉토리도 (maxdepth 4)
find "$PROJECT_ROOT" -maxdepth 4 -type f \( -name "nul" -o -name "NUL" \) 2>/dev/null | while read -r f; do
  rm -f "$f" && log "nul redirect: $f"
done

# 2. nested .claude/.claude/ (PROJECT_ROOT 계산 버그 잔재) — 즉시
if [ -d "$PROJECT_ROOT/.claude/.claude" ]; then
  rm -rf "$PROJECT_ROOT/.claude/.claude" && log "nested .claude/.claude/"
fi

# 2b. 하위 폴더에 생긴 .claude/ — 훅·statusline 이 cd 한 폴더(pwd)를 루트로 착각해 만든 잔재(10-26 nextjs/src/app/pet 등 9곳).
#     아래 이름의 파일만 든 폴더만 지운다 — 다른 파일이 있으면 그대로 두고 로그만.
#     12-25: 종전엔 .claude/ 아래를 통째로 빼서 .claude/scripts/.claude·.claude/scripts/tests/.claude (상태줄 진단 사본) 가 남았다
#       → 빼는 곳을 작업 폴더(worktrees)·백업(backups)·수리 사본(.repair-sandbox)·받아 둔 외부 저장소(voltagent-clone)로 좁히고 진단 사본 이름 2개를 허용
find "$PROJECT_ROOT" -mindepth 2 -maxdepth 7 -type d -name .claude   -not -path "*/node_modules/*" -not -path "*/.git/*" \
  -not -path "$PROJECT_ROOT/.claude/worktrees/*" -not -path "$PROJECT_ROOT/.claude/backups/*" -not -path "$PROJECT_ROOT/.repair-sandbox/*" -not -path "$PROJECT_ROOT/.claude/state/voltagent-clone/*" \
  -not -path "$PROJECT_ROOT/.claude/.claude" 2>/dev/null | while read -r d; do
  other=$(find "$d" -type f ! -name token-usage.jsonl ! -name audit-bat-lines.stamp ! -name statusline-stdin.json ! -name current-tasks.json \
    ! -name last-statusline.txt ! -name last-statusline-cols.txt \
    ! -name 'gate-isolated*.lock' ! -name 'gate-isolated*.running.json' ! -name gate-reuse.log 2>/dev/null | head -1)
  #   12-25: 게이트를 옵션 인자로 돌려 생긴 kit 루트 --help/.claude(12-08 · 원인은 12-10 gate-isolated.py:1209 에서 차단) 잔재 = 게이트 표식·잠금·재사용 로그만
  if [ -z "$other" ]; then
    find "$d" -depth -delete 2>/dev/null && log "stray .claude/: ${d#$PROJECT_ROOT/}"
  else
    log "stray .claude/ 남김(다른 파일 있음): ${d#$PROJECT_ROOT/}"
  fi
done

# 2c. 12-26 결함 점검 영역 0: LOCALAPPDATA 없이 프로젝트 루트에서 PowerShell 이 돌면 모듈 분석 캐시를
#     <루트>/Microsoft/Windows/PowerShell/ModuleAnalysisCache 에 쓴다 → 그 캐시 파일만 든 Microsoft/ 일 때만 지운다
#     (다른 파일이 하나라도 있으면 프로젝트 자산일 수 있어 그대로 두고 로그만)
if [ -d "$PROJECT_ROOT/Microsoft" ]; then
  _ms_other=$(find "$PROJECT_ROOT/Microsoft" -type f ! -path "$PROJECT_ROOT/Microsoft/Windows/PowerShell/ModuleAnalysisCache" 2>/dev/null | head -1)
  if [ -z "$_ms_other" ] && [ -f "$PROJECT_ROOT/Microsoft/Windows/PowerShell/ModuleAnalysisCache" ]; then
    find "$PROJECT_ROOT/Microsoft" -depth -delete 2>/dev/null && log "stray PowerShell cache: Microsoft/"
  fi
fi

# 3. 3일+ 임시 파일 (*.bak / *.orig / *.tmp / *.swp / *~)
DAYS=3
find "$PROJECT_ROOT" -maxdepth 5 -type f \
  \( -name "*.bak" -o -name "*.orig" -o -name "*.tmp" -o -name "*.swp" -o -name "*~" \) \
  -not -path "*/node_modules/*" -not -path "*/.git/*" \
  -not -path "*/.repair-sandbox/*" -not -path "*/.claude/tasks/*" -not -path "*/integrity-baseline/*" \
  -not -path "*/.claude/state/*" -not -path "*/.ai-collab/*" -not -path "*/.claude/backups/*" -not -path "*/.claude/logs/*" \
  ! -iname "*approval*" ! -iname "*audit*" ! -iname "*ledger*" ! -iname "*recover*" \
  -mtime +$DAYS 2>/dev/null | while read -r f; do
  # 2026-11-04 감사: sandbox 증거·미완료 작업·무결성 기준선 안의 파일은 확장자가 같아도 보존
  # R375 c7b4fec5 (12-12 독립 판정): 원장·복구 경로(state·.ai-collab·backups·logs)와 승인·감사·원장·복구 이름(5절과 같은 규칙)은
  #   확장자·나이만으로 지우지 않는다 · state 안 원자적 쓰기 잔재 *.tmp 는 기존 8절 규칙(3일+)이 그대로 맡음
  rm -f "$f" && log "3일+ 임시: $f"
done

# 4. docs/screens/_*.log 3일+ (작업 완료 후 잔재)
find "$PROJECT_ROOT/docs/screens" -maxdepth 1 -type f -name "_*.log" -mtime +$DAYS 2>/dev/null | while read -r f; do
  rm -f "$f" && log "screens log 3일+: $f"
done

# 5. .claude/logs/*.log — 일반 로그 2달력월 보존 (KST 기준 · R375 12-05 사용자 합의 26 · 종전 14일)
#    기준 = KST 오늘에서 2개월 전 날짜 0시 · 그보다 오래 안 바뀐 일반 로그만 · 승인·감사·원장·복구 증거 로그는 제외 ·
#    날짜 계산 실패 = 아무것도 지우지 않음 (보존 쪽)
LOG_CUTOFF="$(TZ=KST-9 date -d '2 months ago' '+%Y-%m-%d 00:00:00' 2>/dev/null || true)"
if [ -n "$LOG_CUTOFF" ]; then
  find "$PROJECT_ROOT/.claude/logs" -maxdepth 2 -type f -name "*.log" ! -newermt "$LOG_CUTOFF" \
    ! -iname "*approval*" ! -iname "*audit*" ! -iname "*ledger*" ! -iname "*recover*" 2>/dev/null | while read -r f; do
    rm -f "$f" && log "logs 2개월+ (KST $LOG_CUTOFF 이전): $f"
  done
fi

# 6. .claude/tasks/done/ 30일+ 완료 task
find "$PROJECT_ROOT/.claude/tasks/done" -maxdepth 2 -type f -mtime +30 2>/dev/null | while read -r f; do
  rm -f "$f" && log "done task 30일+: $f"
done

# 7. claude tool result 임시파일 (사용자 cache 안) 7일+
PROJ_SLUG=$(printf '%s' "$(cygpath -w "$PROJECT_ROOT" 2>/dev/null || echo "$PROJECT_ROOT")" | sed 's/[^A-Za-z0-9]/-/g')   # 프로젝트 위치로 동적 계산
# R375 12-10: 실제 위치는 <설정 폴더>/projects/<slug>/<세션>/tool-results (종전 경로엔 파일 0개) ·
#   사용 중 세션 판정이 없어 여기서는 7일+ 후보 수만 기록하고 지우지 않는다
PROJ_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}/projects/$PROJ_SLUG"
if [ -d "$PROJ_DIR" ]; then
  TR_OLD=$(find "$PROJ_DIR" -mindepth 3 -maxdepth 4 -type f -path "*/tool-results/*" -mtime +7 2>/dev/null | wc -l | tr -d ' ')
  [ "${TR_OLD:-0}" -gt 0 ] && log "tool-results 7일+ 후보 ${TR_OLD}개 (삭제 안 함)"
fi

# 8. [신규] 3일+ 미완료 task·lock·state tmp 요약 (미완료 작업은 보존 · 죽은 pid 의 lock 만 삭제)
STALE_SUMMARY="$PROJECT_ROOT/.claude/state/cleanup-summary-$(date +%Y%m%d).md"
STALE_FOUND=0
STALE_HEADER_WRITTEN=0
write_stale_header() {
  if [ "$STALE_HEADER_WRITTEN" = "0" ]; then
    {
      echo "# 쓰레기 데이터 정리 요약 ($(date +%Y-%m-%d))"
      echo ""
      echo "3일+ 지난 미완료 task·lock·tmp 파일 요약 · 미완료 작업은 보존 (자동 삭제 X) · 종료된 pid 의 lock 만 삭제."
      echo "복원 필요 시 이 파일 참고 (30일 보존)."
      echo ""
      echo "| 경로 | 크기 | 수정일 | 첫 줄 |"
      echo "|---|---|---|---|"
    } > "$STALE_SUMMARY"
    STALE_HEADER_WRITTEN=1
  fi
}
# 대상: pending·in_progress·locks·state 안 *.tmp·*.lock-test
# 2026-11-04 감사 P0: 미완료 작업(pending·in_progress)은 3일 지났다는 것만으로 지우지 않는다 — 요약에 후보로만 남긴다.
# lock 은 기록된 pid 가 더 이상 없을 때만 지운다 (file-locking-policy.md · pid 없거나 살아 있으면 보존).
_pid_alive() {
  [ -n "$1" ] || return 0
  tasklist //FI "PID eq $1" 2>/dev/null | grep -q " $1 " && return 0
  kill -0 "$1" 2>/dev/null
}
for sub in "tasks/pending" "tasks/in_progress" "tasks/locks"; do
  # process substitution: 헤더 플래그·건수가 서브셸에 갇혀 두 번째 폴더가 요약을 덮어쓰던 것 방지
  while read -r f; do
    write_stale_header
    SIZE=$(stat -c "%s" "$f" 2>/dev/null || echo "?")
    MTIME=$(stat -c "%y" "$f" 2>/dev/null | cut -d'.' -f1 || echo "?")
    FIRST=$(head -1 "$f" 2>/dev/null | tr '\n' ' ' | cut -c1-80 || echo "")
    REL="${f#$PROJECT_ROOT/}"
    ACTION="보존 (미완료 작업 · 자동 삭제 안 함)"
    if [ "$sub" = "tasks/locks" ]; then
      LPID=$(grep -o '"pid"[^0-9]*[0-9]*' "$f" 2>/dev/null | grep -o '[0-9]*$' || true)   # pid 없으면 빈 값 (set -e 종료 방지)
      if [ -n "$LPID" ] && ! _pid_alive "$LPID"; then
        rm -f "$f" && ACTION="삭제 (pid $LPID 종료됨)" && log "stale lock (pid $LPID dead): $f"
      else
        ACTION="보존 (pid ${LPID:-없음} · 소유자 확인 불가 또는 실행 중)"
      fi
    fi
    echo "| \`$REL\` | ${SIZE}B | $MTIME | ${FIRST//|/\\|} · $ACTION |" >> "$STALE_SUMMARY"
    STALE_FOUND=$((STALE_FOUND+1))
  done < <(find "$PROJECT_ROOT/.claude/$sub" -maxdepth 2 -type f -mtime +3 2>/dev/null)
done
# state 안 *.tmp·*.lock-test (3일+)
find "$PROJECT_ROOT/.claude/state" -maxdepth 2 -type f \( -name "*.tmp" -o -name "*.lock-test" \) -mtime +3 2>/dev/null | while read -r f; do
  rm -f "$f" && log "state tmp 3d+: $f"
done
# 세션별 띠 표시 자료 band-lines-<세션>.json · band-alive-<세션>.json (2일+ · 92차 세션 격리로 세션마다 생김 · 상태줄·mod 가 다시 만듦)
find "$PROJECT_ROOT/.claude/state" -maxdepth 1 -type f \( -name "band-lines-*.json" -o -name "band-alive-*.json" -o -name "stop-gate-loop-*.json" \) -mtime +2 2>/dev/null | while read -r f; do
  rm -f "$f" && log "band 세션 자료 2d+: $f"
done
# 세션별 위임 표시 delegation-display-<세션8>.json · 옛 단일 delegation-display.json (14일+ · 12-24 실측 세션 최장 3.0일 · 2일 넘는 세션 33%
#   → band 의 2일 기준이면 위임 켜짐 표시가 사라짐 · 표시 전용(보안 판정 근거 아님) · 설계 .ai-collab/evidence/R375/delegation_display_cleanup_5lines_20261224.md)
find "$PROJECT_ROOT/.claude/state" -maxdepth 1 -type f -name "delegation-display*.json" -mtime +14 2>/dev/null | while read -r f; do
  rm -f "$f" && log "위임 표시 14d+: $f"
done
# kit 시험·게이트가 임시 폴더에 만든 git 작업 폴더 3일+ (잠금 없음·미커밋 변경 0 만 · 강제 없는 git worktree remove · 그 밖은 기록만)
#   12-24 실측: 등록 22개 · 이 스크립트에 작업 폴더 규칙 0줄 · 판정 lib/worktree-cleanup.sh · 시험 test_worktree_cleanup_20261224.py
if [ -f "$PROJECT_ROOT/.claude/scripts/lib/worktree-cleanup.sh" ]; then
  # shellcheck disable=SC1091
  . "$PROJECT_ROOT/.claude/scripts/lib/worktree-cleanup.sh"
  worktree_cleanup "$PROJECT_ROOT" 3 2>/dev/null | while read -r line; do
    case "$line" in 제거*|중단된*) log "작업 폴더 $line" ;; esac   # 12-25 ④ 중단된 생성 잠금 해제도 기록
  done
fi
# cleanup-summary-*.md 자체 30일+ 삭제 (요약 파일 retention)
find "$PROJECT_ROOT/.claude/state" -maxdepth 1 -type f -name "cleanup-summary-*.md" -mtime +30 2>/dev/null | while read -r f; do
  rm -f "$f" && log "cleanup-summary 30d+: $f"
done
[ "$STALE_FOUND" -gt 0 ] && echo "[cleanup-pollution] 3일+ 미완료·lock 후보 $STALE_FOUND 건 요약 저장: ${STALE_SUMMARY#$PROJECT_ROOT/}" >&2

# 9. 빈 디렉토리 정리 (carve-out: docs/screens, plugins, .claude 보존)
# 임시 폴더만 (.claude/tasks/*/temp/ 등)
find "$PROJECT_ROOT/.claude/tasks" -maxdepth 3 -type d -empty 2>/dev/null | while read -r d; do
  rmdir "$d" 2>/dev/null && log "empty task dir: $d"
done

# 10. 쌓이는 것 규칙 정리 (2026-11-18 R297·R298 · 하루 1번) — 규칙 = .claude/config/retention.json (+ retention.local.json)
#     프로젝트·폴더 이름을 코드에 박지 않는다: 규칙 파일의 base(PROJECT·TEMP)+glob 로 판정 · base 밖은 지우지 않음
#     규칙에 없는 커진 백업·사본 폴더는 찾아서 기록만 (.claude/state/retention-report.json)
PYR="$(command -v python 2>/dev/null || command -v python3 2>/dev/null || true)"
RSTAMP="$PROJECT_ROOT/.claude/state/retention.stamp"
if [ -n "$PYR" ] && [ -f "$PROJECT_ROOT/.claude/config/retention.json" ] \
   && { [ ! -f "$RSTAMP" ] || [ -n "$(find "$RSTAMP" -mmin +1200 2>/dev/null)" ] || [ -n "${RETENTION_FORCE:-}" ]; }; then
  mkdir -p "$PROJECT_ROOT/.claude/state"
  RES="$("$PYR" -X utf8 - "$PROJECT_ROOT" <<'PYEOF' 2>>"$LOG"
import fnmatch, glob, json, os, re, shutil, subprocess, sys, tempfile, time
def _gnorm(g):   # 76차 D6: 대소문자 거름이 «dir-*/»·«./x-*» 꼴 규칙을 비교 못 해 아무것도 안 지움 → 앞 ./ 와 끝 / 를 떼고 비교
    g = g.replace("\\", "/")
    while g.startswith("./"):
        g = g[2:]
    return g.rstrip("/")
root = os.path.realpath(sys.argv[1])
bases = {"PROJECT": root, "TEMP": os.path.realpath(tempfile.gettempdir())}
rules, disc = [], {}
for name in ("retention.json", "retention.local.json"):
    try:
        d = json.load(open(os.path.join(root, ".claude", "config", name), encoding="utf-8"))
        rules += d.get("rules", [])
        disc = d.get("discover") or disc
    except (OSError, ValueError):
        pass
def inside(p, base):
    rp = os.path.realpath(p)
    return rp != base and rp.startswith(base + os.sep)
def remove(p):
    if os.path.isdir(p) and not os.path.islink(p):
        def _ro(func, q, _e):   # 12-25: 읽기 전용 파일(시험이 만든 .git/objects 등)을 풀고 다시 지움 — ignore_errors 는 조용히 남겼다
            try:
                os.chmod(q, 0o600)
                func(q)
            except OSError:
                pass
        try:
            shutil.rmtree(p, onexc=_ro)
        except TypeError:
            shutil.rmtree(p, onerror=_ro)
        except OSError:
            pass
    else:
        try:
            os.remove(p)
        except OSError:
            pass
    return not os.path.exists(p)
out, now = [], time.time()
for r in rules:
    base = bases.get(r.get("base", "PROJECT"), root)
    gone = 0
    try:
        if r.get("type") == "command":
            if r.get("if_exists") and not os.path.exists(os.path.join(root, r["if_exists"])):
                continue
            p = subprocess.run(r["cmd"], cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
            out.append("%s: 실행 rc=%s" % (r.get("name"), p.returncode))
            continue
        # 75차 #8: Windows 의 glob 은 대소문자를 가리지 않아 [a-z0-9_] 규칙이 대문자 이름(agd-ABCDEFGH)까지 지웠다 → 규칙 글자 그대로(대소문자 구분) 한 번 더 거른다
        hits = [p for p in glob.glob(os.path.join(base, r["glob"])) if inside(p, base)
                and fnmatch.fnmatchcase(os.path.relpath(p, base).replace(os.sep, "/"), _gnorm(r["glob"]))]
        if r.get("type") == "keep_newest":
            hits.sort(key=os.path.getmtime, reverse=True)
            victims = hits[int(r.get("keep", 1)):]
        elif r.get("type") == "max_age_days":
            victims = [p for p in hits if now - os.path.getmtime(p) > float(r["days"]) * 86400]
            if r.get("content_has"):
                def has(p, s=r["content_has"]):
                    try:
                        with open(p, encoding="utf-8", errors="replace") as fh:
                            return s in fh.read(4096)
                    except OSError:
                        return False
                victims = [p for p in victims if os.path.isfile(p) and has(p)]
        else:
            continue
        gone = sum(1 for p in victims if remove(p))
        if gone:
            out.append("%s: %d개 정리" % (r.get("name"), gone))
    except Exception as e:  # noqa: BLE001 — 한 규칙 실패가 다른 규칙을 막지 않게
        out.append("%s: 오류 %s" % (r.get("name"), type(e).__name__))
found = []
if disc.get("name_regex"):
    rx, skip = re.compile(disc["name_regex"]), set(disc.get("skip") or [])
    covered = [r.get("glob", "") for r in rules]
    for dp, dns, _ in os.walk(root):
        rel = os.path.relpath(dp, root).replace("\\", "/")
        depth = 0 if rel == "." else rel.count("/") + 1
        dns[:] = [x for x in dns if x not in skip and os.path.normpath(rel + "/" + x).replace(os.sep, "/") not in skip]
        if depth >= int(disc.get("max_depth", 3)):
            dns[:] = []
        for x in list(dns):
            sub = rel + "/" + x if rel != "." else x
            # 76차 D6: 규칙 있는지 판정도 대소문자 구분(삭제 쪽과 같게)
            if not rx.search(x) or any(fnmatch.fnmatchcase(sub, _gnorm(g)) or fnmatch.fnmatchcase(sub + "/x", _gnorm(g)) for g in covered):
                continue
            size = 0
            for a, _, fs in os.walk(os.path.join(dp, x)):
                for f in fs:
                    try:
                        size += os.path.getsize(os.path.join(a, f))
                    except OSError:
                        pass
            if size >= float(disc.get("min_mb", 100)) * 2 ** 20:
                found.append({"path": sub, "mb": round(size / 2 ** 20)})
            dns.remove(x)
json.dump({"at": int(now), "actions": out, "large_unruled": sorted(found, key=lambda f: -f["mb"])},
          open(os.path.join(root, ".claude", "state", "retention-report.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(" · ".join(out + ["규칙 밖 큰 폴더 %d개 (retention-report.json)" % len(found)] if found else out))
PYEOF
)" || true
  touch "$RSTAMP"
  [ -n "$RES" ] && log "retention: $RES"
fi

# 결과
if [ $REMOVED -gt 0 ]; then
  echo "[cleanup-pollution] 정리: $REMOVED 항목 ($NOW)" >&2
fi
exit 0
