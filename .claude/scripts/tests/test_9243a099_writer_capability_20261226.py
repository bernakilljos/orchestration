"""R375 9243a099 잔여 (12-26): writer 경계 계약 — 명시 실행 컨텍스트·run/worker/test id 전달.

1. request-ledger 운영 쓰기 차단이 명시 컨텍스트(ORCH_RUN_CONTEXT=test)만 있는 자식도 시험으로 본다
   (종전: PYTEST_CURRENT_TEST·ORCH_TEST_MODE 만 봐서 두 변수를 지운 자식은 운영 원장에 썼다 · state_db 판정과 반대)
2. conftest 가 첫 시험 전에 state_db 감사 훅을 설치한다 (종전: env 만 설정 · 훅은 누가 state_db 를 import 했을 때만)
3. 차단 기록에 run_id·worker_id·test_id 가 실린다 (종전: 경로만)
4. 게이트가 자식 pytest 에 넘기는 ORCH_RUN_ID = 게이트 실행 기록의 run_id (새 ID 아님 · 같은 값)
"""
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_ledger_guard_honors_run_context_without_pytest_current_test(tmp_path, monkeypatch):
    rl = _load("_rl_9243", ROOT / ".claude" / "scripts" / "request-ledger.py")
    fake_tmp = tmp_path / "faketemp"
    fake_tmp.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(fake_tmp))   # tmp_path/op 를 «TEMP 밖» 으로
    monkeypatch.setenv("ORCH_RUN_CONTEXT", "test")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("ORCH_TEST_MODE", raising=False)
    monkeypatch.delenv("LEDGER_ALLOW_OPERATIONAL_WRITE", raising=False)
    with pytest.raises(rl.LedgerError):
        rl._guard_operational(tmp_path / "op" / "request-ledger.json")


def test_conftest_installs_audit_hook_before_any_import():
    code = ("import importlib.util,sys;"
            f"s=importlib.util.spec_from_file_location('cf', r'{ROOT / '.claude' / 'scripts' / 'tests' / 'conftest.py'}');"
            "m=importlib.util.module_from_spec(s);s.loader.exec_module(m);"
            "print(bool(getattr(sys,'_orch_state_db_guard',False)))")
    env = {k: v for k, v in os.environ.items() if k not in ("ORCH_RUN_CONTEXT", "ORCH_PROTECTED_STATE_DB")}
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert r.stdout.strip().splitlines()[-1:] == ["True"], r.stderr[-800:]


def test_denial_carries_run_worker_test_ids(tmp_path):
    db = tmp_path / "op.db"
    sqlite3.connect(str(db)).close()
    code = ("import sys,sqlite3;sys.path.insert(0, r'%s');import state_db\n"
            "try:\n  sqlite3.connect(r'%s')\nexcept PermissionError as e:\n  print(e)\n" % (LIB, db))
    env = {**os.environ, "ORCH_RUN_CONTEXT": "test", "ORCH_PROTECTED_STATE_DB": str(db),
           "ORCH_RUN_ID": "r9243", "PYTEST_XDIST_WORKER": "gw7",
           "PYTEST_CURRENT_TEST": "t.py::test_denial_carries_run_worker_test_ids (call)"}
    for k in ("ORCH_WORKER_ID", "ORCH_TEST_ID"):   # 게이트 일꾼·conftest 가 물려준 값이 PYTEST_XDIST_WORKER·PYTEST_CURRENT_TEST 보다 먼저 쓰인다
        env.pop(k, None)                          #   (12-26 B14 3차 게이트 full_only 실패 · 19차 #5 ORCH_TEST_ID 같은 종류)
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, env=env, timeout=120)
    words = set(re.findall(r"\w+", r.stdout))
    assert {"r9243", "gw7", "test_denial_carries_run_worker_test_ids"} <= words, r.stdout + r.stderr[-800:]


