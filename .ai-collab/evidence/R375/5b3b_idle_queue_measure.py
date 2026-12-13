"""R375@5b3bc151 보완 측정 — (1) idle 장시간 추세 (2) 스풀 큐 회수 상한.

이전 측정 5b3b_soak_measure.py 와 같은 방법 재사용: 격리 복사본에서 훅 디스패처(prompt-dispatch · tool-dispatch pre)를
반복 실행하고 자식 프로세스·RSS·핸들을 psutil 로 측정. 이번 차이:
  - 격리 복사본 = `git archive HEAD` 를 임시 폴더에 푼 것 (worktree 메타데이터도 만들지 않음 · 원본 .git 은 읽기만)
  - 자식의 CLAUDE_PROJECT_DIR·ORCHESTRATION_ROOT·TEMP·TMP 를 모두 격리 폴더로
  - 실제 .claude/state 는 쓰지 않음: 시작·끝에 실제 orca.db·스풀 폴더 지문 + 측정 표식(session_id 'idleq-5b3b%') 읽기 전용 조회
재부팅·네트워크 시험·실제 설치/롤백 = 하지 않음 (보류 · 사용자 지시).

사용: python 5b3b_idle_queue_measure.py <out.jsonl> <out.md> [idle_min=30] [load_n=10]
      python 5b3b_idle_queue_measure.py --stamp-rc <out.md> <rc>     (실행 rc 를 md 끝에 기록)
"""
import hashlib
import io
import json
import os
import py_compile
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid

import psutil

NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PY = sys.executable
REAL = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
MARK = "idleq-5b3b"


# ───────────────────────── 공용 ─────────────────────────
def sha_file(p):
    h = hashlib.sha256()
    try:
        with open(p, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
        return h.hexdigest()[:16]
    except OSError as e:
        return "ERR:" + type(e).__name__


def dir_fingerprint(d):
    items = []
    for dp, _dn, fn in os.walk(d):
        for f in fn:
            p = os.path.join(dp, f)
            try:
                st = os.stat(p)
                items.append("%s|%d|%s" % (os.path.relpath(p, d).replace("\\", "/"), st.st_size, sha_file(p)))
            except OSError:
                items.append(os.path.relpath(p, d) + "|ERR")
    items.sort()
    return {"files": len(items), "sha": hashlib.sha256("\n".join(items).encode()).hexdigest()[:16]}


def real_state_probe():
    """실제 상태 지문 (읽기만). orca.db 는 진행 중인 실제 세션 훅이 계속 쓰므로 해시 변화 자체는 측정 탓이 아닐 수 있음 →
    측정 표식 행 수(0 이어야 함)와 측정용 표 존재 여부를 함께 본다."""
    st = os.path.join(REAL, ".claude", "state")
    db = os.path.join(st, "orca.db")
    out = {"orca_db_sha": sha_file(db), "orca_db_size": os.path.getsize(db) if os.path.exists(db) else None,
           "spool_dir": dir_fingerprint(os.path.join(st, "hook-db-spool.d")),
           "spool_drain_last_sha": sha_file(os.path.join(st, "spool-drain-last")),
           "marker_rows": None, "probe_table_present": None}
    try:
        c = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True, timeout=5)
        try:
            tabs = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            out["probe_table_present"] = "idleq_probe" in tabs
            n = 0
            for t in tabs:
                cols = [r[1] for r in c.execute("PRAGMA table_info(\"%s\")" % t.replace('"', '""'))]
                if "session_id" in cols:
                    n += c.execute("SELECT COUNT(*) FROM \"%s\" WHERE session_id LIKE ?" % t.replace('"', '""'),
                                   (MARK + "%",)).fetchone()[0]
            out["marker_rows"] = n
        finally:
            c.close()
    except Exception as e:  # noqa: BLE001
        out["marker_rows"] = "ERR:" + type(e).__name__
    return out


def make_copy(base):
    iso = os.path.join(base, "repo")
    os.makedirs(iso)
    head = subprocess.run(["git", "-C", REAL, "rev-parse", "HEAD"], capture_output=True, text=True,
                          creationflags=NOWIN).stdout.strip()
    p = subprocess.run(["git", "-C", REAL, "archive", "--format=tar", "HEAD"], capture_output=True, creationflags=NOWIN)
    if p.returncode != 0:
        raise SystemExit("git archive 실패 rc=%d" % p.returncode)
    with tarfile.open(fileobj=io.BytesIO(p.stdout)) as tf:
        tf.extractall(iso)
    os.makedirs(os.path.join(iso, "_tmp"), exist_ok=True)
    return iso, head


