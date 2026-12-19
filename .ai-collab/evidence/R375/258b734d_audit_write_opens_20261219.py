import sys, os, runpy, json, collections, io, time
script, sub, payload = sys.argv[1], sys.argv[2], sys.argv[3]
opens = collections.Counter(); writes = collections.Counter()
def hook(ev, args):
    if ev == "open" and isinstance(args[0], str):
        mode = args[1] or "r"
        if any(c in str(mode) for c in "aw+"):
            opens[os.path.relpath(args[0]).replace(os.path.expanduser("~"), "<사용자폴더>")] += 1
sys.addaudithook(hook)
sys.argv = [script, sub]; sys.stdin = io.TextIOWrapper(io.BytesIO(payload.encode("utf-8")), encoding="utf-8")
t = time.perf_counter()
try: runpy.run_path(script, run_name="__main__")
except SystemExit: pass
dt = time.perf_counter() - t
sys.stderr.write(json.dumps({"sec": round(dt, 3), "write_opens_total": sum(opens.values()), "files": len(opens), "top": opens.most_common(12)}, ensure_ascii=False) + "\n")
