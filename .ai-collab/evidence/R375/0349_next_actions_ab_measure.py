"""R375@0349bc55 잔여 근거 — next-actions update 의 Windows 반복·대기/CPU/RAM 전후 실측 (격리 · 운영 파일 미사용).

전(before) = abd6da1a^ (os.replace 실패 뒤 r+b 제자리 덮어쓰기 있던 판) · 후(after) = 지금 작업본 판.
각 판은 자기 옆 lib/proc_lock.py 를 불러오므로 같은 커밋의 lib/proc_lock.py 를 함께 복사한 폴더에서 실행한다
(12-13 1차 측정 무효: 파일 하나만 복사해 잠금 모듈을 못 찾아 매번 «잠금 대기 초과» · stderr 파이프를 안 읽어 4KB 에서 교착 → 폐기).
각 판을 임시 폴더에 복사하고 CLAUDE_PROJECT_DIR 를 빈 임시 프로젝트로 지정 → 운영 next-actions.md·orca.db 를 건드리지 않는다.
측정: 동시 프로세스 W개 × 각 K회 set_block (서로 다른 블록) → wall · 프로세스 CPU 합 · 최대 RSS · 최종 파일에서 각 블록 마지막 값 유실 수.

사용: python 0349_next_actions_ab_measure.py <before.py> <after.py> <out.json> [W] [K] [rounds]
"""
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time

import psutil

BEFORE, AFTER, OUT = sys.argv[1], sys.argv[2], sys.argv[3]
W = int(sys.argv[4]) if len(sys.argv) > 4 else 4
K = int(sys.argv[5]) if len(sys.argv) > 5 else 40
ROUNDS = int(sys.argv[6]) if len(sys.argv) > 6 else 3

WORKER = r'''
import importlib.util, sys
spec = importlib.util.spec_from_file_location("na", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
wid, k = sys.argv[2], int(sys.argv[3])
fails = 0
for i in range(k):
    if not m.set_block("bench-" + wid, "w%s-i%d" % (wid, i)):
        fails += 1
print(fails)
'''


def one_round(script, workdir):
    proj = tempfile.mkdtemp(prefix="na_proj_", dir=workdir)
    os.makedirs(os.path.join(proj, ".claude", "state"))
    drv = os.path.join(workdir, "worker.py")
    with open(drv, "w", encoding="utf-8") as f:
        f.write(WORKER)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": proj}
    t0 = time.perf_counter()
    procs = [psutil.Popen([sys.executable, "-X", "utf8", drv, script, str(w), str(K)], env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) for w in range(W)]
    peak = {p.pid: 0 for p in procs}
    cpu = {p.pid: 0.0 for p in procs}
    while any(p.poll() is None for p in procs):
        for p in procs:
            try:
                if p.poll() is None:
                    peak[p.pid] = max(peak[p.pid], p.memory_info().rss)
                    t = p.cpu_times(); cpu[p.pid] = t.user + t.system
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        time.sleep(0.01)
    wall = time.perf_counter() - t0
    fails = 0
    for p in procs:
        out = p.stdout.read().decode().strip()
        fails += int(out) if out.isdigit() else K   # 출력 없음 = 전부 실패로 계산
    text = open(os.path.join(proj, ".claude", "state", "next-actions.md"), encoding="utf-8").read()
    lost = sum(1 for w in range(W) if ("w%d-i%d" % (w, K - 1)) not in text)
    return {"wall_s": round(wall, 3), "cpu_s_sum_last_sample": round(sum(cpu.values()), 3),
            "peak_rss_mb_max": round(max(peak.values()) / 2**20, 1), "update_false": fails, "last_value_lost": lost}


def main():
    work = tempfile.mkdtemp(prefix="na_ab_")
    res = {"W": W, "K": K, "rounds": ROUNDS, "host_cpu": psutil.cpu_count(), "host_ram_gb": round(psutil.virtual_memory().total / 2**30, 1),
           "mem_pct_start": psutil.virtual_memory().percent, "python": sys.version.split()[0], "runs": {"before": [], "after": []}}
    for r in range(ROUNDS):          # ABBA 순서로 열 편향 줄임
        order = ("before", "after") if r % 2 == 0 else ("after", "before")
        for name in order:
            res["runs"][name].append(one_round(BEFORE if name == "before" else AFTER, work))
    for name in ("before", "after"):
        rs = res["runs"][name]
        res[name + "_summary"] = {k: statistics.median(x[k] for x in rs) for k in ("wall_s", "cpu_s_sum_last_sample", "peak_rss_mb_max")}
        res[name + "_summary"]["update_false_total"] = sum(x["update_false"] for x in rs)
        res[name + "_summary"]["last_value_lost_total"] = sum(x["last_value_lost"] for x in rs)
    res["mem_pct_end"] = psutil.virtual_memory().percent
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in res.items() if k != "runs"}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
