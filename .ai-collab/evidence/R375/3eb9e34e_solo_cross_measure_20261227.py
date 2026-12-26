# R375 3eb9e34eabdce359 — zlib 비용 · git batch 후보 단독 교차 측정 (읽기 전용 · 임시 저장소만 · 운영 저장소 쓰기 없음)
# 사용: python -X utf8 -B <이 파일> <출력 json> [반복 수=7]
# 조건: 회귀 게이트·다른 pytest 가 없을 때만 (단독). 시작·끝 CPU·RAM 을 결과에 남겨 오염 여부를 판정한다.
# 비교 1: 같은 객체 N개를 «git cat-file -p» N번 띄우기 vs «git cat-file --batch» 1개 프로세스 (프로세스 생성 비용 분리)
# 비교 2: zlib 압축 수준 1·6·9 의 객체 크기별 압축·해제 시간 (Git 느슨한 객체 기본 = 속도 우선 · 팩 기본 = 6)
import json, os, statistics, subprocess, sys, tempfile, time, zlib

import psutil

out = sys.argv[1]
reps = int(sys.argv[2]) if len(sys.argv) > 2 else 7
res = {"reps": reps, "start": {"cpu_pct": psutil.cpu_percent(interval=1.0), "ram_pct": psutil.virtual_memory().percent}}
others = [p.info for p in psutil.process_iter(["pid", "name", "cmdline"])
          if p.info["name"] and p.info["name"].lower().startswith("python") and "pytest" in " ".join(p.info["cmdline"] or [])]
res["other_pytest"] = len(others)
if others:
    res["contaminated"] = "다른 pytest %d개 실행 중 — 단독 조건 아님 (결과를 근거로 쓰지 않음)" % len(others)

repo = tempfile.mkdtemp(prefix="r3eb_")
git = ["git", "-c", "maintenance.auto=false", "-c", "gc.auto=0", "-C", repo]
subprocess.run(git + ["init", "-q"], check=True)
shas = []
for i in range(200):   # 시험 임시 저장소와 비슷한 작은 텍스트 객체 200개
    body = ("line %d\n" % i) * (20 + i % 50)
    r = subprocess.run(git + ["hash-object", "-w", "--stdin"], input=body, capture_output=True, text=True, check=True)
    shas.append(r.stdout.strip())


def per_spawn(n):
    t = time.perf_counter()
    for s in shas[:n]:
        subprocess.run(git + ["cat-file", "-p", s], capture_output=True, check=True)
    return time.perf_counter() - t


def batch(n):
    t = time.perf_counter()
    r = subprocess.run(git + ["cat-file", "--batch"], input="\n".join(shas[:n]) + "\n", capture_output=True, text=True, check=True)
    assert r.stdout.count("blob") >= n
    return time.perf_counter() - t


cmp = {}
for n in (10, 50, 200):
    a = [per_spawn(n) for _ in range(reps)]
    b = [batch(n) for _ in range(reps)]
    cmp[str(n)] = {"per_spawn_median_sec": round(statistics.median(a), 4), "batch_median_sec": round(statistics.median(b), 4),
                   "per_object_spawn_ms": round(statistics.median(a) / n * 1000, 2),
                   "ratio": round(statistics.median(a) / max(statistics.median(b), 1e-9), 1)}
res["git_spawn_vs_batch"] = cmp

z = {}
for size in (1_000, 10_000, 100_000, 1_000_000):
    data = (b"0123456789abcdef" * (size // 16 + 1))[:size]
    row = {}
    for lv in (1, 6, 9):
        c = [0.0] * reps; d = [0.0] * reps; comp = b""
        for k in range(reps):
            t = time.perf_counter(); comp = zlib.compress(data, lv); c[k] = time.perf_counter() - t
            t = time.perf_counter(); zlib.decompress(comp); d[k] = time.perf_counter() - t
        row[str(lv)] = {"compress_ms": round(statistics.median(c) * 1000, 3), "decompress_ms": round(statistics.median(d) * 1000, 3),
                        "ratio": round(len(comp) / size, 4)}
    z[str(size)] = row
res["zlib_by_size_level"] = z
res["note"] = ("반복 표본 중앙값 · 같은 PC 단독 · zlib 입력은 반복 패턴이라 실제 객체보다 압축이 잘 됨 [한계] · "
               "실제 코드 변경·성능 향상으로 집계하지 않음 (요구 원문)")
res["end"] = {"cpu_pct": psutil.cpu_percent(interval=1.0), "ram_pct": psutil.virtual_memory().percent}
tmp = out + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
os.replace(tmp, out)
print(json.dumps(res, ensure_ascii=False, indent=1))
