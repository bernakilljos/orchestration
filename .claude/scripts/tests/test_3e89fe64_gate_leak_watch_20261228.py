"""R375 3e89fe64·9243a099·d9c3c29a — 게이트 앞뒤 운영 상태 비교 (설계 2판의 반례 ①~⑩).
일회용 저장소와 가짜 실행기만 쓴다 (실제 회귀·운영 원장 미사용). 각 시험의 기대값은 하나."""
import importlib.util
import json
import os
import sqlite3
import subprocess
import time
from pathlib import Path

import pytest

from tests._gitkit import init_repo

SCRIPTS = Path(__file__).resolve().parents[1]
LEDGER = ".claude/state/request-ledger.json"
DB = ".claude/state/orca.db"


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


gi = _load("gi_leak28", "gate-isolated.py")


@pytest.fixture()
def gl():
    return _load("gl_leak28", "lib/gate_leak.py")


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    init_repo(r, user=None)
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    (r / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(r, "add", "a.py")
    _git(r, "commit", "-qm", "init")
    (r / LEDGER).parent.mkdir(parents=True)
    (r / LEDGER).write_text('{"requests": []}', encoding="utf-8")
    c = sqlite3.connect(r / DB)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE t(a)")
    c.commit()
    c.close()
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    monkeypatch.delenv("ORCH_RUN_CONTEXT", raising=False)      # 운영 쓰기를 흉내 내는 시험이라 시험 표시를 끈다
    return r


def _mode(repo, m):
    p = repo / ".claude" / "config" / "sandbox-policy.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"gate_leak_watch": {"mode": m}}), encoding="utf-8")


def _runner(during=None, calls=None):
    def run(wt):
        if calls is not None:
            calls.append(1)
        if during:
            during()
        p = wt / ".claude" / "state" / "regression-gate.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"tree": _git(wt, "write-tree"), "status": "pass", "at": int(time.time())}), encoding="utf-8")
        return 0
    return run


def _result(repo):
    return json.loads((repo / ".claude" / "state" / f"regression-gate.{_git(repo, 'write-tree')[:12]}.json").read_text(encoding="utf-8"))


def _direct(repo, text='{"requests": [1]}'):
    (repo / LEDGER).write_text(text, encoding="utf-8")


def _ledger_save(repo, monkeypatch):
    rl = _load("rl_leak28", "request-ledger.py")
    monkeypatch.setattr(rl, "LEDGER", repo / LEDGER)
    d = rl._load()
    d["note"] = f"n{time.time()}"
    rl._save(d)


# ① 가드를 우회한 직접 쓰기
def test_direct_write_blocks_result(repo):
    _mode(repo, "block")
    assert gi.run(repo, _runner(lambda: _direct(repo))) == 5


def test_blocked_result_status(repo):
    _mode(repo, "block")
    gi.run(repo, _runner(lambda: _direct(repo)))
    assert _result(repo)["status"] == "blocked"


def test_record_mode_keeps_result_and_records_leak(repo):
    _mode(repo, "record")
    rc = gi.run(repo, _runner(lambda: _direct(repo)))
    r = _result(repo)
    assert (rc, r["status"], r["leak_watch"]["verdict"]) == (0, "pass", "leak")


def test_unreadable_policy_is_reported(repo):
    _mode(repo, "block")
    (repo / ".claude" / "config" / "sandbox-policy.json").write_text("{깨짐", encoding="utf-8")
    gi.run(repo, _runner(lambda: None))
    assert _result(repo)["leak_watch"]["policy_problem"].startswith("정책을 읽지 못함")


def test_unreadable_policy_still_blocks_a_leak(repo):
    """막기로 한 정책 파일이 깨졌다고 누출이 통과로 바뀌지 않는다."""
    (repo / ".claude" / "config" / "sandbox-policy.json").parent.mkdir(parents=True, exist_ok=True)
    (repo / ".claude" / "config" / "sandbox-policy.json").write_text("{깨짐", encoding="utf-8")
    rc = gi.run(repo, _runner(lambda: _direct(repo)))
    assert (rc, _result(repo)["status"]) == (5, "blocked")


def test_missing_watch_module_is_unmeasured(repo, monkeypatch):
    _mode(repo, "block")
    monkeypatch.setattr(gi, "_leak_lib", lambda: None)
    rc = gi.run(repo, _runner(lambda: None))
    assert (rc, _result(repo)["status"], _result(repo)["leak_watch"]["verdict"]) == (5, "blocked", "unmeasured")


def test_run_without_result_still_reports_the_leak(repo, capsys):
    """12-29: 시험이 원장에 쓴 뒤 결과 없이 끝나면 비교도 없이 기록이 지워졌다."""
    _mode(repo, "block")
    rc = gi.run(repo, lambda wt: (_direct(repo), 1)[1])
    out = capsys.readouterr().out
    assert (rc, "결과 없이 끝난 실행의 운영 상태 변화 [leak]" in out) == (1, True), out[-800:]


# ② 다른 세션의 정상 저장
def test_operational_save_is_concurrent(repo, monkeypatch):
    _mode(repo, "block")
    rc = gi.run(repo, _runner(lambda: (_ledger_save(repo, monkeypatch), _ledger_save(repo, monkeypatch))))
    assert (rc, _result(repo)["leak_watch"]["verdict"]) == (0, "clean")


def test_direct_write_hidden_by_later_save_is_leak(repo, monkeypatch):
    _mode(repo, "block")
    gi.run(repo, _runner(lambda: (_direct(repo, '{"requests": [], "z": 1}'), _ledger_save(repo, monkeypatch))))
    assert _result(repo)["leak_watch"]["verdict"] == "leak"


def test_test_context_write_is_leak(repo, gl, monkeypatch):
    _mode(repo, "block")

    def during():
        monkeypatch.setenv("ORCH_RUN_CONTEXT", "test")
        monkeypatch.setenv("ORCH_TEST_ID", "tests/x.py::t")
        old = (repo / LEDGER).read_bytes()
        _direct(repo)
        gl.note_write(repo / LEDGER, old, (repo / LEDGER).read_bytes())
        monkeypatch.delenv("ORCH_RUN_CONTEXT")
    gi.run(repo, _runner(during))
    assert "tests/x.py::t" in _result(repo)["leak_watch"]["leak"][0]


# ③ 지문을 못 읽음
def test_unreadable_is_not_pass(repo):
    _mode(repo, "block")

    def during():
        (repo / LEDGER).unlink()
        (repo / LEDGER).mkdir()                    # 읽기 실패 (파일 없음이 아님)
    gi.run(repo, _runner(during))
    assert _result(repo)["leak_watch"]["verdict"] == "unknown"


# ④ 강제 종료로 표식만 남음 → 결과를 재사용하지 않고 다시 돈다
def test_leftover_marker_reruns(repo):
    calls = []
    m = repo / ".claude" / "state" / "gate-isolated.running.json"
    m.write_text(json.dumps({"tree": _git(repo, "write-tree"), "pid": 999999, "started": 1}), encoding="utf-8")
    gi.run(repo, _runner(calls=calls))
    assert calls == [1]


# ⑤ 반쪽 기록 줄
def test_half_line_keeps_next_record(repo, gl):
    f = repo / gl.PROVENANCE
    f.write_bytes(b'{"at": 1, "path": ".cl')
    gl.note_write(repo / LEDGER, b"a", b"b")
    assert [r["sha"] for r in gl._read(f)] == [gl._sha(b"b")]


# ⑥ 반쯤 쓴 표식
def test_half_marker_reruns(repo):
    calls = []
    (repo / ".claude" / "state" / "gate-isolated.running.json").write_text('{"tree": "ab', encoding="utf-8")
    gi.run(repo, _runner(calls=calls))
    assert calls == [1]


# ⑦ 기록 정리가 도는 게이트 구간의 줄을 지우지 않음
def test_trim_keeps_recent_lines(repo, gl, monkeypatch):
    f = repo / gl.PROVENANCE
    now = time.time()
    f.write_text("".join(json.dumps({"at": now - a, "path": LEDGER, "sha": s}) + "\n" for a, s in ((3 * 86400, "old"), (3600, "gate"))),
                 encoding="utf-8")
    monkeypatch.setattr(gl, "PROVENANCE_MAX_BYTES", 10)
    gl.note_write(repo / LEDGER, b"a", b"b")
    assert [r["sha"] for r in gl._read(f)] == ["gate", gl._sha(b"b")]


# ⑧ WAL 에만 있는 쓰기 / 체크포인트만 / 행 수가 같은 수정
def test_wal_only_write_detected(repo, gl):
    b = gl.fingerprint(repo)
    c = sqlite3.connect(repo / DB)
    try:
        c.execute("PRAGMA wal_autocheckpoint=0")
        c.execute("INSERT INTO t VALUES(1)")
        c.commit()
        assert gl.compare(repo, b, gl.fingerprint(repo), 0)["unattributed"] == [f"{DB}: t(+1)"]
    finally:
        c.close()


def test_checkpoint_only_is_clean(repo, gl):
    c = sqlite3.connect(repo / DB)
    try:
        c.execute("PRAGMA wal_autocheckpoint=0")
        c.execute("INSERT INTO t VALUES(1)")
        c.commit()
        b, raw = gl.fingerprint(repo), (repo / DB).read_bytes()
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        a = gl.fingerprint(repo)
    finally:
        c.close()
    assert (raw != (repo / DB).read_bytes(), gl.compare(repo, b, a, 0)["verdict"]) == (True, "clean")


def test_same_count_update_detected(repo, gl):
    c = sqlite3.connect(repo / DB)
    try:
        c.execute("INSERT INTO t VALUES(1)")
        c.commit()
        b = gl.fingerprint(repo)
        c.execute("UPDATE t SET a=2")
        c.commit()
        assert gl.compare(repo, b, gl.fingerprint(repo), 0)["unattributed"] == [f"{DB}: t(+0)"]
    finally:
        c.close()


# ⑨ 삭제
def test_deleted_target_is_leak(repo):
    _mode(repo, "block")
    gi.run(repo, _runner(lambda: (repo / LEDGER).unlink()))
    assert _result(repo)["leak_watch"]["leak"] == [f"{LEDGER}: 삭제됨"]


# ⑩ 무효가 된 코드의 다른 트리 통과 기록
def test_invalidated_code_not_reused(repo):
    st = repo / ".claude" / "state"
    (st / "regression-gate.aaaaaaaaaaaa.json").write_text(json.dumps({"code_tree": "FP", "status": "pass", "at": 10}), encoding="utf-8")
    (st / "regression-gate.bbbbbbbbbbbb.json").write_text(
        json.dumps({"code_tree": "FP", "status": "blocked", "at": 20, "status_before_leak": "pass", "leak_watch": {"verdict": "leak"}}), encoding="utf-8")
    assert gi._result_by_code_fp(repo, "FP") is None


@pytest.mark.parametrize("blocked", [{"at": 5, "status_before_leak": "pass", "leak_watch": {"verdict": "leak"}},      # 누출 뒤에 다시 통과
                                     {"at": 20, "leak_watch": {"verdict": "clean"}}])                                # 누출과 무관한 차단
def test_later_pass_or_other_block_keeps_result(repo, blocked):
    st = repo / ".claude" / "state"
    (st / "regression-gate.aaaaaaaaaaaa.json").write_text(json.dumps({"code_tree": "FP", "status": "pass", "at": 10}), encoding="utf-8")
    (st / "regression-gate.bbbbbbbbbbbb.json").write_text(json.dumps({"code_tree": "FP", "status": "blocked", **blocked}), encoding="utf-8")
    assert gi._result_by_code_fp(repo, "FP")["at"] == 10


def test_save_after_end_fingerprint_is_not_leak(repo, gl, monkeypatch):
    """지문을 뜬 뒤 비교하기 전에 정상 저장이 한 번 더 있어도 누출이 아니다."""
    b = gl.fingerprint(repo)
    _ledger_save(repo, monkeypatch)
    a = gl.fingerprint(repo)
    _ledger_save(repo, monkeypatch)
    assert gl.compare(repo, b, a, 0)["leak"] == []


def test_file_replaced_by_git_is_not_leak(repo, gl):
    p = repo / ".ai-collab" / "state.json"
    p.parent.mkdir()
    p.write_text('{"a": 1}\n', encoding="utf-8")
    _git(repo, "add", ".ai-collab")
    _git(repo, "commit", "-qm", "s")
    p.write_text('{"a": 2}\n', encoding="utf-8")
    b = gl.fingerprint(repo)
    _git(repo, "checkout", "--", ".ai-collab/state.json")
    assert gl.compare(repo, b, gl.fingerprint(repo), 0)["leak"] == []


def test_no_change_is_clean(repo):
    _mode(repo, "block")
    assert (gi.run(repo, _runner()), _result(repo)["leak_watch"]["verdict"]) == (0, "clean")


def test_off_mode_records_nothing(repo):
    _mode(repo, "off")
    gi.run(repo, _runner(lambda: _direct(repo)))
    assert "leak_watch" not in _result(repo)


def test_unwatched_path_writes_no_record(tmp_path, gl):
    gl.note_write(tmp_path / "ledger.json", None, b"x")
    assert os.listdir(tmp_path) == []


# ── 운영 DB 변경의 귀속 (시험이 연 것 / 다른 세션이 쓴 것) — 실제 파이썬 자식으로 확인 ──
def _child(repo, gl, log, code, env=None):
    import sys
    e = {**os.environ, **gl.child_env(repo, log), **(env or {})}
    e["PYTHONPATH"] = gl.pythonpath_with_site(e)
    return subprocess.run([sys.executable, "-c", code], env=e, capture_output=True, text=True, timeout=60)


def _write_code(repo):
    return f"import sqlite3; c = sqlite3.connect({str(repo / DB)!r}); c.execute('INSERT INTO t VALUES(1)'); c.commit()"


def _verdict(repo, gl, log, b):
    r = gl.compare(repo, b, gl.fingerprint(repo), 0, log)
    return [k for k in ("leak", "concurrent", "unattributed") if any(DB in x for x in r[k])]


def test_db_written_by_test_process_is_leak(repo, gl, tmp_path):
    b, log = gl.fingerprint(repo), tmp_path / "l.tsv"
    _child(repo, gl, log, _write_code(repo), {"ORCH_TEST_ID": "tests/x.py::t"})
    assert (_verdict(repo, gl, log, b), gl.db_opens(log)) == (["leak"], ["tests/x.py::t"])


def test_db_written_by_grandchild_is_leak(repo, gl, tmp_path):
    b, log = gl.fingerprint(repo), tmp_path / "l.tsv"
    _child(repo, gl, log, f"import subprocess, sys; subprocess.run([sys.executable, '-c', {_write_code(repo)!r}], check=True)")
    assert _verdict(repo, gl, log, b) == ["leak"]


def test_db_written_by_other_session_is_concurrent(repo, gl, tmp_path):
    b, log = gl.fingerprint(repo), tmp_path / "l.tsv"
    _child(repo, gl, log, "pass")                                    # 시험은 운영 DB 를 열지 않음
    c = sqlite3.connect(repo / DB)
    c.execute("INSERT INTO t VALUES(1)")
    c.commit()
    c.close()
    assert _verdict(repo, gl, log, b) == ["concurrent"]


@pytest.mark.parametrize("target", ["'file:' + p + '?mode=ro', uri=True", "'file:' + p + '?immutable=1', uri=True", "':memory:'"])
def test_read_only_open_is_not_recorded(repo, gl, tmp_path, target):
    log = tmp_path / "l.tsv"
    _child(repo, gl, log, f"import sqlite3; p = {(repo / DB).as_posix()!r}; sqlite3.connect({target})")
    assert gl.db_opens(log) == []


def test_uri_and_relative_path_open_is_recorded(repo, gl, tmp_path):
    log = tmp_path / "l.tsv"
    _child(repo, gl, log, f"import sqlite3, os; os.chdir({str(repo)!r}); sqlite3.connect({DB!r}); sqlite3.connect('file:' + {DB!r} + '?mode=rw', uri=True)")
    assert log.read_text(encoding="utf-8").count("open\t") == 2


def test_attempt_blocked_by_guard_is_not_recorded(repo, gl, tmp_path):
    """state_db 가드가 막은 시도는 쓰지 못했으므로 누출이 아니다."""
    log = tmp_path / "l.tsv"
    code = (f"import sys, sqlite3; sys.path.insert(0, {str(SCRIPTS / 'lib')!r}); import state_db\n"
            f"try:\n    sqlite3.connect({str(repo / DB)!r})\nexcept PermissionError:\n    print('blocked')")
    r = _child(repo, gl, log, code, {"ORCH_RUN_CONTEXT": "test", "ORCH_PROTECTED_STATE_DB": str(repo / DB)})
    assert (r.stdout.strip(), gl.db_opens(log)) == ("blocked", [])


@pytest.mark.parametrize("raw", [None, b"", b"open\t1\tx\n", b"armed\t1\t-\nope"])
def test_missing_or_broken_log_is_unknown(repo, gl, tmp_path, raw):
    log = tmp_path / "l.tsv"
    if raw is not None:
        log.write_bytes(raw)
    assert gl.db_opens(log) is None


def test_names_do_not_change_gate_fingerprint(repo, gl, tmp_path):
    """실행마다 다른 값이 환경 지문에 들어가면 게시 때 «환경이 다름» 이 된다."""
    m = _load("gei_leak28", "lib/gate_env_inputs.py")
    assert m.gate_env_items({**gl.child_env(repo, tmp_path / "l")}) == m.gate_env_items({})


def test_gate_run_removes_log_and_passes_env(repo, monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setenv("TMP", str(tmp_path))
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))

    def during():
        seen.update(gi._RUN_INFO.get("leak_env") or {})
        Path(seen["GATELEAK_LOG"]).write_text("armed\t1\t-\n", encoding="utf-8")
    gi.run(repo, _runner(during))
    assert (Path(seen["GATELEAK_LOG"]).exists(), list(tmp_path.glob("gateleak-*")), "leak_env" in gi._RUN_INFO) == (False, [], False)


