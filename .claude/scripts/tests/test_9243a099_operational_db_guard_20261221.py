"""R375 9243a099·d9c3c29a (12-21) — 시험 실행 컨텍스트의 운영 orca.db 쓰기 연결 차단 (fail closed).

계약:
- conftest 가 ORCH_RUN_CONTEXT=test 를 시험 모듈 import 전에 설정 · 자식 프로세스는 env 로 상속
- state_db 를 import 한 프로세스에서 운영 DB(정규화 경로 동일)로의 쓰기 연결 = PermissionError
- 허용: 컨텍스트 없음(운영) · URI mode=ro/immutable=1 · :memory: · 다른(임시) 경로 · ORCHESTRATION_ROOT=임시
- 운영 DB 파일은 이 시험에서 한 번도 쓰기 연결되지 않는다 (차단이 sqlite 열기 전에 일어남 · mtime·크기 불변)
"""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))
import state_db  # noqa: E402

OP = state_db._operational_db_file()


def _snap():
    return (OP.stat().st_size, OP.stat().st_mtime_ns) if OP.exists() else None


def test_conftest_sets_explicit_context():
    assert os.environ.get("ORCH_RUN_CONTEXT") == "test"


@pytest.mark.parametrize("form", [
    lambda p: str(p),
    lambda p: str(p).replace("\\", "/"),
    lambda p: str(p).upper() if os.name == "nt" else str(p),
    lambda p: str(p.parent / "." / p.name),
    lambda p: str(p.parent.parent / "state" / p.name),
    lambda p: Path(p),
    lambda p: os.fsencode(str(p)),
])
def test_operational_write_blocked_all_path_forms(form):
    before = _snap()
    with pytest.raises(PermissionError, match="운영 DB 쓰기 연결 차단"):
        sqlite3.connect(form(OP))
    assert _snap() == before


@pytest.mark.parametrize("uri", ["file:{p}", "file:{p}?mode=rw", "file:{p}?mode=rwc", "file:///{p}?cache=shared"])
def test_operational_uri_write_modes_blocked(uri):
    with pytest.raises(PermissionError):
        sqlite3.connect(uri.format(p=str(OP).replace("\\", "/")), uri=True)


def test_readonly_memory_and_temp_allowed(tmp_path):
    if OP.exists():
        c = sqlite3.connect(f"file:{OP.as_posix()}?mode=ro", uri=True)
        c.execute("select count(*) from sqlite_master").fetchone()
        c.close()
    sqlite3.connect(":memory:").close()
    c = sqlite3.connect(str(tmp_path / "x.db"))
    c.execute("create table t(a)")
    c.close()


# 12-21 c98b6cb2 독립 반례: 퍼센트 인코딩·localhost URI·ATTACH 우회 (SQLite 실제 해석 기준 · https://www.sqlite.org/uri.html)
def _pct(p):
    s = p.as_posix()
    return s[:-len(p.name)] + "".join(f"%{ord(ch):02X}" if ch in "ao." else ch for ch in p.name)


@pytest.mark.parametrize("uri", [
    lambda p: "file:///" + _pct(p),
    lambda p: "file:" + _pct(p) + "?mode=rw",
    lambda p: "file://localhost/" + p.as_posix(),
    lambda p: "file:///" + p.as_posix() + "?mode=r%6F&mode=rwc",
])
def test_operational_uri_encoded_forms_blocked(uri):
    before = _snap()
    with pytest.raises(PermissionError):
        sqlite3.connect(uri(OP), uri=True)
    assert _snap() == before


def test_uri_percent_encoded_ro_still_allowed():
    if not OP.exists():
        pytest.skip("운영 DB 없음")
    c = sqlite3.connect("file:///" + _pct(OP) + "?mode=r%6F", uri=True)
    c.execute("select count(*) from sqlite_master").fetchone()
    c.close()


