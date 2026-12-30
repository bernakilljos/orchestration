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

import pytest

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


# ── 12-29 945b2878 (7ef56c5b 에서 이관): 앞 실행이 살아 있는 채 다시 재개해도 각 작업은 정확히 한 번 ──
_RES = ("\nout = ar.resume_dag(7, tasks, str(W), dispatch=disp, **UP)\n"
        "print(json.dumps({'busy': out.get('busy', False), 'st': {k: v['status'] for k, v in out['results'].items()}}))")


def _sub(code, body):
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code + body], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-1200:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_resume_while_previous_run_is_alive_starts_nothing(tmp_path):
    """앞 실행이 b 를 돌리는 중 두 번 더 재개 → 시작 0 · 앞 실행의 기록 그대로 · 앞 실행이 끝나면 재개는 실행 0 으로 정상."""
    code = _env(tmp_path, [_t("a"), _t("b"), _t("c", ["a", "b"])])
    first = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code.replace("time.sleep(120)", "[time.sleep(0.05) for _ in iter(lambda: (W / 'go').exists(), True)]")
                              + "\nar.run_dag(tasks, str(W), dispatch=disp, goal_id=7, **UP)"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        end = time.time() + 40
        while time.time() < end and sorted(_ran(tmp_path)) != ["a", "b"]:
            assert first.poll() is None, first.stderr.read().decode("utf-8", "replace")[-800:]
            time.sleep(0.05)
        time.sleep(0.5)
        before = _rows(tmp_path)
        outs = [_sub(code, _RES) for _ in range(2)]
        during = (sorted(_ran(tmp_path)), _rows(tmp_path) == before)
        (tmp_path / "go").touch()
        assert first.wait(timeout=60) == 0, first.stderr.read().decode("utf-8", "replace")[-800:]
    finally:
        first.kill()
        first.wait()
        first.stderr.close()
    after = _sub(code, _RES)
    assert outs == [{"busy": True, "st": {"a": "skipped", "b": "skipped", "c": "skipped"}}] * 2
    assert (during, sorted(_ran(tmp_path)), after) == ((["a", "b"], True), ["a", "b", "c"], {"busy": False, "st": {"a": "ok", "b": "ok", "c": "ok"}})


def test_many_simultaneous_resumes_run_each_task_once(tmp_path):
    """같은 순간 5개가 재개 — 잠금을 못 잡은 쪽은 시작 0 · 앞이 막 끝난 뒤 잡은 쪽도 옛 기록으로 다시 돌리지 않는다."""
    code = _env(tmp_path, [_t("a"), _t("b", ["a"]), _t("c", ["b"])], hang="-")
    wait = "\nimport os\n(W / ('ready-%d' % os.getpid())).touch()\nwhile not (W / 'start').exists(): time.sleep(0.01)\n"
    ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", code + wait + _RES], stdout=subprocess.PIPE, stderr=subprocess.PIPE) for _ in range(5)]
    end = time.time() + 60
    while time.time() < end and len(list(tmp_path.glob("ready-*"))) < 5:      # 다섯이 모두 출발선에 선 뒤 시작 (고정 대기는 부하 때 하나씩 돌아 겹치지 않는다)
        time.sleep(0.05)
    ready = len(list(tmp_path.glob("ready-*")))
    (tmp_path / "start").touch()
    outs = []
    for p in ps:
        so, se = p.communicate(timeout=90)
        assert p.returncode == 0, se.decode("utf-8", "replace")[-800:]
        outs.append(json.loads(so.decode().strip().splitlines()[-1]))
    assert (ready, sorted(_ran(tmp_path)), any(not o["busy"] for o in outs)) == (5, ["a", "b", "c"], True), outs