# ── 12-29 설계 검증: 막기로 바꾼 뒤 정상 운영까지 막던 것 · 무효 결과를 피해 가던 길 ──
def _save_as(repo, gl, data):
    p = repo / LEDGER
    old = p.read_bytes()
    p.write_bytes(data)
    gl.note_write(p, old, data)


def test_save_during_the_start_fingerprint_is_concurrent(repo, gl):
    t0 = time.time()
    _save_as(repo, gl, b"v1")                      # DB 지문을 뜨는 동안의 저장
    b = gl.fingerprint(repo)
    _save_as(repo, gl, b"v2")
    assert gl.compare(repo, b, gl.fingerprint(repo), t0)["verdict"] == "clean"


def test_record_written_just_after_the_fingerprint_is_concurrent(repo, gl):
    """저장(이름 바꾸기) → 지문 → 기록 한 줄 순서로 끼어도 이어진다."""
    old = (repo / LEDGER).read_bytes()
    (repo / LEDGER).write_bytes(b"v1")
    b = gl.fingerprint(repo)
    gl.note_write(repo / LEDGER, old, b"v1")
    _save_as(repo, gl, b"v2")
    assert gl.compare(repo, b, gl.fingerprint(repo), b["_at"] - 1)["verdict"] == "clean"


@pytest.mark.parametrize("committed, verdict", [(True, "clean"), (False, "leak")])
def test_break_is_explained_only_by_a_committed_version(repo, gl, committed, verdict):
    """저장 → pull 이 바꿈(기록 없음) → 저장. 같은 꼴이라도 커밋된 적 없는 내용이면 누출이다."""
    p = repo / LEDGER
    b = gl.fingerprint(repo)
    _save_as(repo, gl, b"v1")
    if committed:                                  # 게이트 중에 들어온 커밋
        p.write_bytes(b"pulled")
        _git(repo, "add", "-f", LEDGER)
        _git(repo, "commit", "-qm", "pulled")
    p.write_bytes(b"pulled")
    _save_as(repo, gl, b"v3")
    assert gl.compare(repo, b, gl.fingerprint(repo), 0)["verdict"] == verdict


