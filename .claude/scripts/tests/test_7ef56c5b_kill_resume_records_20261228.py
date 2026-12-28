"""R375 7ef56c5b (3d2a1090 반례): a·c 가 끝나고 b 실행 중 run_dag 프로세스를 강제 종료하면 기록이 비어 재개가 a·c 를 다시 실행했다.
완료 조건: 작업이 끝날 때마다 기록 · 재개 시 a·c 0회, b 만 다시 · 실행 중이던 b 는 «결과 미확인» 으로 구분.
함께 확인: 검토 필요 작업이 승인 없이 이어지지 않음 · 후속(followups) 작업이 사라지지 않음 · 기록 실패가 실행을 막지 않음.
실제 프로세스를 띄워 강제 종료한다 (임시 DB · 운영 DB 미접촉).
역검증: AR_SRC=<옛 agent_registry.py> (같은 lib 폴더 사본) 로 돌리면 강제 종료 시험이 실패한다."""
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
SRC = Path(os.environ.get("AR_SRC") or LIB / "agent_registry.py")
sys.path.insert(0, str(LIB))

_HARNESS = '''
import importlib.util, sys, time, sqlite3, json
from pathlib import Path
sys.path.insert(0, {lib!r})
spec = importlib.util.spec_from_file_location("agent_registry", {src!r})
ar = importlib.util.module_from_spec(spec); sys.modules["agent_registry"] = ar; spec.loader.exec_module(ar)
import repair_sandbox as sb
W = Path({work!r})
ar.DB = W / "orca.db"
sb.admission_now = lambda *a, **k: {{"max_parallel": 4, "level": "normal"}}
sb.reserve_memory = lambda n, **k: {{"max_parallel": n, "level": "normal", "granted": [None] * n}}
sb.release_memory = lambda *a, **k: None
ag = {{"name": "a", "tools": ["Read", "Edit"], "model": "m", "body": "", "selection": "t"}}
ar.load_agents = lambda: [ag]; ar.select_agent = lambda *a, **k: ag; ar._changed_files = lambda cwd: []
def disp(prompt, cwd, model, tools, role="", system_prompt=""):
    tid = role.split(":", 1)[-1]
    with open(W / "ran.txt", "a") as f: f.write(tid + "\\n")
    if tid == {hang!r} and not (W / "resume").exists():
        time.sleep(120)
    out = {results!r}.get(tid, "out-" + tid)
    return {{"ok": True, "result": out}}
UP = {{"upper_check": lambda: {{"stop": False, "reason": ""}}}}
tasks = json.loads({tasks!r})
'''


def _env(tmp_path, tasks, hang="b", results=None):
    with sqlite3.connect(tmp_path / "orca.db") as c:
        c.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, task_file TEXT NOT NULL, ai_assigned TEXT, worker_id TEXT,"
                  " status TEXT NOT NULL, created_at INTEGER NOT NULL, retry_count INTEGER)")
        c.execute("CREATE TABLE goal_tasks (goal_id INTEGER, task_id TEXT, sequence INTEGER, PRIMARY KEY(goal_id, task_id))")
    return _HARNESS.format(lib=str(LIB), src=str(SRC), work=str(tmp_path), hang=hang, results=results or {}, tasks=json.dumps(tasks))


def _t(tid, deps=(), **kw):
    return {"id": tid, "needs": ["edit"], "allow_paths": [tid + ".py"], "prompt": tid, "depends_on": list(deps), **kw}


def _rows(tmp_path):
    with sqlite3.connect(tmp_path / "orca.db") as c:
        return {k.split("-dag-")[1]: v for k, v in c.execute("SELECT task_id, status FROM tasks")}


def _ran(tmp_path):
    p = tmp_path / "ran.txt"
    return p.read_text().split() if p.exists() else []


def _kill_when(tmp_path, code, cond):
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code + "\nar.run_dag(tasks, str(W), dispatch=disp, goal_id=7, **UP)"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        end = time.time() + 40
        while time.time() < end and not cond():
            assert p.poll() is None, p.stderr.read().decode("utf-8", "replace")[-800:]
            time.sleep(0.1)
        time.sleep(0.8)                       # 끝난 작업의 기록이 남을 시간
    finally:
        p.kill()
        p.wait()
        p.stderr.close()


