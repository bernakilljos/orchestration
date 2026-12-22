"""R375 2f1a5cb7 기준 1 — 전체 파일 인벤토리 (읽기 전용 · stat 과 git 조회만 · 파일 내용은 읽지 않는다).

usage: python -X utf8 2f1a5cb7_file_inventory_20261222.py <repo_root>  > out.json
쓰기 없음: 결과는 stdout JSON 한 덩어리. git 은 ls-files·log·worktree list·count-objects (조회 명령) 만 부른다.
구분 2축: (1) git 상태 = tracked / untracked / ignored / .git  (2) 용도 = db / log / session_jsonl / cache / pytest_temp / worktree / other
"""
import glob
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict

NOW = time.time()
BUCKETS = [("le4k", 4096), ("le64k", 65536), ("le1m", 1 << 20), ("le16m", 16 << 20), ("gt16m", None)]
RX_DB = re.compile(r"\.(db|sqlite|sqlite3)(-wal|-shm|-journal)?$|\.db\.", re.I)
RX_LOG = re.compile(r"(^|/)logs?/|\.log(\.\d+)?$", re.I)
RX_CACHE = re.compile(r"(^|/)(__pycache__|\.pytest_cache|\.mypy_cache|\.ruff_cache|node_modules|context-cache|\.cache|cache)(/|$)|\.pyc$", re.I)
RX_PYTEST = re.compile(r"(^|/)(\.pytest_cache|pytest-of-[^/]+|pytest-\d+)(/|$)", re.I)
RX_WT = re.compile(r"^(\.claude/worktrees|\.repair-sandbox)/", re.I)


def git(root, *args):
    r = subprocess.run(["git", "-c", "core.quotepath=off", "-C", root, *args], capture_output=True)
    return r.stdout.decode("utf-8", errors="replace")


def use(path):
    p = path.replace("\\", "/")
    if RX_WT.search(p):
        return "worktree"
    if RX_PYTEST.search(p):
        return "pytest_temp"
    if RX_DB.search(p):
        return "db"
    if p.endswith(".jsonl"):
        return "jsonl"
    if RX_LOG.search(p):
        return "log"
    if RX_CACHE.search(p):
        return "cache"
    return "other"


def pct(sorted_vals, q):
    if not sorted_vals:
        return 0
    return sorted_vals[min(len(sorted_vals) - 1, int(len(sorted_vals) * q))]


def summarize(rows):
    """rows = [(size, mtime, atime)]"""
    sizes = sorted(r[0] for r in rows)
    out = {"n": len(sizes), "bytes": sum(sizes), "p50": pct(sizes, 0.5), "p90": pct(sizes, 0.9), "p95": pct(sizes, 0.95),
           "p99": pct(sizes, 0.99), "max": sizes[-1] if sizes else 0}
    b = Counter()
    bb = Counter()
    for s in sizes:
        for name, lim in BUCKETS:
            if lim is None or s <= lim:
                b[name] += 1
                bb[name] += s
                break
    out["size_buckets_n"] = {k: b[k] for k, _ in BUCKETS}
    out["size_buckets_bytes"] = {k: bb[k] for k, _ in BUCKETS}
    for label, days in (("1d", 1), ("7d", 7), ("30d", 30)):
        out["mtime_within_" + label] = sum(1 for r in rows if NOW - r[1] <= days * 86400)
        out["atime_within_" + label] = sum(1 for r in rows if NOW - r[2] <= days * 86400)
    return out


def stat_list(root, rels):
    rows, missing = {}, 0
    for rel in rels:
        try:
            st = os.stat(os.path.join(root, rel))
        except OSError:
            missing += 1
            continue
        if not os.path.isfile(os.path.join(root, rel)):
            continue
        rows[rel] = (st.st_size, st.st_mtime, st.st_atime)
    return rows, missing


def walk(top, skip_git=False):
    rows = []
    errs = 0
    stack = [top]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            errs += 1
            continue
        with it:
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if skip_git and e.name == ".git":
                            continue
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        st = e.stat(follow_symlinks=False)
                        rows.append((e.path, st.st_size, st.st_mtime, st.st_atime))
                except OSError:
                    errs += 1
    return rows, errs


