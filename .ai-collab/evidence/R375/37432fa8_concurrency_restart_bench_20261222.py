# -*- coding: utf-8 -*-
"""R375 37432fa8 잔여 — 동시 읽기·쓰기 / 쓰기 중 강제 종료 후 재기동 / 대체 물리·논리 I/O (psutil) — 임시 폴더 전용.

대상 = 운영 정본 쓰기 함수 그대로: request-ledger.py 의 `_Lock`(OS 파일 잠금) + `_atomic_write`(임시 파일 → fsync → os.replace).
  모듈은 CLAUDE_PROJECT_DIR=<임시 폴더> 로 불러 운영 원장·상태에는 쓰지 않는다 (_guard_operational 기준과 같음).
대조군 = «잠금 없이 제자리 덮어쓰기»(open('wb')) — 측정 방법이 깨짐·유실을 실제로 잡는지 확인(역검증)용.

사용: python -X utf8 37432fa8_concurrency_restart_bench_20261222.py [all|conc|kill]
한계: psutil.Process.io_counters 는 Windows 에서 «프로세스가 요청한 읽기/쓰기 바이트»(캐시 포함 논리 I/O) ·
      disk_io_counters 는 시스템 전체 물리 디스크 누계(다른 프로세스·회귀 게이트 포함) → 물리 I/O 는 시스템 차분의 상한 근사.
      WPR/WPA(관리자) 미사용 — 파일별 물리 I/O 귀속은 불가."""
import hashlib
import importlib.util
import json
import multiprocessing as mp
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

RL = Path(os.environ.get("R375_BENCH_RL") or Path(__file__).resolve().parents[3] / ".claude" / "scripts" / "request-ledger.py")
SIZES = [("100KB", 100 * 1024), ("1MB", 2 ** 20), ("10MB", 10 * 2 ** 20)]


def load():
    return {"cpu": psutil.cpu_percent(0.5), "ram": psutil.virtual_memory().percent}


