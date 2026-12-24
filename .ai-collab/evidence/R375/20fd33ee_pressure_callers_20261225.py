# R375 20fd33ee 잔여 «압박 시점 commit/working set/호출부» 새 원시 증거 — 게이트 실행 중 표본마다
#   commit 총량(repair_sandbox.commit_memory) + 작업 집합(RSS) 상위 5 프로세스 · 그 부모 · 실행 대상(파일 이름만) 기록.
# 실행: python -X utf8 <이 파일> <표본 수> <간격초> <출력 jsonl>  |  python -X utf8 <이 파일> --selftest
# 읽기 전용 · 명령줄 원문은 남기지 않음 (비밀값 노출 방지 · 실행 파일·.py 이름·pytest 대상 파일 이름만)
import json
import os
import sys
import time
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import repair_sandbox as rs  # noqa: E402

TOP = 5


def tag(cmdline):
    """명령줄 → 짧은 실행 대상 꼬리표 (.py·시험 파일 이름 · 없으면 실행 파일 이름). 인자 값은 버림."""
    parts = [str(x) for x in (cmdline or [])]
    if not parts:
        return ""
    names = [os.path.basename(p.replace("\\", "/")) for p in parts if p.endswith(".py")]
    tests = [n for n in names if n.startswith("test_")]
    if tests:
        return "pytest:" + ",".join(tests[:2]) + ("…" if len(tests) > 2 else "")
    if names:
        return names[0]
    return os.path.basename(parts[0].replace("\\", "/"))


def _info(p):
    try:
        with p.oneshot():
            rss = p.memory_info().rss
            try:
                par = p.parent()
                pname = par.name() if par else ""
                ptag = tag(par.cmdline()) if par else ""
            except (psutil.Error, OSError):
                pname, ptag = "", ""
            try:
                t = tag(p.cmdline())
            except (psutil.Error, OSError):
                t = ""
            return {"pid": p.pid, "name": p.name(), "rss_mb": round(rss / 2**20, 1), "target": t,
                    "parent": pname, "parent_target": ptag}
    except (psutil.Error, OSError):
        return None


def sample(procs=None):
    rows = [r for r in (_info(p) for p in (procs if procs is not None else psutil.process_iter())) if r]
    rows.sort(key=lambda r: -r["rss_mb"])
    cm = rs.commit_memory()
    vm = psutil.virtual_memory()
    return {"t": time.strftime("%H:%M:%S"),
            "commit_memory": {k: cm.get(k) for k in ("percent", "free_gb", "phys_free_gb")},
            "phys_percent": vm.percent, "top_rss": rows[:TOP], "procs_seen": len(rows)}


def selftest():
    class Gone:
        pid = 1

        def oneshot(self):
            raise psutil.NoSuchProcess(1)

    class Denied(Gone):
        def oneshot(self):
            raise psutil.AccessDenied(1)

    assert _info(Gone()) is None and _info(Denied()) is None
    assert tag(["python", "-m", "pytest", "C:/x/tests/test_a.py", "--token=SECRET"]) == "pytest:test_a.py"
    assert "SECRET" not in tag(["tool.exe", "--key", "SECRET"])
    s = sample([Gone(), psutil.Process()])
    assert s["procs_seen"] == 1 and s["top_rss"][0]["pid"] == os.getpid()
    print("selftest ok 4")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--selftest"]:
        selftest()
        sys.exit(0)
    n, gap, out = int(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
    with out.open("a", encoding="utf-8", newline="\n") as f:
        for _ in range(n):
            t0 = time.time()
            f.write(json.dumps(sample(), ensure_ascii=False) + "\n")
            f.flush()
            time.sleep(max(0.0, gap - (time.time() - t0)))
