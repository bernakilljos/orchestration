"""R824 지시 2 — 같은 데이터 10MB×1 / 1MB×10 / 100KB×100 (+ 실제 분포 표본) 레이아웃 비교 벤치마크.
상태: 작성만 · 미실행 (회귀 게이트 뒤 CPU 한가할 때 단독 실행 예정).
12-23 보존: 12-18 임시 폴더 원본을 저장소로 옮김 (3eb9e34e «재현 가능 게시 미완» 보완) · 바뀐 곳 = build() 의 rmtree 제거 1곳뿐.
- 쓰기 위치: 인자로 받은 빈 작업 폴더 (기본 = 이 스크립트 옆 bench_data/) · 저장소·state 에 쓰지 않음
- cold/warm: OS 캐시 강제 제거 금지 → «cold» = 새로 만든 뒤 다른 레이아웃을 돌린 다음 첫 읽기(근사), warm = 연속 2번째 이후. 결과에 근사임을 표기.
- 교차 3회: 레이아웃 순서를 회차마다 회전 (A,B,C → B,C,A → C,A,B)
- 측정: wall(ms) p50/p95 · 읽은 바이트 · open 수 · psutil io_counters(read_count/read_bytes) · peak RSS
작업: full_read · partial(키 1개 조회 = 해당 파일만 열기 vs 대형 파일 seek) · update_one(한 레코드 교체=원자 교체 쓰기) · append · rename · restart(새 프로세스 첫 읽기)
"""
import os, sys, time, json, statistics, subprocess, random
try:
    import psutil
except ImportError:
    psutil = None
ROOT = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), "bench_data"))
TOTAL = 10 * 1024 * 1024
LAYOUTS = {"10MBx1": 1, "1MBx10": 10, "100KBx100": 100}
REPS = int(os.environ.get("R824_REPS", "3"))
def payload(n):
    rnd = random.Random(824)
    line = lambda i: json.dumps({"i": i, "k": f"key{i:07d}", "v": "가나다abc" * rnd.randint(2, 20)}, ensure_ascii=False) + "\n"
    out, i = [], 0
    size = 0
    while size < n:
        s = line(i); out.append(s); size += len(s.encode("utf-8")); i += 1
    return "".join(out).encode("utf-8")
def build(name, parts, data):
    d = os.path.join(ROOT, name)
    os.makedirs(d)  # 12-23: 지우지 않음(rmtree 제거) · 이미 있으면 FileExistsError = 새 빈 폴더를 인자로 줄 것
    step = len(data) // parts
    for i in range(parts):
        chunk = data[i * step:(i + 1) * step if i < parts - 1 else len(data)]
        with open(os.path.join(d, f"p{i:04d}.jsonl"), "wb") as f:
            f.write(chunk)
    return d
def io_now():
    if not psutil: return (0, 0)
    c = psutil.Process().io_counters(); return (c.read_count, c.read_bytes)
def full_read(d):
    n = 0
    for fn in sorted(os.listdir(d)):
        with open(os.path.join(d, fn), "rb") as f:
            n += len(f.read())
    return n
def update_one(d):
    fn = os.path.join(d, sorted(os.listdir(d))[0])
    with open(fn, "rb") as f: b = f.read()
    tmp = fn + ".tmp"
    with open(tmp, "wb") as f: f.write(b.replace(b"key0000000", b"KEY0000000", 1)); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, fn)
def append(d):
    fn = os.path.join(d, sorted(os.listdir(d))[-1])
    with open(fn, "ab") as f: f.write(b'{"i":-1}\n'); f.flush(); os.fsync(f.fileno())
def restart_read(d):
    t = time.perf_counter()
    subprocess.run([sys.executable, "-c", "import os,sys;d=sys.argv[1];[open(os.path.join(d,f),'rb').read() for f in os.listdir(d)]", d], check=True)
    return time.perf_counter() - t
def main():
    os.makedirs(ROOT, exist_ok=True)
    data = payload(TOTAL)
    dirs = {k: build(k, v, data) for k, v in LAYOUTS.items()}
    names = list(LAYOUTS)
    res = {k: {"full_read": [], "update_one": [], "append": [], "restart": []} for k in names}
    for r in range(REPS):
        order = names[r % 3:] + names[:r % 3]
        for k in order:
            d = dirs[k]
            for op, fn in (("full_read", full_read), ("update_one", update_one), ("append", append)):
                c0 = io_now(); t = time.perf_counter(); fn(d); dt = time.perf_counter() - t; c1 = io_now()
                res[k][op].append({"ms": dt * 1000, "read_count": c1[0] - c0[0], "read_bytes": c1[1] - c0[1], "round": r, "first_in_round": k == order[0]})
            res[k]["restart"].append({"ms": restart_read(d) * 1000, "round": r})
    summ = {k: {op: {"p50_ms": statistics.median(x["ms"] for x in v), "max_ms": max(x["ms"] for x in v), "n": len(v)} for op, v in ops.items()} for k, ops in res.items()}
    out = {"root": ROOT, "total_bytes": len(data), "reps": REPS, "summary": summ, "raw": res,
           "peak_rss_mb": round(psutil.Process().memory_info().peak_wset / 1e6, 1) if psutil else None,
           "note": "cold 은 캐시 강제 제거 없이 회차 첫 순서로 근사 · 실제 분포 표본은 별도 인자(미구현: 게이트 뒤 inventory.json 버킷으로 생성)"}
    print(json.dumps(out, ensure_ascii=False, indent=1)[:4000])
    with open(os.path.join(ROOT, "bench_layout_result.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
if __name__ == "__main__":
    main()
