# -*- coding: utf-8 -*-
"""R824 1068c8be t12 Binary serialization — 읽기 전용. msgpack 은 설치돼 있을 때만 측정 (설치 안 함 · pickle/marshal 역직렬화 측정 안 함).
호출부: 전부 JSON/JSONL (원장 request-ledger.py:207 _load · 341 _save · state.json · jsonl-scan-cache statusline_context.py:1142/1170).
같은 날 선행 실측 a35482b8_serialization_20261222.md(7회 중앙값 · 6파일)를 재사용하고, 여기서는 msgpack 유무·금지 역직렬화 사용처·검토성(텍스트 diff)만 추가 확인."""
import importlib.util as iu, json, re, statistics, sys, time, zlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
def load():
    import psutil
    return f"cpu {psutil.cpu_percent(0.3)}% mem {psutil.virtual_memory().percent}%"
print("부하 시작:", load())
has = {m: iu.find_spec(m) is not None for m in ("msgpack", "orjson", "cbor2", "ujson")}
print("설치:", has)
hits = []
for p in list((ROOT / ".claude/scripts").rglob("*.py")) + list((ROOT / ".claude/hooks").rglob("*.py")):
    if "tests" in p.parts or "__pycache__" in p.parts: continue
    try: t = p.read_text(encoding="utf-8", errors="replace")
    except OSError: continue
    for i, ln in enumerate(t.splitlines(), 1):
        if re.search(r"\b(pickle|marshal|shelve|dill)\.(loads?|Unpickler|open)\b", ln) and not ln.lstrip().startswith("#"):
            hits.append(f"{p.relative_to(ROOT).as_posix()}:{i}: {ln.strip()[:110]}")
print(f"pickle/marshal/shelve 역직렬화 호출 {len(hits)}건"); [print("  " + h) for h in hits]
files = [".claude/state/request-ledger.json", ".ai-collab/state.json"]
for rel in files:
    raw = (ROOT / rel).read_bytes(); obj = json.loads(raw)
    cod = {"json": (lambda o: json.dumps(o, ensure_ascii=False).encode("utf-8"), json.loads)}
    if has["orjson"]:
        import orjson; cod["orjson"] = (orjson.dumps, orjson.loads)
    if has["msgpack"]:
        import msgpack; cod["msgpack"] = (lambda o: msgpack.packb(o, use_bin_type=True), lambda b: msgpack.unpackb(b, raw=False, strict_map_key=False))
    print(f"{rel} · {len(raw)/2**20:.2f}MiB")
    for name, (enc, dec) in cod.items():
        e, d = [], []
        for _ in range(5):
            t = time.perf_counter(); b = enc(obj); e.append((time.perf_counter() - t) * 1000)
            t = time.perf_counter(); o = dec(b); d.append((time.perf_counter() - t) * 1000)
        print(f"  {name}\t인코드 {statistics.median(e):.1f}ms\t디코드 {statistics.median(d):.1f}ms\t크기 {len(b):,}B\tzlib6 뒤 {len(zlib.compress(b, 6)):,}B\t왕복 동등 {o == obj}")
    if not has["msgpack"]: print("  msgpack\t[미확인] 미설치 — 측정 안 함 (의존성 설치 금지)")
print("부하 끝:", load())