def test_gate_child_env_run_id_matches_gate_record(tmp_path, monkeypatch):
    iv = _load("_iv_9243", LIB / "independent_verifier.py")
    seen = []

    class R:
        returncode = 0
        stdout = "1 passed"
        stderr = ""

    def fake(cmd, **kw):
        seen.append(dict(kw.get("env") or {}))
        return R()

    monkeypatch.setattr(iv, "_gate_resv_file", lambda: tmp_path / "gate-reservations.json")
    monkeypatch.setattr(iv, "_run_with_peak", fake)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 0)
    iv._pytest_run(tmp_path, ["test_x.py"], 60)
    assert seen and seen[-1].get("ORCH_RUN_ID") == iv._GATE_RUN_EVENTS[-1]["run_id"]


def test_child_without_pytest_vars_still_carries_test_and_worker_ids(tmp_path):
    """12-26 설계 검증 7차 B2: 자식이 PYTEST_* 를 지우면 출처가 «worker=- test=-» 로 비었다 → conftest 가 ORCH_TEST_ID·ORCH_WORKER_ID 로 넘긴다."""
    db = tmp_path / "op.db"
    sqlite3.connect(str(db)).close()
    code = ("import sys,sqlite3;sys.path.insert(0, r'%s');import state_db\n"
            "try:\n  sqlite3.connect(r'%s')\nexcept PermissionError as e:\n  print(e)\n" % (LIB, db))
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update({"ORCH_RUN_CONTEXT": "test", "ORCH_PROTECTED_STATE_DB": str(db), "ORCH_WORKER_ID": "gw3"})
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, env=env, timeout=120)
    assert "test_child_without_pytest_vars_still_carries_test_and_worker_ids" in r.stdout and "worker=gw3" in r.stdout, r.stdout + r.stderr[-800:]


_CHILD = """
import os, sqlite3, sys, time
sys.path.insert(0, os.environ["T_LIB"])
import state_db
while True:
    try:
        c = sqlite3.connect(os.environ["ORCH_PROTECTED_STATE_DB"]); c.execute("insert into t values (2)"); c.commit(); r = "wrote"
    except PermissionError:
        r = "denied"
    with open(os.environ["T_BEAT"], "a") as f:
        f.write(r + chr(10))
    time.sleep(0.05)
"""
_HANG = """
import os, sqlite3, subprocess, sys, time
sys.path.insert(0, os.environ["T_LIB"])

def test_hangs_while_child_keeps_trying():
    import state_db
    subprocess.Popen([sys.executable, "-X", "utf8", os.environ["T_CHILD"]])
    try:
        sqlite3.connect(os.environ["ORCH_PROTECTED_STATE_DB"]).execute("insert into t values (1)")
        r = "wrote"
    except PermissionError:
        r = "denied"
    open(os.environ["T_SELF"], "w").write(r)
    time.sleep(600)
"""