def test_clearing_the_ledger_is_not_a_leak(repo, gl, monkeypatch):
    rl = _load("rl_clear28", "request-ledger.py")
    monkeypatch.setattr(rl, "LEDGER", repo / LEDGER)
    b = gl.fingerprint(repo)
    rl.cmd_clear(all_sessions=True)
    assert ((repo / LEDGER).exists(), gl.compare(repo, b, gl.fingerprint(repo), 0)["verdict"]) == (False, "clean")


def _other_session_write(repo):
    c = sqlite3.connect(repo / DB)
    c.execute("INSERT INTO t VALUES(1)")
    c.commit()
    c.close()


def test_gate_that_starts_no_test_process_is_clean(repo):
    """문법 오류·건너뜀으로 pytest 를 띄우지 않은 게이트 — 다른 세션의 DB 쓰기를 확인 불가로 막지 않는다."""
    _mode(repo, "block")
    assert (gi.run(repo, _runner(lambda: _other_session_write(repo))), _result(repo)["leak_watch"]["verdict"]) == (0, "clean")


def test_started_tests_without_the_recorder_stay_unknown(repo, monkeypatch):
    _mode(repo, "block")
    iv = _load("iv_leak29", "lib/independent_verifier.py")

    def during():
        iv._leak_pythonpath(dict(gi._RUN_INFO["leak_env"]))      # 시험은 띄웠지만 장치가 «armed» 를 못 남김
        _other_session_write(repo)
    assert (gi.run(repo, _runner(during)), _result(repo)["leak_watch"]["verdict"]) == (5, "unknown")