# ───────────────────────── 1) idle 장시간 ─────────────────────────
def entries(iso):
    return {
        "prompt-dispatch": ([PY, "-X", "utf8", os.path.join(iso, ".claude", "hooks", "prompt-dispatch.py")],
                            lambda i: {"session_id": "%s-%04d" % (MARK, i // 10), "prompt": "측정용 질문 %d: 지금 상태는 어때?" % i,
                                       "cwd": iso, "hook_event_name": "UserPromptSubmit"}),
        "tool-dispatch-pre": ([PY, "-X", "utf8", os.path.join(iso, ".claude", "hooks", "tool-dispatch.py"), "pre"],
                              lambda i: {"session_id": MARK, "tool_name": "Bash", "cwd": iso, "hook_event_name": "PreToolUse",
                                         "tool_input": {"command": "git status --short", "description": "idleq"}}),
    }


SEEN = set()  # (pid, create_time) — 측정이 띄운 프로세스 트리 전체 (부모 종료 뒤 분리된 자식 포함)


def run_once(cmd, payload, env, iso):
    t0 = time.perf_counter()
    p = psutil.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=iso,
                     creationflags=NOWIN)
    SEEN.add((p.pid, p.create_time()))
    seen = set()
    peak_rss = peak_handles = 0
    p.stdin.write(json.dumps(payload).encode()); p.stdin.close()
    while p.poll() is None:
        try:
            peak_rss = max(peak_rss, p.memory_info().rss)
            peak_handles = max(peak_handles, p.num_handles())
            for c in p.children(recursive=True):
                seen.add((c.pid, c.create_time()))
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
        time.sleep(0.02)
    p.stdout.read(); p.stderr.read()
    SEEN.update(seen)
    alive = [pid for pid, ct in seen if _alive(pid, ct)]
    return {"wall_ms": round((time.perf_counter() - t0) * 1000), "rc": p.returncode,
            "peak_rss_mb": round(peak_rss / 2**20, 1), "peak_handles": peak_handles,
            "children_seen": len(seen), "children_alive_after_exit": len(alive)}


def _alive(pid, ct):
    try:
        q = psutil.Process(pid)
        return q.create_time() == ct and q.is_running() and q.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def proc_sample(iso, exclude):
    """잔존 프로세스 = SEEN 중 살아 있는 것 ∪ 명령줄·작업 폴더에 격리 경로가 들어간 프로세스 (측정기·잠금 도우미 제외)."""
    low = iso.lower()
    found = {}
    for pid, ct in list(SEEN):
        if pid not in exclude and _alive(pid, ct):
            found[pid] = "tree"
    for q in psutil.process_iter(["pid"]):
        if q.pid in exclude or q.pid in found:
            continue
        try:
            cl = " ".join(q.cmdline()).lower()
            cwd = (q.cwd() or "").lower()
            if low in cl or cwd.startswith(low):
                found[q.pid] = "path"
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            pass
    rss = handles = threads = 0
    for pid in found:
        try:
            q = psutil.Process(pid)
            rss += q.memory_info().rss
            handles += q.num_handles()
            threads += q.num_threads()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return {"resid_procs": len(found), "resid_rss_mb": round(rss / 2**20, 1), "resid_handles": handles,
            "resid_threads": threads}


def inventory(iso, pl):
    """디스패처가 남기는 파일 — 잠금(잡힘 여부)·임시·스풀·outbox·로그·trace."""
    inv = {"files": 0, "bytes": 0, "lock_files": 0, "locks_held": 0, "tmp_files": 0, "spool_files": 0, "spool_bytes": 0,
           "outbox_files": 0, "log_files": 0, "log_bytes": 0, "trace_files": 0, "temp_dir_files": 0, "temp_dir_bytes": 0}
    for base in (os.path.join(iso, ".claude", "state"), os.path.join(iso, ".claude", "logs")):
        for dp, _dn, fn in os.walk(base):
            for f in fn:
                p = os.path.join(dp, f)
                try:
                    sz = os.path.getsize(p)
                except OSError:
                    continue
                if f in (".gitkeep", "README.md") and dp == os.path.join(iso, ".claude", "state"):
                    continue
                inv["files"] += 1; inv["bytes"] += sz
                rel = os.path.relpath(p, iso).replace("\\", "/").lower()
                if f.endswith(".lock"):
                    inv["lock_files"] += 1
                    fd = pl.try_lock(p)
                    if fd is None:
                        inv["locks_held"] += 1
                    else:
                        pl.release(fd)
                if ".tmp" in f or f.startswith(".tmp-"):
                    inv["tmp_files"] += 1
                if "hook-db-spool" in rel:
                    inv["spool_files"] += 1; inv["spool_bytes"] += sz
                if "outbox" in rel:
                    inv["outbox_files"] += 1
                if rel.startswith(".claude/logs/"):
                    inv["log_files"] += 1; inv["log_bytes"] += sz
                if "trace" in f.lower():
                    inv["trace_files"] += 1
    for dp, _dn, fn in os.walk(os.path.join(iso, "_tmp")):
        for f in fn:
            try:
                inv["temp_dir_bytes"] += os.path.getsize(os.path.join(dp, f)); inv["temp_dir_files"] += 1
            except OSError:
                pass
    return inv


def load_phase(tag, iso, env, n, emit):
    rows = []
    for name, (cmd, mk) in entries(iso).items():
        for i in range(n):
            r = run_once(cmd, mk(i if tag == "load1" else i + 100), env, iso)
            r.update(phase=tag, entry=name, i=i)
            rows.append(r); emit(r)
    return rows


def summarize_load(rows):
    out = {}
    for name in sorted({r["entry"] for r in rows}):
        rs = [r for r in rows if r["entry"] == name]
        ws = sorted(r["wall_ms"] for r in rs)
        out[name] = {"n": len(rs), "rc_bad": sum(1 for r in rs if r["rc"] not in (0, 2)),
                     "wall_p50": statistics.median(ws), "wall_max": ws[-1],
                     "peak_rss_mean_mb": round(statistics.mean(r["peak_rss_mb"] for r in rs), 1),
                     "peak_handles_mean": round(statistics.mean(r["peak_handles"] for r in rs), 1),
                     "children_seen": sum(r["children_seen"] for r in rs),
                     "alive_right_after": sum(r["children_alive_after_exit"] for r in rs)}
    return out