def _resume(tmp_path, code, extra=""):
    (tmp_path / "resume").touch()
    (tmp_path / "ran.txt").write_text("")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code + "\nst = ar.dag_status(7)\n" + extra
                        + "\nout = ar.resume_dag(7, tasks, str(W), dispatch=disp, **UP)\n"
                        "print(json.dumps({'before': st, 'resumed': sorted(out['resumed']), 'pend': out['review_pending'],"
                        " 'unc': out.get('unconfirmed_rerun'), 'st': {k: v['status'] for k, v in out['results'].items()},"
                        " 'after': ar.dag_status(7)}))"], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-1200:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_kill_while_b_runs_resumes_only_b(tmp_path):
    code = _env(tmp_path, [_t("a"), _t("b"), _t("c"), _t("d", ["a", "b", "c"])])
    _kill_when(tmp_path, code, lambda: sorted(_ran(tmp_path)) == ["a", "b", "c"])
    assert _rows(tmp_path) == {"a": "completed", "b": "running", "c": "completed", "d": "skipped"}   # 시작 전 d 도 등록 (목표 달성 오판 방지)
    o = _resume(tmp_path, code)
    assert (sorted(_ran(tmp_path)), o["resumed"], o["unc"]) == (["b", "d"], ["a", "c"], ["b"])
    assert (o["before"]["done"], o["before"]["unconfirmed"]) == (["a", "c"], ["b"])
    assert o["after"] == {"goal_id": 7, "done": ["a", "b", "c", "d"], "failed": [], "review_pending": [], "deferred": []}


def test_kill_before_review_does_not_count_as_approved(tmp_path):
    """검토 필요한 a 가 끝난 직후 끊김 → 재개가 a 를 승인된 것으로 보고 e 를 시작하면 안 된다."""
    code = _env(tmp_path, [_t("a", review_required=True), _t("b"), _t("e", ["a"])])
    _kill_when(tmp_path, code, lambda: sorted(_ran(tmp_path)) == ["a", "b"])
    o = _resume(tmp_path, code)
    assert (_ran(tmp_path), o["pend"], o["st"]["e"]) == (["b"], ["a"], "skipped")


_FU = '{"followups": [{"id": "x", "prompt": "do x"}]}'


def test_followups_survive_kill_before_and_after_spawn(tmp_path):
    """후속을 만들기 전(같은 묶음의 b 가 실행 중) 끊김 → 재개 때 a 는 다시 안 돌고 후속 a.x 는 실행된다."""
    code = _env(tmp_path, [_t("a", may_spawn=True), _t("b")], results={"a": _FU})
    _kill_when(tmp_path, code, lambda: sorted(_ran(tmp_path)) == ["a", "b"])
    assert _rows(tmp_path)["a"] == "running"                        # 후속 등록 전에는 완료로 보이지 않음
    o = _resume(tmp_path, code)
    assert (sorted(_ran(tmp_path)), o["before"]["done"], o["st"]) == (["a.x", "b"], ["a"], {"a": "ok", "b": "ok", "a.x": "ok"})


def test_followup_running_at_kill_is_restored(tmp_path):
    code = _env(tmp_path, [_t("a", may_spawn=True)], hang="a.x", results={"a": _FU})
    _kill_when(tmp_path, code, lambda: _ran(tmp_path) == ["a", "a.x"])
    o = _resume(tmp_path, code)
    assert (_ran(tmp_path), o["resumed"], o["unc"], o["st"]) == (["a.x"], ["a"], ["a.x"], {"a": "ok", "a.x": "ok"})
    o = _resume(tmp_path, code)                                      # 다 끝난 뒤 다시 재개 = 실행 0
    assert (_ran(tmp_path), o["resumed"]) == ([], ["a", "a.x"])


def test_first_record_failure_disables_midrun_records(tmp_path):
    """첫 등록과 맨 끝 기록이 모두 실패하는 경우 — 작업은 끝까지 돌고 예외는 종전처럼 올라온다 · 첫 등록이 실패하면 중간 기록을 하지 않는다(일부만 completed 로 남지 않게)."""
    code = _env(tmp_path, [_t("a"), _t("c", ["a"])], hang="-")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code + "\nreal = ar._record_nodes\nn = [0]\n"
                        "def flaky(g, rows):\n    n[0] += 1\n    if n[0] <= 2: raise sqlite3.OperationalError('locked')\n    return real(g, rows)\n"
                        "ar._record_nodes = flaky\nout = {}\ntry:\n    out = ar.run_dag(tasks, str(W), dispatch=disp, goal_id=7, **UP)\nexcept sqlite3.OperationalError: pass\n"
                        "print(json.dumps([n[0], (W / 'ran.txt').read_text().split(), ar.dag_status(7)['done']]))"],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-1200:]
    assert json.loads(r.stdout.strip().splitlines()[-1]) == [2, ["a", "c"], []]       # 첫 등록 실패 → 맨 끝 1회만 시도(종전과 같이 예외)


