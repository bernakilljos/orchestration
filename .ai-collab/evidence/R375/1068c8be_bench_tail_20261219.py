import os, mmap, time, tempfile, statistics as st, threading
d = tempfile.mkdtemp(prefix="btail-"); f = os.path.join(d, "log.txt")
line = ("x" * 120 + "\n").encode()
with open(f, "wb") as fh:
    for _ in range(200_000): fh.write(line)          # 약 24MB 로그
TAIL = 64 * 1024
def by_seek():
    with open(f, "rb") as fh:
        fh.seek(0, 2); n = fh.tell(); fh.seek(max(0, n - TAIL)); return fh.read()
def by_mmap():
    with open(f, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as m:
        return m[max(0, len(m) - TAIL):]
res = {"seek": [], "mmap": []}
for r in range(6):
    for name, fn in (("seek", by_seek), ("mmap", by_mmap)) if r % 2 == 0 else (("mmap", by_mmap), ("seek", by_seek)):
        t = time.perf_counter()
        for _ in range(200): b = fn()
        res[name].append((time.perf_counter() - t) / 200 * 1e6)
assert by_seek() == by_mmap()
for k, v in res.items(): print(f"{k}: 1회 중앙 {st.median(v):.0f}µs (6회 {', '.join(f'{x:.0f}' for x in v)})")
# 반례: mmap 이 열려 있는 동안 다른 쪽에서 파일 교체(os.replace)·삭제·자르기
fh = open(f, "rb"); m = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
for name, op in (("교체 os.replace", lambda: (open(f + ".new", "wb").write(b"new"), os.replace(f + ".new", f))),
                 ("삭제 os.remove", lambda: os.remove(f)),
                 ("자르기 open(w)", lambda: open(f, "wb").close())):
    try: op(); print(f"{name}: 성공(매핑 중)")
    except OSError as e: print(f"{name}: 실패 {type(e).__name__} winerror={getattr(e,'winerror',None)}")
m.close(); fh.close()
try: os.replace(f + ".new", f) if os.path.exists(f + ".new") else None
except OSError: pass
for name, op in (("매핑 해제 뒤 교체", lambda: (open(f + ".n2", "wb").write(b"n"), os.replace(f + ".n2", f))),):
    try: op(); print(f"{name}: 성공")
    except OSError as e: print(f"{name}: 실패 {type(e).__name__}")
# 동시 append 중 seek 꼬리 읽기 일관성
stop = False; bad = 0
def writer():
    with open(f, "ab") as w:
        while not stop: w.write(line); w.flush()
t = threading.Thread(target=writer); t.start()
for _ in range(2000):
    b = by_seek()
    if b and not b.endswith(b"\n"): bad += 1
stop = True; t.join()
print(f"동시 append 중 seek 꼬리 2000회: 줄 끝이 잘린 읽기 {bad}회")
