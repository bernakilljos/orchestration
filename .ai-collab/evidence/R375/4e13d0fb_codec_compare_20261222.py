"""R375 4e13d0fb N2 — zlib/zstd/lz4/snappy 비교 실측 (읽기 전용 · 운영 파일 미변경).
입력: 메인 state regression-gate.*.json 최근 N개 안 zlib+base64 칸 원문 (= independent_verifier 가 실제 압축하는 데이터).
사용: python this.py [parent]  | 자식(코덱 1개 · RSS 격리): python this.py --child <코덱> <blobs.bin> """
import base64, glob, json, os, statistics, struct, subprocess, sys, tempfile, time, zlib
from pathlib import Path
import psutil
R = int(os.environ.get("R", "6"))  # 첫 회 워밍업 제외 → 5회
ROOT = Path(__file__).resolve().parents[3]
def load_blobs(n=20):
    files = sorted(glob.glob(str(ROOT / ".claude/state/regression-gate.*.json")), key=os.path.getmtime)[-n:]
    blobs = []
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in ("z", "planned_z", "executed_z") and isinstance(v, str) and v:
                    try: blobs.append(zlib.decompress(base64.b64decode(v)))
                    except Exception: pass
                else: walk(v)
        elif isinstance(o, list):
            for v in o: walk(v)
    for f in files:
        try: walk(json.loads(Path(f).read_text(encoding="utf-8")))
        except Exception: pass
    return blobs
def pack(bl): return b"".join(struct.pack("<I", len(b)) + b for b in bl)
def unpack(raw):
    out, i = [], 0
    while i < len(raw):
        (n,) = struct.unpack_from("<I", raw, i); out.append(raw[i+4:i+4+n]); i += 4+n
    return out
def codecs(train=None):
    import zstandard as zs, lz4.frame as lf, snappy
    d = {}
    for lv in (1, 6, 9): d[f"zlib-{lv}"] = (lambda b, lv=lv: zlib.compress(b, lv), zlib.decompress)
    for lv in (1, 3, 9, 19):
        c = zs.ZstdCompressor(level=lv, write_checksum=True); dc = zs.ZstdDecompressor()
        d[f"zstd-{lv}"] = (lambda b, c=c: c.compress(b), lambda b, dc=dc: dc.decompress(b))
    d["lz4-frame"] = (lambda b: lf.compress(b, content_checksum=True), lf.decompress)
    d["lz4-frame-nochk"] = (lambda b: lf.compress(b), lf.decompress)
    d["snappy"] = (snappy.compress, snappy.uncompress)
    if train is not None:
        try:
            dic = zs.train_dictionary(16384, train)
            for lv in (3, 9):
                c = zs.ZstdCompressor(level=lv, dict_data=dic, write_checksum=True); dc = zs.ZstdDecompressor(dict_data=dic)
                d[f"zstd-{lv}+dict"] = (lambda b, c=c: c.compress(b), lambda b, dc=dc: dc.decompress(b))
        except Exception as e:
            print("dict 학습 실패:", repr(e), file=sys.stderr)
    return d
def p95(xs): xs = sorted(xs); return xs[min(len(xs)-1, int(len(xs)*0.95))]
def child(name, path):
    blobs = unpack(Path(path).read_bytes()); half = len(blobs)//2
    train, test = blobs[:half], blobs[half:]
    cd = codecs(train); comp, dec = cd[name]
    use = test if "dict" in name else blobs   # dict 는 평가 표본(후반)만
    ps = psutil.Process(); base = ps.memory_info().peak_wset
    cs, ds, sizes, ok = [], [], 0, True
    perblob = [[] for _ in use]
    for r in range(R):
        t = time.perf_counter(); c = []
        for b in use:
            t1 = time.perf_counter(); c.append(comp(b)); perblob[len(c)-1].append(time.perf_counter()-t1) if r else None
        t1 = time.perf_counter() - t
        t = time.perf_counter(); d = [dec(x) for x in c]; t2 = time.perf_counter() - t
        if r:  # 첫 회 워밍업 제외
            cs.append(t1*1000); ds.append(t2*1000)
        sizes = sum(len(x) for x in c); ok = ok and d == use
    raw = sum(len(b) for b in use)
    pb = [statistics.median(x) * 1000 for x in perblob if x]
    print(json.dumps(dict(name=name, n=len(use), raw=raw, out=sizes, ratio=sizes/raw, c_med=statistics.median(cs), c_p95=p95(cs), d_med=statistics.median(ds), d_p95=p95(ds),
        blob_c_p95=p95(pb), rss_mb=ps.memory_info().peak_wset/2**20, rss_base_mb=base/2**20, ok=ok)))