def test_kill_releases_the_goal_and_other_goals_are_independent(tmp_path):
    code = _env(tmp_path, [_t("a"), _t("b")])
    first = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code + "\nar.run_dag(tasks, str(W), dispatch=disp, goal_id=7, **UP)"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    end = time.time() + 40
    while time.time() < end and sorted(_ran(tmp_path)) != ["a", "b"]:
        time.sleep(0.05)
    (tmp_path / "resume").touch()                                    # 이제부터 b 는 바로 끝남
    other = _sub(code, _RES.replace("resume_dag(7,", "resume_dag(8,"))
    first.kill()
    first.wait()
    again = _sub(code, _RES)
    assert (other, again) == ({"busy": False, "st": {"a": "ok", "b": "ok"}},) * 2


_SEEN = ("\nimport os\nseen = []\nreal = disp\ncheck0 = ar._git_index_identity\nbase = lambda: 'W' if ar._base_cwd() == str(W) else 'other'\n")


def test_base_folder_is_restored_after_run(tmp_path):
    """실행 중 = 그 폴더 · 정상으로 끝나도 예외로 끝나도 원래대로 (남으면 다음 자원 판정이 옛 폴더의 compose 파일·저장소를 본다 · Linux CI 실패)."""
    code = _env(tmp_path, [_t("a")], hang="-")
    o = _sub(code, _SEEN + "UP2 = {'upper_check': lambda: (seen.append(base()), {'stop': False, 'reason': ''})[1]}\n"
                   "ar.run_dag(tasks, str(W), dispatch=disp, **UP2)\nseen = [seen[0], base()]\n"
                   "def boom(*a, **k): raise RuntimeError('x')\nar._metrics = boom\n"
                   "try:\n    ar.run_dag(tasks, str(W), dispatch=disp, **UP)\nexcept RuntimeError:\n    seen.append('raised')\n"
                   "print(json.dumps(seen + [base()]))")
    assert o == ["W", "other", "raised", "other"]


@pytest.mark.parametrize("how", ["nested", "thread"])
def test_overlapping_run_does_not_change_base_folder(tmp_path, how):
    """t0 이 도는 동안 다른 폴더의 실행이 시작하고 끝나도, 같은 색인을 쓰는 t1·t2 는 여전히 차례로 돈다."""
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    (tmp_path / "x").mkdir()
    code = _env(tmp_path, [], hang="-")
    o = _sub(code, "\nimport threading\nrepo = W / 'repo'\n"
                   "inner = lambda: ar.run_dag([{'id': 'i', 'needs': ['edit'], 'allow_paths': ['i.py'], 'prompt': 'i'}], str(W / 'x'), dispatch=disp, **UP)\n"
                   "def d2(prompt, cwd, model, tools, role='', system_prompt=''):\n"
                   "    if role.endswith(':t0'):\n"
                   f"        if {how!r} == 'nested': inner()\n"
                   "        else:\n            t = threading.Thread(target=inner); t.start(); t.join()\n"
                   "    return disp(prompt, cwd, model, tools, role, system_prompt)\n"
                   "ts = [{'id': 't0', 'needs': ['edit'], 'allow_paths': ['t0.py'], 'prompt': 't0'}] + [{'id': k, 'needs': ['edit'], 'allow_paths': [k + '.py'],"
                   " 'prompt': k, 'depends_on': ['t0'], 'resources': {'git:index' if k == 't1' else 'git:index:' + str(repo): 'write'}} for k in ('t1', 't2')]\n"
                   "out = ar.run_dag(ts, str(repo), dispatch=d2, **UP)\nprint(json.dumps(out['waves']))")
    assert o == [["t0"], ["t1"], ["t2"]]


