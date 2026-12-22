"""12-22 설계 점검·외부 사례 1순위 — 저장소 전체 불변식 시험(@pytest.mark.invariant)을 게이트가 항상·먼저 돌린다.
근거: 최근 게이트 회귀 6회 중 2회가 3~4초짜리 불변식 시험인데 영향 선택에 안 걸려 전체 회귀 끝(31·47분)에서야 발견."""
import importlib.util
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def iv(monkeypatch):
    sys.path.insert(0, str(LIB))
    spec = importlib.util.spec_from_file_location("_iv_inv", LIB / "independent_verifier.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _repo(tmp_path):
    (tmp_path / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n", encoding="utf-8")
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_a.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    (t / "test_inv.py").write_text("import pytest\npytestmark = pytest.mark.invariant\n\ndef test_i():\n    pass\n", encoding="utf-8")
    (t / "test_mention.py").write_text("# invariant 이라는 낱말만 있음\ndef test_m():\n    pass\n", encoding="utf-8")
    return tmp_path


def test_invariant_files_found_by_marker_only(iv, tmp_path, monkeypatch):
    r = _repo(tmp_path)
    monkeypatch.setattr(iv, "_project_files", lambda cwd: ["pytest.ini", "tests/test_a.py", "tests/test_inv.py", "tests/test_mention.py"])
    assert iv.invariant_tests(r) == ["tests/test_inv.py"]


def test_real_repo_marks_the_two_observed_invariants(iv):
    got = iv.invariant_tests(ROOT)
    assert ".claude/scripts/tests/test_claude_env_r375.py" in got
    assert ".claude/scripts/tests/test_8ff3930c_stage_classification_complete_20261219.py" in got


def test_invariant_runs_in_first_stage_and_failure_skips_full(iv, tmp_path, monkeypatch):
    r = _repo(tmp_path)
    monkeypatch.setattr(iv, "invariant_tests", lambda cwd: ["tests/test_inv.py"])
    monkeypatch.setattr(iv, "changed_symbols", lambda cwd: [])
    calls = []

    def fake(cwd, tests, timeout, deadline=None):
        calls.append(list(tests))
        return ({"tests/test_inv.py::test_i"}, "1 failed", 1) if "tests/test_inv.py" in tests else (set(), "ok", 0)
    monkeypatch.setattr(iv, "_pytest_failures", fake)
    res = {}
    fails, summary, rc = iv._targeted_then_full(r, ["tests/test_a.py", "tests/test_inv.py"], ["tests"], 60, res)
    assert calls[0] == ["tests/test_inv.py"]                     # 먼저 단계 = 불변식
    assert rc == 1 and fails == {"tests/test_inv.py::test_i"}
    assert len(calls) == 1                                       # 실패 = 영향·전체 회귀 생략


def test_invariant_pass_then_not_run_twice(iv, tmp_path, monkeypatch):
    r = _repo(tmp_path)
    monkeypatch.setattr(iv, "invariant_tests", lambda cwd: ["tests/test_inv.py"])
    monkeypatch.setattr(iv, "changed_symbols", lambda cwd: [])
    calls = []
    monkeypatch.setattr(iv, "_pytest_failures", lambda cwd, tests, timeout, deadline=None: (calls.append(list(tests)) or (set(), "ok", 0)))
    iv._targeted_then_full(r, ["tests/test_a.py", "tests/test_inv.py"], ["tests"], 60, {})
    assert calls[0] == ["tests/test_inv.py"]
    assert all("tests/test_inv.py" not in c for c in calls[1:2])  # 영향 단계에서 빠짐 (두 번 X)
