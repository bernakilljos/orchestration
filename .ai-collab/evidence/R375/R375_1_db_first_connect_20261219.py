"""R375#1 DB 동시 최초 연결 반복 측정 (읽기 전용 · 운영 DB 무관 · 빈 임시 폴더만).

사용: python -X utf8 R375_1_db_first_connect_20261219.py <출력 json>
- 무경합: N 개 프로세스가 같은 시각에 빈 임시 폴더의 같은 DB 로 improvement_db.connect (최초 생성 경합)
- 경합: 다른 프로세스가 BEGIN IMMEDIATE 로 쓰기 잠금을 HOLD 초 잡은 동안 N 개가 connect → 30초 대기 상한 중 실제 사용 시간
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

LIB = Path(__file__).resolve().parents[3] / ".claude" / "scripts" / "lib"


def _worker(db, start_at, q):
    sys.path.insert(0, str(LIB))
    import improvement_db
    while time.time() < start_at:
        time.sleep(0.001)
    t0 = time.perf_counter()
    try:
        c = improvement_db.connect(Path(db))
        c.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()
        c.close()
        q.put((time.perf_counter() - t0, None))
    except Exception as e:  # noqa: BLE001 - 측정: 실패도 기록
        q.put((time.perf_counter() - t0, f"{type(e).__name__}: {e}"))


def _holder(db, hold, ready):
    sys.path.insert(0, str(LIB))
    import improvement_db
    improvement_db.connect(Path(db)).close()          # 스키마 먼저 생성
    c = sqlite3.connect(db, timeout=30)
    c.execute("BEGIN IMMEDIATE")
    ready.set()
    time.sleep(hold)
    c.rollback()
    c.close()


def run(n, hold=0.0):
    d = tempfile.mkdtemp(prefix="r375_1_")
    db = os.path.join(d, "improvement.db")
    q = mp.Queue()
    h = None
    if hold:
        ready = mp.Event()
        h = mp.Process(target=_holder, args=(db, hold, ready))
        h.start()
        ready.wait(30)
    start_at = time.time() + 1.0
    ps = [mp.Process(target=_worker, args=(db, start_at, q)) for _ in range(n)]
    for p in ps:
        p.start()
    res = [q.get(timeout=120) for _ in ps]
    for p in ps:
        p.join()
    if h:
        h.join()
    return res


def main():
    out = {"python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version, "rows": []}
    plans = [(8, 0.0), (16, 0.0), (32, 0.0), (8, 2.0), (16, 2.0)]
    for n, hold in plans:
        secs, errs = [], []
        for _ in range(5):
            for s, e in run(n, hold):
                secs.append(s)
                if e:
                    errs.append(e)
        secs.sort()
        out["rows"].append({
            "procs": n, "rounds": 5, "hold_sec": hold, "fail": len(errs), "total": len(secs),
            "median": round(statistics.median(secs), 3), "p90": round(secs[int(len(secs) * 0.9) - 1], 3),
            "max": round(secs[-1], 3), "over_1s": sum(1 for s in secs if s > 1), "errors": errs[:3]})
        print(out["rows"][-1], flush=True)
    Path(sys.argv[1]).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