def test_unreadable_records_start_nothing(tmp_path):
    """기록 DB 가 잠겨 읽지 못하면 «기록 없음» 이 아니다 — 끝난 작업을 다시 돌리지 않고, 풀린 뒤에는 이어받는다."""
    code = _env(tmp_path, [_t("a"), _t("b", ["a"])], hang="-")
    assert _sub(code, _RES)["busy"] is False
    (tmp_path / "ran.txt").write_text("")
    hold = sqlite3.connect(tmp_path / "orca.db", isolation_level=None)
    try:
        hold.execute("BEGIN EXCLUSIVE")
        o = _sub(code, _RES.replace("'busy': out.get('busy', False)", "'busy': out.get('lock_state')"))
    finally:
        hold.close()
    assert (o, _ran(tmp_path)) == ({"busy": "unreadable", "st": {"a": "skipped", "b": "skipped"}}, [])
    assert (_sub(code, _RES), _ran(tmp_path)) == ({"busy": False, "st": {"a": "ok", "b": "ok"}}, [])


def test_goal_is_released_when_run_raises_and_direct_run_is_refused(tmp_path):
    code = _env(tmp_path, [_t("a")], hang="-")
    o = _sub(code, "\nimport proc_lock\nm0 = ar._metrics\ndef boom(*a, **k): raise RuntimeError('x')\nar._metrics = boom\nout = []\n"
                   "try:\n    ar.resume_dag(7, tasks, str(W), dispatch=disp, **UP)\nexcept RuntimeError:\n    out.append('raised')\nar._metrics = m0\n"
                   "st, fd = proc_lock.lock_state(W / 'dag-goal-7.lock')\nout.append(st)\n"
                   "out.append(ar.run_dag(tasks, str(W), dispatch=disp, goal_id=7, **UP).get('busy', False))\nproc_lock.release(fd)\n"
                   "print(json.dumps(out))")
    assert o == ["raised", "acquired", True]


def test_lock_and_release_by_many_processes_is_never_unknown(tmp_path):
    """잠금 파일을 지우던 판은 지우는 순간 연 쪽이 «확인 못 함» 이 됐다 (주인이 없는데 재개 거부)."""
    code = _env(tmp_path, [_t("a")])
    loop = ("\nimport collections\nn = collections.Counter()\nend = time.time() + 4\nwhile time.time() < end:\n"
            "    st, fd, *rest = ar._goal_lock(7)\n    n[st] += 1\n    if fd is not None: ar._goal_unlock(fd, *rest)\nprint(json.dumps(n))")
    ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", code + loop], stdout=subprocess.PIPE) for _ in range(3)]
    got = [json.loads(p.communicate(timeout=60)[0]) for p in ps]
    assert (sum(g.get("unknown", 0) for g in got), all(g.get("acquired") for g in got)) == (0, True), got


_CLI = ("\nimport real_repair_chain as rc\nar._upper_stop = UP['upper_check']\nimport subprocess\n"
        "def d3(prompt, cwd, model, tools, role='', system_prompt=''):\n"
        "    if (W / 'child').exists(): return disp(prompt, cwd, model, tools, role, system_prompt)\n"
        "    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(90)'])\n"
        "    (W / 'child.tmp').write_text(str(p.pid)); (W / 'child.tmp').rename(W / 'child'); p.wait()\n"
        "    return {'ok': True, 'result': 'late'}\nrc.dispatch_agent = d3\n"
        "(W / 'tasks.json').write_text(json.dumps(tasks), encoding='utf-8')\n"
        "sys.exit(ar._cli(['agent_registry', 'resume', '7', str(W / 'tasks.json'), str(W)]))")


@pytest.mark.skipif(os.name != "nt", reason="Windows 작업 객체 (다른 OS 는 알려진 한계)")
def test_killed_resume_command_takes_its_child_down(tmp_path):
    """재개 명령을 강제 종료 → 하위 프로세스도 끝남 (산 채로 남으면 다음 재개와 같은 작업을 겹쳐 한다) · 다음 재개는 정상 완료."""
    sys.path.insert(0, str(LIB))
    import proc_lock
    code = _env(tmp_path, [_t("a")], hang="-")
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code + _CLI], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.time() + 40
        while time.time() < end and not (tmp_path / "child").exists():
            assert p.poll() is None
            time.sleep(0.05)
        pid = int((tmp_path / "child").read_text())
        was = proc_lock.pid_state(pid)
    finally:
        p.kill()
        p.wait()
    end = time.time() + 15
    while time.time() < end and proc_lock.pid_state(pid) != proc_lock.DEAD:
        time.sleep(0.1)
    assert (was, proc_lock.pid_state(pid)) == (proc_lock.ALIVE, proc_lock.DEAD)
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code + _CLI], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert (r.returncode, _ran(tmp_path)) == (0, ["a"]), r.stderr[-800:]


