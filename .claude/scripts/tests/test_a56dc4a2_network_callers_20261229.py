"""R375@a56dc4a2 네트워크 시험: 응답 없는 http 원격에서도 시간 제한 안에 돌아오고, push 응답만 끊긴 경우를 실패로 적지 않는다.

127.0.0.1 만 사용한다. 종전에는 직계 자식만 끝내 손자(git-remote-http)가 출력 통로를 쥐어 돌아오지 않았다(실측 25초 초과)."""
import importlib.util
import json
import socket
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
LIB = SCRIPTS / "lib"
sys.path.insert(0, str(LIB))
import runner  # noqa: E402

NOWIN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def _g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL, **NOWIN)


@pytest.fixture
def silent():
    """연결만 받고 응답하지 않는 http 원격 주소."""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(16)
    held = []

    def loop():
        while True:
            try:
                held.append(s.accept()[0])
            except OSError:
                return
    threading.Thread(target=loop, daemon=True).start()
    yield f"http://127.0.0.1:{s.getsockname()[1]}/r.git", held
    s.close()
    for c in held:
        c.close()


@pytest.fixture
def repo(tmp_path, silent):
    r = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True, timeout=60, **NOWIN)
    (r / "a.txt").write_text("1", encoding="utf-8")
    _g(r, "add", ".")
    _g(r, "commit", "-qm", "1")
    _g(r, "remote", "add", "origin", silent[0])
    _g(r, "update-ref", "refs/remotes/origin/main", "HEAD")
    _g(r, "config", "branch.main.remote", "origin")
    _g(r, "config", "branch.main.merge", "refs/heads/main")
    return r


@pytest.fixture
def short(monkeypatch):
    """운영 상한(20~180초)을 시험에서만 3초로 줄인다 — 나무째 종료 동작은 실제 함수 그대로."""
    real = runner.run_tree
    monkeypatch.setattr(runner, "run_tree", lambda argv, timeout=3, **k: real(argv, min(timeout, 3), **k))


def _bounded(fn, sec=20):
    """fn 을 따로 돌려 sec 초 안에 돌아왔는지 확인하고 (값, 예외) 를 준다."""
    box = {}

    def body():
        try:
            box["v"] = (fn(), None)
        except Exception as e:  # noqa: BLE001
            box["v"] = (None, e)
    th = threading.Thread(target=body, daemon=True)
    th.start()
    th.join(sec)
    assert not th.is_alive(), f"{sec}초 안에 돌아오지 않음"
    return box["v"]


def test_doc_publish_fetch_returns_on_silent_remote(repo, silent, short):
    dp = _load(SCRIPTS / "doc-publish.py", "dp_a56d")
    _, e = _bounded(lambda: dp._run(repo, "fetch", "--quiet", "origin", "refs/heads/main", timeout=3))
    assert isinstance(e, subprocess.TimeoutExpired)
    assert silent[1], "원격에 연결하지 않음 = 시험 무효"


def test_size_limit_remote_tips_returns_none(repo, silent, short, monkeypatch):
    monkeypatch.setenv("ORCH_VCS_LSREMOTE_TIMEOUT", "3")
    v = _load(LIB / "vcs_size_limits.py", "vsl_a56d")
    r, e = _bounded(lambda: v._remote_tips(repo, silent[0]))
    assert (r, e) == (None, None)
    assert silent[1]


def test_own_cleanup_ls_remote_returns(repo, silent, short):
    oc = _load(SCRIPTS / "own-cleanup.py", "oc_a56d")
    _, e = _bounded(lambda: oc._git(str(repo), "ls-remote", "origin", timeout=3))
    assert isinstance(e, subprocess.TimeoutExpired)
    assert silent[1]


def test_ack_outbox_waits_instead_of_hanging(repo, silent, short, tmp_path):
    db = _load(LIB / "improvement_db.py", "idb_a56d")
    box = tmp_path / "outbox"
    box.mkdir()
    r, e = _bounded(lambda: db.ack_outbox(box, repo, tid="t1", approved_url=silent[0]))
    assert e is None
    assert r["refused"] == "원격 확인 실패 — 대기"
    assert silent[1]


def test_ledger_commit_evidence_marks_remote_unknown(repo, silent, short, monkeypatch):
    rl = _load(SCRIPTS / "request-ledger.py", "rl_a56d")
    monkeypatch.setattr(rl, "ROOT", repo)
    r, e = _bounded(lambda: rl._commit_evidence([_g(repo, "rev-parse", "HEAD").stdout.strip()]))
    assert e is None
    assert r[0]["remote_live_why"] == "ls-remote 실행 실패·시간 초과"
    assert silent[1]


