"""R375 b263f19b·R824 후속 (12-22 gate115 실기록): 게이트 pytest 의 결과 기록 플러그인 환경 변수(ORCH_BATCH_*)가
시험이 띄운 중첩 pytest 로 그대로 상속돼, 중첩 실행이 게이트 자신의 기록 파일에 쓴다.
실측: gate115 session.json 이 21:19:40 에 exitstatus 1 · 실행 0.01초로 덮임 = test_r350_staging_preflight 의 중첩 실행
(OUTCOMES·PLANNED 만 바꾸고 STATUS 는 상속) · 게이트가 시간 초과로 끝나면 그 값이 게이트 판정 근거로 남는다.
중첩 실행이 OUTCOMES 까지 상속하면 남의 nodeid 가 게이트 «실행 집합» 에 섞인다.
환경에서 지우는 방식은 틀림 (12-22 2차): xdist 일꾼이 지워진 환경을 물려받아 기록 0 · tests/conftest 의 «게이트 안» 판정이 깨짐
→ 기록 주체 경로(ORCH_BATCH_OWNER_*)와 같은 값을 시험 안 중첩 실행이 쓰지 않게 한다 (새로 준 경로는 기록)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import independent_verifier as iv  # noqa: E402

_INNER = "def test_inner():\n    assert 0\n"
_OUTER = '''import os, subprocess, sys
from pathlib import Path

def test_outer(tmp_path):
    (tmp_path / "test_inner.py").write_text({inner!r}, encoding="utf-8")
    subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes", "test_inner.py"],
                   cwd=str(tmp_path), env=dict(os.environ), capture_output=True, text=True, timeout=120)
'''


def _run_parent(tmp_path):
    proj, td = tmp_path / "proj", tmp_path / "td"
    proj.mkdir()
    td.mkdir()
    (proj / "test_outer.py").write_text(_OUTER.format(inner=_INNER), encoding="utf-8")
    (td / "orca_batch_outcomes.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCH_BATCH_", "PYTEST_"))}
    env.update({"ORCH_BATCH_OUTCOMES": str(td / "outcomes.jsonl"), "ORCH_BATCH_PLANNED": str(td / "planned.json"),
                "ORCH_BATCH_STATUS": str(td / "session.json"),
                "PYTHONPATH": str(td) + os.pathsep + os.environ.get("PYTHONPATH", "")})
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes", "test_outer.py"],
                       cwd=str(proj), env=env, capture_output=True, text=True, timeout=300)
    rows = [json.loads(x) for x in (td / "outcomes.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    return r, rows, json.loads((td / "session.json").read_text(encoding="utf-8")), json.loads((td / "planned.json").read_text(encoding="utf-8"))


def test_nested_pytest_does_not_write_parent_records(tmp_path):
    r, rows, sess, plan = _run_parent(tmp_path)
    assert r.returncode == 0, r.stdout[-800:]
    assert [x["id"] for x in rows] == ["test_outer.py::test_outer"]        # 중첩 실행의 test_inner 가 섞이지 않음
    assert plan["ids"] == ["test_outer.py::test_outer"]
    assert sess["exitstatus"] == 0                                          # 부모 결과 (중첩 실패 1 이 아님)


def test_plugin_still_records_its_own_run(tmp_path):
    """중첩 차단이 자기 실행 기록을 지우지 않음."""
    _r, rows, sess, _plan = _run_parent(tmp_path)
    assert rows and rows[0]["outcome"] == "passed"
    assert sess.get("started_at") and sess.get("finished_at")


def _write(td, proj, files):
    td.mkdir(exist_ok=True)
    proj.mkdir(exist_ok=True)
    (td / "orca_batch_outcomes.py").write_text(iv._BATCH_PLUGIN, encoding="utf-8")
    for name, body in files.items():
        (proj / name).write_text(body, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ORCH_BATCH_", "PYTEST_"))}
    env.update({"ORCH_BATCH_OUTCOMES": str(td / "outcomes.jsonl"), "ORCH_BATCH_PLANNED": str(td / "planned.json"),
                "ORCH_BATCH_STATUS": str(td / "session.json"),
                "PYTHONPATH": str(td) + os.pathsep + os.environ.get("PYTHONPATH", "")})
    return env


def test_xdist_workers_still_record(tmp_path):
    """일꾼은 컨트롤러 환경을 물려받는다 — 컨트롤러가 값을 지우면 병렬 게이트 기록이 비었다 (1차 수정의 결함)."""
    td, proj = tmp_path / "td", tmp_path / "proj"
    env = _write(td, proj, {"test_a.py": "def test_1():\n    pass\n\ndef test_2():\n    pass\n",
                            "test_b.py": "def test_3():\n    pass\n"})
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes", "-n", "2"],
                       cwd=str(proj), env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-800:]
    rows = [json.loads(x) for x in (td / "outcomes.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    assert sorted({x["id"] for x in rows if x.get("when") == "call"}) == ["test_a.py::test_1", "test_a.py::test_2", "test_b.py::test_3"]


_SEES = """import os

def test_sees_gate_env():
    assert os.environ.get("ORCH_BATCH_OUTCOMES")   # tests/conftest 의 «게이트 안» 판정 근거가 남아 있음
"""


def test_gate_env_still_visible_to_tests(tmp_path):
    td, proj = tmp_path / "td", tmp_path / "proj"
    env = _write(td, proj, {"test_s.py": _SEES})
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes", "test_s.py"],
                       cwd=str(proj), env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-800:]


_OUTER_FRESH = """import json, os, subprocess, sys
from pathlib import Path

def test_outer(tmp_path):
    (tmp_path / "test_inner.py").write_text("def test_inner():\\n    assert 0\\n", encoding="utf-8")
    env = dict(os.environ)
    env["ORCH_BATCH_OUTCOMES"] = str(tmp_path / "inner_out.jsonl")       # r350 형태: 두 값만 새로 · STATUS 는 상속
    env["ORCH_BATCH_PLANNED"] = str(tmp_path / "inner_plan.json")
    subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes", "test_inner.py"],
                   cwd=str(tmp_path), env=env, capture_output=True, text=True, timeout=120)
    ids = [json.loads(x)["id"] for x in (tmp_path / "inner_out.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    assert ids and all(i.endswith("test_inner") for i in ids)          # 새로 준 경로에는 중첩 실행 기록이 남음
    st = Path(os.environ["ORCH_BATCH_STATUS"])                           # 부모 실행 도중 = 부모는 아직 안 씀
    assert not st.exists(), st.read_text(encoding="utf-8")             # 중첩 실행이 상속한 STATUS 에 쓰지 않음 (gate115 21:19:40 덮어쓰기)
"""


def test_nested_fresh_paths_recorded_inherited_status_kept(tmp_path):
    td, proj = tmp_path / "td", tmp_path / "proj"
    env = _write(td, proj, {"test_outer.py": _OUTER_FRESH})
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "orca_batch_outcomes", "test_outer.py"],
                       cwd=str(proj), env=env, capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stdout[-800:]
    sess = json.loads((td / "session.json").read_text(encoding="utf-8"))
    assert sess["exitstatus"] == 0                                          # 부모 결과