def test_every_way_of_running_tests_marks_and_arms(repo, gl, monkeypatch, tmp_path):
    """메모리가 모자라 나눠 돌리는 경로에 기록 장치가 없어 시험의 DB 쓰기를 다른 세션 것으로 보던 것 — 실제 pytest 로 확인."""
    iv, log = _load("iv_leak30", "lib/independent_verifier.py"), tmp_path / "l.tsv"
    gl.start_log(log)
    for k, v in gl.child_env(repo, log).items():
        monkeypatch.setenv(k, v)
    t = tmp_path / "test_w.py"
    t.write_text("def test_w():\n    " + _write_code(repo) + "; c.close()\n", encoding="utf-8")
    b = gl.fingerprint(repo)
    iv._pytest_batch(tmp_path, [str(t)], 120)
    assert _verdict(repo, gl, log, b) == ["leak"]


@pytest.mark.parametrize("moved, verdict", [(True, "clean"), (False, "leak")])
def test_going_back_to_an_older_commit_is_not_a_pull(repo, gl, moved, verdict):
    """게이트 뒤에 들어온 커밋의 내용만 pull·merge 로 본다 — 시험이 옛 커밋판으로 되돌려 쓴 것은 누출."""
    p = repo / LEDGER

    def commit(raw):
        p.write_bytes(raw)
        _git(repo, "add", "-f", LEDGER)
        _git(repo, "commit", "-qm", "c")
    if not moved:
        commit(b"other")
    commit(b"head")
    b = gl.fingerprint(repo)
    if moved:
        commit(b"other")
        commit(b"head2")
    p.write_bytes(b"other")
    _save_as(repo, gl, b"next")
    assert gl.compare(repo, b, gl.fingerprint(repo), 0)["verdict"] == verdict


@pytest.mark.parametrize("then_save", [False, True])
def test_reverting_uncommitted_records_is_not_clean(repo, gl, then_save):
    """커밋 안 한 운영 내용을 기록 없이 커밋판으로 되돌리면 HEAD 와 같아 «정상» 으로 봤다."""
    p = repo / LEDGER
    _git(repo, "add", "-f", LEDGER)
    _git(repo, "commit", "-qm", "c")
    head = p.read_bytes()
    _save_as(repo, gl, b"operational")
    b = gl.fingerprint(repo)
    p.write_bytes(head)
    if then_save:
        _save_as(repo, gl, b"next")
    assert gl.compare(repo, b, gl.fingerprint(repo), b["_at"])["verdict"] == ("leak" if then_save else "unknown")


def test_reverting_is_not_excused_by_an_unrelated_commit(repo, gl):
    """게이트 중 무관한 커밋이 하나 들어오면 HEAD 판으로 되돌려 쓴 것까지 «pull» 로 봤다."""
    p = repo / LEDGER
    _git(repo, "add", "-f", LEDGER)
    _git(repo, "commit", "-qm", "c")
    head = p.read_bytes()
    _save_as(repo, gl, b"operational")
    b = gl.fingerprint(repo)
    (repo / "doc.md").write_text("x", encoding="utf-8")
    _git(repo, "add", "doc.md")
    _git(repo, "commit", "-qm", "doc", "--", "doc.md")
    p.write_bytes(head)
    assert gl.compare(repo, b, gl.fingerprint(repo), b["_at"])["verdict"] == "unknown"


def test_policy_loosened_only_in_the_work_folder_still_needs_a_watch(repo):
    _mode(repo, "block")
    _git(repo, "add", "-f", ".claude/config/sandbox-policy.json")
    _mode(repo, "record")
    assert (gi._must_watch(repo, _git(repo, "write-tree")), _hook_says(repo, {"tree": "T", "status": "pass"})) == (True, "unwatched")


def test_result_without_a_watch_is_not_reused_when_it_must_be_watched(repo):
    _mode(repo, "block")
    gi.run(repo, _runner())
    r = _result(repo)
    r.pop("leak_watch")
    head = r["isolated"]["head"]
    assert (gi.reusable(r, r["tree"], head, True), gi.reusable(r, r["tree"], head)) == (False, True)


def test_run_without_any_earlier_result_still_voids(repo):
    """이전 결과가 없어도 무효 표시가 남아야 게시·훅이 알아본다."""
    _mode(repo, "block")
    gi.run(repo, lambda wt: (_direct(repo), 1)[1])
    assert (_result(repo)["status"], _result(repo)["status_before_leak"]) == ("blocked", "none")


_KILLED = """
import importlib.util, os, sys, time
from pathlib import Path
s = importlib.util.spec_from_file_location("gi", sys.argv[1]); gi = importlib.util.module_from_spec(s); s.loader.exec_module(gi)
def runner(wt):
    if sys.argv[3] == "leak":
        Path(sys.argv[4]).write_text('{"requests": [9]}', encoding="utf-8")
    os._exit(9)                                    # 정리 코드가 돌지 못하는 종료
gi.run(Path(sys.argv[2]), runner)
"""


@pytest.mark.parametrize("what, want", [("leak", "blocked"), ("none", "pass")])
def test_killed_run_is_compared_by_the_next_run(repo, what, want):
    """강제 종료된 게이트는 비교할 틈이 없어 그 사이의 누출이 새 기준이 되고, 같은 트리의 이전 통과가 근거로 남았다."""
    import sys
    _mode(repo, "block")
    st = repo / ".claude" / "state"
    assert gi.run(repo, _runner()) == 0
    old = f"regression-gate.{_git(repo, 'write-tree')[:12]}.json"
    env = {**os.environ, "REGRESSION_GATE_NO_REUSE": "1"}
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", _KILLED, str(SCRIPTS / "gate-isolated.py"), str(repo), what, str(repo / LEDGER)],
                       cwd=str(repo), env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    left = len(list(st.glob("gate-leak-start.*.json")))
    (repo / "a.py").write_text("x = 2\\n", encoding="utf-8")      # 다음 게이트는 다른 트리
    _git(repo, "add", "a.py")
    assert gi.run(repo, _runner()) == 0, r.stderr[-500:]
    assert (r.returncode, left, json.loads((st / old).read_text(encoding="utf-8"))["status"], list(st.glob("gate-leak-start.*"))) == (9, 1, want, [])


def test_mark_of_a_running_gate_is_left_alone(repo, gl):
    _mode(repo, "block")
    f = gi._write_leak_mark(repo, "f" * 40, time.time(), gl.fingerprint(repo), repo / "x.tsv")
    gi._check_killed_run(repo, gl, "e" * 40, "block")
    assert f.exists()


def test_broken_mark_voids_the_old_pass_once(repo, gl):
    """깨진 시작 지문 = 누출 여부를 모른다. 이전 통과를 그대로 두지 않고, 다음부터는 다시 걸리지 않는다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    st, tree = repo / ".claude" / "state", _git(repo, "write-tree")
    (st / f"gate-leak-start.{tree[:12]}.1.json").write_text("{", encoding="utf-8")
    gi._check_killed_run(repo, gl, "e" * 40, "block")
    assert (_result(repo)["status"], list(st.glob("gate-leak-start.*.json"))) == ("blocked", [])


def test_killed_run_is_compared_before_the_old_pass_is_reused(repo, gl, monkeypatch):
    """통과한 트리를 다시 돌리다 누출 뒤 강제 종료 → 다음 실행이 이전 통과를 재사용하고 끝내면 누출이 묻힌다."""
    _mode(repo, "block")
    calls = []
    assert gi.run(repo, _runner(calls=calls)) == 0
    f = gi._write_leak_mark(repo, _git(repo, "write-tree"), time.time(), gl.fingerprint(repo), repo / "x.tsv")
    monkeypatch.setattr(gi, "_alive_since", lambda *a: False)
    _direct(repo)
    gi.run(repo, _runner(calls=calls))
    assert (len(calls), f.exists()) == (2, False)


def test_broken_mark_voids_the_canonical_pass_without_a_tree_result(repo, gl):
    """트리별 결과가 없어도 커밋 훅이 보는 정본의 통과는 무효가 된다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    st, tree = repo / ".claude" / "state", _git(repo, "write-tree")
    (st / f"regression-gate.{tree[:12]}.json").unlink()
    (st / f"gate-leak-start.{tree[:12]}.1.json").write_text("{", encoding="utf-8")
    gi._check_killed_run(repo, gl, "e" * 40, "block")
    assert json.loads((st / "regression-gate.json").read_text(encoding="utf-8"))["status"] == "blocked"


