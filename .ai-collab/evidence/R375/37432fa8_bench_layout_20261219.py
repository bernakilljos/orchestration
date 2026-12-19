import os, sys, time, tempfile, shutil, statistics as st
base = tempfile.mkdtemp(prefix="blay-")
layouts = {"10MBx1": (1, 10*2**20), "1MBx10": (10, 2**20), "100KBx100": (100, 100*2**10), "10KBx1000": (1000, 10*2**10)}
buf = os.urandom(10*2**20)
res = {k: {"write": [], "read": []} for k in layouts}
for rnd in range(3):
    order = list(layouts) if rnd % 2 == 0 else list(reversed(layouts))   # 교차 순서
    for k in order:
        n, sz = layouts[k]; d = os.path.join(base, f"{k}-{rnd}"); os.makedirs(d)
        t = time.perf_counter()
        for i in range(n):
            with open(os.path.join(d, f"f{i}"), "wb") as fh:
                fh.write(buf[:sz]); fh.flush(); os.fsync(fh.fileno())
        res[k]["write"].append(time.perf_counter() - t)
        t = time.perf_counter(); tot = 0
        for i in range(n):
            with open(os.path.join(d, f"f{i}"), "rb") as fh:
                tot += len(fh.read())
        res[k]["read"].append(time.perf_counter() - t)
        assert tot == n * sz
for k, v in res.items():
    print(f"{k}\twrite(fsync) 중앙 {st.median(v['write'])*1000:.0f}ms [{', '.join(f'{x*1000:.0f}' for x in v['write'])}]\tread(warm) 중앙 {st.median(v['read'])*1000:.1f}ms [{', '.join(f'{x*1000:.1f}' for x in v['read'])}]")
shutil.rmtree(base)
