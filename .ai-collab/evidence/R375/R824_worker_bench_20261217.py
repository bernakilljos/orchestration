"""R824 일꾼 수 비교 (지시 090c9cb3 · 사용자 «5분씩 1~6개와 동적»). 게이트·push 가 끝난 뒤 «단독» 으로만 실행한다.

같은 커밋의 고정 작업 폴더 · 같은 시험 파일과 순서 · 같은 시간 창으로 일꾼 수만 바꾼다.
창이 끝나면 이 스크립트가 띄운 프로세스만 종료한다. 끝나지 않은 시험은 통과로 세지 않는다.
  python R824_worker_bench_20261217.py --window 300 --workers 1,2,3,4,5,6,dynamic --out 결과.json [--plan]
정책 A(1스레드)·B(2스레드·각 2GiB 하한)·C(2스레드·실측 메모리)는 «그 순간 몇 개를 허용하는가» 만 다르므로 개수를 계산해 함께 기록한다.
"""
import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PLUGIN = '''
import json, os, time
def pytest_runtest_logreport(report):
    if os.environ.get("PYTEST_XDIST_WORKER"):
        return
    with open(os.environ["BENCH_LOG"], "a", encoding="utf-8") as f:
        f.write(json.dumps([report.nodeid, report.when, report.outcome, round(report.duration, 3), time.time()]) + "\\n")
'''
POLICIES = {"A": (1, 0, 0), "B": (2, 2, 2), "C": (2, 0, 0)}


def git(*a, cwd=ROOT):
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout.strip()


def policy_workers(files):
    """정책별로 지금 허용되는 일꾼 수 (설정 파일은 바꾸지 않고 읽는 함수만 바꿔 끼움)."""
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import independent_verifier as iv
    base, real, out = dict(iv._gate_policy()), iv._gate_policy, {}
    os.environ.pop("ORCA_GATE_WORKERS", None)
    for name, (th, rss, commit) in {**POLICIES, "현재정책": (None,) * 3}.items():
        pol = dict(base) if th is None else {**base, "gate_worker_threads": th, "gate_worker_memory_floor_gb": rss, "gate_worker_commit_floor_gb": commit}
        iv._gate_policy = lambda *a, _p=pol, **k: _p
        try:
            out[name] = {"workers": iv._gate_workers(ROOT, files), "why": str(iv._LAST_GATE_WORKERS.get("why"))[:400]}
        except Exception as e:  # noqa: BLE001 — 계산 실패도 결과로 남긴다
            out[name] = {"workers": None, "why": f"{type(e).__name__}: {e}"}
        finally:
            iv._gate_policy = real
    return out


def others():
    """비교를 흐리는 다른 시험·게이트 (이 스크립트가 띄운 것 제외)."""
    import psutil
    mine, found = {os.getpid(), os.getppid()}, []
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        c = " ".join(p.info["cmdline"] or [])
        if p.info["pid"] not in mine and (p.info["name"] or "").lower().startswith("python") and ("pytest" in c or "gate-isolated" in c):
            found.append(p.info["pid"])
    return found


