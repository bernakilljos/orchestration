import os, sys, subprocess, time, json, atexit
_LOG = os.environ.get("C871_LOG")
if _LOG:
    _orig_run = subprocess.run
    _orig_init = subprocess.Popen.__init__
    _st = {"run_n": 0, "run_sec": 0.0, "popen_n": 0, "by": {}}
    def _name(cmd):
        c = cmd[0] if isinstance(cmd, (list, tuple)) and cmd else str(cmd).split(" ")[0]
        b = os.path.basename(str(c)).lower()
        if b.startswith("python") and isinstance(cmd, (list, tuple)):
            for a in cmd[1:]:
                if str(a).endswith(".py"): return "py:" + os.path.basename(str(a))
        if b == "git" and isinstance(cmd, (list, tuple)) and len(cmd) > 1:
            a = [x for x in cmd[1:] if not str(x).startswith("-")]
            return "git " + (str(a[1]) if a and a[0] == cmd[2] and len(a) > 1 else str(a[0]) if a else "")
        return b
    def _run(cmd, *a, **k):
        t = time.perf_counter()
        try: return _orig_run(cmd, *a, **k)
        finally:
            dt = time.perf_counter() - t; n = _name(cmd)
            _st["run_n"] += 1; _st["run_sec"] += dt
            b = _st["by"].setdefault(n, [0, 0.0]); b[0] += 1; b[1] += dt
    def _init(self, *a, **k):
        _st["popen_n"] += 1
        return _orig_init(self, *a, **k)
    subprocess.run = _run
    subprocess.Popen.__init__ = _init
    def _dump():
        with open(_LOG, "a", encoding="utf-8") as f: f.write(json.dumps({"pid": os.getpid(), "argv0": sys.argv[0][-40:], **_st}) + "\n")
    atexit.register(_dump)