def corrupt_test(blobs):
    half = len(blobs)//2; cd = codecs(blobs[:half]); test = [b for b in blobs[half:] if len(b) > 200][:30]
    import random; rnd = random.Random(7); res = {}
    for name, (comp, dec) in cd.items():
        err = wrong = same = 0
        for b in test:
            c = bytearray(comp(b)); res_n = 0
            for _ in range(5):
                i = rnd.randrange(len(c)); m = bytearray(c); m[i] ^= 0x01
                try: o = dec(bytes(m)); same += (o == b); wrong += (o != b)
                except Exception: err += 1
        res[name] = (err, wrong, same)
    return res
def snap(): return f"CPU {psutil.cpu_percent(interval=1):.0f}% RAM {psutil.virtual_memory().percent:.0f}%"
def parent():
    blobs = load_blobs(); print("시작", snap()); half = len(blobs)//2
    print(f"blobs {len(blobs)} 원문 {sum(map(len,blobs))/1024:.0f}KiB · 학습 {half} / 평가 {len(blobs)-half} · python {sys.version.split()[0]} zlib {zlib.ZLIB_RUNTIME_VERSION}")
    tmp = Path(tempfile.mkdtemp()) / "blobs.bin"; tmp.write_bytes(pack(blobs))
    names = list(codecs(blobs[:half]).keys()); rows = []
    for n in names:
        o = subprocess.run([sys.executable, "-X", "utf8", __file__, "--child", n, str(tmp)], capture_output=True, text=True)
        if o.returncode: print(n, "실패", o.stderr[-300:]); continue
        rows.append(json.loads(o.stdout.strip().splitlines()[-1]))
    print("name | n | 원문KiB | 결과KiB | 비율 | 압축ms med/p95(전체) | 해제ms med/p95 | blob압축p95 ms | peakRSS MB | 왕복")
    for r in rows:
        print(f"{r['name']} | {r['n']} | {r['raw']/1024:.0f} | {r['out']/1024:.0f} | {r['ratio']:.3f} | {r['c_med']:.1f}/{r['c_p95']:.1f} | {r['d_med']:.1f}/{r['d_p95']:.1f} | {r['blob_c_p95']:.2f} | {r['rss_mb']:.0f} | {'일치' if r['ok'] else '불일치'}")
    print("손상 검출 (1바이트 뒤집기 · 오류/틀린결과/원본동일 건수)")
    for k, (e, w, s) in corrupt_test(blobs).items(): print(f"{k} | 오류 {e} | 조용히 틀림 {w} | 원본동일 {s}")
    print("끝", snap())
    # 기존 reader 호환
    import lz4.frame as lf, zstandard as zs
    z = zs.ZstdCompressor().compress(b"x" * 100)
    for nm, data in (("zstd", z), ("lz4", lf.compress(b"x"*100))):
        try: zlib.decompress(data); print("zlib reader +", nm, "=> 성공(예상 밖)")
        except Exception as e: print("zlib reader +", nm, "=>", type(e).__name__, str(e)[:60])
        try: zlib.decompress(base64.b64decode(base64.b64encode(data))); 
        except Exception: pass
if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--child": child(sys.argv[2], sys.argv[3])
    else: parent()
