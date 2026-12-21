# -*- coding: utf-8 -*-
"""a35482b8 직렬화 실측: json vs orjson vs msgpack(있으면) + zlib. 운영 파일은 읽기만, 사본에서 측정."""
import importlib.util
import json
import shutil
import statistics
import sys
import tempfile
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).with_name("a35482b8_serialization_20261222.json")
TARGETS = [
    (".ai-collab/state.json", "json"),
    (".claude/state/request-ledger.json", "json"),
    (".claude/state/jsonl-scan-cache.json", "json"),
    (".claude/state/regression-gate.json", "json"),
    (".claude/state/dispatch-log.jsonl", "jsonl"),
    (".claude/state/token-usage.jsonl", "jsonl"),
]
REPEAT = 7

HAS = {m: importlib.util.find_spec(m) is not None for m in ("orjson", "msgpack")}
orjson = __import__("orjson") if HAS["orjson"] else None
msgpack = __import__("msgpack") if HAS["msgpack"] else None


def med(fn, n=REPEAT):
    ts = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        ts.append(time.perf_counter() - t)
    return statistics.median(ts) * 1000.0


def load_obj(path, kind):
    raw = path.read_bytes()
    if kind == "json":
        return json.loads(raw)
    return [json.loads(l) for l in raw.decode("utf-8").splitlines() if l.strip()]


def codecs():
    c = {
        "json": (lambda o: json.dumps(o, ensure_ascii=False).encode("utf-8"), json.loads),
        "json_indent2": (lambda o: json.dumps(o, ensure_ascii=False, indent=2).encode("utf-8"), json.loads),
    }
    if orjson:
        c["orjson"] = (orjson.dumps, orjson.loads)
        c["orjson_indent2"] = (lambda o: orjson.dumps(o, option=orjson.OPT_INDENT_2), orjson.loads)
    if msgpack:
        c["msgpack"] = (lambda o: msgpack.packb(o, use_bin_type=True), lambda b: msgpack.unpackb(b, raw=False))
    return c


def bench_file(path, kind):
    obj = load_obj(path, kind)
    res = {"file": str(path.name), "bytes_on_disk": path.stat().st_size, "kind": kind, "codecs": {}}
    for name, (enc, dec) in codecs().items():
        try:
            blob = enc(obj)
            if kind == "jsonl" and name.startswith(("json", "orjson")):
                pass
            r = {
                "size": len(blob),
                "enc_ms": round(med(lambda: enc(obj)), 3),
                "dec_ms": round(med(lambda: dec(blob)), 3),
                "roundtrip_equal": dec(blob) == obj,
            }
            for lv in (1, 6, 9):
                z = zlib.compress(blob, lv)
                r["zlib%d" % lv] = {"size": len(z), "comp_ms": round(med(lambda: zlib.compress(blob, lv), 3), 3),
                                    "decomp_ms": round(med(lambda: zlib.decompress(z), 3), 3)}
            res["codecs"][name] = r
        except Exception as e:  # noqa: BLE001
            res["codecs"][name] = {"error": "%s: %s" % (type(e).__name__, e)}
    return res


def edge_cases():
    cases = {
        "korean": {"k": "한글 ☃ \U0001f600"},
        "big_int_2^70": {"n": 2 ** 70},
        "int64_max": {"n": 2 ** 63 - 1},
        "nan": {"x": float("nan")},
        "inf": {"x": float("inf")},
        "nested_200": None,
        "int_key": {1: "a"},
        "float": {"f": 0.1 + 0.2},
    }
    d = cur = {}
    for _ in range(200):
        cur["a"] = {}
        cur = cur["a"]
    cases["nested_200"] = d
    out = {}
    for cname, (enc, dec) in codecs().items():
        if cname.endswith("indent2"):
            continue
        row = {}
        for k, v in cases.items():
            try:
                back = dec(enc(v))
                eq = back == v
                if k == "nan":
                    eq = back["x"] != back["x"] if isinstance(back.get("x"), float) else False
                row[k] = "동등" if eq else "불일치(%r)" % (str(back)[:40],)
            except Exception as e:  # noqa: BLE001
                row[k] = "예외 %s" % type(e).__name__
        out[cname] = row
    return out


def main():
    results = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        for rel, kind in TARGETS:
            src = ROOT / rel
            if not src.exists():
                results.append({"file": rel, "missing": True})
                continue
            dst = Path(td) / src.name
            shutil.copyfile(src, dst)
            try:
                results.append(bench_file(dst, kind))
            except Exception as e:  # noqa: BLE001
                results.append({"file": rel, "error": "%s: %s" % (type(e).__name__, e)})
    doc = {"python": sys.version.split()[0], "orjson": getattr(orjson, "__version__", None),
           "msgpack": getattr(msgpack, "version", None) if msgpack else "[미확인] 미설치",
           "repeat": REPEAT, "files": results, "edge": edge_cases()}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    for r in results:
        print(r.get("file"), r.get("bytes_on_disk"))
        for n, c in r.get("codecs", {}).items():
            print("  %-15s" % n, c if "error" in c else (c["size"], c["enc_ms"], c["dec_ms"], c["roundtrip_equal"], c["zlib6"]["size"]))
    print(json.dumps(doc["edge"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
