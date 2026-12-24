"""R375 7ef56c5b 잔여 «H5 실행중 실제 중단/실패 격리/독립 작업 지속 계약 미입증» — 가짜 dispatch 가 아니라
실제 자식 프로세스를 띄우고, 한 작업의 프로세스를 실행 도중 OS 수준에서 강제 종료(kill)한다.
계약: 죽은 작업 = failed(사유에 종료 코드) · 그 의존 작업 = dispatch 없이 skipped · 같은 wave 형제 = ok ·
다음 wave 독립 작업 = ok · 끝난 뒤 남은 자식 프로세스 0 · run_dag 자체는 예외 없이 결과를 돌려줌."""
import subprocess
import sys
import threading
import time
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))

import agent_registry as ar  # noqa: E402
import repair_sandbox as sb  # noqa: E402

CHILD = "import sys,time; time.sleep(float(sys.argv[1])); print('done')"


def _setup(monkeypatch):
    monkeypatch.setattr(sb, "admission_now", lambda *a, **k: {"max_parallel": 4, "level": "normal"})
    monkeypatch.setenv("ORCH_DAG_MEM_WAIT_SEC", "0")
    ag = {"name": "a", "tools": ["Read"], "model": "m", "body": "", "selection": "t"}
    monkeypatch.setattr(ar, "load_agents", lambda: [ag])
    monkeypatch.setattr(ar, "select_agent", lambda *a, **k: ag)
    monkeypatch.setattr(ar, "_changed_files", lambda cwd: [])


def _t(tid, deps=None):
    return {"id": tid, "needs": ["read"], "prompt": tid, "allow_paths": [f"f_{tid}"], "depends_on": deps or []}


def _id(role):
    return (role or "").split(":", 1)[-1]


def test_real_child_killed_mid_run_isolated_and_independent_work_continues(monkeypatch, tmp_path):
    _setup(monkeypatch)
    procs, ran = {}, []
    victim_started = threading.Event()
    lock = threading.Lock()

    def disp(prompt, cwd, model, tools, role="", system_prompt=""):
        tid = _id(role)
        ran.append(tid)
        secs = "30" if tid == "victim" else "0.5"
        p = subprocess.Popen([sys.executable, "-c", CHILD, secs], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             creationflags=0x08000000 if sys.platform == "win32" else 0)
        with lock:
            procs[tid] = p
        if tid == "victim":
            victim_started.set()
        out, _ = p.communicate(timeout=60)
        return {"ok": p.returncode == 0, "result": out.decode("utf-8", "replace"), "error": f"rc={p.returncode}"}

    def killer():                       # 실제 중단: 실행 중인 victim 자식을 바깥에서 강제 종료
        assert victim_started.wait(20)
        time.sleep(0.3)
        procs["victim"].kill()

    th = threading.Thread(target=killer)
    th.start()
    t0 = time.monotonic()
    tasks = [_t("victim"), _t("sibling"), _t("child", ["victim"]), _t("indep", ["sibling"])]
    out = ar.run_dag(tasks, str(tmp_path), dispatch=disp, upper_check=lambda: {"stop": False, "reason": ""})
    th.join(10)
    r = out["results"]
    assert time.monotonic() - t0 < 25                     # 30초 자식을 끝까지 기다리지 않음 (실제로 죽었음)
    assert r["victim"]["status"] == "failed"
    assert r["sibling"]["status"] == "ok"                 # 같은 wave 형제는 영향 없음
    assert r["child"]["status"] == "skipped" and "victim" in r["child"]["reason"]
    assert "child" not in ran                              # 의존 작업은 dispatch 자체를 안 함
    assert r["indep"]["status"] == "ok"                   # 다음 wave 독립 작업은 계속
    assert all(p.poll() is not None for p in procs.values())   # 남은 자식 프로세스 0
    assert procs["victim"].returncode != 0
