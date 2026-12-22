"""R375 37432fa8 잔여 — 배치별(10MB x1 / 1MB x10 / 100KB x100) 부분조회·한 레코드 변경·append·삭제+rename·p95·peak RSS.
임시 폴더 전용(운영 파일 쓰기 0). 변경/append 는 fsync 포함. 연산 20회 → 중앙·p95. 3회 교차 순서(라운드마다 배치 순서 회전). 캐시 강제 비움 안 함(warm).
선행 측정(37432fa8_bench_layout_20261219.py: 쓰기·순차읽기 warm)과 겹치지 않는 연산만."""
import os, random, statistics, tempfile, time, psutil
def load(): return {"cpu": psutil.cpu_percent(0.5), "ram": psutil.virtual_memory().percent}
LAY = [("10MBx1", 1, 10 * 2**20), ("1MBx10", 10, 2**20), ("100KBx100", 100, 100 * 1024)]
REC = 1000  # 레코드 크기(바이트)
def p95(xs): xs = sorted(xs); return xs[min(len(xs) - 1, int(len(xs) * 0.95))]
def build(root, n, size):
    os.makedirs(root); data = bytes(random.Random(1).getrandbits(8) for _ in range(4096)) * (size // 4096 + 1)
    for i in range(n):
        with open(os.path.join(root, f"f{i}.bin"), "wb") as f: f.write(data[:size]); f.flush(); os.fsync(f.fileno())
def ops(root, n, size):
    r = random.Random(7); out = {}
    def rep(fn, k=20):
        xs = []
        for _ in range(k):
            a = time.perf_counter(); fn(); xs.append((time.perf_counter() - a) * 1000)
        return xs
    def part():  # 한 레코드(1000B) 부분 조회
        i = r.randrange(n); off = r.randrange(0, size - REC)
        with open(os.path.join(root, f"f{i}.bin"), "rb") as f: f.seek(off); f.read(REC)
    def upd():  # 한 레코드 제자리 변경 + fsync
        i = r.randrange(n); off = r.randrange(0, size - REC)
        with open(os.path.join(root, f"f{i}.bin"), "r+b") as f: f.seek(off); f.write(b"x" * REC); f.flush(); os.fsync(f.fileno())
    def app():  # 마지막 파일에 1줄 append + fsync
        with open(os.path.join(root, f"f{n-1}.bin"), "ab") as f: f.write(b"y" * REC); f.flush(); os.fsync(f.fileno())
    cnt = [0]
    def delren():  # 파일 하나 이름 바꾸고 삭제
        p = os.path.join(root, "tmp%d.bin" % cnt[0]); cnt[0] += 1
        with open(p, "wb") as f: f.write(b"z" * REC)
        os.replace(p, p + ".r"); os.remove(p + ".r")
    for k, fn in [("부분조회1KB", part), ("한레코드변경+fsync", upd), ("append+fsync", app), ("생성·rename·삭제", delren)]:
        out[k] = rep(fn)
    return out
print("load_start", load())
proc = psutil.Process(); rss0 = proc.memory_info().rss; peak = rss0
res = {l[0]: {} for l in LAY}
for rnd in range(3):
    order = LAY[rnd % 3:] + LAY[:rnd % 3]
    for name, n, size in order:
        with tempfile.TemporaryDirectory(prefix="r375_37432fa8_") as d:
            root = os.path.join(d, name); build(root, n, size)
            for k, xs in ops(root, n, size).items(): res[name].setdefault(k, []).append(xs)
        peak = max(peak, proc.memory_info().rss)
print("연산\t배치\t3회 중앙(ms)\tp95(ms 전체60표본)\t라운드별 중앙")
for k in ["부분조회1KB", "한레코드변경+fsync", "append+fsync", "생성·rename·삭제"]:
    for name, _, _ in LAY:
        rounds = res[name][k]; allx = [x for r_ in rounds for x in r_]
        print(f"{k}\t{name}\t{statistics.median(allx):.3f}\t{p95(allx):.3f}\t{[round(statistics.median(r_),3) for r_ in rounds]}")
print("peak RSS 증가(MiB):", round((peak - rss0) / 2**20, 1))
print("load_end", load())
