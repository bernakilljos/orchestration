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