def group(rows_by_rel, keyfn, top=12):
    g = defaultdict(list)
    for rel, r in rows_by_rel.items():
        g[keyfn(rel)].append(r)
    items = sorted(g.items(), key=lambda kv: -sum(x[0] for x in kv[1]))[:top]
    return {k: {"n": len(v), "bytes": sum(x[0] for x in v)} for k, v in items}


def top_dir(rel, depth=2):
    parts = rel.replace("\\", "/").split("/")
    return "/".join(parts[:depth]) if len(parts) > depth else "/".join(parts[:-1]) or "(root)"


def ext(rel):
    e = os.path.splitext(rel)[1].lower()
    return e or "(none)"


def main():
    root = os.path.abspath(sys.argv[1])
    out = {"root": root, "generated_epoch": int(NOW), "head": git(root, "rev-parse", "HEAD").strip()}

    tracked = [p for p in git(root, "ls-files", "-z").split("\0") if p]
    untracked = [p for p in git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0") if p]
    ignored = [p for p in git(root, "ls-files", "-z", "--others", "--ignored", "--exclude-standard").split("\0") if p]
    cls = {}
    for name, rels in (("tracked", tracked), ("untracked", untracked), ("ignored", ignored)):
        rows, missing = stat_list(root, rels)
        cls[name] = rows
        s = summarize(list(rows.values()))
        s["listed"] = len(rels)
        s["missing_in_worktree"] = missing
        s["by_use"] = {u: {"n": len(v), "bytes": sum(x[0] for x in v)}
                       for u, v in sorted(_by_use(rows).items())}
        s["top_dirs"] = group(rows, top_dir)
        s["top_ext"] = group(rows, ext)
        s["largest"] = [[rel, r[0]] for rel, r in sorted(rows.items(), key=lambda kv: -kv[1][0])[:10]]
        out[name] = s

    # .git
    grows, gerr = walk(os.path.join(root, ".git"))
    gsub = defaultdict(list)
    for p, sz, mt, at in grows:
        rel = os.path.relpath(p, os.path.join(root, ".git")).replace("\\", "/")
        parts = rel.split("/")
        key = "/".join(parts[:2]) if parts[0] in ("objects", "worktrees") and len(parts) > 2 else parts[0]
        if parts[0] == "objects" and parts[1] not in ("pack", "info"):
            key = "objects/(loose)"
        if parts[0] == "worktrees":
            key = "worktrees"
        gsub[key].append((sz, mt, at))
    out["dot_git"] = summarize([(sz, mt, at) for _, sz, mt, at in grows])
    out["dot_git"]["walk_errors"] = gerr
    out["dot_git"]["by_part"] = {k: {"n": len(v), "bytes": sum(x[0] for x in v)}
                                 for k, v in sorted(gsub.items(), key=lambda kv: -sum(x[0] for x in kv[1]))[:10]}
    out["git_count_objects"] = dict(l.split(": ", 1) for l in git(root, "count-objects", "-v").strip().split("\n") if ": " in l)

    # worktrees
    wts, cur = [], {}
    for line in git(root, "worktree", "list", "--porcelain").split("\n"):
        if line.startswith("worktree "):
            cur = {"path": line[9:]}
            wts.append(cur)
        elif line.startswith("HEAD "):
            cur["head"] = line[5:13]
        elif line.startswith("locked"):
            cur["locked"] = True
        elif line.startswith("prunable"):
            cur["prunable"] = True
    for w in wts:
        if os.path.normcase(os.path.abspath(w["path"])) == os.path.normcase(root):
            w["main"] = True
            continue
        if not os.path.isdir(w["path"]):
            w["exists"] = False
            continue
        r, e = walk(w["path"], skip_git=True)
        w.update({"exists": True, "n": len(r), "bytes": sum(x[1] for x in r), "walk_errors": e,
                  "newest_mtime_age_h": round((NOW - max((x[2] for x in r), default=NOW)) / 3600, 1)})
    out["worktrees"] = wts

    # %TEMP% 게이트·회귀·pytest 사본 (git worktree 목록에 없는 것도 포함)
    tmp = tempfile.gettempdir()
    temp = []
    listed = {os.path.normcase(os.path.abspath(w["path"])) for w in wts}
    for pat in ("orch-gate-*", "regress-base-*", "pytest-of-*", "orca-repair-sandbox-test"):
        for d in sorted(glob.glob(os.path.join(tmp, pat))):
            if not os.path.isdir(d):
                continue
            r, e = walk(d)
            temp.append({"path": d, "n": len(r), "bytes": sum(x[1] for x in r), "walk_errors": e,
                         "is_git_worktree": os.path.normcase(os.path.abspath(d)) in listed,
                         "newest_mtime_age_h": round((NOW - max((x[2] for x in r), default=NOW)) / 3600, 1)})
    out["temp_copies"] = temp

    # 세션 JSONL (내용은 읽지 않음 · 개수와 크기만)
    home = os.path.expanduser("~")
    proj = re.sub(r"[^A-Za-z0-9]", "-", root)
    sess = []
    for d in sorted(glob.glob(os.path.join(home, ".claude*", "projects", proj))):
        r, e = walk(d)
        j = [x for x in r if x[0].endswith(".jsonl")]
        top_level = [x for x in j if os.path.dirname(x[0]) == d]
        s = summarize([(x[1], x[2], x[3]) for x in j])
        s.update({"dir": d, "all_files": len(r), "all_bytes": sum(x[1] for x in r), "jsonl_top_level": len(top_level),
                  "jsonl_nested(subagent 등)": len(j) - len(top_level), "walk_errors": e})
        sess.append(s)
    out["session_jsonl"] = sess

    # DB 파일 (저장소 전체 · git 상태별)
    dbs = []
    for name, rows in cls.items():
        for rel, r in rows.items():
            if use(rel) == "db":
                dbs.append([rel, name, r[0], round((NOW - r[1]) / 3600, 1)])
    dbs.sort(key=lambda x: -x[2])
    out["db_files"] = {"n": len(dbs), "bytes": sum(x[2] for x in dbs), "by_git": dict(Counter(x[1] for x in dbs)),
                       "top30": dbs[:30]}
    gq = os.path.join(home, ".claude", "orca")
    if os.path.isdir(gq):
        r, e = walk(gq)
        out["global_queue_dir"] = {"path": gq, "n": len(r), "bytes": sum(x[1] for x in r),
                                   "db": [[os.path.basename(x[0]), x[1]] for x in r if RX_DB.search(x[0])]}

    # 변경률: git 이력 (추적 파일) — 7·30·90일 안에 1회 이상 바뀐 파일 수 / 현재 추적 파일 수
    tset = set(tracked)
    rate = {}
    for label, since in (("7d", "7.days"), ("30d", "30.days"), ("90d", "90.days")):
        log = git(root, "log", "--since=" + since, "--name-only", "--pretty=format:@@%H")
        commits = log.count("@@")
        c = Counter(l for l in log.split("\n") if l and not l.startswith("@@"))
        live = {k: v for k, v in c.items() if k in tset}
        rate[label] = {"commits": commits, "paths_touched_any": len(c), "tracked_now_touched": len(live),
                       "tracked_now_total": len(tset), "touches_total": sum(c.values()),
                       "touched_ge5": sum(1 for v in live.values() if v >= 5),
                       "touched_ge20": sum(1 for v in live.values() if v >= 20),
                       "top15": sorted(live.items(), key=lambda kv: -kv[1])[:15]}
    out["change_rate_git"] = rate
    st = git(root, "status", "--porcelain", "--untracked-files=no")
    out["uncommitted_tracked_changes"] = sum(1 for l in st.split("\n") if l.strip())
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)


def _by_use(rows):
    g = defaultdict(list)
    for rel, r in rows.items():
        g[use(rel)].append(r)
    return g


if __name__ == "__main__":
    main()
