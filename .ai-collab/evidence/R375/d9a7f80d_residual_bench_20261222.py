"""R375 d9a7f80d 잔여 — 주기 지문 확인 비용 (읽기 전용). 가장 큰 최근 대화 기록 jsonl 을 읽기만 한다.
비교: 5창×4KB 지문 읽기 vs 전체 sha256 vs 전체 파싱(t07 수치 참조). 5회 중앙값."""
import glob, hashlib, json, os, statistics, time, psutil
from pathlib import Path
proj = Path.home() / ".claude-personal/projects/C--pjt-orchestration-v1"
if not proj.is_dir(): proj = Path.home() / ".claude/projects/C--pjt-orchestration-v1"
js = sorted(glob.glob(str(proj / "*.jsonl")), key=os.path.getsize)[-1]
size = os.path.getsize(js)
def load(): return {"cpu": psutil.cpu_percent(0.5), "ram": psutil.virtual_memory().percent}
print("load_start", load(), "file MiB", round(size / 2**20, 1))
def t(f, n=5):
    xs = []
    for _ in range(n):
        a = time.perf_counter(); r = f(); xs.append((time.perf_counter() - a) * 1000)
    return xs[0], statistics.median(xs), min(xs), max(xs), r
def windows5():
    h = hashlib.sha256()
    with open(js, "rb") as f:
        for i in range(5):
            f.seek(max(0, size * i // 5)); h.update(f.read(4096))
    return h.hexdigest()[:8]
def full_sha():
    h = hashlib.sha256()
    with open(js, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b: break
            h.update(b)
    return h.hexdigest()[:8]
def full_lines():
    n = 0
    with open(js, "rb") as f:
        for _ in f: n += 1
    return n
for name, f, n in [("5창x4KB 지문 읽기", windows5, 5), ("전체 sha256 (1MiB 청크)", full_sha, 5), ("전체 줄 순회(파싱 없음)", full_lines, 3)]:
    a, m, lo, hi, r = t(f, n)
    print(f"{name}\t1회차 {a:.1f}ms\t중앙 {m:.1f}ms\t최소~최대 {lo:.1f}~{hi:.1f}ms\t결과 {r}")
print("load_end", load())
