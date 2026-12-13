"""R375 476974b7 — 훅 기록 경로(state_db.bounded_insert → 스풀 → spool_drain) 실제 부하 실측 (격리 임시 DB · 운영 orca.db 무관).

시나리오:
  normal   : M 프로세스 × N 이벤트 동시 기록
  contended: 위 + 잠금 보유 프로세스(0.3초 쓰기 잠금 / 0.2초 쉼 반복)로 강제 스풀
  ordered  : contended + stream 지정(프로세스별 흐름) → 흐름 안 순서 역전 측정
측정: 접수(ok*/spooled) · 거부(spool-full/fail) · drain 뒤 commit 행 · 고유 eid · 중복 · 유실(접수−고유) · 지연 p50/p95/max ·
      스풀 최대 대기(1초 표본) · 순서 역전 수. 사용법: python 476974b7_fixture_load_measure.py <kit> <out.json> [runs] [M] [N]
"""
import json
import multiprocessing as mp
import os
import sqlite3
import statistics
import sys
import tempfile
import time
from pathlib import Path

KIT = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(KIT / ".claude" / "scripts" / "lib"))
DDL = ("CREATE TABLE IF NOT EXISTS ev (eid TEXT, proc INTEGER, seq INTEGER, at REAL)",)


def worker(args):
    db, i, n, stream, bar = args
    sys.path.insert(0, str(KIT / ".claude" / "scripts" / "lib"))
    import state_db as sd
    bar.wait()
    res, lat = [], []
    for k in range(n):
        t0 = time.perf_counter()
        r = sd.bounded_insert(db, "load", [("INSERT INTO ev VALUES (?,?,?,?)", [f"p{i}-{k}", i, k, time.time()])],
                              setup=DDL, stream=(f"s{i}" if stream else None))
        lat.append(time.perf_counter() - t0)
        res.append(r.split(":")[0].split("+")[0])
    return res, lat


def locker(db, stop):
    c = sqlite3.connect(db, timeout=5)
    while not stop.is_set():
        try:
            c.execute("BEGIN IMMEDIATE")
            time.sleep(0.3)
            c.execute("COMMIT")
        except sqlite3.Error:
            pass
        time.sleep(0.2)
    c.close()


def spool_sampler(db, stop, peak):
    import state_db as sd
    while not stop.is_set():
        s = sd.spool_stats(db)
        peak.value = max(peak.value, s["json"] + s["ordered"] + s["intake"] + s["inflight"])
        time.sleep(1.0)


def run(scn, m, n):
    import state_db as sd
    tmp = Path(tempfile.mkdtemp(prefix="orch476974b7_"))
    db = str(tmp / "fixture.db")
    c = sqlite3.connect(db)
    c.execute(DDL[0])
    c.commit()
    c.close()
    mgr = mp.Manager()
    bar, stop, peak = mgr.Barrier(m), mgr.Event(), mgr.Value("i", 0)
    lk = mp.Process(target=locker, args=(db, stop)) if scn != "normal" else None
    sp = mp.Process(target=spool_sampler, args=(db, stop, peak))
    sp.start()
    if lk:
        lk.start()
    t0 = time.time()
    with mp.Pool(m) as pool:
        outs = pool.map(worker, [(db, i, n, scn == "ordered", bar) for i in range(m)])
    write_s = time.time() - t0
    stop.set()
    if lk:
        lk.join()
    sp.join()
    t1 = time.time()
    drains = []
    for _ in range(20):
        d = sd.spool_drain(db, budget=30)
        drains.append(d.get("status"))
        if d.get("status") in ("empty", "drained"):
            break
    drain_s = time.time() - t1
    res = [r for o in outs for r in o[0]]
    lat = sorted(x for o in outs for x in o[1])
    acc = sum(1 for r in res if r in ("ok", "spooled"))
    c = sqlite3.connect(db)
    rows = c.execute("SELECT COUNT(*), COUNT(DISTINCT eid) FROM ev").fetchone()
    inv = 0
    for i in range(m):
        seqs = [s for (s,) in c.execute("SELECT seq FROM ev WHERE proc=? ORDER BY rowid", (i,))]
        inv += sum(1 for a, b in zip(seqs, seqs[1:]) if b < a)
    c.close()
    st = sd.spool_stats(db)
    q = lambda p: round(lat[min(len(lat) - 1, int(len(lat) * p))] * 1000, 1)  # noqa: E731
    return {"scenario": scn, "M": m, "N": n, "calls": len(res),
            "result_counts": {k: res.count(k) for k in sorted(set(res))},
            "accepted": acc, "rows": rows[0], "distinct": rows[1], "duplicates": rows[0] - rows[1],
            "lost": acc - rows[1], "order_inversions": inv, "spool_peak_files": peak.value,
            "spool_after": {k: st[k] for k in ("json", "ordered", "intake", "inflight", "held", "failed", "unknown")},
            "blocked_streams": st["blocked"], "drain_status": drains, "write_s": round(write_s, 2), "drain_s": round(drain_s, 2),
            "lat_ms_p50": q(0.5), "lat_ms_p95": q(0.95), "lat_ms_max": round(lat[-1] * 1000, 1), "tmp": str(tmp)}


if __name__ == "__main__":
    out = Path(sys.argv[2])
    runs = int(sys.argv[3]) if len(sys.argv) > 3 else 3
    m = int(sys.argv[4]) if len(sys.argv) > 4 else 4
    n = int(sys.argv[5]) if len(sys.argv) > 5 else 300
    allr = []
    for scn in ("normal", "contended", "ordered"):
        for r in range(runs):
            x = run(scn, m, n)
            x["run"] = r + 1
            allr.append(x)
            print(json.dumps(x, ensure_ascii=False), flush=True)
    out.write_text(json.dumps(allr, ensure_ascii=False, indent=1), encoding="utf-8")