def test_timeout_mode_blocks_operational_write_and_stops_children(tmp_path):
    """timeout 모드: 게이트의 실제 실행 함수가 시간 초과로 끊는 동안 시험과 그 자식이 운영 DB 에 쓰지 못하고, 끊긴 뒤 자식이 남지 않는다."""
    import time
    iv = _load("_iv_9243_to", LIB / "independent_verifier.py")
    db, beat, me, child = (tmp_path / n for n in ("op.db", "beat.txt", "self.txt", "child.py"))
    con = sqlite3.connect(str(db))
    con.execute("create table t (x)")
    con.commit()
    con.close()
    before = db.read_bytes()
    child.write_text(_CHILD, encoding="utf-8")
    (tmp_path / "test_hang.py").write_text(_HANG, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    env.update({"ORCH_RUN_CONTEXT": "test", "ORCH_PROTECTED_STATE_DB": str(db), "T_LIB": str(LIB), "T_BEAT": str(beat),
                "T_SELF": str(me), "T_CHILD": str(child)})
    cmd = [sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir", str(tmp_path), str(tmp_path / "test_hang.py")]
    with pytest.raises(subprocess.TimeoutExpired):
        iv._run_with_peak(cmd, str(tmp_path), 20, env)
    n1 = beat.stat().st_size
    time.sleep(1.5)
    tried = set(beat.read_text().split())
    assert (me.read_text(), tried, beat.stat().st_size == n1, db.read_bytes() == before) == ("denied", {"denied"}, True, True)


def _collab(tmp_path, monkeypatch, name="_ac_9243"):
    ac = _load(name, ROOT / ".claude" / "scripts" / "ai-collab-report.py")
    fake_tmp = tmp_path / "faketemp"
    fake_tmp.mkdir(exist_ok=True)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(fake_tmp))   # tmp_path/op 를 «TEMP 밖 = 운영» 으로
    monkeypatch.setenv("ORCH_RUN_CONTEXT", "test")
    for k in ("PYTEST_CURRENT_TEST", "ORCH_TEST_MODE", "LEDGER_ALLOW_OPERATIONAL_WRITE"):
        monkeypatch.delenv(k, raising=False)
    return ac, fake_tmp


def test_collab_ledger_refuses_operational_write_in_test_context(tmp_path, monkeypatch):
    """협업 원장(.ai-collab/state.json)도 요청 원장·운영 DB 와 같은 기준으로 시험의 운영 쓰기를 거부하고 원본을 그대로 둔다."""
    ac, _ = _collab(tmp_path, monkeypatch)
    op = tmp_path / "op" / "state.json"
    op.parent.mkdir()
    op.write_text('{"keep": 1}', encoding="utf-8")
    monkeypatch.setattr(ac, "STATE", op)
    monkeypatch.setenv("ORCH_RUN_ID", "r9243c")
    with pytest.raises(PermissionError) as e:
        ac._save_state({"x": 1})
    assert ("run=r9243c" in str(e.value), op.read_text(encoding="utf-8"), [p.name for p in op.parent.iterdir()]) == (True, '{"keep": 1}', ["state.json"])


def test_collab_side_records_refuse_operational_write(tmp_path, monkeypatch):
    ac, _ = _collab(tmp_path, monkeypatch)
    op = tmp_path / "op"
    monkeypatch.setattr(ac, "GIT_CACHE", op / "cache.json")
    monkeypatch.setattr(ac, "_queue_log_path", lambda: op / "ai-collab.log")
    ac._gc()["dirty"] = True
    ac._gc_save()
    logged = ac._log_queue_line("x")
    with pytest.raises(PermissionError):
        ac._atomic_json(op / "wait.json", {})
    assert (logged, op.exists()) == (False, False)


def test_collab_ledger_still_writes_in_temp_and_in_operation(tmp_path, monkeypatch):
    ac, fake_tmp = _collab(tmp_path, monkeypatch)
    monkeypatch.setattr(ac, "STATE", fake_tmp / "p" / "state.json")
    ac._save_state({"in": "temp"})
    monkeypatch.delenv("ORCH_RUN_CONTEXT")                               # 정상 운영
    monkeypatch.setattr(ac, "STATE", tmp_path / "op2" / "state.json")
    ac._save_state({"in": "op"})
    assert (json.loads((fake_tmp / "p/state.json").read_text("utf-8")), json.loads((tmp_path / "op2/state.json").read_text("utf-8"))) == ({"in": "temp"}, {"in": "op"})


def test_temp_copy_of_collab_script_cannot_write_operational_ledger(tmp_path, monkeypatch):
    """시험 표시 변수를 모두 지워도 TEMP 아래 사본 스크립트는 TEMP 밖 원장에 쓰지 못한다."""
    ac, fake_tmp = _collab(tmp_path, monkeypatch)
    monkeypatch.delenv("ORCH_RUN_CONTEXT")
    monkeypatch.setattr(ac, "__file__", str(fake_tmp / "copy" / "ai-collab-report.py"))
    monkeypatch.setattr(ac, "STATE", tmp_path / "op3" / "state.json")
    with pytest.raises(PermissionError):
        ac._save_state({})