@pytest.mark.parametrize("stmt", ["literal", "param"])
def test_attach_operational_from_memory_denied(stmt):
    before = _snap()
    c = sqlite3.connect(":memory:")
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        if stmt == "literal":
            c.execute(f"ATTACH '{OP.as_posix()}' AS o")
        else:
            c.execute("ATTACH ? AS o", (str(OP),))
    c.close()
    assert _snap() == before


def test_attach_temp_db_literal_allowed(tmp_path):
    o = tmp_path / "other.db"
    c = sqlite3.connect(":memory:")
    c.execute(f"ATTACH '{o.as_posix()}' AS z")
    c.execute("create table z.t(a)")
    c.execute("insert into z.t values (1)")
    c.commit()
    c.close()
    assert o.exists()


def test_child_attach_operational_denied():
    env = {**os.environ, "PYTHONUTF8": "1"}
    code = (f"import sys,sqlite3;sys.path.insert(0,{str(LIB)!r});import state_db\n"
            "c=sqlite3.connect(':memory:')\n"
            f"try:\n c.execute(\"ATTACH '{OP.as_posix()}' AS o\");print('ATTACHED')\n"
            "except sqlite3.DatabaseError:\n print('DENIED')")
    before = _snap()
    r = _child(code, env)
    assert r.stdout.strip() == "DENIED", r.stderr
    assert _snap() == before


