"""476974b7 원인 조사: ordered+경합에서 0.5초 예산 초과 호출의 단계별 시간 분해 (격리 임시 DB)."""
import json, multiprocessing as mp, os, sqlite3, sys, tempfile, time
from pathlib import Path
KIT = Path(sys.argv[1]).resolve(); OUT = Path(sys.argv[2])
M, N = int(sys.argv[3]), int(sys.argv[4])
LIB = str(KIT / ".claude" / "scripts" / "lib")
DDL = ("CREATE TABLE IF NOT EXISTS ev (eid TEXT, proc INTEGER, seq INTEGER, at REAL)",)

def worker(args):
    db, i, n, bar = args
    sys.path.insert(0, LIB)
    import state_db as sd
    cur = {}
    def wrap(name, fn):
        def w(*a, **k):
            t = time.perf_counter()
            try:
                return fn(*a, **k)
            finally:
                cur.setdefault(name, 0.0); cur[name] += time.perf_counter() - t
        return w
    for nm in ("_stream_scan", "_sequence_intake", "_next_seq", "_spool_write", "spool_replay", "_count_at_least"):
        setattr(sd, nm, wrap(nm, getattr(sd, nm)))
    _fs = os.fsync
    def fs(fd):
        t = time.perf_counter(); _fs(fd); cur.setdefault("fsync", 0.0); cur["fsync"] += time.perf_counter() - t
    os.fsync = fs
    BS = sd.BoundedSession
    class TB(BS):
        def commit(self):
            t = time.perf_counter()
            try: return super().commit()
            finally: cur.setdefault("commit", 0.0); cur["commit"] += time.perf_counter() - t
        def sql(self, *a, **k):
            t = time.perf_counter()
            try: return super().sql(*a, **k)
            finally: cur.setdefault("sql", 0.0); cur["sql"] += time.perf_counter() - t
    sd.BoundedSession = TB
    bar.wait(); over = []; lat = []
    for k in range(n):
        cur.clear(); t0 = time.perf_counter()
        r = sd.bounded_insert(db, "load", [("INSERT INTO ev VALUES (?,?,?,?)", [f"p{i}-{k}", i, k, time.time()])],
                              setup=DDL, stream=f"s{i}")
        el = time.perf_counter() - t0; lat.append(el)
        if el > 0.5:
            over.append({"ms": round(el * 1000, 1), "r": r, **{a: round(b * 1000, 1) for a, b in cur.items()}})
    return over, lat

def locker(db, stop):
    c = sqlite3.connect(db, timeout=5)
    while not stop.is_set():
        try:
            c.execute("BEGIN IMMEDIATE"); time.sleep(0.3); c.execute("COMMIT")
        except sqlite3.Error: pass
        time.sleep(0.2)
    c.close()

if __name__ == "__main__":
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        db = os.path.join(td, "t.db"); sqlite3.connect(db).executescript(DDL[0] + ";").close()
        mgr = mp.Manager(); bar = mgr.Barrier(M); stop = mp.Event()
        lk = mp.Process(target=locker, args=(db, stop)); lk.start()
        with mp.Pool(M) as p:
            res = p.map(worker, [(db, i, N, bar) for i in range(M)])
        stop.set(); lk.join()
        over = [o for r in res for o in r[0]]; lat = sorted(x for r in res for x in r[1])
        q = lambda f: round(lat[min(len(lat) - 1, int(f * len(lat)))] * 1000, 1)
        keys = sorted({k for o in over for k in o if k not in ("ms", "r")})
        avg = {k: round(sum(o.get(k, 0) for o in over) / max(1, len(over)), 1) for k in keys}
        out = {"M": M, "N": N, "calls": len(lat), "p50": q(.5), "p95": q(.95), "max": q(1.0), "over_0.5s": len(over),
               "over_avg_phase_ms": avg, "over_worst5": sorted(over, key=lambda o: -o["ms"])[:5]}
        OUT.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8"); print(json.dumps(out, ensure_ascii=False, indent=1))
