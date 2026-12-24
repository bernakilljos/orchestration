# a60ef0ea 동일 조건 비교: HEAD 판 vs 스테이징 판 trace.events() — 새 프로세스 · ABBA · wall/CPU/peak RSS
import json, os, subprocess, sys, statistics, time
ROOT = r"C:\pjt\orchestration_v1"
SP = os.path.dirname(os.path.abspath(__file__))
def dump(spec, name):
    src = subprocess.run(["git", "-C", ROOT, "show", spec], capture_output=True).stdout
    d = os.path.join(SP, "a60v", name); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, "trace.py"), "wb").write(src)
    return d
A = dump("HEAD:.claude/scripts/lib/trace.py", "old")
B = dump(":.claude/scripts/lib/trace.py", "new")
CHILD = r'''
import sys, time, os, json, psutil
sys.path.insert(0, sys.argv[1]); import trace as tm
tids = json.load(open(sys.argv[2]))
p = psutil.Process(); c0 = p.cpu_times(); t0 = time.perf_counter()
n = 0
for t in tids: n += len(tm.events(t))
w = time.perf_counter() - t0; c1 = p.cpu_times()
mi = p.memory_info()
print(json.dumps({"wall_ms": w*1000/len(tids), "cpu_ms": ((c1.user-c0.user)+(c1.system-c0.system))*1000/len(tids), "peak_mb": getattr(mi, "peak_wset", mi.rss)/1e6, "n": n}))
'''
cf = os.path.join(SP, "a60_child.py"); open(cf, "w", encoding="utf-8").write(CHILD)
# 표본 trace_id: 실로그 이벤트에서 고르게 10개
import importlib.util
spec = importlib.util.spec_from_file_location("tmn", os.path.join(B, "trace.py")); tmn = importlib.util.module_from_spec(spec); spec.loader.exec_module(tmn)
path = os.path.join(ROOT, ".claude", "logs", "trace-events.jsonl")
print("file", path, os.path.getsize(path) if path else "?")
ids = []
with open(path, "rb") as f:
    for i, ln in enumerate(f):
        if i % 4000 == 0:
            try: ids.append(json.loads(ln)["trace_id"])
            except Exception: pass
ids = list(dict.fromkeys(ids))[:10]
tf = os.path.join(SP, "a60_tids.json"); json.dump(ids, open(tf, "w"))
res = {"old": [], "new": []}
order = ["old", "new", "new", "old"] * 3
for k in order:
    out = subprocess.run([sys.executable, "-X", "utf8", cf, A if k == "old" else B, tf], capture_output=True, text=True)
    r = json.loads(out.stdout.strip().splitlines()[-1]); res[k].append(r)
for k in ("old", "new"):
    rs = res[k]
    print(k, "n", rs[0]["n"], "wall p50 %.1f" % statistics.median(r["wall_ms"] for r in rs),
          "cpu p50 %.1f" % statistics.median(r["cpu_ms"] for r in rs),
          "peak MB p50 %.1f" % statistics.median(r["peak_mb"] for r in rs), "runs", len(rs))
json.dump(res, open(os.path.join(SP, "a60_abba_result.json"), "w"), indent=1)
