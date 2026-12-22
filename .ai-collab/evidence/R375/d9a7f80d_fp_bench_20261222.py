import glob, os, sys, time, statistics, importlib.util
sys.path.insert(0, sys.argv[2] + "/lib")
spec = importlib.util.spec_from_file_location("statusline_context", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
try:
    import psutil; print(f"부하 시작: cpu {psutil.cpu_percent(0.5)}% mem {psutil.virtual_memory().percent}%")
except ImportError: psutil = None
home = os.path.expanduser("~")
fs = sorted(glob.glob(home + "/.claude*/projects/*/*.jsonl"), key=os.path.getsize, reverse=True)
p = fs[0]; size = os.path.getsize(p); print(f"대상 크기 {size/2**20:.1f}MiB")
st = os.stat(p)
ent = {"size": st.st_size, "off": st.st_size, "mtime": st.st_mtime_ns, "full": time.time_ns() - 2000 * 10**9, "head": ""}
def med(f, n=9):
    ts = []
    for _ in range(n):
        t = time.perf_counter(); f(); ts.append((time.perf_counter() - t) * 1000)
    return ts[0], statistics.median(ts), min(ts), max(ts)
r = med(lambda: m._scan_head(p, st.st_size)); print("다섯 창 지문 _scan_head  1회차 %.2fms 중앙 %.2fms 최소~최대 %.2f~%.2fms" % r)
r = med(lambda: m._scan_fp_due(os.stat(p), ent, time.time_ns()), 50); print("판정 _scan_fp_due+stat  1회차 %.3fms 중앙 %.3fms 최소~최대 %.3f~%.3fms" % r)
r = med(lambda: os.stat(p), 50); print("stat 만(HEAD 경로)       1회차 %.3fms 중앙 %.3fms 최소~최대 %.3f~%.3fms" % r)
if psutil: print(f"부하 끝: cpu {psutil.cpu_percent(0.5)}% mem {psutil.virtual_memory().percent}%")
