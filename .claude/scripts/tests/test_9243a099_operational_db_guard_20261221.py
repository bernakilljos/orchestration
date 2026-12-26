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


def _conftest_mod():
    import importlib.util as _iu
    src = os.environ.get("CONFTEST_SRC") or str(Path(__file__).resolve().parent / "conftest.py")
    sp = _iu.spec_from_file_location("conftest_9243_probe", src)
    m = _iu.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


class _It:
    nodeid = "tests/x.py::t"


def test_c42018b0_serial_setup_drops_inherited_worker_id(monkeypatch):
    """리뷰 c42018b0: 직렬·중첩 실행에서 물려받은 이전 ORCH_WORKER_ID 가 남으면 안 된다 (CONFTEST_SRC 로 옛 판 역검증)."""
    m = _conftest_mod()
    monkeypatch.delenv("PYTEST_XDIST_WORKER", raising=False)
    monkeypatch.setenv("ORCH_WORKER_ID", "gw9")
    m.pytest_runtest_setup(_It())
    assert "ORCH_WORKER_ID" not in os.environ


def test_c42018b0_test_id_restored_after_finish(monkeypatch):
    """리뷰 c42018b0: 시험이 끝나면 ORCH_TEST_ID 가 세션 시작 값으로 돌아가야 한다 (teardown 이후 출처 수명)."""
    monkeypatch.delenv("ORCH_TEST_ID", raising=False)
    m = _conftest_mod()
    m.pytest_runtest_setup(_It())
    assert os.environ.get("ORCH_TEST_ID") == "tests/x.py::t"
    m.pytest_runtest_logfinish("tests/x.py::t", None)
    assert "ORCH_TEST_ID" not in os.environ



def test_v87_nested_pytest_does_not_inherit_outer_xdist_worker(monkeypatch):
    """설계 검증 87차 #7: xdist 일꾼 안에서 띄운 중첩 pytest 는 PYTEST_XDIST_WORKER 를 물려받는다 — 안쪽 시험 출처의 worker 가
    바깥 일꾼(gw1)으로 찍히면 안 된다 (conftest 는 config.workerinput 으로만 일꾼 판정 · state_db 는 conftest 관리 중이면 되돌아가지 않음).
    CONFTEST_SRC·옛 state_db 사본으로 역검증."""
    import importlib.util as _iu
    m = _conftest_mod()
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw1")
    monkeypatch.delenv("ORCH_WORKER_ID", raising=False)
    m.pytest_runtest_setup(_It())               # _It 에는 config.workerinput 없음 = 일꾼 아닌 안쪽 pytest
    assert "ORCH_WORKER_ID" not in os.environ
    src = os.environ.get("STATE_DB_SRC") or str(Path(__file__).resolve().parents[1] / "lib" / "state_db.py")
    sp = _iu.spec_from_file_location("state_db_v87_probe", src)
    sd = _iu.module_from_spec(sp)
    sp.loader.exec_module(sd)
    assert "worker=- " in sd.write_provenance() + " ", sd.write_provenance()

def _state_db_probe(name):
    import importlib.util as _iu
    src = os.environ.get("STATE_DB_SRC") or str(Path(__file__).resolve().parents[1] / "lib" / "state_db.py")
    sp = _iu.spec_from_file_location(name, src)
    sd = _iu.module_from_spec(sp)
    sp.loader.exec_module(sd)
    return sd


def test_v88_real_xdist_worker_id_is_recorded(monkeypatch):
    """88차 #4: 진짜 xdist 일꾼(config.workerinput)이면 ORCH_WORKER_ID 가 채워지고 출처에 그 이름이 찍힌다 (긍정 경로 · 판정 줄을 지우면 실패)."""
    m = _conftest_mod()
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw3")
    monkeypatch.delenv("ORCH_WORKER_ID", raising=False)

    class _Cfg:
        workerinput = {"workerid": "gw3"}

    class _ItW(_It):
        config = _Cfg()
    m.pytest_runtest_setup(_ItW())
    assert os.environ.get("ORCH_WORKER_ID") == "gw3"
    assert " worker=gw3 " in " " + _state_db_probe("state_db_v88a").write_provenance() + " "


def test_v88_inner_xdist_without_conftest_keeps_real_worker(monkeypatch):
    """88차 #5: conftest 를 싣지 않은 안쪽 xdist 일꾼(ORCH_TEST_ID 는 바깥에서 물려받음 · PYTEST_XDIST_WORKER 는 안쪽 진짜 gw0)의
    일꾼 ID 가 지워지면 안 된다 · 바깥 값을 그대로 물려받은 경우(gw1 = 시작 때 값)는 계속 버린다."""
    m = _conftest_mod()
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw1")
    monkeypatch.delenv("ORCH_WORKER_ID", raising=False)
    m.pytest_runtest_setup(_It())                # 바깥: 일꾼 아님 표시 · 시작 때 PYTEST_XDIST_WORKER = gw1
    sd = _state_db_probe("state_db_v88b")
    assert "worker=- " in sd.write_provenance() + " "
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")   # 안쪽 진짜 일꾼 (conftest 없음 → ORCH_* 는 바깥 값 그대로)
    assert " worker=gw0 " in " " + sd.write_provenance() + " ", sd.write_provenance()


def test_v91_inner_worker_under_outer_worker_uses_inner_id(monkeypatch):
    """91차 #2: 바깥이 진짜 일꾼(ORCH_WORKER_ID=gw1 · 시작 때 값 gw1)이고 conftest 없는 안쪽 일꾼이 gw0 이면 안쪽 gw0 으로 찍힌다."""
    sd = _state_db_probe("state_db_v91")
    monkeypatch.setenv("ORCH_TEST_ID", "outer::t")
    monkeypatch.setenv("ORCH_WORKER_ID", "gw1")
    monkeypatch.setenv("ORCH_XDIST_SEEN", "gw1")
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw0")
    assert " worker=gw0 " in " " + sd.write_provenance() + " ", sd.write_provenance()
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw1")   # 바깥 값 그대로 = 바깥 일꾼 이름 유지
    assert " worker=gw1 " in " " + sd.write_provenance() + " ", sd.write_provenance()


def test_v93_serial_outer_keeps_explicit_worker_id(monkeypatch):
    """93차 D8: 바깥이 직렬(ORCH_XDIST_SEEN 빈 값)이면 명시한 ORCH_WORKER_ID(gw3)가 물려받은 PYTEST_XDIST_WORKER(gw7)보다 먼저."""
    sd = _state_db_probe("state_db_v93")
    monkeypatch.setenv("ORCH_TEST_ID", "outer::t")
    monkeypatch.setenv("ORCH_XDIST_SEEN", "")
    monkeypatch.setenv("ORCH_WORKER_ID", "gw3")
    monkeypatch.setenv("PYTEST_XDIST_WORKER", "gw7")
    assert " worker=gw3 " in " " + sd.write_provenance() + " ", sd.write_provenance()
