"""4e13d0fb 잔여 «RSS 격리 측정» (12-23): 후보 코덱마다 새 python 프로세스에서 같은 입력(최근 게이트 결과 20개의 z 블롭 원문)을
압축·해제하고, 코덱 import 전 기저 working set 대비 peak working set 증가를 잰다 (Windows peak_wset · 부모 부하와 분리).
사용: python 4e13d0fb_rss_isolated_20261223.py [반복=5]"""
import json
import statistics
import subprocess
import sys

CHILD = r'''
import base64, glob, json, os, sys, zlib, psutil
from pathlib import Path
ROOT = Path(sys.argv[2])
files = sorted(glob.glob(str(ROOT / ".claude/state/regression-gate.*.json")), key=os.path.getmtime)[-20:]
raw = b"".join(Path(f).read_bytes() for f in files)
p = psutil.Process()
base = p.memory_info().peak_wset
name = sys.argv[1]
if name.startswith("zlib"):
    lv = int(name.split("-")[1]); c = lambda b: zlib.compress(b, lv); d = zlib.decompress
elif name.startswith("zstd"):
    import zstandard as zs
    lv = int(name.split("-")[1]); c = zs.ZstdCompressor(level=lv).compress; d = zs.ZstdDecompressor().decompress
elif name == "lz4":
    import lz4.frame as lf; c = lambda b: lf.compress(b, content_checksum=True); d = lf.decompress
elif name == "snappy":
    import snappy; c = snappy.compress; d = snappy.decompress
z = c(raw); assert d(z) == raw
print(json.dumps({"in_mb": round(len(raw) / 2**20, 2), "ratio": round(len(z) / len(raw), 4),
                  "base_mb": round(base / 2**20, 1), "peak_delta_mb": round((p.memory_info().peak_wset - base) / 2**20, 2)}))
'''
ROOT = __file__.rsplit("\\.ai-collab", 1)[0] if "\\.ai-collab" in __file__ else __file__.rsplit("/.ai-collab", 1)[0]
reps = int(sys.argv[1]) if len(sys.argv) > 1 else 5
out = {}
for name in ("zlib-9", "zlib-6", "zlib-1", "zstd-3", "zstd-19", "lz4", "snappy"):
    rows = []
    for _ in range(reps):
        r = subprocess.run([sys.executable, "-c", CHILD, name, ROOT], capture_output=True, text=True, timeout=600,
                           creationflags=0x08000000 if sys.platform == "win32" else 0)
        if r.returncode == 0:
            rows.append(json.loads(r.stdout.strip().splitlines()[-1]))
        else:
            rows.append({"error": r.stderr[-200:]})
    ok = [x for x in rows if "peak_delta_mb" in x]
    out[name] = {"n": len(ok), "in_mb": ok[0]["in_mb"] if ok else None, "ratio": ok[0]["ratio"] if ok else None,
                 "peak_delta_mb_median": statistics.median(x["peak_delta_mb"] for x in ok) if ok else None,
                 "peak_delta_mb_max": max(x["peak_delta_mb"] for x in ok) if ok else None,
                 "base_mb_median": statistics.median(x["base_mb"] for x in ok) if ok else None,
                 "errors": [x["error"] for x in rows if "error" in x][:1]}
print(json.dumps(out, ensure_ascii=False, indent=1))
