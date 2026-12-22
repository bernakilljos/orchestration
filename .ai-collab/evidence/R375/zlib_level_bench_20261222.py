"""88e5e94c 2항 · 1068c8be #2 — 게이트 증거 압축(zlib level 9) 대안 실측 (읽기 전용 · 운영 파일 미변경).
입력: 메인 state 의 보관 게이트 결과 regression-gate.*.json 최근 N개 안 zlib+base64 칸(z·planned_z·executed_z) 원문.
측정: level 0/1/6/9 · 압축 결과 크기 · 압축/해제 시간 중앙값(반복 R) · 원문 왕복 일치."""
import base64, glob, json, os, statistics, sys, time, zlib
from pathlib import Path
root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]
N, R = int(os.environ.get("N", "20")), int(os.environ.get("R", "7"))
files = sorted(glob.glob(str(root / ".claude/state/regression-gate.*.json")), key=os.path.getmtime)[-N:]
blobs = []
def walk(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("z", "planned_z", "executed_z") and isinstance(v, str) and v:
                try:
                    blobs.append(zlib.decompress(base64.b64decode(v)))
                except Exception:
                    pass
            else:
                walk(v)
    elif isinstance(o, list):
        for v in o:
            walk(v)
for f in files:
    try:
        walk(json.loads(Path(f).read_text(encoding="utf-8")))
    except Exception:
        pass
raw = sum(len(b) for b in blobs)
print(f"파일 {len(files)}개 · 압축 칸 {len(blobs)}개 · 원문 합 {raw/1024:.1f}KiB · 최대 {max(map(len, blobs))/1024 if blobs else 0:.1f}KiB · 반복 {R}")
print("level | 결과 합(KiB) | 비율 | 압축 ms 중앙값(전체) | 해제 ms 중앙값(전체) | 왕복")
for lv in (0, 1, 6, 9):
    cs, ds, out, ok = [], [], 0, True
    for _ in range(R):
        t = time.perf_counter(); c = [zlib.compress(b, lv) for b in blobs]; cs.append((time.perf_counter() - t) * 1000)
        t = time.perf_counter(); d = [zlib.decompress(x) for x in c]; ds.append((time.perf_counter() - t) * 1000)
        out = sum(len(base64.b64encode(x)) for x in c); ok = ok and d == blobs
    print(f"{lv} | {out/1024:.1f} | {out/raw if raw else 0:.3f} | {statistics.median(cs):.2f} | {statistics.median(ds):.2f} | {'일치' if ok else '불일치'}")
print(f"python {sys.version.split()[0]} · zlib {zlib.ZLIB_RUNTIME_VERSION}")
