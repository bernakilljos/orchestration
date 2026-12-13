"""R375 78e49824 실측 — statusline_context._cached_cmd 동시 호출 시 실제 명령 실행 횟수·응답 지연.

격리 임시 프로젝트만 사용 (운영 캐시 미사용). 시나리오:
  cold  = 캐시 파일 없음 (첫 렌더) · N 프로세스 동시 호출
  stale = 같은 argv 의 기한 지난 값 있음 · N 프로세스 동시 호출
  fresh = 기한 안 값 있음 · N 프로세스 동시 호출
측정 대상 명령 = 실행마다 카운터 파일에 한 줄 쓰고 SLEEP 초 자는 python (진단 스크립트 대역).
실행: python -X utf8 78e4_cold_cache_measure.py <kit 루트> [N] [SLEEP] → JSON 출력
"""
import json
import multiprocessing as mp
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path


def _worker(kit, proj, argv, start_at, q):
    sys.path.insert(0, str(Path(kit) / ".claude" / "scripts"))
    sys.path.insert(0, str(Path(kit) / ".claude" / "scripts" / "lib"))
    import statusline_context as sc
    while time.time() < start_at:
        time.sleep(0.001)
    t0 = time.perf_counter()
    rc, out, age = sc._cached_cmd(proj, "measure", argv, 60)
    q.put({"rc": rc, "out": (out or "").strip(), "age": round(age, 2), "ms": round((time.perf_counter() - t0) * 1000)})


def run(kit, scenario, n, sleep):
    proj = tempfile.mkdtemp(prefix="78e4-")
    try:
        st = Path(proj) / ".claude" / "state"
        st.mkdir(parents=True)
        counter = Path(proj) / "runs.txt"
        code = ("import time,sys;open(sys.argv[1],'a').write('x\\n');time.sleep(float(sys.argv[2]));print('new')")
        argv = [sys.executable, "-c", code, str(counter), str(sleep)]
        if scenario in ("stale", "fresh"):
            ts = time.time() - (3600 if scenario == "stale" else 1)
            (st / "statusline-cmd-cache.json").write_text(
                json.dumps({"measure": {"ts": ts, "rc": 0, "out": "old\n", "argv": argv}}), encoding="utf-8")
        q = mp.Queue()
        start_at = time.time() + 1.5
        ps = [mp.Process(target=_worker, args=(kit, proj, argv, start_at, q)) for _ in range(n)]
        for p in ps:
            p.start()
        res = [q.get(timeout=60) for _ in ps]
        for p in ps:
            p.join(30)
        runs = len(counter.read_text().splitlines()) if counter.exists() else 0
        ms = sorted(r["ms"] for r in res)
        return {"scenario": scenario, "callers": n, "cmd_sec": sleep, "cmd_runs": runs,
                "answers": {k: sum(1 for r in res if r["out"] == k) for k in ("new", "old", "")},
                "latency_ms": {"min": ms[0], "p50": ms[len(ms) // 2], "max": ms[-1]}}
    finally:
        shutil.rmtree(proj, ignore_errors=True)


if __name__ == "__main__":
    kit = sys.argv[1]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    sleep = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
    print(json.dumps([run(kit, s, n, sleep) for s in ("cold", "stale", "fresh")], ensure_ascii=False, indent=1))
