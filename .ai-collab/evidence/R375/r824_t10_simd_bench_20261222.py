# -*- coding: utf-8 -*-
"""R824 1068c8be t10 SIMD — 읽기 전용 탐지 + 기존 네이티브 구현 vs 파이썬 루프 (같은 실제 파일 · 5회 교차 중앙값).
호출부: hashlib.sha*/md5 136곳 · zlib 4곳 · json 전역 · statusline_context.py:1151 orjson(있으면) · 킷 쪽 CPU 기능 분기 없음."""
import ctypes, hashlib, json, os, statistics, sys, time, zlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
def load():
    import psutil
    return f"cpu {psutil.cpu_percent(0.3)}% mem {psutil.virtual_memory().percent}%"
print("부하 시작:", load())
if os.name == "nt":
    k = ctypes.windll.kernel32
    print("CPU 기능:", " ".join(f"{n}={bool(k.IsProcessorFeaturePresent(i))}" for n, i in (("SSE4.2", 38), ("AVX", 39), ("AVX2", 40), ("AVX512F", 41))))
import ssl
print("zlib 런타임:", zlib.ZLIB_RUNTIME_VERSION, "· OpenSSL:", ssl.OPENSSL_VERSION, "· json C 가속:", json.decoder.c_scanstring is not None and json.encoder.c_make_encoder is not None)
try:
    import orjson; print("orjson:", orjson.__version__)
except ImportError:
    orjson = None; print("orjson: 없음 (표준 json 사용)")
try:
    from numpy._core._multiarray_umath import __cpu_features__ as cf
    print("numpy 탐지 SIMD:", " ".join(n for n in ("SSE42", "AVX", "AVX2", "FMA3", "AVX512F") if cf.get(n)))
except Exception as e:  # noqa: BLE001
    print("numpy SIMD 탐지 불가:", type(e).__name__)
b = (ROOT / ".ai-collab/reviews/R375.md").read_bytes(); led = (ROOT / ".claude/state/request-ledger.json").read_bytes(); s = b.decode("utf-8")
def py_count(x):
    n = 0
    for c in x:
        if c == 10: n += 1
    return n
def py_adler(x):                                  # 파이썬 루프 체크섬 (zlib.adler32 와 같은 값)
    a, d = 1, 0
    for c in x:
        a = (a + c) % 65521; d = (d + a) % 65521
    return (d << 16) | a
cases = [("줄 수: bytes.count(b'\\n') [네이티브]", lambda: b.count(b"\n")), ("줄 수: 파이썬 for 루프", lambda: py_count(b)),
         ("체크섬: zlib.adler32 [네이티브]", lambda: zlib.adler32(b)), ("체크섬: 파이썬 루프(같은 값)", lambda: py_adler(b)),
         ("sha256 [OpenSSL]", lambda: hashlib.sha256(b).digest()), ("sha1 [OpenSSL]", lambda: hashlib.sha1(b).digest()), ("blake2b", lambda: hashlib.blake2b(b).digest()),
         ("UTF-8 디코드", lambda: b.decode("utf-8")), ("UTF-8 인코드", lambda: s.encode("utf-8")), ("zlib level6 압축", lambda: zlib.compress(b, 6)),
         ("json.loads(원장 0.93MiB)", lambda: json.loads(led))]
if orjson: cases.append(("orjson.loads(원장)", lambda: orjson.loads(led)))
assert py_count(b) == b.count(b"\n") and py_adler(b) == zlib.adler32(b)
res = {n: [] for n, _ in cases}
for rnd in range(5):
    for n, fn in (cases if rnd % 2 == 0 else cases[::-1]):
        t = time.perf_counter(); fn(); res[n].append((time.perf_counter() - t) * 1000)
print(f"입력 reviews/R375.md {len(b)/2**20:.2f}MiB")
for n, v in res.items():
    m = statistics.median(v); print(f"  {n}\t1회차 {v[0]:.2f}ms\t중앙 {m:.2f}ms\t({len(b)/2**20/(m/1000):.0f} MiB/s)" if "원장" not in n else f"  {n}\t1회차 {v[0]:.2f}ms\t중앙 {m:.2f}ms")
print("동등성: 줄 수·체크섬 네이티브 == 파이썬 루프 OK"); print("부하 끝:", load())