def run_window(tree, files, n, window, tmp, cycle):
    import psutil
    log = tmp / f"w{n}-{cycle}.jsonl"
    env = {**os.environ, "BENCH_LOG": str(log), "PYTHONPATH": str(tmp), "PYTHONUTF8": "1"}
    cmd = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "bench_plugin", "--tb=no", "-m", "not timing",
           *(["-n", str(n), "--dist", "loadfile"] if n else []), *files]
    ring, stop = [], threading.Event()
    io0, t0 = psutil.disk_io_counters(), time.time()
    p = subprocess.Popen(cmd, cwd=tree, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=0x08000000 if os.name == "nt" else 0)
    root, seen = psutil.Process(p.pid), {}

    def sample():
        while not stop.wait(1.0):
            rss = commit = 0
            try:
                for q in [root, *root.children(recursive=True)]:
                    seen[q.pid] = q
                    m = q.memory_info()
                    rss, commit = rss + m.rss, commit + getattr(m, "private", m.vms)
            except psutil.Error:
                pass
            ring.append((psutil.cpu_percent(None), rss, commit, psutil.virtual_memory().available))
    th = threading.Thread(target=sample, daemon=True)
    psutil.cpu_percent(None)
    th.start()
    try:
        rc = p.wait(timeout=window)
    except subprocess.TimeoutExpired:
        rc = None
    wall = time.time() - t0
    stop.set()
    th.join(3)
    for q in [*seen.values()]:
        try:
            if q.is_running():
                q.kill()
        except psutil.Error:
            pass
    left = [q.pid for q in psutil.wait_procs(list(seen.values()), timeout=10)[1]]
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    done, bad, phase, first = {}, {}, {"setup": 0.0, "call": 0.0, "teardown": 0.0}, None
    for nid, when, outcome, dur, at in rows:
        first = first or at - dur
        phase[when] = phase.get(when, 0.0) + dur
        if outcome == "failed":
            bad[nid] = when
        if when == "teardown":
            done[nid] = 1
    io1, k = psutil.disk_io_counters(), max(1, len(ring))
    return {"workers": n, "cycle": cycle, "rc": rc, "finished_all": rc is not None, "wall_sec": round(wall, 1),
            "startup_sec": round(first - t0, 1) if first else None, "done": len(done), "done_per_min": round(len(done) / wall * 60, 1),
            "failed": sorted(bad), "phase_sec": {a: round(b, 1) for a, b in phase.items()}, "files_touched": len({x.split("::")[0] for x in done}),
            "cpu_avg": round(sum(r[0] for r in ring) / k, 1), "cpu_ge90_pct": round(sum(r[0] >= 90 for r in ring) / k * 100, 1),
            "peak_rss_gb": round(max((r[1] for r in ring), default=0) / 2**30, 2), "peak_commit_gb": round(max((r[2] for r in ring), default=0) / 2**30, 2),
            "min_free_gb": round(min((r[3] for r in ring), default=0) / 2**30, 2),
            "disk_mb": round((io1.read_bytes + io1.write_bytes - io0.read_bytes - io0.write_bytes) / 2**20) if io0 and io1 else None,
            "left_processes": left, "done_ids": sorted(done)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=300)
    ap.add_argument("--workers", default="1,2,3,4,5,6,dynamic")
    ap.add_argument("--cycles", type=int, default=1)
    ap.add_argument("--seed", type=int, default=20261217)
    ap.add_argument("--out", required=True)
    ap.add_argument("--plan", action="store_true", help="실행하지 않고 조건만 출력")
    a = ap.parse_args()
    import psutil
    files = sorted(x for x in git("ls-files", ".claude/scripts/tests").splitlines() if Path(x).name.startswith("test_") and x.endswith(".py"))
    random.Random(a.seed).shuffle(files)
    meta = {"sha": git("rev-parse", "HEAD"), "files": len(files), "seed": a.seed, "window": a.window, "python": sys.version.split()[0],
            "logical_cpus": psutil.cpu_count(), "ram_gb": round(psutil.virtual_memory().total / 2**30, 2), "policy_workers": policy_workers(files)}
    dyn = meta["policy_workers"]["현재정책"]["workers"]
    order = [("dynamic", dyn) if w == "dynamic" else (w, int(w)) for w in a.workers.split(",")]
    print(json.dumps({**meta, "order": order, "others": others()}, ensure_ascii=False, indent=1), flush=True)
    if a.plan:
        return 0
    if others():
        print("다른 시험이 돌고 있어 시작하지 않음 (단독 조건)", flush=True)
        return 3
    res = []
    with tempfile.TemporaryDirectory(prefix="orca-bench-", ignore_cleanup_errors=True) as d:
        tmp, tree = Path(d), Path(d) / "wt"
        (tmp / "bench_plugin.py").write_text(PLUGIN, encoding="utf-8")
        git("worktree", "add", "--detach", "-f", str(tree), meta["sha"])
        try:
            for c in range(a.cycles):
                for label, n in (order if c % 2 == 0 else order[::-1]):
                    if n is None:
                        res.append({"label": label, "blocked": "동적 개수 계산 실패"})
                        continue
                    before = others()
                    r = {"label": label, "foreign_before": before, **run_window(tree, files, n, a.window, tmp, f"{label}-{c}"), "foreign_after": others()}
                    r["valid"] = not before and not r["foreign_after"] and not r["left_processes"]
                    res.append(r)
                    Path(a.out).write_text(json.dumps({"meta": meta, "results": res}, ensure_ascii=False, indent=1), encoding="utf-8")
                    print(json.dumps({k: v for k, v in r.items() if k != "done_ids"}, ensure_ascii=False)[:900], flush=True)
                    time.sleep(10)
        finally:
            git("worktree", "remove", "--force", str(tree))
    return 0


if __name__ == "__main__":
    sys.exit(main())
