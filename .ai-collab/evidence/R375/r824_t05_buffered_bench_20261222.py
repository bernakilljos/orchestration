# -*- coding: utf-8 -*-
"""R824 1068c8be t05 Buffered I/O — 읽기 전용(쓰기는 임시 폴더). 호출부: statusline_context.py:1176 json.dump(_SCAN, f) (5MB · 렌더마다) ·
json.dump(obj, f) 꼴 37곳 · os.fsync 20곳(원자 게시) · jsonl 한 줄 append. 같은 객체를 임시 파일에 쓰는 방식별 5회 교차 중앙값 + write 호출 수."""
import io, json, os, statistics, sys, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
def load():
    import psutil
    return f"cpu {psutil.cpu_percent(0.3)}% mem {psutil.virtual_memory().percent}%"
print("부하 시작:", load(), "· io.DEFAULT_BUFFER_SIZE", io.DEFAULT_BUFFER_SIZE)
tmpd = tempfile.mkdtemp(prefix="r824bf-"); out = os.path.join(tmpd, "o.json")
class Count(io.TextIOWrapper):
    n = 0
    def write(self, s):
        Count.n += 1; return super().write(s)
def dump_stream(obj, **kw):                       # 현행: json.dump(obj, f)
    with open(out, "w", encoding="utf-8") as f: json.dump(obj, f, **kw)
def dumps_once(obj, **kw):                        # 대안: 한 번에 만들어 1회 write
    with open(out, "w", encoding="utf-8") as f: f.write(json.dumps(obj, **kw))
def dumps_buf(obj, size, **kw):
    with open(out, "w", encoding="utf-8", buffering=size) as f: f.write(json.dumps(obj, **kw))
def dumps_fsync(obj, **kw):
    with open(out, "w", encoding="utf-8") as f:
        f.write(json.dumps(obj, **kw)); f.flush(); os.fsync(f.fileno())
def count_writes(obj, **kw):
    Count.n = 0
    with Count(open(out, "wb"), encoding="utf-8") as f: json.dump(obj, f, **kw)
    return Count.n
targets = [(".claude/state/jsonl-scan-cache.json", {"separators": (",", ":")}), (".claude/state/request-ledger.json", {"ensure_ascii": False, "indent": 2}),
           (".ai-collab/state.json", {"ensure_ascii": False, "indent": 2})]
for rel, kw in targets:
    p = ROOT / rel
    try: obj = json.loads(p.read_bytes())
    except Exception as e: print(rel, "읽기 실패(쓰는 중일 수 있음):", type(e).__name__); continue
    cases = [("json.dump(obj, f) 스트림", lambda: dump_stream(obj, **kw)), ("f.write(json.dumps(obj)) 1회", lambda: dumps_once(obj, **kw)),
             ("  〃 buffering=1MiB", lambda: dumps_buf(obj, 1 << 20, **kw)), ("  〃 buffering=8KiB", lambda: dumps_buf(obj, 8192, **kw)),
             ("  〃 + flush + fsync", lambda: dumps_fsync(obj, **kw))]
    res = {n: [] for n, _ in cases}; ref = None
    for rnd in range(5):
        for n, fn in (cases if rnd % 2 == 0 else cases[::-1]):
            t = time.perf_counter(); fn(); res[n].append((time.perf_counter() - t) * 1000)
            b = Path(out).read_bytes(); ref = ref or b; assert b == ref, "출력 바이트 불일치"
    print(f"\n{rel} · {p.stat().st_size/2**20:.2f}MiB · json.dump 의 f.write 호출 수 {count_writes(obj, **kw):,} · 방식별 출력 바이트 동일 OK")
    for n, v in res.items():
        print(f"  {n}\t1회차 {v[0]:.1f}ms\t중앙 {statistics.median(v):.1f}ms\t최소~최대 {min(v):.1f}~{max(v):.1f}ms")
# jsonl 한 줄 append: 매번 열고 닫기(현행 · 프로세스당 1줄) vs 열어 둔 채 200줄
line = json.dumps({"ts": time.time(), "event": "x" * 150}, ensure_ascii=False) + "\n"; lp = os.path.join(tmpd, "a.jsonl"); r = {"줄마다 open('a')+close ×200": [], "한 번 열어 200줄": []}
for rnd in range(5):
    t = time.perf_counter()
    for _ in range(200):
        with open(lp, "a", encoding="utf-8") as f: f.write(line)
    r["줄마다 open('a')+close ×200"].append((time.perf_counter() - t) * 1000)
    t = time.perf_counter()
    with open(lp, "a", encoding="utf-8") as f:
        for _ in range(200): f.write(line)
    r["한 번 열어 200줄"].append((time.perf_counter() - t) * 1000)
print("\njsonl append (임시 파일)")
for n, v in r.items(): print(f"  {n}\t중앙 {statistics.median(v):.1f}ms\t(줄당 {statistics.median(v)/200*1000:.0f}µs)")
tmps = list((ROOT / ".claude/state").glob("jsonl-scan-cache.json.*.tmp"))
print(f"\n관측: 끊긴 쓰기 흔적 jsonl-scan-cache.json.<pid>.tmp {len(tmps)}개 · 합 {sum(x.stat().st_size for x in tmps)/2**20:.1f}MiB (읽기만 · 삭제 안 함)")
for f in os.listdir(tmpd): os.remove(os.path.join(tmpd, f))
os.rmdir(tmpd)
print("부하 끝:", load())
