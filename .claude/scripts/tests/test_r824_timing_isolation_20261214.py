"""R824 2단계 (12-14): 시간 민감 시험을 병렬 기능 시험에서 분리해 직렬 격리 실행.

근거: 12-14 게이트 2~4회가 신규 회귀 0인데 «전체 실행에서만 실패»(부하·시간 의존) 시험으로 차단 — 회차마다 다른 시험.
분류 = 과거 게이트 결과의 full_only_failures (기존 저장 재사용 · 파일명 하드코딩 X) + 명시 마커 @pytest.mark.timing.
분류는 실행 순서만 바꾼다: 직렬 격리에서도 실패하면 그대로 실패 (판정 기준 동일)."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIB = KIT / ".claude" / "scripts" / "lib"
_spec = importlib.util.spec_from_file_location("iv_r824", LIB / "independent_verifier.py")
iv = importlib.util.module_from_spec(_spec)
sys.path.insert(0, str(LIB))
_spec.loader.exec_module(iv)

N_FILES = max(iv.GATE_PARALLEL_MIN_FILES, 20)


def _hist(d: Path, name: str, full_only):
    d.mkdir(parents=True, exist_ok=True)
    (d / f"regression-gate.{name}.json").write_text(json.dumps({"full_only_failures": full_only}), encoding="utf-8")


def test_learned_list_comes_from_existing_gate_results(tmp_path, monkeypatch):
    st = tmp_path / "state"
    _hist(st, "aaa", ["x/tests/test_a.py::test_one", "x\\tests\\test_b.py::test_two[p1]", "no-separator"])
    _hist(st, "bbb", ["x/tests/test_a.py::test_one"])                       # 중복 1개로
    (st / "regression-gate.bad.json").write_text("{broken", encoding="utf-8")  # 깨진 결과는 건너뜀
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    assert iv.timing_sensitive_tests(tmp_path) == ["x/tests/test_a.py::test_one", "x/tests/test_b.py::test_two[p1]"]


def test_candidates_scoped_to_selection_and_explicit_marker(tmp_path, monkeypatch):
    st = tmp_path / "state"
    _hist(st, "c", ["tests/test_in.py::test_t", "other/test_out.py::test_t"])
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_in.py").write_text("def test_t():\n    pass\n", encoding="utf-8")
    (tmp_path / "tests" / "test_mark.py").write_text("import pytest\n@pytest.mark.timing\ndef test_m():\n    pass\n",
                                                     encoding="utf-8")
    got = iv._timing_candidates(tmp_path, ["tests"])
    assert "tests/test_in.py::test_t" in got and "tests/test_mark.py" in got
    assert not any(g.startswith("other/") for g in got)                    # 선정 범위 밖 학습 항목은 제외
    assert iv._timing_candidates(tmp_path, ["tests/test_in.py"]) == ["tests/test_in.py::test_t"]


def _project(tmp_path: Path, timing_body: str, marked: bool = False) -> Path:
    """작은 저장소: 일반 시험 N개 + 시간 민감 시험 1개 (xdist 일꾼 안에서만 실패 = 병렬 부하에서만 깨지는 시험 모사)."""
    p = tmp_path / "proj"
    t = p / "tests"
    t.mkdir(parents=True)
    (p / "pytest.ini").write_text("[pytest]\ntestpaths = tests\naddopts = --strict-markers\nmarkers =\n"
                                  "    timing: time/load-sensitive\n", encoding="utf-8")
    (t / "conftest.py").write_text(
        "import importlib.util\n"
        f"_s = importlib.util.spec_from_file_location('kitconf_r824', {str(KIT / '.claude' / 'scripts' / 'tests' / 'conftest.py')!r})\n"
        "_m = importlib.util.module_from_spec(_s)\n_s.loader.exec_module(_m)\n\n\n"
        "def pytest_collection_modifyitems(config, items):\n    _m._mark_timing(items)\n", encoding="utf-8")
    for i in range(N_FILES):
        (t / f"test_n{i:02d}.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
    deco = "@pytest.mark.timing\n" if marked else ""
    (t / "test_timing.py").write_text(f"import os\nimport pytest\n\n\n{deco}def test_sensitive():\n{timing_body}",
                                      encoding="utf-8")
    return p


_XDIST_ONLY_FAIL = "    assert os.environ.get('PYTEST_XDIST_WORKER') is None, 'parallel load'\n"


@pytest.fixture
def gate_env(tmp_path, monkeypatch):
    if importlib.util.find_spec("xdist") is None:
        pytest.skip("pytest-xdist 없음 — 병렬 단계가 없는 PC")
    st = tmp_path / "state"
    st.mkdir()
    for k in [k for k in os.environ if k.startswith("PYTEST_XDIST")]:
        monkeypatch.delenv(k)          # 바깥 시험이 xdist 일꾼일 때 안쪽 직렬 단계가 그 표지를 물려받지 않게
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    monkeypatch.setenv("ORCA_GATE_WORKERS", "2")
    monkeypatch.setattr(iv, "_gate_admit_and_reserve", lambda cwd, tests: 2)   # 자원 admission 은 별도 시험 (여기선 2단계 흐름만)
    monkeypatch.setattr(iv, "_gate_release", lambda: None)
    return st


def test_reverse_without_isolation_the_load_only_failure_reproduces(tmp_path, gate_env):
    """역검증: 학습 기록이 없으면 병렬 단계에서 돌아 실패한다 (이 시험이 실제로 차이를 만든다는 증거)."""
    p = _project(tmp_path, _XDIST_ONLY_FAIL)
    fails, summary, rc = iv._pytest_failures(p, ["tests"], 300)
    assert rc == 1 and any(f.endswith("test_timing.py::test_sensitive") for f in fails), (fails, summary)
    assert "직렬 격리" not in summary


def test_learned_timing_test_runs_serial_isolated_and_passes(tmp_path, gate_env):
    p = _project(tmp_path, _XDIST_ONLY_FAIL)
    _hist(gate_env, "prev", ["tests/test_timing.py::test_sensitive"])         # 과거 게이트: 전체 실행에서만 실패
    fails, summary, rc = iv._pytest_failures(p, ["tests"], 300)
    assert (fails, rc) == (set(), 0), summary
    assert "시간 민감 직렬 격리: 1 passed" in summary and f"{N_FILES} passed" in summary, summary
    assert iv._LAST_GATE_WORKERS["timing_isolated"]["candidates"] == 1


def test_real_failure_in_isolated_stage_still_fails(tmp_path, gate_env):
    """분류는 실행 순서만 바꾼다 — 직렬 격리에서도 실패하면 실패 (재시험 통과로 무효화 X)."""
    p = _project(tmp_path, "    assert False, 'real defect'\n", marked=True)
    fails, summary, rc = iv._pytest_failures(p, ["tests"], 300)
    assert rc == 1 and any(f.endswith("test_timing.py::test_sensitive") for f in fails), summary
    assert "시간 민감 직렬 격리: 1 failed" in summary


def test_mass_failure_run_is_environment_breakage_not_learned(tmp_path, monkeypatch):
    """한 회차 대량 «전체에서만 실패» = 환경 붕괴 (12-11 실측 170건·12파일) → 학습 X · 상한은 정책 파일 값."""
    st = tmp_path / ".claude" / "state"
    _hist(st, "mass", [f"tests/test_m{i}.py::test_x" for i in range(11)])
    _hist(st, "small", ["tests/test_s.py::test_y"])
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    assert iv.timing_sensitive_tests(tmp_path) == ["tests/test_s.py::test_y"]               # 기본 상한 10
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".claude" / "config" / "sandbox-policy.json").write_text('{"gate_timing_learn_max_per_run": 20}',
                                                                         encoding="utf-8")
    assert len(iv.timing_sensitive_tests(tmp_path)) == 12                                   # 정책 값을 따름 (하드코딩 X)


def test_history_keeps_full_only_when_same_tree_result_is_overwritten(tmp_path, monkeypatch):
    """같은 트리 재실행이 regression-gate.<tree>.json 을 덮어도 append-only 이력에서 학습 (12-14 4회 → 5회 덮어씀 실측)."""
    st = tmp_path / ".claude" / "state"
    _hist(st, "same", [])                                                                    # 5회 통과가 덮어쓴 결과
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(st))
    iv._gate_history_append(tmp_path, {"tree": "same", "status": "blocked",
                                       "full_only_failures": ["tests/test_p.py::test_perf"]})
    assert iv.timing_sensitive_tests(tmp_path) == ["tests/test_p.py::test_perf"]
