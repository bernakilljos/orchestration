"""R375 64bbf729380fb35a 실측 (12-22): 같은 트리·같은 시험·같은 환경에서 변수 하나(병렬 일꾼 수)만 바꿔 대표 표본 3회 이상 교차 비교.

사용: python -X utf8 64bbf729_cross_compare.py [표본 파일 수=40] [반복=3] — 게이트·무거운 시험이 없을 때 단독 실행.
- 표본: 시험 파일을 이름순으로 정렬해 균등 간격으로 뽑음(크기 편향 없음 · 결정적).
- 변수: pytest-xdist 일꾼 수 0(직렬)·2·4. 나머지(트리·파일·환경 변수·python)는 고정.
- cold/warm 분리: 첫 1회(직렬)는 cold 로 따로 기록하고 비교에서 뺌. 이후 순서를 회차마다 돌려(0,2,4 → 2,4,0 → 4,0,2) 시간 흐름 편향을 상쇄.
- 측정: 경과시간(wall)·passed/failed/skipped·수집 nodeid 수(중복·누락 대조)·실행 중 CPU %·commit 메모리 % (psutil 0.5초 표본).
결과: 같은 폴더 64bbf729_cross_compare_<날짜>.json (경로·환경 값 원문 없음)."""
from __future__ import annotations

import json
import re
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[3]
TESTS = ROOT / ".claude" / "scripts" / "tests"
OUT = Path(__file__).with_name(f"64bbf729_cross_compare_{time.strftime('%Y%m%d')}.json")
WORKERS = (0, 2, 4)


def sample(n: int) -> list[Path]:
    files = sorted(TESTS.glob("test_*.py"))
    step = max(1, len(files) // n)
    return files[::step][:n]


def _norm(nodeid: str) -> str:
    path, _, rest = nodeid.partition("::")
    return re.split(r"[\\/]", path)[-1] + "::" + rest


def run_once(files: list[Path], workers: int) -> dict:
    cmd = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--no-header", "-rA"]
    if workers:
        cmd += ["-n", str(workers)]
    cmd += [str(f) for f in files]
    cpu, mem, stop = [], [], threading.Event()

    def poll():
        psutil.cpu_percent(None)
        while not stop.is_set():
            time.sleep(0.5)
            cpu.append(psutil.cpu_percent(None))
            vm, sw = psutil.virtual_memory(), psutil.swap_memory()
            mem.append(round(100 * (vm.used + sw.used) / (vm.total + sw.total), 1))

    th = threading.Thread(target=poll, daemon=True)
    th.start()
    t0 = time.perf_counter()
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    wall = time.perf_counter() - t0
    stop.set()
    th.join()
    tail = (p.stdout.strip().splitlines() or [""])[-1]
    cnt = {k: int(v) for v, k in re.findall(r"(\d+) (passed|failed|skipped|error|errors)", tail)}
    # -rA 요약 줄 «PASSED|FAILED|ERROR <nodeid>» (SKIPPED 줄은 nodeid 없음 → 결과 수로만) · 경로 앞부분을 파일명으로 정규화
    ran = [_norm(x) for x in re.findall(r"^(?:PASSED|FAILED|ERROR|XFAIL|XPASS) (\S+::\S+)", p.stdout, re.M)]
    return {"workers": workers, "wall_s": round(wall, 2), "rc": p.returncode, "counts": cnt, "_ran": ran,
            "cpu_p50": statistics.median(cpu) if cpu else None, "cpu_max": max(cpu) if cpu else None,
            "commit_p50": statistics.median(mem) if mem else None, "commit_max": max(mem) if mem else None}


def collect_ids(files: list[Path]) -> list[str]:
    p = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "--collect-only", "-qq", "-p", "no:cacheprovider"]
                       + [str(f) for f in files], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return [_norm(l.strip()) for l in p.stdout.splitlines() if "::" in l]


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    reps = int(sys.argv[2]) if len(sys.argv) > 2 else 3
    files = sample(n)
    ids = collect_ids(files)
    cold = run_once(files, 0)
    runs = []
    for r in range(reps):
        order = WORKERS[r % 3:] + WORKERS[:r % 3]
        for w in order:
            res = run_once(files, w)
            res["round"] = r + 1
            runs.append(res)
    idset = set(ids)
    for x in [cold] + runs:
        ran = x.pop("_ran")
        x["nodeid_ran"] = len(ran)
        x["nodeid_dup"] = len(ran) - len(set(ran))
        x["nodeid_missing"] = len(idset - set(ran))  # = skipped 수와 같아야 정상 (SKIPPED 요약 줄엔 nodeid 없음)
        x["nodeid_extra"] = len(set(ran) - idset)
    summary = {}
    for w in WORKERS:
        ws = [x["wall_s"] for x in runs if x["workers"] == w]
        summary[str(w)] = {"n": len(ws), "median_s": round(statistics.median(ws), 2),
                           "stdev_s": round(statistics.stdev(ws), 2) if len(ws) > 1 else None,
                           "min_s": min(ws), "max_s": max(ws),
                           "cv_pct": round(100 * statistics.stdev(ws) / statistics.mean(ws), 1) if len(ws) > 1 else None,
                           "passed_set": sorted({x["counts"].get("passed", 0) for x in runs if x["workers"] == w})}
    out = {"key": "64bbf729380fb35a", "measured_at": time.strftime("%Y-%m-%d %H:%M"),
           "tree_head": subprocess.run(["git", "rev-parse", "--short=12", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip(),
           "sample_files": [f.name for f in files], "collected_nodeids": len(ids), "duplicate_nodeids": len(ids) - len(set(ids)),
           "cpu_count": psutil.cpu_count(), "cold": cold, "runs": runs, "summary": summary}
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    print(json.dumps({"cold": cold["wall_s"], "summary": summary, "nodeids": len(ids), "dup": out["duplicate_nodeids"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