def test_mark_that_cannot_be_opened_now_is_left_for_later(repo, gl):
    """잠긴 것(여기서는 폴더로 대신)은 깨진 것이 아니다 — 표식은 그대로 두고, 이전 통과는 재사용하지 않는다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    f = repo / ".claude" / "state" / f"gate-leak-start.{_git(repo, 'write-tree')[:12]}.1.json"
    f.mkdir()
    calls = []
    gi.run(repo, _runner(calls=calls))
    assert (len(calls), f.exists()) == (1, True)      # 비교를 못 했으면 이전 통과를 근거로 끝내지 않고 다시 시험한다


def test_leak_found_while_publishing_reaches_the_canonical_result(repo, gl, monkeypatch):
    """무효 처리는 게시와 같은 잠금을 쓴다 — 잠금을 쥔 채 비교하면 정본에 통과가 남은 채 표식만 지워진다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    st, tree = repo / ".claude" / "state", _git(repo, "write-tree")
    f = gi._write_leak_mark(repo, tree, time.time(), gl.fingerprint(repo), repo / "x.tsv")
    monkeypatch.setattr(gi, "_alive_since", lambda *a: False)
    monkeypatch.setenv("ORCH_GATE_PUBLISH_WAIT_SEC", "1")
    monkeypatch.setattr(gi, "load_snapshot", lambda r, s: ({"tree": tree, "sha": "a" * 40, "base": _git(repo, "rev-parse", "HEAD")}, ""))
    _direct(repo)
    assert gi.publish_snapshot(repo, "a" * 40) == 5
    assert (json.loads((st / "regression-gate.json").read_text(encoding="utf-8"))["status"], f.exists()) == ("blocked", False)


def _publish_with_late_mark(repo, gl, monkeypatch, age):
    """주인을 끝내 확인 못 하는 지문이 남은 채 게시 → (종료 코드, 지문이 남았는지). age = 지문이 통과보다 앞선 초."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    tree = _git(repo, "write-tree")
    f = gi._write_leak_mark(repo, tree, time.time(), gl.fingerprint(repo), repo / "x.tsv")
    os.utime(f, (time.time() - age,) * 2)
    monkeypatch.setattr(gi, "_alive_since", lambda *a: None)
    monkeypatch.setattr(gi, "load_snapshot", lambda r, s: ({"tree": tree, "sha": _git(repo, "rev-parse", "HEAD"), "base": _git(repo, "rev-parse", "HEAD")}, ""))
    return gi.publish_snapshot(repo, "a" * 40), f.exists()


def test_uncompared_mark_blocks_publishing_the_older_pass(repo, gl, monkeypatch):
    assert _publish_with_late_mark(repo, gl, monkeypatch, -60) == (1, True)


def test_pass_made_after_the_mark_can_be_published(repo, gl, monkeypatch):
    """지문 뒤에 다시 시험해 통과했으면 그 통과가 새 근거다 — 지문 하나가 그 트리의 게시를 영영 막지 않는다."""
    assert _publish_with_late_mark(repo, gl, monkeypatch, 60) == (0, True)


def test_new_failure_free_of_leaks_also_counts_as_the_newer_pass(repo, gl):
    """기준선 실패만 있는 결과(preexisting)도 커밋 훅이 받는 상태다 — 이것만 빼면 게시가 영영 막힌다."""
    st, f = repo / ".claude" / "state", gi._write_leak_mark(repo, "c" * 40, time.time(), gl.fingerprint(repo), repo / "x.tsv")
    got = []
    for status, verdict in (("preexisting", "clean"), ("pass", "leak"), ("regression", "clean")):
        (st / f"regression-gate.{'c' * 12}.json").write_text(json.dumps({"status": status, "at": f.stat().st_mtime + 60, "leak_watch": {"verdict": verdict}}), encoding="utf-8")
        got.append(gi._passed_after_marks(repo, "c" * 12))
    assert got == [True, False, False]


def test_finished_leaky_run_keeps_its_mark_until_the_canonical_pass_is_voided(repo, monkeypatch):
    """끝까지 돈 실행의 무효 결과도 정본에 못 실리면 지문을 남긴다 — 지우면 이전 통과가 커밋 훅에서 계속 쓰인다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    st = repo / ".claude" / "state"
    monkeypatch.setenv("REGRESSION_GATE_NO_REUSE", "1")
    monkeypatch.setenv("ORCH_GATE_PUBLISH_WAIT_SEC", "0")
    pl = gi._proc_lib()
    got, fd = pl.lock_state(st / "gate-publish.lock")
    assert got == pl.ACQUIRED
    try:
        rc = gi.run(repo, _runner(lambda: _direct(repo)))
    finally:
        pl.release(fd)
    assert (rc, _canon(repo)["status"], len(list(st.glob("gate-leak-start.*.json")))) == (5, "pass", 1)
    monkeypatch.setattr(gi, "_alive_since", lambda *a: False)      # 그 실행이 끝난 뒤의 다음 실행
    gi._check_left_marks(repo, _git(repo, "write-tree"))
    assert (_canon(repo)["status"], list(st.glob("gate-leak-start.*.json"))) == ("blocked", [])


def test_voided_result_reaches_the_canonical_pass_of_the_same_code_after_restaging(repo):
    """코드를 바꿔 스테이징했어도 정본에 남은 그 코드의 통과는 무효로 바꾼다 — 코드를 되돌리면 다시 쓰이기 때문이다."""
    st = repo / ".claude" / "state"
    k = st / "regression-gate.aaaaaaaaaaaa.json"
    k.write_text(json.dumps({"tree": "aaaaaaaaaaaa", "code_tree": "FP0", "status": "blocked", "status_before_leak": "pass"}), encoding="utf-8")
    got = []
    for code in ("FP0", "FP1"):
        (st / "regression-gate.json").write_text(json.dumps({"tree": "old", "code_tree": code, "status": "pass"}), encoding="utf-8")
        gi.publish(repo, "aaaaaaaaaaaa", k)
        got.append(_canon(repo)["status"])
    assert got == ["blocked", "pass"]


