"""R375 0faec58a 잔여 계측 (12-14): 프로세스 소유권 + CPU·working set·private·handle·commit 시계열 + 계측 부하.
읽기 전용 · 어떤 프로세스도 종료·변경하지 않음. 사용: python -X utf8 <this> <out.json> [초] [간격]"""
import json, os, sys, time
from pathlib import Path
import psutil

ROOT = Path(__file__).resolve().parents[3]
NAMES = {"claude.exe", "node.exe", "python.exe", "pythonw.exe", "bash.exe", "code.exe", "powershell.exe", "pwsh.exe", "git.exe"}


def owner(p, me_tree):
    try:
        cl = " ".join(p.cmdline()).lower()
        cwd = (p.cwd() or "").lower()
    except (psutil.Error, OSError):
        return "unknown"
    root = str(ROOT).lower()
    if p.pid in me_tree:
        return "measurer"
    if root in cl or cwd.startswith(root):
        return "this_project"
    if "orch-gate-" in cl or "orch-gate-" in cwd:
        return "this_project_gate"
    return "other"


def main():
    out = Path(sys.argv[1]); dur = float(sys.argv[2]) if len(sys.argv) > 2 else 300; iv = float(sys.argv[3]) if len(sys.argv) > 3 else 10
    me = psutil.Process()
    me_tree = {me.pid} | {c.pid for c in me.children(recursive=True)}
    me_cpu0 = me.cpu_times(); t0 = time.time()
    procs = {}
    samples = []
    for p in psutil.process_iter(["name"]):
        if (p.info["name"] or "").lower() in NAMES:
            try:
                p.cpu_percent(None); procs[p.pid] = p
            except psutil.Error:
                pass
    while time.time() - t0 < dur:
        time.sleep(iv)
        vm = psutil.virtual_memory(); sw = psutil.swap_memory()
        row = {"t": round(time.time() - t0, 1), "sys_cpu": psutil.cpu_percent(None), "ram_pct": vm.percent,
               "commit_like_pct": round(100 * (vm.total - vm.available + sw.used) / (vm.total + sw.total), 1), "procs": []}
        for p in psutil.process_iter(["name"]):
            if (p.info["name"] or "").lower() in NAMES and p.pid not in procs:
                try:
                    p.cpu_percent(None); procs[p.pid] = p
                except psutil.Error:
                    pass
        for pid, p in list(procs.items()):
            try:
                with p.oneshot():
                    mi = p.memory_info()
                    row["procs"].append({"pid": pid, "name": p.name(), "ppid": p.ppid(), "created": round(p.create_time(), 1),
                                         "owner": owner(p, me_tree), "cpu": p.cpu_percent(None),
                                         "ws_mb": round(mi.rss / 2**20, 1), "private_mb": round(getattr(mi, "private", mi.vms) / 2**20, 1),
                                         "handles": p.num_handles() if hasattr(p, "num_handles") else None})
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                procs.pop(pid, None)
        samples.append(row)
    me_cpu1 = me.cpu_times(); wall = time.time() - t0
    overhead = {"measurer_cpu_sec": round((me_cpu1.user + me_cpu1.system) - (me_cpu0.user + me_cpu0.system), 3),
                "wall_sec": round(wall, 1), "cpu_count": psutil.cpu_count(),
                "measurer_rss_mb": round(me.memory_info().rss / 2**20, 1)}
    overhead["measurer_cpu_pct_of_machine"] = round(100 * overhead["measurer_cpu_sec"] / (wall * overhead["cpu_count"]), 4)
    out.write_text(json.dumps({"overhead": overhead, "samples": samples}, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(overhead, ensure_ascii=False))


if __name__ == "__main__":
    main()