def test_mid_run_record_failure_is_reported_and_run_completes(tmp_path):
    code = _env(tmp_path, [_t("a"), _t("c", ["a"])], hang="-")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code + "\nreal = ar._record_nodes\nn = [0]\n"
                        "def flaky(g, rows):\n    n[0] += 1\n    if n[0] == 3: raise sqlite3.OperationalError('locked')\n    return real(g, rows)\n"
                        "ar._record_nodes = flaky\nout = ar.run_dag(tasks, str(W), dispatch=disp, goal_id=7, **UP)\n"
                        "print(json.dumps([len(out['record_errors']), ar.dag_status(7)['done']]))"],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-1200:]
    assert json.loads(r.stdout.strip().splitlines()[-1]) == [1, ["a", "c"]]


# ── 12-28 설계 검증 2회차 결함 1~5 ──
def _kill_again(tmp_path, code, cond):
    """재개도 b 에서 멈추게 한 뒤 다시 강제 종료."""
    (tmp_path / "ran.txt").write_text("")
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code + "\nar.resume_dag(7, tasks, str(W), dispatch=disp, **UP)"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + 40
        while time.time() < end and not cond():
            assert p.poll() is None
            time.sleep(0.1)
        time.sleep(0.8)
    finally:
        p.kill()
        p.wait()


def test_second_kill_does_not_rerun_finished_followup(tmp_path):
    code = _env(tmp_path, [_t("a", may_spawn=True), _t("b")], results={"a": _FU})
    _kill_when(tmp_path, code, lambda: sorted(_ran(tmp_path)) == ["a", "b"])
    _kill_again(tmp_path, code, lambda: sorted(_ran(tmp_path)) == ["a.x", "b"])
    _resume(tmp_path, code)
    assert _ran(tmp_path) == ["b"]


def test_unreviewed_task_is_not_completed_for_supervisor(tmp_path):
    code = _env(tmp_path, [_t("a", review_required=True)], hang="-")
    subprocess.run([sys.executable, "-X", "utf8", "-c", code + "\nimport os\n"
                    "ar.run_dag(tasks, str(W), dispatch=disp, goal_id=7, review_check=lambda t, r: os._exit(9), **UP)"], timeout=60)
    assert _rows(tmp_path) == {"a": "running"}


def test_unreviewed_task_not_rerun_after_kill(tmp_path):
    code = _env(tmp_path, [_t("a", review_required=True)], hang="-")
    subprocess.run([sys.executable, "-X", "utf8", "-c", code + "\nimport os\n"
                    "ar.run_dag(tasks, str(W), dispatch=disp, goal_id=7, review_check=lambda t, r: os._exit(9), **UP)"], timeout=60)
    o = _resume(tmp_path, code)
    assert (_ran(tmp_path), o["pend"]) == ([], ["a"])


def test_supervisor_reset_rows_run_again(tmp_path):
    code = _env(tmp_path, [_t("a"), _t("b")])
    _kill_when(tmp_path, code, lambda: sorted(_ran(tmp_path)) == ["a", "b"])
    with sqlite3.connect(tmp_path / "orca.db") as c:
        c.execute("UPDATE tasks SET status='pending'")            # supervisor._reset_tasks_for_retry 와 같은 되돌리기
    _resume(tmp_path, code)
    assert sorted(_ran(tmp_path)) == ["a", "b"]


_STOP = "UP['upper_check'] = lambda: {'stop': True, 'reason': '시험'}\n"


def test_unconfirmed_mark_survives_deferred_resume(tmp_path):
    code = _env(tmp_path, [_t("a"), _t("b")])
    _kill_when(tmp_path, code, lambda: sorted(_ran(tmp_path)) == ["a", "b"])
    _resume(tmp_path, code, extra=_STOP)
    assert _resume(tmp_path, code)["unc"] == ["b"]


def test_unstarted_task_not_reported_as_rerun(tmp_path):
    code = _env(tmp_path, [_t("a"), _t("b")])
    _kill_when(tmp_path, code, lambda: sorted(_ran(tmp_path)) == ["a", "b"])
    o = _resume(tmp_path, code, extra="UP['task_check'] = lambda: {'stop': True, 'reason': '시험'}\n")
    assert (_ran(tmp_path), o["unc"]) == ([], [])