def _rl(root: str):
    os.environ["CLAUDE_PROJECT_DIR"] = root
    spec = importlib.util.spec_from_file_location("rl_bench_37432fa8", RL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _doc(gen: int, counts: dict, size: int) -> bytes:
    """세대·카운터·채움 + 본문 sha256 — 읽은 쪽이 «완전한 한 판» 인지 확인 가능."""
    body = {"gen": gen, "counts": counts, "pad": "x" * max(0, size - 200 - 30 * len(counts))}
    raw = json.dumps(body, sort_keys=True).encode()
    return json.dumps({"sha": hashlib.sha256(raw).hexdigest(), "body": body}, sort_keys=True).encode()


def _check(raw: bytes):
    d = json.loads(raw)
    raw2 = json.dumps(d["body"], sort_keys=True).encode()
    if hashlib.sha256(raw2).hexdigest() != d["sha"]:
        raise ValueError("sha 불일치")
    return d["body"]


# ── 동시 읽기·쓰기 ────────────────────────────────────────────────────────────────
def writer(root, path, wid, n, size, mode, q):
    m = _rl(root) if mode == "kit" else None
    p = Path(path)
    io0 = psutil.Process().io_counters()
    lat, refused = [], 0
    for _ in range(n):
        t = time.perf_counter()
        if mode == "kit":
            try:
                with m._Lock():
                    b = _check(p.read_bytes())
                    b["counts"][str(wid)] = b["counts"].get(str(wid), 0) + 1
                    m._atomic_write(p, _doc(b["gen"] + 1, b["counts"], size))
            except m.LedgerError:                           # 잠금 30초·교체 10초 초과 = 저장 거부(호출자에 오류) — 조용한 유실과 구분해 셈
                refused += 1
        else:                                               # 대조군: 잠금 없음 · 제자리 덮어쓰기
            try:
                b = _check(p.read_bytes())
            except Exception:  # noqa: BLE001
                b = {"gen": 0, "counts": {}}
            b["counts"][str(wid)] = b["counts"].get(str(wid), 0) + 1
            with open(p, "wb") as f:
                f.write(_doc(b["gen"] + 1, b["counts"], size))
        lat.append((time.perf_counter() - t) * 1000)
    io1 = psutil.Process().io_counters()
    q.put(("w", wid, lat, io1.write_bytes - io0.write_bytes, io1.read_bytes - io0.read_bytes, refused))


def reader(path, stop, q):
    p = Path(path)
    ok = bad = err = 0
    seen = set()
    while not stop.is_set():
        try:
            raw = p.read_bytes()
        except OSError:
            err += 1                                        # 교체 순간 Windows 공유 위반 등 = 읽기 실패(깨짐 아님) 따로 셈
            continue
        try:
            seen.add(_check(raw)["gen"])
            ok += 1
        except Exception:  # noqa: BLE001
            bad += 1
    q.put(("r", ok, bad, err, len(seen)))


def conc(rounds=3, writers=4, per=15, readers=2):
    print("[동시 읽기·쓰기] writers", writers, "× 갱신", per, "· readers", readers, "· 라운드", rounds, "· load", load())
    for mode in ("kit", "naive"):
        for name, size in SIZES:
            rows = []
            for r in range(rounds):
                with tempfile.TemporaryDirectory(prefix="r375_37432fa8_c_") as d:
                    p = Path(d) / "state.json"
                    p.write_bytes(_doc(0, {}, size))
                    q, stop = mp.Queue(), mp.Event()
                    d0 = psutil.disk_io_counters()
                    t = time.perf_counter()
                    rs = [mp.Process(target=reader, args=(str(p), stop, q)) for _ in range(readers)]
                    ws = [mp.Process(target=writer, args=(d, str(p), i, per, size, mode, q)) for i in range(writers)]
                    for x in rs + ws:
                        x.start()
                    res = [q.get(timeout=600) for _ in ws]
                    for x in ws:
                        x.join()
                    wall = (time.perf_counter() - t) * 1000
                    stop.set()
                    res += [q.get(timeout=60) for _ in rs]
                    for x in rs:
                        x.join()
                    d1 = psutil.disk_io_counters()
                    try:
                        fin = _check(p.read_bytes())
                        total, final_ok = sum(fin["counts"].values()), True
                    except Exception:  # noqa: BLE001
                        total, final_ok = -1, False
                    lat = [x for e in res if e[0] == "w" for x in e[2]]
                    rd = [e for e in res if e[0] == "r"]
                    refused = sum(e[5] for e in res if e[0] == "w")
                    rows.append({"wall": wall, "lost": writers * per - refused - total if final_ok else None, "final_ok": final_ok,
                                 "refused": refused,
                                 "p50": statistics.median(lat), "p95": sorted(lat)[int(len(lat) * .95)],
                                 "rok": sum(e[1] for e in rd), "rbad": sum(e[2] for e in rd), "rerr": sum(e[3] for e in rd),
                                 "gens": max(e[4] for e in rd),
                                 "proc_w": sum(e[3] for e in res if e[0] == "w"), "proc_r": sum(e[4] for e in res if e[0] == "w"),
                                 "disk_w": d1.write_bytes - d0.write_bytes, "disk_r": d1.read_bytes - d0.read_bytes,
                                 "leftover_tmp": len(list(Path(d).glob("*.tmp")))})
            med = lambda k: statistics.median([x[k] for x in rows])   # noqa: E731
            upd = writers * per
            print(f"{mode}\t{name}\t유실 {[x['lost'] for x in rows]}\t저장 거부(오류 반환) {[x['refused'] for x in rows]}\t최종본 정상 {[x['final_ok'] for x in rows]}\t"
                  f"읽기 정상/깨짐/실패 {sum(x['rok'] for x in rows)}/{sum(x['rbad'] for x in rows)}/{sum(x['rerr'] for x in rows)}\t"
                  f"wall 중앙 {med('wall'):.0f}ms\t갱신 p50/p95 {med('p50'):.1f}/{med('p95'):.1f}ms\t"
                  f"IOPS≈{upd / (med('wall') / 1000):.1f}갱신/s\t프로세스 쓰기 {med('proc_w') / upd / 1024:.0f}KiB/갱신\t"
                  f"디스크(시스템) 쓰기 {med('disk_w') / 2**20:.1f}MiB 읽기 {med('disk_r') / 2**20:.1f}MiB\t남은 tmp {[x['leftover_tmp'] for x in rows]}")
    print("load_end", load())


# ── 쓰기 중 강제 종료 → 재기동 ────────────────────────────────────────────────────────
_CHILD = r"""
import sys, importlib.util, json, hashlib, os
from pathlib import Path
sys.path.insert(0, sys.argv[5])
import bench
mode, root, path, size = sys.argv[1], sys.argv[2], Path(sys.argv[3]), int(sys.argv[4])
m = bench._rl(root) if mode == "kit" else None
print("READY", flush=True)
g = 0
while True:
    g += 1
    raw = bench._doc(g, {"k": g}, size)
    if mode == "kit":
        with m._Lock():
            m._atomic_write(path, raw)
    else:
        with open(path, "wb") as f:
            f.write(raw)
"""


def kill(trials=20):
    print("[쓰기 중 강제 종료 → 재기동] 시도", trials, "· load", load())
    os.environ["R375_BENCH_RL"] = str(RL)                          # 자식(임시 폴더 사본 모듈)도 같은 정본 request-ledger.py
    alias = Path(tempfile.gettempdir()) / "r375_37432fa8_bench_mod"
    alias.mkdir(exist_ok=True)
    (alias / "bench.py").write_bytes(Path(__file__).read_bytes())    # 자식이 import 할 이름
    for mode in ("kit", "naive"):
        for name, size in SIZES:
            bad = ok = 0
            rec, tmps, lockwait = [], [], []
            for i in range(trials):
                with tempfile.TemporaryDirectory(prefix="r375_37432fa8_k_") as d:
                    p = Path(d) / "state.json"
                    p.write_bytes(_doc(0, {"k": 0}, size))
                    c = subprocess.Popen([sys.executable, "-c", _CHILD, mode, d, str(p), str(size), str(alias)],
                                         stdout=subprocess.PIPE, text=True)
                    assert c.stdout.readline().strip() == "READY"
                    time.sleep(random.Random(i).uniform(0.05, 0.6))   # 쓰기 반복 중 임의 시점
                    c.kill()                                           # TerminateProcess (정리 코드 실행 안 됨)
                    c.wait()
                    t = time.perf_counter()                            # 재기동 = 새 프로세스가 읽고 다시 잠금·쓰기
                    r = subprocess.run([sys.executable, "-c",
                                        "import sys;sys.path.insert(0,sys.argv[4]);import bench;from pathlib import Path;"
                                        "p=Path(sys.argv[2]);b=bench._check(p.read_bytes());"
                                        "m=bench._rl(sys.argv[1]) if sys.argv[3]=='kit' else None\n"
                                        "if m:\n  import time;t=time.perf_counter()\n  with m._Lock(): m._atomic_write(p, bench._doc(b['gen']+1,{'k':b['gen']+1},100))\n"
                                        "  print('LOCK', (time.perf_counter()-t)*1000)\n"
                                        "print('GEN', b['gen'])",
                                        d, str(p), mode, str(alias)], capture_output=True, text=True, timeout=120)
                    rec.append((time.perf_counter() - t) * 1000)
                    if r.returncode == 0 and "GEN" in r.stdout:
                        ok += 1
                        for ln in r.stdout.splitlines():
                            if ln.startswith("LOCK"):
                                lockwait.append(float(ln.split()[1]))
                    else:
                        bad += 1
                    tmps.append(len(list(Path(d).glob("*.tmp"))))
            print(f"{mode}\t{name}\t재기동 읽기 정상 {ok}/{trials} · 깨짐 {bad}\t남은 임시 파일 {sum(tmps)}개(시도 {sum(1 for x in tmps if x)}회)\t"
                  f"재기동(읽기+재쓰기) 중앙 {statistics.median(rec):.0f}ms\t" +
                  (f"잠금 재획득 중앙 {statistics.median(lockwait):.1f}ms 최대 {max(lockwait):.1f}ms" if lockwait else ""))
    print("load_end", load())


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "all"
    print("결과 원문(1차 실행 동시 측정 포함): 37432fa8_dev_20261222.md")
    print("python", sys.version.split()[0], "psutil", psutil.__version__, "disk:", "NVMe SSD (2f1a5cb7 §6 Get-PhysicalDisk)")
    if what in ("all", "conc"):
        conc()
    if what in ("all", "kill"):
        kill()