def idle_phase(iso, pl, idle_min, emit, exclude, me):
    marks = [0, 5, 10, 15, 20, 30, 45, 60] + [60 * m for m in range(2, idle_min + 1)]
    t0 = time.monotonic()
    rows = []
    for t in marks:
        while time.monotonic() - t0 < t:
            time.sleep(min(1.0, max(0.05, t - (time.monotonic() - t0))))
        r = {"phase": "idle", "t_sec": t, **proc_sample(iso, exclude), **inventory(iso, pl),
             "measurer_rss_mb": round(me.memory_info().rss / 2**20, 1), "measurer_handles": me.num_handles(),
             "measurer_threads": me.num_threads()}
        rows.append(r); emit(r)
    return rows


def post_sample(tag, iso, pl, exclude, emit, wait=30):
    time.sleep(wait)
    r = {"phase": tag, "t_sec": wait, **proc_sample(iso, exclude), **inventory(iso, pl)}
    emit(r)
    return r


# ───────────────────────── 2) 큐 회수 상한 ─────────────────────────
LOCKER = r"""
import sqlite3, sys
c = sqlite3.connect(sys.argv[1], timeout=5, isolation_level=None)
c.execute("BEGIN EXCLUSIVE")
sys.stdout.write("locked\n"); sys.stdout.flush()
sys.stdin.readline()
c.execute("ROLLBACK"); c.close()
sys.stdout.write("released\n"); sys.stdout.flush()
"""

SETUP = ("CREATE TABLE IF NOT EXISTS idleq_probe(seq INTEGER, scen TEXT, tag TEXT, ts TEXT)",)
INS = "INSERT INTO idleq_probe(seq, scen, tag, ts) VALUES(?,?,?,?)"


def new_db(qroot):
    st = os.path.join(qroot, ".claude", "state")
    os.makedirs(st, exist_ok=True)
    os.makedirs(os.path.join(qroot, ".claude", "logs"), exist_ok=True)
    db = os.path.join(st, "orca.db")
    c = sqlite3.connect(db)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute(SETUP[0])
    c.commit(); c.close()
    return db


def start_locker(db, env):
    p = psutil.Popen([PY, "-X", "utf8", "-c", LOCKER, db], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE, env=env, creationflags=NOWIN, text=True)
    SEEN.add((p.pid, p.create_time()))
    line = p.stdout.readline().strip()
    if line != "locked":
        raise RuntimeError("잠금 도우미 실패: " + line + p.stderr.read()[:300])
    return p


def stop_locker(p):
    p.stdin.write("go\n"); p.stdin.flush()
    out = p.stdout.readline().strip()
    p.wait(timeout=10)
    return out


def verify(db, scen, n_expected):
    c = sqlite3.connect(db, timeout=10)
    try:
        seqs = [r[0] for r in c.execute("SELECT seq FROM idleq_probe WHERE scen=? ORDER BY rowid", (scen,))]
        applied_rows = c.execute("SELECT COUNT(*) FROM hook_spool_applied").fetchone()[0] if c.execute(
            "SELECT 1 FROM sqlite_master WHERE name='hook_spool_applied'").fetchone() else 0
    finally:
        c.close()
    inversions = sum(1 for a, b in zip(seqs, seqs[1:]) if b < a)
    return {"rows": len(seqs), "distinct": len(set(seqs)), "dups": len(seqs) - len(set(seqs)),
            "missing": n_expected - len(set(seqs) & set(range(n_expected))), "order_inversions": inversions,
            "in_order": seqs == sorted(seqs), "hook_spool_applied_rows": applied_rows}


def drain_until_empty(sdb, db, max_calls=40, budget=5.0):
    calls, t0 = [], time.perf_counter()
    for _ in range(max_calls):
        t1 = time.perf_counter()
        r = sdb.spool_drain(db, budget=budget)
        calls.append({"status": r["status"], "applied": r["applied"], "rounds": r["rounds"],
                      "sec": round(time.perf_counter() - t1, 3),
                      "after_events": (r.get("after") or {}).get("events")})
        if r["status"] in ("drained", "empty") or r["status"].startswith(("error", "skip")):
            break
    return calls, round(time.perf_counter() - t0, 3)