def test_mark_stays_when_the_canonical_result_could_not_be_voided(repo, gl, monkeypatch):
    """다른 게시가 잠금을 쥐어 정본에 무효를 못 실었는데 지문을 지우면, 커밋 훅은 누출된 실행의 통과를 계속 받는다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    st, tree = repo / ".claude" / "state", _git(repo, "write-tree")
    f = gi._write_leak_mark(repo, tree, time.time(), gl.fingerprint(repo), repo / "x.tsv")
    monkeypatch.setattr(gi, "_alive_since", lambda *a: False)
    monkeypatch.setenv("ORCH_GATE_PUBLISH_WAIT_SEC", "0")
    _direct(repo)
    pl = gi._proc_lib()
    got, fd = pl.lock_state(st / "gate-publish.lock")
    assert got == pl.ACQUIRED
    try:
        late = gi._check_left_marks(repo, tree)
    finally:
        pl.release(fd)
    assert (late, f.exists()) == ({tree[:12]}, True)
    gi._check_left_marks(repo, tree)          # 잠금이 풀린 다음 실행
    assert (json.loads((st / "regression-gate.json").read_text(encoding="utf-8"))["status"], f.exists()) == ("blocked", False)


def test_waiting_gate_does_not_share_a_pass_voided_while_waiting(repo, gl, monkeypatch):
    """주인이 끝난 뒤의 비교가 결과를 무효로 바꾼다 — 그 전에 읽어 둔 통과를 공유하면 종료 코드 0 이 나간다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    st, tree, head = repo / ".claude" / "state", _git(repo, "write-tree"), _git(repo, "rev-parse", "HEAD")
    gi._write_leak_mark(repo, tree, time.time(), gl.fingerprint(repo), repo / "x.tsv")
    monkeypatch.setattr(gi, "_alive_since", lambda *a: False)
    running = st / "gate-isolated.running.json"
    running.write_text(json.dumps({"tree": tree, "head": head, "env": gi.env_key(), "pid": 1, "started": 0}), encoding="utf-8")
    _direct(repo)
    got = gi._wait_and_share(repo, gi._proc_lib(), st / "gate-isolated.lock", running, st / f"regression-gate.{tree[:12]}.json", tree, head)
    assert (got, _canon(repo)["status"]) == (1, "blocked")