@pytest.mark.parametrize("arrived,state,no_url", [(True, "executed", False), (False, "failed", False), (True, "failed", True),
                                                   ("more", "executed", False), ("other", "failed", False)])
def test_push_reply_lost_is_judged_by_remote_tip(tmp_path, monkeypatch, arrived, state, no_url):
    """push 가 rc≠0 이어도 원격 끝이 그 커밋이면 성공, 아니면 실패 — 원격은 실제 저장소, 끊긴 응답만 흉내 낸다."""
    bare, work = tmp_path / "r.git", tmp_path / "w"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True, timeout=60, **NOWIN)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True, timeout=60, **NOWIN)
    (work / "a.txt").write_text("1", encoding="utf-8")
    _g(work, "add", ".")
    _g(work, "commit", "-qm", "1")
    _g(work, "remote", "add", "origin", str(bare))
    sha = _g(work, "rev-parse", "HEAD").stdout.strip()
    db = tmp_path / "gate.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE tasks(task_id TEXT, approval_state TEXT, status TEXT, risk_detail TEXT)")
        c.execute("INSERT INTO tasks VALUES('push-1','approved','',?)",
                  (json.dumps({"detail": {"root": str(work), "commit": sha, "remote": "origin", "branch": "main"}}),))
    wg = _load(LIB / "worker_git.py", "wg_a56d")
    monkeypatch.setattr(wg, "_gate", lambda: type("G", (), {"get_db_path": staticmethod(lambda: db)}))
    real = wg._git

    def cut(root, *a):
        if no_url and a[:2] == ("remote", "get-url"):      # 원격 주소 조회가 멈춤 = 확인 못 함 (예외가 새면 행이 approved 로 남는다)
            raise subprocess.TimeoutExpired(a, 120)
        if a[0] != "push":
            return real(root, *a)
        if arrived == "other":      # 내 커밋은 거부되고 다른 이력이 먼저 올라감
            two = tmp_path / "w2"
            subprocess.run(["git", "init", "-q", "-b", "main", str(two)], check=True, timeout=60, **NOWIN)
            _g(two, "commit", "-q", "--allow-empty", "-m", "other")
            assert _g(two, "push", "-q", str(bare), "main").returncode == 0
        elif arrived:
            assert real(root, *a).returncode == 0
        if arrived == "more":       # 내 커밋이 올라간 바로 뒤에 다른 PC 가 그 위에 하나 더 올림
            two = tmp_path / "w2"
            subprocess.run(["git", "clone", "-q", str(bare), str(two)], check=True, timeout=60, **NOWIN)
            _g(two, "commit", "-q", "--allow-empty", "-m", "2")
            assert _g(two, "push", "-q", "origin", "main").returncode == 0
        return subprocess.CompletedProcess(a, 128, "", "fatal: the remote end hung up unexpectedly")
    monkeypatch.setattr(wg, "_git", cut)
    assert wg.push_approved(work)[0]["pushed"] is (state == "executed")
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT approval_state FROM tasks").fetchone()[0] == state


def test_refused_push_with_separate_push_url_is_not_executed(tmp_path, monkeypatch):
    """받는 주소에는 이미 그 커밋이 있고 올리는 주소(pushurl)는 거부 — 받는 주소만 보면 거부된 push 를 성공으로 적는다."""
    pull, push, work = tmp_path / "pull.git", tmp_path / "push.git", tmp_path / "w"
    for b in (pull, push):
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(b)], check=True, timeout=60, **NOWIN)
    hook = push / "hooks" / "pre-receive"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True, timeout=60, **NOWIN)
    (work / "a.txt").write_text("1", encoding="utf-8")
    _g(work, "add", ".")
    _g(work, "commit", "-qm", "1")
    _g(work, "remote", "add", "origin", str(pull))
    _g(work, "push", "-q", "origin", "main")
    _g(work, "remote", "set-url", "--push", "origin", str(push))
    sha = _g(work, "rev-parse", "HEAD").stdout.strip()
    db = tmp_path / "gate.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE tasks(task_id TEXT, approval_state TEXT, status TEXT, risk_detail TEXT)")
        c.execute("INSERT INTO tasks VALUES('push-1','approved','',?)",
                  (json.dumps({"detail": {"root": str(work), "commit": sha, "remote": "origin", "branch": "main"}}),))
    wg = _load(LIB / "worker_git.py", "wg_a56d_url")
    monkeypatch.setattr(wg, "_gate", lambda: type("G", (), {"get_db_path": staticmethod(lambda: db)}))
    assert [x["pushed"] for x in wg.push_approved(work)] == [False]
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT approval_state FROM tasks").fetchone()[0] == "failed"
