"""R824 c1f33f5f 2·3·5 — 워커 수별 회귀 시간·자원 비교 측정 계획 스크립트.
상태: 작성만 · 미실행. 12-23 보존: 12-18 임시 폴더 원본을 그대로 저장소로 옮김 (d2ef5931 측정용 · 내용 변경 없음). 게이트 뒤 단독 실행 (다른 게이트·개발 lane 없음 확인 후).
안전: 워커 후보는 memory_admission·_gate_workers 가 지금 허용하는 범위로만 자른다(admission 우회 X) · 실행 중 강제 종료 X (시간 초과만 자기 자식).
대상: 같은 트리(고정 worktree 경로 인자)·같은 시험 묶음(인자) · 순서 회전 3회 (w1,w2,… → 회전).
단계 분리: ① --collect-only 시간 ② 실행 (pytest --durations=0 로 setup/call/teardown 분리 · junitxml 로 nodeid·결과 동등성)
표본(1초): 시스템 commit(GetPerformanceInfo · repair_sandbox.commit_memory) · 물리 여유 · 프로세스 트리 RSS 합(공유 페이지 중복 포함 표시) · private 합(commit 몫)
          · psutil.cpu_percent(percpu=True) · 트리 num_page_faults 증분 · Get-Counter 는 쓰지 않음(외부 프로세스 부하) → Pages Output/sec 는 별도 1회 표본.
출력: JSON (wall·p50/p95(반복 간)·수집/실행 분리·peak RSS/private·commit 최대·page fault 증분·nodeid 집합 해시·통과/실패 수).
"""
import os, sys, json, time, subprocess, statistics, threading, hashlib
sys.path.insert(0, os.path.join(sys.argv[1], ".claude", "scripts", "lib"))
import repair_sandbox as sb  # noqa: E402
try:
    import psutil
except ImportError:
    psutil = None
REPO, OUT = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
TESTS = sys.argv[3:] or [".claude/scripts/tests"]
CANDIDATES = [int(x) for x in os.environ.get("R824_WORKERS", "1,2,4,6,8").split(",")]
REPS = int(os.environ.get("R824_REPS", "3"))
os.makedirs(OUT, exist_ok=True)
def allowed(w):
    adm = sb.memory_admission()
    if adm.get("level") in ("blocked", "unknown"):
        return False, adm.get("reason")
    return (w <= max(1, (os.cpu_count() or 1) // 2)), adm.get("reason")
def sampler(proc, box, stop):
    while not stop.is_set():
        try:
            cm = sb.commit_memory()
            tree = [psutil.Process(proc.pid)] + psutil.Process(proc.pid).children(recursive=True)
            infos = [p.memory_info() for p in tree if p.is_running()]
            box.append({"t": time.time(), "commit_pct": cm.get("percent"), "phys_free_gb": cm.get("phys_free_gb"),
                        "rss_mb": sum(i.rss for i in infos) / 2**20, "private_mb": sum(getattr(i, "private", 0) for i in infos) / 2**20,
                        "faults": sum(i.num_page_faults for i in infos), "cpu": psutil.cpu_percent(None, percpu=True)})
        except Exception:
            pass
        stop.wait(1.0)
def run(w, rep):
    env = dict(os.environ, PYTHONUTF8="1")
    t = time.perf_counter()
    c = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", *TESTS], cwd=REPO, capture_output=True, text=True, env=env)
    collect = time.perf_counter() - t
    ids = sorted(l for l in c.stdout.splitlines() if "::" in l)
    xml = os.path.join(OUT, f"w{w}_r{rep}.xml")
    args = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--durations=0", f"--junitxml={xml}", *TESTS] + (["-n", str(w), "--dist", "loadfile"] if w > 1 else [])
    box, stop = [], threading.Event()
    t = time.perf_counter(); p = subprocess.Popen(args, cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env)
    th = threading.Thread(target=sampler, args=(p, box, stop)); th.start()
    out, _ = p.communicate(); wall = time.perf_counter() - t; stop.set(); th.join()
    return {"workers": w, "rep": rep, "collect_s": collect, "wall_s": wall, "rc": p.returncode, "ids_n": len(ids),
            "ids_sha": hashlib.sha256("\n".join(ids).encode()).hexdigest()[:16], "tail": out.splitlines()[-1:] ,
            "peak_rss_mb": max((b["rss_mb"] for b in box), default=None), "peak_private_mb": max((b["private_mb"] for b in box), default=None),
            "max_commit_pct": max((b["commit_pct"] or 0 for b in box), default=None), "min_phys_free_gb": min((b["phys_free_gb"] or 99 for b in box), default=None),
            "fault_delta": (box[-1]["faults"] - box[0]["faults"]) if len(box) > 1 else None, "samples": len(box)}
def main():
    res = []
    for rep in range(REPS):
        order = CANDIDATES[rep % len(CANDIDATES):] + CANDIDATES[:rep % len(CANDIDATES)]
        for w in order:
            ok, why = allowed(w)
            if not ok:
                res.append({"workers": w, "rep": rep, "skipped": why}); continue
            res.append(run(w, rep))
            json.dump(res, open(os.path.join(OUT, "bench_workers.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    by = {}
    for r in res:
        if "wall_s" in r: by.setdefault(r["workers"], []).append(r["wall_s"])
    print(json.dumps({w: {"p50": statistics.median(v), "max": max(v), "n": len(v)} for w, v in by.items()}, indent=1))
if __name__ == "__main__":
    main()