def queue_scenario(sdb, base, env, scen, n, stream, recover="drain", emit=None):
    qroot = os.path.join(base, "q", scen)
    db = new_db(qroot)
    lk = start_locker(db, env)
    t0 = time.perf_counter()
    res = {}
    try:
        for i in range(n):
            r = sdb.bounded_insert(db, "idleq_probe", [(INS, [i, scen, uuid.uuid4().hex[:8],
                                                            time.strftime("%Y-%m-%d %H:%M:%S")])],
                                   budget=0.1, setup=SETUP, stream=stream)
            res[r.split(":")[0] if r.startswith("spool-fail") else ("ok" if r.startswith("ok") else r)] = \
                res.get(r.split(":")[0] if r.startswith("spool-fail") else ("ok" if r.startswith("ok") else r), 0) + 1
        enq_sec = round(time.perf_counter() - t0, 3)
        stats_locked = sdb.spool_stats(db)
        spool_bytes = sum(os.path.getsize(os.path.join(dp, f)) for dp, _d, fn in os.walk(sdb.spool_dir(db)) for f in fn)
    finally:
        rel = stop_locker(lk)
    rec = {"phase": "queue", "scen": scen, "n": n, "stream": stream, "recover": recover, "enqueue_results": res,
           "enqueue_sec": enq_sec, "locker": rel, "spool_while_locked": {k: stats_locked[k] for k in ("json", "ordered", "intake", "inflight", "held", "failed")},
           "spool_bytes_while_locked": spool_bytes}
    if recover == "drain":
        calls, tot = drain_until_empty(sdb, db)
        rec.update(drain_calls=calls, recover_sec=tot)
    else:  # 훅 경로: 새 기록 1건마다 spool_replay(max_events=20) 가 따라 붙는 경로
        calls, t1 = [], time.perf_counter()
        for k in range(40):
            before = sdb.spool_backlog(db)["events"]
            r = sdb.bounded_insert(db, "idleq_probe", [(INS, [100000 + k, scen + "-hook", "h", "x"])], setup=SETUP)
            after = sdb.spool_backlog(db)["events"]
            calls.append({"result": r, "backlog_before": before, "backlog_after": after})
            if after == 0:
                break
        rec.update(hook_calls=calls, recover_sec=round(time.perf_counter() - t1, 3))
    rec["after"] = {k: v for k, v in sdb.spool_stats(db).items() if k != "counters"}
    rec["verify"] = verify(db, scen, n)
    if emit:
        emit(rec)
    return rec


def cap_scenario(sdb, base, emit):
    """상한 실측 — 대기 상한 5000(채워 두고 append) · 이벤트 크기 64KB · 나이(오래된 대기 이벤트·임시 파일) · 5000건 회수 속도."""
    qroot = os.path.join(base, "q", "cap")
    db = new_db(qroot)
    d = sdb.spool_dir(db)
    os.makedirs(d, exist_ok=True)
    cap = sdb.SPOOL_MAX_EVENTS
    t0 = time.perf_counter()
    old_ts = time.time() - 3 * 86400
    big = sdb.spool_append(db, "idleq_probe", [(INS, [-1, "cap", "z" * (70 * 1024), "x"])], "cap-test", SETUP)  # 빈 폴더에서 크기 상한만 확인
    for i in range(cap - 1):
        tns = time.time_ns()
        eid = "%020d-%d-%s" % (tns, os.getpid(), uuid.uuid4().hex[:12])
        rec = {"id": eid, "gen": sdb.SPOOL_GEN, "ts": old_ts if i == 0 else time.time(), "kind": "idleq_probe",
               "why": "prefill", "setup": [[SETUP[0], []]], "ops": [[INS, [i, "cap", "f", "x"]]]}
        with open(os.path.join(d, eid + ".json"), "w", encoding="utf-8") as f:
            f.write(json.dumps(rec))
        if i == 0:
            os.utime(os.path.join(d, eid + ".json"), (old_ts, old_ts))   # 3일 된 대기 이벤트 (나이 상한 확인)
    fill_sec = round(time.perf_counter() - t0, 3)
    a1 = sdb.spool_append(db, "idleq_probe", [(INS, [cap - 1, "cap", "a", "x"])], "cap-test", SETUP)
    a2 = sdb.spool_append(db, "idleq_probe", [(INS, [cap, "cap", "b", "x"])], "cap-test", SETUP)
    stale = os.path.join(d, ".tmp-stale-idleq")
    with open(stale, "w") as f:
        f.write("{")
    os.utime(stale, (time.time() - 2 * 3600, time.time() - 2 * 3600))
    count_after = sdb.spool_backlog(db, cap=100000)["events"]
    calls, tot = drain_until_empty(sdb, db, max_calls=60)
    v = verify(db, "cap", cap)
    st = sdb.spool_stats(db)
    rec = {"phase": "cap", "cap_const": cap, "event_max_bytes": sdb.SPOOL_EVENT_MAX_BYTES, "prefill": cap - 1,
           "prefill_sec": fill_sec, "append_at_4999": a1, "append_at_5000": a2, "append_70KB": big,
           "events_after_appends": count_after, "drain_calls": calls, "recover_sec": tot,
           "old_3day_event_applied": None, "stale_tmp_moved_to_held": os.path.exists(os.path.join(d, "held")) and any(
               n.startswith(".tmp-stale-idleq") for n in os.listdir(os.path.join(d, "held"))),
           "after": {k: v2 for k, v2 in st.items() if k != "counters"}, "verify": v}
    c = sqlite3.connect(db)
    rec["old_3day_event_applied"] = c.execute("SELECT COUNT(*) FROM idleq_probe WHERE scen='cap' AND seq=0").fetchone()[0] == 1
    c.close()
    emit(rec)
    return rec


