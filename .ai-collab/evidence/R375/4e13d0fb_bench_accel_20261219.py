import sys, time, zlib, statistics as st, pathlib
try:
    from compression import zstd as Z; zc=lambda b,l: Z.compress(b, level=l); zd=Z.decompress; src="stdlib compression.zstd"
except ImportError:
    import zstandard as zs; zc=lambda b,l: zs.ZstdCompressor(level=l).compress(b); zd=lambda b: zs.ZstdDecompressor().decompress(b); src="zstandard"
files=[p for p in sys.argv[1:] if pathlib.Path(p).is_file()]
data=b"".join(pathlib.Path(p).read_bytes() for p in files)
print(f"입력 {len(files)}파일 {len(data)/2**20:.2f}MB · zstd={src} · zlib={zlib.ZLIB_RUNTIME_VERSION}")
cands=[("zlib",1),("zlib",6),("zlib",9),("zstd",1),("zstd",3),("zstd",9)]
for rnd in range(3):
    pass
res={c:{"c":[],"d":[],"r":None} for c in cands}
for rnd in range(3):
    for c in (cands if rnd%2==0 else cands[::-1]):
        k,l=c; t=time.perf_counter(); out=zlib.compress(data,l) if k=="zlib" else zc(data,l); tc=time.perf_counter()-t
        t=time.perf_counter(); back=zlib.decompress(out) if k=="zlib" else zd(out); td=time.perf_counter()-t
        assert back==data; res[c]["c"].append(tc); res[c]["d"].append(td); res[c]["r"]=len(out)/len(data)
for c,v in res.items():
    print(f"{c[0]}-{c[1]}\t비율 {v['r']*100:.1f}%\t압축 중앙 {st.median(v['c'])*1000:.0f}ms\t해제 중앙 {st.median(v['d'])*1000:.1f}ms\t왕복 동등 OK")
