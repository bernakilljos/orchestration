"""R375 8c1425cd Batch I/O 잔여 — 파일 stat/open 묶음 비용 (읽기 전용 · 임시 폴더 없음).
대상: .claude/scripts 아래 파일 (읽기/stat 만). 방식: 경로별 os.stat vs os.scandir 1회 · 경로별 open+read vs 같은 파일 묶어 읽기.
3~5회 교차 중앙값. 시작/끝 psutil CPU·RAM 기록. 쓰기 0."""
import os, statistics, time, glob, psutil
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
D = os.path.join(ROOT, ".claude", "scripts")
paths = [p for p in glob.glob(os.path.join(D, "**", "*.py"), recursive=True)]
def load(): return {"cpu": psutil.cpu_percent(0.5), "ram": psutil.virtual_memory().percent}
def t(f, n=5):
    xs = []
    for _ in range(n):
        a = time.perf_counter(); r = f(); xs.append((time.perf_counter() - a) * 1000)
    return xs[0], statistics.median(xs), min(xs), max(xs), r
print("load_start", load(), "files", len(paths))
def stat_each(): return sum(os.stat(p).st_size for p in paths)
def stat_scandir():
    tot = 0
    dirs = {}
    for p in paths: dirs.setdefault(os.path.dirname(p), set()).add(os.path.basename(p))
    for d, names in dirs.items():
        with os.scandir(d) as it:
            for e in it:
                if e.name in names: tot += e.stat().st_size
    return tot
def read_each():
    n = 0
    for p in paths:
        with open(p, "rb") as f: n += len(f.read())
    return n
def read_path_read_bytes():
    from pathlib import Path
    return sum(len(Path(p).read_bytes()) for p in paths)
for name, f in [("os.stat 경로별", stat_each), ("scandir 디렉터리별 1회(DirEntry.stat)", stat_scandir),
                ("open+read 경로별", read_each), ("Path.read_bytes 경로별", read_path_read_bytes)]:
    a, m, lo, hi, r = t(f)
    print(f"{name}\t1회차 {a:.1f}ms\t중앙 {m:.1f}ms\t최소~최대 {lo:.1f}~{hi:.1f}ms\t결과 {r}")
print("동등성 stat_each==scandir:", stat_each() == stat_scandir())
print("load_end", load())
