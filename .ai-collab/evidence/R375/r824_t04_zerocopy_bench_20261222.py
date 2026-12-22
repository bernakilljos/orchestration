# -*- coding: utf-8 -*-
"""R824 1068c8be t04 Zero-copy — 읽기 전용(쓰기는 임시 폴더). 호출부: merge-to-target.py:924·1299 memoryview(_write_all) ·
hashlib.sha*(p.read_bytes()) 꼴 9곳 · hashlib.file_digest 사용 0. 실제 파일로 시간·추가 할당(tracemalloc) 5회 교차 중앙값."""
import hashlib, os, statistics, sys, tempfile, time, tracemalloc
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
def load():
    import psutil
    return f"cpu {psutil.cpu_percent(0.3)}% mem {psutil.virtual_memory().percent}%"
ev = max((p for p in (ROOT / ".ai-collab/evidence/R375").iterdir() if p.is_file()), key=lambda p: p.stat().st_size)
files = [ROOT / ".ai-collab/reviews/R375.md", ROOT / ".claude/state/request-ledger.json", ev]
print("부하 시작:", load())
def h_read(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def h_digest(p):
    with open(p, "rb") as f: return hashlib.file_digest(f, "sha256").hexdigest()      # readinto 버퍼 재사용 (3.11+)
def r_read(p):
    with open(p, "rb") as f: return len(f.read())
def r_into(p):
    n = os.path.getsize(p); buf = bytearray(n)
    with open(p, "rb", buffering=0) as f: return f.readinto(memoryview(buf))
tmpd = tempfile.mkdtemp(prefix="r824zc-"); iters = {}
def w_mv(p, data=None):
    data = data or p.read_bytes(); fd = os.open(os.path.join(tmpd, "o.bin"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)); k = 0
    view = memoryview(data)
    while view:
        n = os.write(fd, view); view = view[n:]; k += 1
    os.close(fd); iters["mv"] = k
def w_slice(p):
    data = p.read_bytes(); fd = os.open(os.path.join(tmpd, "o.bin"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)); k = 0
    while data:
        n = os.write(fd, data); data = data[n:]; k += 1                                  # bytes 슬라이스 = 남은 부분 복사
    os.close(fd); iters["slice"] = k
cases = [("sha256(read_bytes) [현행 꼴]", h_read), ("hashlib.file_digest", h_digest), ("read()", r_read), ("readinto(memoryview)", r_into),
         ("os.write + memoryview [현행 _write_all]", w_mv), ("os.write + bytes 슬라이스", w_slice)]
for p in files:
    res = {n: [] for n, _ in cases}
    assert h_read(p) == h_digest(p)
    for rnd in range(5):
        for n, fn in (cases if rnd % 2 == 0 else cases[::-1]):
            tracemalloc.start(); t = time.perf_counter(); fn(p); dt = (time.perf_counter() - t) * 1000
            pk = tracemalloc.get_traced_memory()[1]; tracemalloc.stop(); res[n].append((dt, pk))
    print(f"\n{p.relative_to(ROOT).as_posix()} · {p.stat().st_size/2**20:.2f}MiB · os.write 반복 횟수 mv={iters['mv']} slice={iters['slice']} · 해시 동등 OK")
    for n, v in res.items():
        print(f"  {n}\t1회차 {v[0][0]:.2f}ms\t중앙 {statistics.median(x[0] for x in v):.2f}ms\t추가 할당 최대 {max(x[1] for x in v)/2**20:.2f}MiB")
for f in os.listdir(tmpd): os.remove(os.path.join(tmpd, f))
os.rmdir(tmpd)
print("\n부하 끝:", load())
