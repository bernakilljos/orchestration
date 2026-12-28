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
