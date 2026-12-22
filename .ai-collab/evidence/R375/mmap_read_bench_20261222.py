"""1068c8be t03 mmap — 큰 협업 문서·JSONL 의 «전체 읽기+검색» vs «mmap 검색» 실측 (읽기 전용)."""
import mmap, os, statistics, sys, time
from pathlib import Path
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
R = int(os.environ.get("R", "9"))
cands = [root / ".ai-collab/reviews/R375.md", root / ".ai-collab/reports/R375.md", root / ".ai-collab/state.json",
         root / ".claude/logs/regression-gate-history.jsonl", root / ".claude/state/request-ledger.json"]
needle = "1068c8bedb2c1393".encode()
print("파일 | 크기 MiB | 전체 읽기+디코드+검색 ms | 바이트 읽기+검색 ms | mmap 검색 ms")
for f in cands:
    if not f.is_file():
        print(f"{f.name} | 없음"); continue
    a, b, c = [], [], []
    for _ in range(R):
        t = time.perf_counter(); s = f.read_text(encoding="utf-8", errors="replace"); s.find(needle.decode()); a.append(time.perf_counter() - t)
        t = time.perf_counter(); d = f.read_bytes(); d.find(needle); b.append(time.perf_counter() - t)
        t = time.perf_counter()
        with open(f, "rb") as h, mmap.mmap(h.fileno(), 0, access=mmap.ACCESS_READ) as m:
            m.find(needle)
        c.append(time.perf_counter() - t)
    ms = lambda x: statistics.median(x) * 1000
    print(f"{f.name} | {f.stat().st_size/2**20:.2f} | {ms(a):.2f} | {ms(b):.2f} | {ms(c):.2f}")