def test_verdict_already_given_survives_a_restored_ledger(repo, monkeypatch):
    """무효 표시를 정본에 못 실은 뒤 바뀐 자료가 원래대로 돌아가면 다시 비교한 결과는 깨끗하다 — 그래도 이미 난 판정을 싣는다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    st, was = repo / ".claude" / "state", (repo / LEDGER).read_bytes()
    monkeypatch.setenv("REGRESSION_GATE_NO_REUSE", "1")
    monkeypatch.setenv("ORCH_GATE_PUBLISH_WAIT_SEC", "0")
    pl = gi._proc_lib()
    got, fd = pl.lock_state(st / "gate-publish.lock")
    assert got == pl.ACQUIRED
    try:
        gi.run(repo, _runner(lambda: _direct(repo)))
    finally:
        pl.release(fd)
    (repo / LEDGER).write_bytes(was)
    monkeypatch.setattr(gi, "_alive_since", lambda *a: False)
    gi._check_left_marks(repo, _git(repo, "write-tree"))
    assert (_canon(repo)["status"], list(st.glob("gate-leak-start.*.json"))) == ("blocked", [])


def test_skip_result_after_the_mark_counts_like_the_commit_hook(repo, gl):
    st, f = repo / ".claude" / "state", gi._write_leak_mark(repo, "c" * 40, time.time(), gl.fingerprint(repo), repo / "x.tsv")
    (st / f"regression-gate.{'c' * 12}.json").write_text(json.dumps({"status": "skip", "at": f.stat().st_mtime + 60}), encoding="utf-8")
    assert gi._passed_after_marks(repo, "c" * 12) is True


def test_broken_mark_that_could_not_be_voided_is_reported_late(repo, monkeypatch):
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    st, tree = repo / ".claude" / "state", _git(repo, "write-tree")
    f = st / f"gate-leak-start.{tree[:12]}.1.json"
    f.write_text("{", encoding="utf-8")
    monkeypatch.setattr(gi, "_void_old_pass", lambda *a: False)
    assert (gi._check_killed_run(repo, gi._leak_lib(), "e" * 40, "block"), f.exists()) == ({tree[:12]}, True)


@pytest.mark.parametrize("age, want", [(-60, "uncompared"), (60, "pass")])
def test_commit_hook_refuses_a_pass_older_than_an_uncompared_run(repo, gl, age, want):
    """통과 뒤 같은 트리를 다시 돌리다 강제 종료하고 게이트 없이 커밋하면, 비교 전의 통과가 그대로 쓰였다."""
    f = gi._write_leak_mark(repo, "T", time.time(), gl.fingerprint(repo), repo / "x.tsv")
    os.utime(f, (time.time() - age,) * 2)
    assert _hook_says(repo, {"tree": "T", "status": "pass", "at": int(time.time()), "leak_watch": {"verdict": "clean"}}, "1") == want


def test_push_refuses_a_pass_older_than_an_uncompared_run(repo, gl):
    _mode(repo, "block")
    (repo / "a.py").write_text("x = 3\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    assert gi.run(repo, _runner()) == 0
    base = _git(repo, "rev-parse", "HEAD")
    _git(repo, "commit", "-qm", "code")
    line = f"refs/heads/main {_git(repo, 'rev-parse', 'HEAD')} refs/heads/main {base}"
    before = gi.push_check(repo, [line])[0]
    f = gi._write_leak_mark(repo, _git(repo, "rev-parse", "HEAD^{tree}"), time.time(), gl.fingerprint(repo), repo / "x.tsv")
    os.utime(f, (time.time() + 60,) * 2)
    assert (before, gi.push_check(repo, [line])[0]) == (True, False)


@pytest.mark.parametrize("canon, runs", [({"code_tree": "FP", "at": 1}, 1), ({"code_tree": "FP", "at": 9_999_999_999}, 2), ({"code_tree": "다른 코드", "at": 9_999_999_999}, 1)])
def test_older_pass_of_a_sibling_tree_does_not_cover_a_later_void(repo, canon, runs):
    """문서만 다른 트리의 이전 통과를 다시 쓰면 같은 코드의 무효 표시가 통과로 덮였다 — 무효 뒤에는 다시 시험한다."""
    _mode(repo, "block")
    calls, st = [], repo / ".claude" / "state"
    assert gi.run(repo, _runner(calls=calls)) == 0
    keep = st / f"regression-gate.{_git(repo, 'write-tree')[:12]}.json"
    keep.write_text(json.dumps({**json.loads(keep.read_text(encoding="utf-8")), "code_tree": "FP"}), encoding="utf-8")
    (st / "regression-gate.json").write_text(json.dumps({"tree": "x", "status": "blocked", "status_before_leak": "pass", **canon}), encoding="utf-8")
    gi.run(repo, _runner(calls=calls))
    assert len(calls) == runs


def _code_result(repo, tree, code, at, status="pass", **kw):
    (repo / ".claude" / "state" / f"regression-gate.{tree[:12]}.json").write_text(json.dumps({"tree": tree, "code_tree": code, "status": status, "at": at, "leak_watch": {"verdict": "clean"}, **kw}), encoding="utf-8")
    return {"tree": tree, "code_tree": code, "status": status, "at": at}


def test_pass_is_not_trusted_after_the_same_code_leaked_in_a_sibling_tree(repo):
    """문서만 다른 형제 트리가 누출로 무효가 된 뒤 정본이 다른 코드로 넘어가도, 그 코드의 이전 통과는 근거가 아니다."""
    old, new, other = _code_result(repo, "a" * 40, "C" * 40, 100), _code_result(repo, "d" * 40, "C" * 40, 300), _code_result(repo, "b" * 40, "E" * 40, 100)
    gi._note_void(repo, "C" * 40, 200.0)
    (repo / ".claude" / "state" / "regression-gate.json").write_text(json.dumps(other), encoding="utf-8")
    assert [bool(gi._distrust(repo, r)) for r in (old, new, other)] == [True, False, False]


def test_killed_run_of_a_sibling_tree_holds_the_older_pass_of_the_same_code(repo, gl, monkeypatch):
    monkeypatch.setattr(gi, "_commit_code_fp", lambda r, t: "C" * 40)
    old, new = _code_result(repo, "a" * 40, "C" * 40, int(time.time()) - 600), _code_result(repo, "d" * 40, "C" * 40, int(time.time()) + 600)
    other = {**old, "code_tree": "E" * 40}
    gi._write_leak_mark(repo, "f" * 40, time.time(), gl.fingerprint(repo), repo / "x.tsv")
    clean = {"leak_watch": {"verdict": "clean"}}
    said = [_hook_says(repo, {**r, **clean, "tree": "T", "code_tree": r["code_tree"]}, "1") for r in (old,)]
    assert ([bool(gi._distrust(repo, r)) for r in (old, new, other)], said) == ([True, False, False], ["uncompared"])


def test_commit_hook_reads_the_void_time_of_the_code(repo):
    gi._note_void(repo, "C" * 40, 200.0)
    base = {"tree": "T", "code_tree": "C" * 40, "status": "pass", "leak_watch": {"verdict": "clean"}}
    assert [_hook_says(repo, {**base, "at": at}, "1") for at in (100, 300)] == ["leak", "pass"]


def test_finished_leak_is_remembered_by_code(repo, monkeypatch):
    _mode(repo, "block")
    monkeypatch.setattr(gi, "_commit_code_fp", lambda r, t: "C" * 40)
    gi.run(repo, _runner(lambda: _direct(repo)))
    old = {"tree": "a" * 40, "code_tree": "C" * 40, "status": "pass", "at": int(time.time()) - 600}
    assert gi._distrust(repo, old) != ""


def test_new_pass_is_not_voided_by_an_older_mark(repo, gl, monkeypatch):
    """주인을 확인 못 하던 지문이 남은 사이 새로 통과했으면, 나중에 그 지문을 비교해도 새 통과는 그대로다."""
    _mode(repo, "block")
    tree = _git(repo, "write-tree")
    f = gi._write_leak_mark(repo, tree, time.time() - 600, gl.fingerprint(repo), repo / "x.tsv")
    os.utime(f, (time.time() - 600,) * 2)
    monkeypatch.setattr(gi, "_alive_since", lambda *a: None)
    assert gi.run(repo, _runner()) == 0
    _direct(repo)
    monkeypatch.setattr(gi, "_alive_since", lambda *a: False)
    gi._check_left_marks(repo, tree)
    assert (_result(repo)["status"], f.exists()) == ("pass", False)


def test_mark_is_kept_when_the_owner_cannot_be_checked(repo, gl, monkeypatch, capsys):
    _mode(repo, "block")
    f = gi._write_leak_mark(repo, "f" * 40, time.time(), gl.fingerprint(repo), repo / "x.tsv")
    monkeypatch.setattr(gi, "_alive_since", lambda *a: None)
    gi._check_killed_run(repo, gl, "e" * 40, "block")
    assert (f.exists(), "확인 못 함" in capsys.readouterr().out) == (True, True)


def test_finished_run_is_known_without_psutil(monkeypatch):
    import sys
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait(60)
    monkeypatch.setitem(sys.modules, "psutil", None)
    assert (gi._alive_since(p.pid, time.time()), gi._alive_since(os.getpid(), time.time())) == (False, None)


@pytest.mark.parametrize("fails", ["publish", "compare"])
def test_mark_stays_when_the_verdict_was_not_recorded(repo, monkeypatch, fails):
    """비교나 기록이 실패했는데 시작 지문까지 지우면 다음 실행도 누출을 알 수 없다."""
    _mode(repo, "block")

    def boom(*a, **k):
        raise OSError("disk")
    if fails == "publish":
        monkeypatch.setattr(gi, "publish", boom)
    else:
        real = gi._leak_lib

        def lib():
            m = real()
            m.compare = boom
            return m
        monkeypatch.setattr(gi, "_leak_lib", lib)
    with pytest.raises(OSError):
        gi.run(repo, _runner(lambda: _direct(repo)))
    assert len(list((repo / ".claude" / "state").glob("gate-leak-start.*.json"))) == 1


def test_recorder_arms_in_a_log_the_gate_created(repo, gl, tmp_path):
    b, log = gl.fingerprint(repo), tmp_path / "l.tsv"
    gl.start_log(log)
    _child(repo, gl, log, _write_code(repo))
    assert _verdict(repo, gl, log, b) == ["leak"]


def test_text_that_is_not_utf8_is_still_compared(repo, gl):
    c = sqlite3.connect(repo / DB)
    c.execute("INSERT INTO t VALUES(CAST(x'ff' AS TEXT))")
    c.commit()
    b = gl.fingerprint(repo)
    c.execute("UPDATE t SET a = CAST(x'fe' AS TEXT)")
    c.commit()
    c.close()
    assert (b[DB]["state"], gl.compare(repo, b, gl.fingerprint(repo), 0)["unattributed"]) == ("ok", [f"{DB}: t(+0)"])


def _canon(repo):
    return json.loads((repo / ".claude" / "state" / "regression-gate.json").read_text(encoding="utf-8"))


def _with_verifier(repo):
    p = repo / ".claude" / "scripts" / "lib"
    p.mkdir(parents=True, exist_ok=True)
    (p / "independent_verifier.py").write_text("def code_fingerprint(c): return 'FP'\n", encoding="utf-8")


def test_voided_result_replaces_the_old_pass_after_docs_were_staged(repo):
    """게이트 중 문서만 더 스테이징하면 무효 결과가 복사되지 않아 이전 «통과» 정본이 커밋 훅을 지났다."""
    _with_verifier(repo)
    st = repo / ".claude" / "state"
    (st / "regression-gate.json").write_text(json.dumps({"tree": "old", "code_tree": "FP", "status": "pass"}), encoding="utf-8")
    k = st / "regression-gate.aaaaaaaaaaaa.json"
    k.write_text(json.dumps({"tree": "aaaaaaaaaaaa", "code_tree": "FP", "status": "blocked", "status_before_leak": "pass"}), encoding="utf-8")
    assert (gi.publish(repo, "aaaaaaaaaaaa", k), _canon(repo)["status"]) == (True, "blocked")


def test_run_without_result_voids_the_old_pass_of_the_same_tree(repo):
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    os.environ["REGRESSION_GATE_NO_REUSE"] = "1"
    try:
        gi.run(repo, lambda wt: (_direct(repo), 1)[1])
    finally:
        del os.environ["REGRESSION_GATE_NO_REUSE"]
    assert (_result(repo)["status"], _canon(repo)["status"]) == ("blocked", "blocked")


def test_policy_of_the_tested_tree_wins_over_an_uncommitted_edit(repo):
    _mode(repo, "block")
    _git(repo, "add", "-f", ".claude/config/sandbox-policy.json")
    _mode(repo, "off")
    assert gi.run(repo, _runner(lambda: _direct(repo))) == 5


def test_pass_with_an_unclean_watch_is_not_reused(repo):
    _mode(repo, "record")
    gi.run(repo, _runner(lambda: _direct(repo)))
    r = _result(repo)
    clean = {**r, "leak_watch": {"verdict": "clean"}}
    head = r["isolated"]["head"]
    assert (gi.reusable(r, r["tree"], head), gi.reusable(clean, r["tree"], head)) == (False, True)


def test_voided_result_says_what_to_do_and_is_not_no_tests(repo):
    _mode(repo, "block")
    gi.run(repo, _runner(lambda: _direct(repo)))
    r = _result(repo)
    assert (LEDGER in r["reason"], "gate-isolated.py" in r["reason"], r["no_tests"]) == (True, True, False)


@pytest.mark.parametrize("target, want", [(False, "block"), (True, "record")])
def test_propagated_target_uses_its_own_mode(repo, gl, monkeypatch, target, want):
    p = repo / ".claude" / "config" / "sandbox-policy.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"gate_leak_watch": {"mode": "block", "target_mode": "record"}}), encoding="utf-8")
    if target:
        (repo / "plugins" / "exec_orch").mkdir(parents=True)
        (repo / ".claude-plugin").mkdir()
        (repo / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
    assert gl.mode(repo) == want


def _hook_says(repo, res, kit="1"):
    """커밋 훅 안의 판정 글을 그대로 떼어 돌린다."""
    import re
    import sys
    src = (SCRIPTS.parent / "hooks" / "pre-commit-full-check.sh").read_text(encoding="utf-8")
    code = re.search(r'GATE=\$\("\$PYBIN" -X utf8 -c "(.*?)" "\$TREE"', src, re.S)[1]
    (repo / ".claude" / "state" / "regression-gate.json").write_text(json.dumps(res), encoding="utf-8")
    return subprocess.run([sys.executable, "-X", "utf8", "-c", code, "T", r"(^|/)pytest\.ini$", kit], cwd=str(repo), capture_output=True, text=True, encoding="utf-8", timeout=60).stdout.strip()


@pytest.mark.parametrize("mode, res, kit, want", [
    ("block", {"status": "pass"}, "1", "unwatched"),                                   # 검증기를 직접 돌린 결과
    ("block", {"status": "pass", "leak_watch": {"verdict": "clean"}}, "1", "pass"),
    ("block", {"status": "blocked", "status_before_leak": "pass", "no_tests": True}, "0", "leak"),
    ("block", {"status": "pass"}, "0", "pass"),
    ("Block", {"status": "pass"}, "1", "unwatched"),                                   # 오타는 게이트와 같이 막기로 읽는다
    ("record", {"status": "pass"}, "1", "pass"),
    ("block", {"status": "regression"}, "1", "regression")])
def test_commit_hook_accepts_only_watched_results(repo, mode, res, kit, want):
    _mode(repo, mode)
    assert _hook_says(repo, {"tree": "T", **res}, kit) == want


def test_unreadable_void_record_counts_from_its_write_time(repo):
    """무효 기록이 있는데 읽지 못하면 그 전 통과를 믿지 않는다. 그 뒤에 새로 통과한 것은 인정한다 (영원히 막히지 않게)."""
    f = gi._void_file(repo, "C" * 40)
    f.write_text("{", encoding="utf-8")
    os.utime(f, (200, 200))
    gi._note_void(repo, "C" * 40, 50.0)                      # 더 이른 시각으로 덮어도 못 읽던 기록의 시각은 남는다
    assert json.loads(f.read_text(encoding="utf-8"))["at"] == 200
    f.write_text("{", encoding="utf-8")
    os.utime(f, (200, 200))
    old, new = ({"tree": "T", "code_tree": "C" * 40, "status": "pass", "at": at, "leak_watch": {"verdict": "clean"}} for at in (100, 300))
    assert [bool(gi._distrust(repo, r)) for r in (old, new)] == [True, False]
    assert [_hook_says(repo, r, "1") for r in (old, new)] == ["leak", "pass"]


def test_gate_does_not_start_without_its_start_mark(repo, monkeypatch):
    """지문 없이 돌다 강제 종료되면 누출이 있었는지 모른 채 이전 통과가 쓰인다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    monkeypatch.setenv("REGRESSION_GATE_NO_REUSE", "1")
    calls = []
    monkeypatch.setattr(gi, "_write_leak_mark", lambda *a: None)
    lk = gi._leak_lib()
    monkeypatch.setattr(lk, "compare", lambda *a, **k: {"verdict": "unknown", "leak": [], "unknown": ["x"], "unattributed": []})
    monkeypatch.setattr(gi, "_leak_lib", lambda: lk)
    assert (gi.run(repo, _runner(calls=calls)), calls) == (1, [])
    assert _canon(repo)["status"] == "pass"      # 돌리지 않은 시험을 이유로 이전 통과를 무효로 만들지 않는다


