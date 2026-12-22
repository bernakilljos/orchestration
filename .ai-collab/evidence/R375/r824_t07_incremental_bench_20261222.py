# -*- coding: utf-8 -*-
"""R824 1068c8be t07 Incremental Parsing — 읽기 전용. 호출부: statusline_context.py:1274 _scan_jsonl(offset 증분 · 캐시 1142 _scan_load) ·
request-ledger.py:1644 background_running(tail_bytes=4MB) · 1703 running_gate_tasks(전체 줄 순회) · ai-collab-report.py:3653 _read_timeline.
입력: 가장 큰 최근 대화 기록 jsonl(읽기만). 전체 파싱 vs 끝부분 증분 · 캐시 적재 비용 포함 5회 교차 중앙값."""
import glob, json, os, statistics, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
def load():
    import psutil
    return f"cpu {psutil.cpu_percent(0.3)}% mem {psutil.virtual_memory().percent}%"
proj = Path.home() / ".claude-personal/projects/C--pjt-orchestration-v1"
if not proj.is_dir(): proj = Path.home() / ".claude/projects/C--pjt-orchestration-v1"
js = sorted(glob.glob(str(proj / "*.jsonl")), key=os.path.getmtime)[-5:]
tp = max(js, key=os.path.getsize); SZ = os.path.getsize(tp)       # 측정 시작 시 크기로 고정 (기록 중 파일)
cache = ROOT / ".claude/state/jsonl-scan-cache.json"
print("부하 시작:", load(), f"· 대화 기록 {SZ/2**20:.1f}MiB · 캐시 {cache.stat().st_size/2**20:.2f}MiB")
def parse(raw):
    n = u = 0
    for ln in raw.splitlines():
        if not ln.strip(): continue
        try: e = json.loads(ln)
        except ValueError: continue
        n += 1
        if isinstance(e, dict) and isinstance((e.get("message") or {}).get("usage"), dict): u += 1
    return n, u
def full():
    with open(tp, "rb") as f: return parse(f.read(SZ))
def incr(frac):                                   # 이미 센 오프셋부터 (줄 경계에 맞춤)
    off = int(SZ * (1 - frac))
    with open(tp, "rb") as f:
        f.seek(off); raw = f.read(SZ - off)
    return parse(raw[raw.find(b"\n") + 1:])
def tail(nbytes):
    with open(tp, "rb") as f:
        f.seek(max(0, SZ - nbytes)); return len(f.read(min(nbytes, SZ)).decode("utf-8", errors="replace").splitlines())
def cache_json():
    return len(json.loads(cache.read_bytes()))
def cache_orjson():
    import orjson
    return len(orjson.loads(cache.read_bytes()))
def full_lines_filter():                          # running_gate_tasks 꼴: 전체 줄 순회 + 부분 문자열 선별 뒤 json
    k = 0
    with open(tp, encoding="utf-8", errors="replace") as f:
        for ln in f:
            if "gate" not in ln and "running in background" not in ln: continue
            try: json.loads(ln); k += 1
            except ValueError: pass
    return k
cases = [("전체 파싱(캐시 없음)", full), ("증분 5%(끝 5%만)", lambda: incr(.05)), ("증분 1%", lambda: incr(.01)),
         ("캐시 적재 json [fallback]", cache_json), ("캐시 적재 orjson [현행]", cache_orjson),
         ("끝 4MB 읽기+디코드+줄 나눔 [background_running]", lambda: tail(4_000_000)), ("끝 256KB 〃", lambda: tail(256_000)),
         ("전체 줄 순회+선별 json [running_gate_tasks]", full_lines_filter)]
res = {n: [] for n, _ in cases}; val = {}
for rnd in range(5):
    for n, fn in (cases if rnd % 2 == 0 else cases[::-1]):
        try:
            t = time.perf_counter(); v = fn(); res[n].append((time.perf_counter() - t) * 1000); val[n] = v
        except Exception as e:  # noqa: BLE001 — 캐시가 쓰이는 중이면 읽기 실패 가능
            val[n] = "실패 " + type(e).__name__
for n, v in res.items():
    if v: print(f"{n}\t1회차 {v[0]:.1f}ms\t중앙 {statistics.median(v):.1f}ms\t최소~최대 {min(v):.1f}~{max(v):.1f}ms\t결과 {val[n]}")
    else: print(f"{n}\t측정 실패 {val.get(n)}")
# 동등성: 전체 = 앞 95% + 끝 5% (줄 경계 기준 합)
off = int(SZ * .95)
with open(tp, "rb") as f: raw = f.read(SZ)
cut = raw.find(b"\n", off) + 1
a, b, c = parse(raw), parse(raw[:cut]), parse(raw[cut:])
print(f"동등성: 전체 {a} == 앞 {b} + 끝 {c} → {a == (b[0] + c[0], b[1] + c[1])}")
# 반례: 여러 바이트 글자 중간에서 자른 오프셋
bad = next((i for i in range(off, off + 4096) if raw[i] & 0xC0 == 0x80), None)
if bad is not None:
    try: raw[bad:bad + 200].decode("utf-8"); r = "디코드됨"
    except UnicodeDecodeError: r = "UnicodeDecodeError (줄 경계에 맞추거나 errors=replace 필요)"
    print(f"반례: 글자 중간 오프셋 {bad} 에서 strict 디코드 → {r} · 줄 경계 맞춤 뒤 정상 파싱 {parse(raw[raw.find(b'\n', bad) + 1:bad + 20000])[0] >= 0}")
print("부하 끝:", load())
