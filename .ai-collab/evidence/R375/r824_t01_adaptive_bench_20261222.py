# -*- coding: utf-8 -*-
"""R824 1068c8be t01 Adaptive Compression — 읽기 전용. 호출부: independent_verifier.py:1166 (_pack_evidence · zlib 9) · 3889.
같은 입력(보관 게이트 결과 최근 20개 안 압축 칸 원문)에 정책별 저장 크기·압축 시간 비교. 5회 교차 중앙값."""
import base64, glob, json, os, statistics, sys, time, zlib
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
def load():
    import psutil
    return f"cpu {psutil.cpu_percent(0.3)}% mem {psutil.virtual_memory().percent}%"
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
for f in sorted(glob.glob(str(ROOT / ".claude/state/regression-gate.*.json")), key=os.path.getmtime)[-20:]:
    try: walk(json.loads(Path(f).read_text(encoding="utf-8")))
    except Exception: pass
print("부하 시작:", load())
sz = sorted(len(b) for b in blobs)
q = lambda p: sz[min(len(sz) - 1, int(len(sz) * p))]
print(f"칸 {len(blobs)}개 · 원문 합 {sum(sz)/1024:.1f}KiB · 최소 {sz[0]}B · p10 {q(.1)}B · 중앙 {q(.5)}B · p90 {q(.9)}B · 최대 {sz[-1]}B")
def stored(b, lv):        # 저장 크기: 비압축 = JSON 문자열 그대로 · 압축 = base64(zlib)
    if lv is None: return len(json.dumps(b.decode("utf-8"), ensure_ascii=False).encode("utf-8"))
    return len(base64.b64encode(zlib.compress(b, lv)))
loss = [len(b) for b in blobs if stored(b, 9) >= stored(b, None)]
print(f"압축이 손해(base64(zlib9) ≥ 비압축)인 칸: {len(loss)}개" + (f" · 그중 최대 원문 {max(loss)}B" if loss else ""))
pol = {
    "현행 고정 level9": lambda b: 9,
    "고정 level6": lambda b: 6,
    "고정 level1": lambda b: 1,
    "비압축": lambda b: None,
    "적응(크기별: <4KiB 비압축 · <64KiB 6 · 그 이상 1)": lambda b: None if len(b) < 4096 else 6 if len(b) < 65536 else 1,
    "적응(손익: 압축이 손해면 비압축 · 아니면 6)": lambda b: 6,   # 아래에서 결과 크기로 판정 (압축 1회 비용 포함)
}
res = {k: [] for k in pol}; size = {}
for rnd in range(5):
    for name in (list(pol) if rnd % 2 == 0 else list(pol)[::-1]):
        t = time.perf_counter(); tot = 0
        for b in blobs:
            lv = pol[name](b)
            if lv is None:
                tot += len(json.dumps(b.decode("utf-8"), ensure_ascii=False).encode("utf-8"))
            else:
                c = len(base64.b64encode(zlib.compress(b, lv)))
                tot += min(c, len(b) + 2) if name.startswith("적응(손익") else c
        res[name].append((time.perf_counter() - t) * 1000); size[name] = tot
base = size["현행 고정 level9"]
print("정책 | 저장 합 KiB | 현행 대비 | 압축 ms 중앙(20게이트 합) | 1회차 | 최소~최대")
for k, v in res.items():
    print(f"{k} | {size[k]/1024:.1f} | {size[k]/base:.3f} | {statistics.median(v):.1f} | {v[0]:.1f} | {min(v):.1f}~{max(v):.1f}")
print("부하 끝:", load(), "· python", sys.version.split()[0], "zlib", zlib.ZLIB_RUNTIME_VERSION)
