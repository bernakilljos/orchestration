"""R375 0faec58a 잔여 계측 (12-14): 프로세스 소유권 + CPU·working set·private·handle·commit 시계열 + 계측 부하.
읽기 전용 · 어떤 프로세스도 종료·변경하지 않음. 사용: python -X utf8 <this> <out.json> [초] [간격]"""
import json, os, sys, time
from pathlib import Path
import psutil

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))


def real_commit():
    """46d2b9f6 0faec58a: 실제 commit = 기존 정본 repair_sandbox.commit_memory (Windows GetPerformanceInfo ·
    CommitTotal·CommitLimit 페이지 × PageSize → 바이트 · 공식 PERFORMANCE_INFORMATION 계약) · 실패 = None + 사유 (UNKNOWN · 근사로 대체 X)."""
    try:
        import repair_sandbox as _sb
        m = _sb.commit_memory() or {}
    except Exception as e:  # noqa: BLE001 — 읽기 실패 = 미측정
        return None, "import 실패 %s" % type(e).__name__
    if not m.get("measured", "percent" in m):
        return None, str(m.get("reason") or "측정 실패")
    return m.get("percent"), "GetPerformanceInfo"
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
        cpct, csrc = real_commit()
        row = {"t": round(time.time() - t0, 1), "sys_cpu": psutil.cpu_percent(None), "ram_pct": vm.percent,
               "commit_pct": cpct, "commit_source": csrc,            # 실제 값 (없으면 None · UNKNOWN)
               "commit_like_pct": round(100 * (vm.total - vm.available + sw.used) / (vm.total + sw.total), 1),   # 종전 근사 (비교용)
               "procs": [], "exited": [], "denied": []}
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
                                         "handles": p.num_handles() if hasattr(p, "num_handles") else None,
                                         "threads": p.num_threads()})         # 1f88ce4d: 원문 «handle/thread» 의 스레드 수
            except psutil.NoSuchProcess:
                # 누락 종료 반례: 종료를 조용히 버리지 않고 PID+생성 시각과 함께 기록 (PID 재사용 구분)
                row["exited"].append({"pid": pid, "created": round(getattr(p, "_create_time", 0) or 0, 1)})
                procs.pop(pid, None)
            except psutil.AccessDenied:
                row["denied"].append(pid)                     # 권한 거부 = 종료 아님 (미관측 · 추적 유지)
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
