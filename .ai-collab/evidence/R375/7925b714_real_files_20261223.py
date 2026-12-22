"""7925b714 잔여 «실제 저장소 파일 크기 분포에서의 효과» (12-23): Hook·보고·원장이 실제로 반복 읽는 파일에서
read()+decode 대 readinto(재사용 버퍼)+decode 의 시간·추가 할당을 잰다 (decode 까지 = 실제 소비 경로와 같은 끝점).
사용: python 7925b714_real_files_20261223.py [반복=30]"""
import json
import os
import statistics
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CANDS = [".ai-collab/reports/R375.md", ".ai-collab/state.json", ".ai-collab/reviews/R375.md",
         ".claude/state/request-ledger.json", ".claude/logs/trace-events.jsonl",
         ".claude/logs/permission-blocks.jsonl", ".claude/state/adaptive-shadow.jsonl", "CLAUDE.md"]
reps = int(sys.argv[1]) if len(sys.argv) > 1 else 30


def by_read(p):
    with open(p, "rb") as f:
        return f.read().decode("utf-8", "replace")


def make_readinto(size):
    buf = bytearray(size)
    mv = memoryview(buf)

    def fn(p):
        with open(p, "rb", buffering=0) as f:
            n = f.readinto(mv)
        return bytes(mv[:n]).decode("utf-8", "replace") if False else mv[:n].tobytes().decode("utf-8", "replace")
    return fn


def measure(fn, p):
    ts = []
    for _ in range(reps):
        t = time.perf_counter(); fn(p); ts.append((time.perf_counter() - t) * 1000)
    tracemalloc.start(); fn(p); peak = tracemalloc.get_traced_memory()[1]; tracemalloc.stop()
    return round(statistics.median(ts), 3), round(peak / 2**20, 2)


out = []
for rel in CANDS:
    p = ROOT / rel
    if not p.exists():
        out.append({"file": rel, "exists": False}); continue
    size = p.stat().st_size
    r_t, r_m = measure(by_read, p)
    ri = make_readinto(size + 1)
    i_t, i_m = measure(ri, p)
    out.append({"file": rel, "mb": round(size / 2**20, 2), "read_ms": r_t, "read_peak_mb": r_m,
                "readinto_ms": i_t, "readinto_peak_mb": i_m, "saving_ms": round(r_t - i_t, 3)})
print(json.dumps(out, ensure_ascii=False, indent=1))