# ───────────────────────── 코드 근거 (HEAD 복사본 기준 파일:줄) ─────────────────────────
def code_refs(iso):
    rel = ".claude/scripts/lib/state_db.py"
    lines = open(os.path.join(iso, rel), encoding="utf-8").read().splitlines()

    def at(pat):
        for k, ln in enumerate(lines, 1):
            if pat in ln:
                return "%s:%d" % (rel, k)
        return rel + ":?"
    other_delete, other_spool_ref = [], []
    for dp, dn, fn in os.walk(iso):
        dn[:] = [x for x in dn if x not in ("_tmp", ".git", "node_modules", "tests")]
        for f in fn:
            if not f.endswith((".py", ".sh", ".ps1", ".bat")):
                continue
            p = os.path.join(dp, f)
            r = os.path.relpath(p, iso).replace("\\", "/")
            try:
                t = open(p, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            if "DELETE FROM hook_spool_applied" in t:
                other_delete.append(r)
            if r != rel and ("hook-db-spool.d" in t or "spool_dir(" in t) and "held" in t:
                other_spool_ref.append(r)
    return {"count_cap": at("SPOOL_MAX_EVENTS = 5000"), "count_cap_check": at("full = _count_at_least(d, SPOOL_MAX_EVENTS)"),
            "cap_bypass_on_scan_timeout": at("if full is None:"), "event_size_cap": at("SPOOL_EVENT_MAX_BYTES = 64"),
            "tmp_age_only": at("SPOOL_STALE_TMP_SEC = 3600"), "applied_ddl": at("SPOOL_APPLIED_DDL = ("),
            "applied_insert": at("sess.sql(\"INSERT INTO hook_spool_applied"), "park": at("def _park("),
            "replay_max_events": at("def spool_replay(sess"), "drain_budget": at("SPOOL_DRAIN_SEC_DEFAULT = 5.0"),
            "drain_rounds": at("def spool_drain(db_path"),
            "delete_hook_spool_applied_anywhere": other_delete, "held_failed_cleanup_refs_outside_state_db": other_spool_ref}


# ───────────────────────── 보고서 ─────────────────────────
def write_md(path, R):
    L = []
    a = L.append
    s1, s2 = R["load1_summary"], R["load2_summary"]
    idle = R["idle"]
    a("# R375@5b3bc151 보완 측정 — idle 장시간 · 큐 회수 상한 (격리 층 · %s)" % R["date"])
    a("")
    a("층: **코드/격리** 실측만 · 격리 복사본 = `git archive HEAD`(%s) 를 임시 폴더에 풂 · 자식 CLAUDE_PROJECT_DIR/ORCHESTRATION_ROOT/TEMP = 격리 폴더 · 창 없음(CREATE_NO_WINDOW)." % R["head"][:8])
    a("스크립트 `5b3b_idle_queue_measure.py` · 원자료 `5b3b_idle_queue_result.jsonl` · 이전 방법 `5b3b_soak_measure.py` 재사용 (run_once·psutil 측정).")
    a("환경: Python %s · RAM %.1fGB · py_compile rc=%d · 시작 %s · 끝 %s" % (R["py"], R["ram_gb"], R["py_compile_rc"], R["t_start"], R["t_end"]))
    a("")
    a("## 1) idle 장시간 (%d회×2 진입점 부하 → %d분 idle → 다시 %d회×2)" % (R["load_n"], R["idle_min"], R["load_n"]))
    a("| t | 잔존 프로세스 | 잔존 RSS MB | 잔존 핸들 | 파일 수 | 바이트 | 잠금 파일(잡힘) | 임시 | 스풀 | outbox | 로그 바이트 | TEMP 파일 | 측정기 RSS/핸들/스레드 |")
    a("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for r in idle:
        t = r["t_sec"]
        a("| %s | %d | %.1f | %d | %d | %d | %d(%d) | %d | %d | %d | %d | %d | %.1f/%d/%d |" % (
            ("%ds" % t) if t < 120 else ("%d분" % (t // 60)), r["resid_procs"], r["resid_rss_mb"], r["resid_handles"],
            r["files"], r["bytes"], r["lock_files"], r["locks_held"], r["tmp_files"], r["spool_files"], r["outbox_files"],
            r["log_bytes"], r["temp_dir_files"], r["measurer_rss_mb"], r["measurer_handles"], r["measurer_threads"]))
    a("")
    first0 = next((r["t_sec"] for r in idle if r["resid_procs"] == 0), None)
    grow = {k: idle[-1][k] - idle[0][k] for k in ("files", "bytes", "lock_files", "locks_held", "tmp_files", "spool_files",
                                                   "outbox_files", "log_bytes", "temp_dir_files")}
    grow_after_60 = {k: idle[-1][k] - next(r for r in idle if r["t_sec"] >= 60)[k] for k in grow}
    a("- 잔존 프로세스 0 도달 시점: %s" % ("%d초" % first0 if first0 is not None else "**도달 못 함**"))
    a("- idle 시작→끝 증가: %s" % json.dumps(grow, ensure_ascii=False))
    a("- idle 60초→끝 증가 (부하 직후 정리 이후): %s" % json.dumps(grow_after_60, ensure_ascii=False))
    a("- 측정기 자신 RSS %.1f→%.1f MB · 핸들 %d→%d" % (idle[0]["measurer_rss_mb"], idle[-1]["measurer_rss_mb"],
                                                  idle[0]["measurer_handles"], idle[-1]["measurer_handles"]))
    a("")
    a("### 재부하 비교 (재시작 없이 같은 격리 폴더)")
    a("| 진입점 | 부하 | rc 비정상 | wall p50/max ms | 최대 RSS 평균 MB | 최대 핸들 평균 | 본 자식 | 종료 직후 산 자식 | 30초 뒤 잔존 |")
    a("|---|---|---|---|---|---|---|---|---|")
    for name in sorted(s1):
        for tag, s, post in (("1차", s1[name], R["post1"]), ("재부하", s2[name], R["post2"])):
            a("| %s | %s | %d/%d | %s/%s | %.1f | %.1f | %d | %d | %d |" % (name, tag, s["rc_bad"], s["n"], s["wall_p50"], s["wall_max"],
                                                                     s["peak_rss_mean_mb"], s["peak_handles_mean"], s["children_seen"],
                                                                     s["alive_right_after"], post["resid_procs"]))
    a("- 재부하 30초 뒤 파일·바이트: 1차 %d/%d → 재부하 %d/%d (재부하 1회분 증가 %d B)" % (
        R["post1"]["files"], R["post1"]["bytes"], R["post2"]["files"], R["post2"]["bytes"], R["post2"]["bytes"] - idle[-1]["bytes"]))
    a("")
    a("## 2) 큐 회수 상한 (state_db 스풀 `hook-db-spool.d` · 격리 DB · 다른 프로세스가 BEGIN EXCLUSIVE 유지 → 적재 → 해제 → 회수)")
    a("적재는 실제 훅 정본 `bounded_insert`(예산 0.1초) · 회수는 `spool_drain`(세션 시작·압축 경로 · 예산 5초) 또는 훅 경로(`bounded_insert` 뒤 `spool_replay` max_events=20).")
    a("| 시나리오 | N | 흐름 | 적재 결과 | 적재 초 | 잠금 중 대기(json/순번/접수) | 스풀 바이트 | 회수 경로 | 회수 호출(적용 수·초) | 회수 총 초 | 남은 대기 | 행/중복/누락 | 순서 |")
    a("|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for q in R["queue"]:
        w = q["spool_while_locked"]
        if q["recover"] == "drain":
            cs = " · ".join("%d/%.2fs(%s)" % (c["applied"], c["sec"], c["status"]) for c in q["drain_calls"])
        else:
            cs = " · ".join("%d→%d" % (c["backlog_before"], c["backlog_after"]) for c in q["hook_calls"][:12]) + (
                " …(%d회)" % len(q["hook_calls"]) if len(q["hook_calls"]) > 12 else "")
        af = q["after"]
        v = q["verify"]
        a("| %s | %d | %s | %s | %.2f | %d/%d/%d | %d | %s | %s | %.2f | %d | %d/%d/%d | %s (역전 %d) |" % (
            q["scen"], q["n"], q["stream"] or "독립", json.dumps(q["enqueue_results"], ensure_ascii=False), q["enqueue_sec"],
            w["json"], w["ordered"], w["intake"], q["spool_bytes_while_locked"], q["recover"], cs, q["recover_sec"],
            af["json"] + af["ordered"] + af["intake"] + af["inflight"], v["rows"], v["dups"], v["missing"],
            "보존" if v["in_order"] else "**뒤섞임**", v["order_inversions"]))
    a("")
    c = R["cap"]
    a("### 상한 실측 (대기 %d건 채운 뒤)" % c["prefill"])
    a("- 4,999건에서 append → `%s` · 5,000건에서 append → `%s` · 70KB 이벤트 → `%s` · append 뒤 대기 %d건" % (
        c["append_at_4999"], c["append_at_5000"], c["append_70KB"], c["events_after_appends"]))
    a("- 5,000건 회수: 호출 %d회 · 총 %.2f초 · 호출별 적용 %s" % (len(c["drain_calls"]), c["recover_sec"],
                                                     " · ".join("%d(%s)" % (x["applied"], x["status"]) for x in c["drain_calls"])))
    a("- 3일 된 대기 이벤트 → 반영됨=%s (나이 만료 없음) · 2시간 된 쓰다 만 임시 파일 → held/ 이동=%s · 회수 뒤 held=%d failed=%d" % (
        c["old_3day_event_applied"], c["stale_tmp_moved_to_held"], c["after"]["held"], c["after"]["failed"]))
    a("- 검증: 행 %d · 중복 %d · 누락 %d · hook_spool_applied 행 %d" % (c["verify"]["rows"], c["verify"]["dups"], c["verify"]["missing"],
                                                                     c["verify"]["hook_spool_applied_rows"]))
    a("")
    cr = R["code_refs"]
    a("### 코드상 상한 (HEAD 복사본 파일:줄)")
    a("| 종류 | 상한 | 근거 |")
    a("|---|---|---|")
    a("| 대기 건수 | 5,000 (상한 확인 0.2초 안에 못 세면 보존 우선으로 초과 허용) | %s · %s · %s |" % (cr["count_cap"], cr["count_cap_check"], cr["cap_bypass_on_scan_timeout"]))
    a("| 이벤트 1건 크기 | 64KB | %s |" % cr["event_size_cap"])
    a("| 전체 바이트 | 별도 상한 없음 (건수×64KB ≈ 320MB 가 사실상 상한) | %s |" % cr["event_size_cap"])
    a("| 대기 이벤트 나이 | **없음** (쓰다 만 `.tmp-` 만 1시간 뒤 held/) | %s |" % cr["tmp_age_only"])
    a("| 회수 1회 | 훅 경로 max_events=20 · drain 예산 5초×최대 200회차 | %s · %s · %s |" % (cr["replay_max_events"], cr["drain_budget"], cr["drain_rounds"]))
    a("| held/·failed/·unknown/ 보관분 | **없음** (자동 정리 코드 없음 · state_db 밖 참조 %d곳) | %s |" % (len(cr["held_failed_cleanup_refs_outside_state_db"]), cr["park"]))
    a("| hook_spool_applied 표 | **없음** (DELETE 하는 코드 %d곳) | %s · %s |" % (len(cr["delete_hook_spool_applied_anywhere"]), cr["applied_ddl"], cr["applied_insert"]))
    a("")
    a("## 실제 상태 불변 확인 (읽기만)")
    b, e = R["real_before"], R["real_after"]
    a("| 항목 | 시작 | 끝 |")
    a("|---|---|---|")
    for k in ("orca_db_sha", "orca_db_size", "spool_drain_last_sha", "marker_rows", "probe_table_present"):
        a("| %s | %s | %s |" % (k, b[k], e[k]))
    a("| spool_dir (파일수·지문) | %s | %s |" % (json.dumps(b["spool_dir"]), json.dumps(e["spool_dir"])))
    a("- orca.db 해시는 진행 중인 실제 세션 훅이 같은 시간에 쓰므로 바뀔 수 있음 → 측정 표식(session_id `%s%%`) 행 수와 측정 표(`idleq_probe`) 존재로 판정." % MARK)
    a("")
    a("## 정리")
    a("- 측정이 띄운 프로세스(트리·격리 경로) 끝 잔존: %d · 격리 폴더 삭제: %s" % (R["final_resid"], R["cleanup"]))
    a("- 재부팅·네트워크 시험·실제 설치/롤백: **보류(사용자 지시)** — 이번에 실행하지 않음")
    a("")
    a("## 판정")
    for x in R["verdict"]:
        a("- " + x)
    a("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")


def verdicts(R):
    v = []
    idle = R["idle"]
    i60 = next(r for r in idle if r["t_sec"] >= 60)
    inc = [k for k in ("resid_procs", "files", "bytes", "lock_files", "locks_held", "tmp_files", "spool_files", "outbox_files",
                       "temp_dir_files") if idle[-1][k] > i60[k]]
    first0 = next((r["t_sec"] for r in idle if r["resid_procs"] == 0), None)
    v.append(("[확인] idle %d분 동안 60초 이후 증가 없음 (프로세스·파일·잠금·임시·스풀·outbox·TEMP)" % R["idle_min"]) if not inc else
             "[확인] idle 중 증가 항목: %s" % ", ".join(inc))
    v.append("[확인] 잔존 프로세스 0 도달: %s" % ("%d초" % first0 if first0 is not None else "도달 못 함 — 결함 후보"))
    worse = []
    for name in R["load1_summary"]:
        a, b = R["load1_summary"][name], R["load2_summary"][name]
        if b["peak_rss_mean_mb"] > a["peak_rss_mean_mb"] * 1.2 or b["peak_handles_mean"] > a["peak_handles_mean"] * 1.2:
            worse.append(name)
    v.append("[확인] 재부하 RSS·핸들 1차와 같은 수준 (±20% 안)" if not worse else "[확인] 재부하에서 20% 넘게 증가: " + ", ".join(worse))
    v.append("[확인] 재부하 30초 뒤 잔존 프로세스 %d" % R["post2"]["resid_procs"])
    bad = [q["scen"] for q in R["queue"] if q["verify"]["dups"] or q["verify"]["missing"]]
    v.append("[확인] 큐 시나리오 중복·누락 0" if not bad else "[확인] 중복/누락 발생: " + ", ".join(bad))
    ordered_bad = [q["scen"] for q in R["queue"] if q["stream"] and not q["verify"]["in_order"]]
    v.append("[확인] 순서 흐름(stream) 순서 보존" if not ordered_bad else "[확인] 순서 흐름 뒤섞임: " + ", ".join(ordered_bad))
    uno = [q for q in R["queue"] if not q["stream"]]
    v.append("[확인] 독립 흐름 반영 순서: %s (계약상 순서 보장 X)" % ", ".join(
        "%s %s(역전 %d)" % (q["scen"], "보존" if q["verify"]["in_order"] else "뒤섞임", q["verify"]["order_inversions"]) for q in uno))
    c = R["cap"]
    v.append("[확인] 대기 건수 상한 5,000 실측 준수: 4,999→%s · 5,000→%s · 크기 상한 70KB→%s" % (c["append_at_4999"], c["append_at_5000"], c["append_70KB"]))
    cr = R["code_refs"]
    v.append("[결함 후보 · 수정 안 함] hook_spool_applied 표 보존 상한 없음 — 반영 이벤트마다 1행 영구 누적 (DELETE 코드 %d곳) · %s · %s" % (
        len(cr["delete_hook_spool_applied_anywhere"]), cr["applied_ddl"], cr["applied_insert"]))
    v.append("[결함 후보 · 수정 안 함] 대기 이벤트 나이 상한 없음 — 3일 된 이벤트도 그대로 반영 (의도된 무손실일 수 있음 · 만료 정책 부재 기록) · %s" % cr["tmp_age_only"])
    v.append("[결함 후보 · 수정 안 함] held/·failed/·unknown/·attempts/ 보관 건수·크기 상한·정리 없음 (state_db 밖 정리 참조 %d곳) · %s" % (
        len(cr["held_failed_cleanup_refs_outside_state_db"]), cr["park"]))
    v.append("[기록] 대기 건수 상한은 상한 확인이 0.2초 안에 안 끝나면 보존 우선으로 초과 허용 (설계 의도 · 경계) · %s" % cr["cap_bypass_on_scan_timeout"])
    v.append("[미확인] 재부팅·네트워크 시험·실제 설치/롤백 — 보류(사용자 지시) · 8시간 연속은 이번 범위 밖")
    return v


# ───────────────────────── main ─────────────────────────
def main():
    if sys.argv[1] == "--stamp-rc":
        with open(sys.argv[2], "a", encoding="utf-8") as f:
            f.write("실행 rc = %s (측정 스크립트 종료 코드 · 실행기가 기록)\n" % sys.argv[3])
        return 0
    out_jsonl, out_md = sys.argv[1], sys.argv[2]
    idle_min = int(sys.argv[3]) if len(sys.argv) > 3 else 30
    load_n = int(sys.argv[4]) if len(sys.argv) > 4 else 10
    try:
        py_compile.compile(os.path.abspath(__file__), doraise=True, cfile=os.path.join(tempfile.gettempdir(), "idleq_pyc_check.pyc"))
        pyc_rc = 0
    except py_compile.PyCompileError:
        pyc_rc = 1
    R = {"date": time.strftime("%Y-%m-%d"), "t_start": time.strftime("%H:%M:%S"), "py": sys.version.split()[0],
         "ram_gb": psutil.virtual_memory().total / 2**30, "py_compile_rc": pyc_rc, "idle_min": idle_min, "load_n": load_n}
    R["real_before"] = real_state_probe()
    base = tempfile.mkdtemp(prefix="idleq5b3b-")
    me = psutil.Process()
    fo = open(out_jsonl, "w", encoding="utf-8")

    def emit(r):
        fo.write(json.dumps(r, ensure_ascii=False) + "\n"); fo.flush()
    exclude = {me.pid}
    try:
        iso, head = make_copy(base)
        R["head"] = head
        emit({"phase": "start", "head": head, "py_compile_rc": pyc_rc, "real_before": R["real_before"]})
        sys.path.insert(0, os.path.join(iso, ".claude", "scripts", "lib"))
        import proc_lock as pl  # noqa: E402 — 격리 복사본의 모듈
        env = {**os.environ, "CLAUDE_PROJECT_DIR": iso, "ORCHESTRATION_ROOT": iso, "PYTHONIOENCODING": "utf-8",
               "TEMP": os.path.join(iso, "_tmp"), "TMP": os.path.join(iso, "_tmp")}
        # 1) idle
        l1 = load_phase("load1", iso, env, load_n, emit)
        R["load1_summary"] = summarize_load(l1)
        R["idle"] = idle_phase(iso, pl, idle_min, emit, exclude, me)
        R["post1"] = R["idle"][[r["t_sec"] for r in R["idle"]].index(30)]
        l2 = load_phase("load2", iso, env, load_n, emit)
        R["load2_summary"] = summarize_load(l2)
        R["post2"] = post_sample("post-load2", iso, pl, exclude, emit)
        emit({"phase": "load-summary", "load1": R["load1_summary"], "load2": R["load2_summary"]})
        # 2) 큐
        os.environ["ORCHESTRATION_ROOT"] = iso
        import state_db as sdb  # noqa: E402 — 격리 복사본의 모듈
        R["queue"] = [
            queue_scenario(sdb, base, env, "indep50", 50, None, emit=emit),
            queue_scenario(sdb, base, env, "indep200", 200, None, emit=emit),
            queue_scenario(sdb, base, env, "stream50", 50, "idleq_order", emit=emit),
            queue_scenario(sdb, base, env, "stream200", 200, "idleq_order", emit=emit),
            queue_scenario(sdb, base, env, "indep200hook", 200, None, recover="hook", emit=emit),
        ]
        R["cap"] = cap_scenario(sdb, base, emit)
        R["code_refs"] = code_refs(iso)
        emit({"phase": "code_refs", **R["code_refs"]})
    finally:
        # 측정이 띄운 프로세스만 정리 (SEEN·격리 경로) → 잔존 0 확인
        time.sleep(2)
        try:
            left = proc_sample(iso, exclude)["resid_procs"] if "iso" in dir() else 0
        except Exception:  # noqa: BLE001
            left = -1
        if left:
            for pid, ct in list(SEEN):
                if _alive(pid, ct):
                    try:
                        psutil.Process(pid).kill()
                    except psutil.Error:
                        pass
            time.sleep(2)
            left = proc_sample(iso, exclude)["resid_procs"]
        R["final_resid"] = left
        sys.path[:] = [p for p in sys.path if not p.startswith(base)]
        for _ in range(5):
            shutil.rmtree(base, ignore_errors=True)
            if not os.path.exists(base):
                break
            time.sleep(2)
        R["cleanup"] = "완료" if not os.path.exists(base) else "일부 남음"
        R["real_after"] = real_state_probe()
        R["t_end"] = time.strftime("%H:%M:%S")
        emit({"phase": "end", "final_resid": left, "cleanup": R["cleanup"], "real_after": R["real_after"]})
        fo.close()
    R["verdict"] = verdicts(R)
    write_md(out_md, R)
    with open(out_jsonl, "a", encoding="utf-8") as f:
        f.write(json.dumps({"phase": "verdict", "items": R["verdict"]}, ensure_ascii=False) + "\n")
    print("\n".join(R["verdict"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