def test_resume_command_exits_3_while_goal_is_held(tmp_path):
    sys.path.insert(0, str(LIB))
    import proc_lock
    code = _env(tmp_path, [_t("a")], hang="-")
    st, fd = proc_lock.lock_state(tmp_path / "dag-goal-7.lock")
    try:
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", code + _CLI], capture_output=True, text=True, encoding="utf-8", timeout=60)
    finally:
        proc_lock.release(fd)
    assert (st, r.returncode, json.loads(r.stdout)["busy"], (tmp_path / "child").exists()) == (proc_lock.ACQUIRED, 3, True, False), r.stderr[-800:]


def test_lock_that_cannot_be_checked_starts_nothing(tmp_path):
    code = _env(tmp_path, [_t("a")], hang="-")
    o = _sub(code, "\nimport proc_lock\nproc_lock.lock_state = lambda p: (proc_lock.UNKNOWN, None)" + _RES)
    assert (o["busy"], o["st"], _ran(tmp_path)) == (True, {"a": "skipped"}, [])


# ── 12-29 독립 설계 검증의 반례: 정상·예외 종료 때의 작업 객체 ──
_JOB = """
import os, subprocess, sys, time
sys.path.insert(0, %r)
import agent_registry as ar, proc_lock
kid = [sys.executable, '-c', 'import time; time.sleep(120)']
def fake(goal, tasks, cwd, **kw):
    p = subprocess.Popen(kid, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=%s)
    open(%r, 'w').write(str(p.pid))
    if %r == 'raise':
        raise RuntimeError('x')
    if %r == 'hang':
        time.sleep(120)
    return {'metrics': {}}
ar.resume_dag = fake
sys.exit(ar._cli(['x', 'resume', '7', %r, %r]))
"""


@pytest.mark.skipif(os.name != "nt", reason="Windows 작업 객체")
@pytest.mark.parametrize("end,flags,alive", [
    ("ok", "0x08000000", True),                      # 정상 종료 = 뒷작업 유지
    ("raise", "0x08000000", False),                  # 예외 종료 = 하위 AI 가 남지 않음
    ("hang", "0x08000000", False),                   # 강제 종료 = 하위 AI 가 남지 않음
    ("hang", "0x08000000 | 0x01000000", True),       # 분리(BREAKAWAY)를 명시한 뒷작업은 거부되지 않고 남음
])
def test_child_after_resume_command_ends(tmp_path, end, flags, alive):
    import signal
    sys.path.insert(0, str(LIB))
    import proc_lock
    (tmp_path / "t.json").write_text("[]", encoding="utf-8")
    pidf = tmp_path / "kid"
    code = _JOB % (str(LIB), flags, str(pidf), end, end, str(tmp_path / "t.json"), str(tmp_path))
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=0x08000000)
    pid = 0
    try:
        limit = time.time() + 60
        while time.time() < limit and not (pidf.exists() and pidf.read_text()):
            time.sleep(0.05)
        pid = int(pidf.read_text())
        if end == "hang":
            p.kill()
        p.wait(60)
        limit = time.time() + (3 if alive else 15)
        while time.time() < limit and proc_lock.pid_state(pid) != proc_lock.DEAD:
            time.sleep(0.1)
        assert (proc_lock.pid_state(pid) == proc_lock.ALIVE) is alive
    finally:
        p.kill()
        if pid and proc_lock.pid_state(pid) == proc_lock.ALIVE:
            os.kill(pid, signal.SIGTERM)                 # 이 시험이 띄운 자식만