def test_leak_verdict_survives_a_failed_result_write(repo, monkeypatch):
    """누출로 판정한 뒤 결과를 못 쓰고 그 사이 자료가 원복돼도 이전 통과는 무효다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    monkeypatch.setenv("REGRESSION_GATE_NO_REUSE", "1")
    ledger = repo / ".claude" / "state" / "request-ledger.json"
    before, real, hit = ledger.read_bytes(), gi._leak_void, []

    def fail_once(*a, **k):
        if not hit:
            hit.append(1)
            ledger.write_bytes(before)
            raise OSError("쓰기 실패")
        return real(*a, **k)
    monkeypatch.setattr(gi, "_leak_void", fail_once)
    with pytest.raises(OSError):
        gi.run(repo, _runner(lambda: _direct(repo)))
    assert _canon(repo)["status"] == "blocked"


def test_void_record_is_written_before_the_result(repo, monkeypatch):
    """결과를 바꾸고 무효 기록 전에 강제 종료되면 형제 트리의 통과가 다시 쓰인다."""
    _mode(repo, "block")
    assert gi.run(repo, _runner()) == 0
    tree = _git(repo, "write-tree")
    keep = repo / ".claude" / "state" / f"regression-gate.{tree[:12]}.json"
    seen = []
    monkeypatch.setattr(gi, "_note_void", lambda *a: seen.append(json.loads(keep.read_text(encoding="utf-8"))["status"]))
    gi._void_old_pass(repo, tree, keep, {"verdict": "leak", "leak": ["x"], "concurrent": [], "unattributed": [], "unknown": [], "mode": "block"}, time.time())
    assert seen == ["pass"]


def test_performance_stage_child_is_recorded(tmp_path, monkeypatch, gl):
    """성능 단계가 띄운 파이썬이 운영 DB 를 쓰기로 열면 «다른 세션의 쓰기» 가 아니라 시험이 연 것으로 남는다."""
    import sys
    iv = _load("iv_perf30", "lib/independent_verifier.py")
    db = tmp_path / DB
    db.parent.mkdir(parents=True)
    sqlite3.connect(db).close()
    log = tmp_path / "opens.tsv"
    gl.start_log(log)
    for k, v in gl.child_env(tmp_path, log).items():
        monkeypatch.setenv(k, v)
    cmd = [sys.executable, "-c", f"import sqlite3; c = sqlite3.connect({str(db)!r}); c.execute('create table if not exists t(a)'); c.close()"]
    assert iv._perf_measure(tmp_path, {"name": "x", "cmd": cmd, "warmup": 1, "runs": 3}) is not None
    assert len(gl.db_opens(log)) == 1, log.read_text(encoding="utf-8")