# 12-21 c98b6cb2 d9c3c29a: phase12 setup_module 도중 예외 → teardown 없이도 env·DB 상수·_heal_module 복원
def test_phase12_setup_failure_restores_isolation(monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("_p12_setup_probe", Path(__file__).with_name("test_phase12_self_heal_ops.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    env_before = os.environ.get("ORCHESTRATION_ROOT")
    dbs_before = {mod.__name__: mod.DB for mod in m._ISO_MODS if hasattr(mod, "DB")}
    heal_before = m.supervisor._heal_module

    def boom():
        raise RuntimeError("schema 실패 주입")
    monkeypatch.setattr(m, "_ensure_all_schema", boom)
    with pytest.raises(RuntimeError, match="schema 실패 주입"):
        m.setup_module(None)
    assert os.environ.get("ORCHESTRATION_ROOT") == env_before
    assert {mod.__name__: mod.DB for mod in m._ISO_MODS if hasattr(mod, "DB")} == dbs_before
    assert m.supervisor._heal_module is heal_before


def test_get_db_with_temp_root_allowed(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(tmp_path))
    c = state_db.get_db()
    c.execute("create table if not exists t(a)")
    c.close()
    assert (tmp_path / ".claude" / "state" / OP.name).exists()


def test_get_db_without_root_fails_closed(monkeypatch):
    monkeypatch.delenv("ORCHESTRATION_ROOT", raising=False)
    before = _snap()
    with pytest.raises(PermissionError):
        state_db.get_db()
    assert _snap() == before


def test_no_context_operational_unchanged(monkeypatch):
    """운영 실행(컨텍스트 없음) 판정은 그대로 — 실제 연결 없이 판정 함수만."""
    monkeypatch.delenv("ORCH_RUN_CONTEXT", raising=False)
    assert state_db._operational_write_attempt(str(OP)) is False
    monkeypatch.setenv("ORCH_RUN_CONTEXT", "TEST ")
    assert state_db._operational_write_attempt(str(OP)) is True
    monkeypatch.setenv("ORCH_RUN_CONTEXT", "prod")
    assert state_db._operational_write_attempt(str(OP)) is False


def test_symlink_to_operational_blocked(tmp_path):
    link = tmp_path / "alias.db"
    try:
        os.symlink(OP, link)
    except (OSError, NotImplementedError) as e:
        pytest.skip(f"심볼릭 링크 생성 불가 환경: {e}")
    with pytest.raises(PermissionError):
        sqlite3.connect(str(link))


def _child(code, env):
    return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          encoding="utf-8", errors="backslashreplace", env=env, timeout=60)


def test_child_process_inherits_context_and_is_blocked():
    env = {**os.environ, "PYTHONUTF8": "1"}
    env.pop("ORCHESTRATION_ROOT", None)
    code = (f"import sys;sys.path.insert(0,{str(LIB)!r});import state_db\n"
            "try:\n state_db.get_db();print('WROTE')\nexcept PermissionError:\n print('BLOCKED')")
    before = _snap()
    r = _child(code, env)
    assert r.stdout.strip() == "BLOCKED", r.stderr
    assert _snap() == before


def test_child_with_temp_root_allowed(tmp_path):
    env = {**os.environ, "PYTHONUTF8": "1", "ORCHESTRATION_ROOT": str(tmp_path)}
    code = (f"import sys;sys.path.insert(0,{str(LIB)!r});import state_db\n"
            "c=state_db.get_db();c.execute('create table t(a)');c.close();print('OK')")
    r = _child(code, env)
    assert r.stdout.strip() == "OK", r.stderr


def test_copied_kit_temp_db_allowed_and_real_db_still_blocked(tmp_path):
    """12-21 1차 전체 시험 반례: lib 을 임시 kit 로 복사한 시험(fable_weekly_cap 등)에서 복사본 state_db 가
    자기 위치의 임시 orca.db 를 운영으로 오판해 막던 것 → 보호 대상 = conftest 가 명시한 ORCH_PROTECTED_STATE_DB."""
    import shutil
    kit = tmp_path / "kit"
    shutil.copytree(LIB, kit / ".claude" / "scripts" / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    env = {**os.environ, "PYTHONUTF8": "1", "ORCHESTRATION_ROOT": str(kit)}
    assert env.get("ORCH_PROTECTED_STATE_DB")
    clib = kit / ".claude" / "scripts" / "lib"
    ok = _child(f"import sys;sys.path.insert(0,{str(clib)!r});import state_db\n"
                "c=state_db.get_db();c.execute('create table t(a)');c.close();print('OK')", env)
    assert ok.stdout.strip() == "OK", ok.stderr
    before = _snap()
    bad = _child(f"import sys,sqlite3;sys.path.insert(0,{str(clib)!r});import state_db\n"
                 f"try:\n sqlite3.connect({str(OP)!r});print('WROTE')\nexcept PermissionError:\n print('BLOCKED')", env)
    assert bad.stdout.strip() == "BLOCKED", bad.stderr
    assert _snap() == before


def test_protected_path_is_explicit_from_conftest():
    assert Path(os.environ["ORCH_PROTECTED_STATE_DB"]).resolve() == (ROOT / ".claude" / "state" / OP.name).resolve()


def _run_as_module(modname, fn_src, *args):
    """fn_src 를 이름이 modname 인 모듈 안에서 정의·실행 (호출 쌓임의 __name__ 판정 재현)."""
    import types
    m = types.ModuleType(modname)
    exec(fn_src, m.__dict__)
    return m.go(*args)


_ATTACH_PARAM = "import sqlite3\ndef go(p):\n    c = sqlite3.connect(':memory:')\n    c.execute('ATTACH ? AS other_db', (p,))\n    c.execute('create table other_db.t(a)')\n    c.close()\n    return True\n"


def test_coverage_param_attach_of_own_data_allowed(tmp_path):
    """12-22 CI 실측: pytest-cov 병합의 `ATTACH ? AS other_db`(매개변수) 가 SQLITE_AUTH 로 막혀 Linux 참고 단계 INTERNALERROR (rc 3)."""
    data = tmp_path / ".coverage.host.1.2"
    assert _run_as_module("coverage.sqldata", _ATTACH_PARAM, str(data)) is True
    assert data.exists()


def test_param_attach_outside_coverage_still_denied(tmp_path):
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        _run_as_module("evil_mod", _ATTACH_PARAM, str(tmp_path / "x.db"))


def test_coverage_name_does_not_open_operational_by_literal():
    before = _snap()
    src = f"import sqlite3\ndef go():\n    c = sqlite3.connect(':memory:')\n    c.execute(\"ATTACH '{OP.as_posix()}' AS o\")\n"
    with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
        _run_as_module("coverage.sqldata", src)
    assert _snap() == before
