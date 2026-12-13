"""R375 회귀 성능 P0 (12-14): 회귀 게이트 병렬 수·직렬 사유 계측.
실측: pytest-xdist 미설치로 _gate_workers 가 조용히 0(직렬) → 최근 게이트 4회 28~32분 · 결과 파일에 병렬 수 기록 없음 → 안 보였다."""
import importlib.util
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import independent_verifier as iv  # noqa: E402


def _tests(tmp_path, n):
    d = tmp_path / "t"
    d.mkdir()
    for i in range(n):
        (d / f"test_{i}.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    return ["t"]


def test_serial_reason_recorded_when_xdist_missing(tmp_path, monkeypatch):
    real = importlib.util.find_spec
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "xdist" else real(name, *a))
    monkeypatch.setenv("ORCA_GATE_WORKERS", "3")
    assert iv._gate_workers(tmp_path, _tests(tmp_path, 30)) == 0
    assert iv._LAST_GATE_WORKERS["workers"] == 0 and "xdist" in iv._LAST_GATE_WORKERS["why"]


def test_serial_reason_recorded_for_small_batch_and_setting(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCA_GATE_WORKERS", "3")
    assert iv._gate_workers(tmp_path, _tests(tmp_path, 2)) == 0
    assert "시험 파일 2" in iv._LAST_GATE_WORKERS["why"] or "xdist" in iv._LAST_GATE_WORKERS["why"]
    monkeypatch.setenv("ORCA_GATE_WORKERS", "0")
    assert iv._gate_workers(tmp_path, _tests(tmp_path, 30) if not (tmp_path / "t").exists() else ["t"]) == 0
    assert "명시 ORCA_GATE_WORKERS=0" in iv._LAST_GATE_WORKERS["why"]


def test_parallel_recorded_with_empty_reason(tmp_path, monkeypatch):
    if importlib.util.find_spec("xdist") is None:
        import pytest
        pytest.skip("xdist 없음")
    monkeypatch.setenv("ORCA_GATE_WORKERS", "2")
    monkeypatch.setattr(iv, "_gate_workers", iv._gate_workers)
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30.0, "phys_free_gb": 20.0})
    n = iv._gate_workers(tmp_path, _tests(tmp_path, 30))
    assert n == 2 and iv._LAST_GATE_WORKERS["workers"] == 2 and iv._LAST_GATE_WORKERS["why"] == ""
    assert "명시 ORCA_GATE_WORKERS=2" in iv._LAST_GATE_WORKERS["budget"]


# --- R375 6f5c90de: CPU 스레드 동적 일꾼 수 (12-14 «쓰레드도 80프로까지») ---
import types  # noqa: E402

import pytest  # noqa: E402


def _fake_psutil(monkeypatch, load, affinity=12, fail=False):
    ps = types.ModuleType("psutil")
    ps.Error = Exception

    class P:
        def cpu_affinity(self):
            return list(range(affinity))
    ps.Process = P

    def cpu_percent(interval=None):
        if fail:
            raise OSError("측정 불가")
        return load
    ps.cpu_percent = cpu_percent
    monkeypatch.setitem(sys.modules, "psutil", ps)


@pytest.mark.parametrize("load,affinity,expect", [(0, 12, 9), (18, 12, 7), (61, 12, 2), (79, 12, 0), (95, 12, 0), (0, 4, 3)])
def test_cpu_budget_follows_target_minus_load(monkeypatch, load, affinity, expect):
    _fake_psutil(monkeypatch, load, affinity)
    n, why = iv._gate_cpu_budget()
    assert n == expect and f"현재 부하 {load}%" in why


def test_cpu_budget_unknown_keeps_default_with_reason(monkeypatch):
    _fake_psutil(monkeypatch, 0, fail=True)
    n, why = iv._gate_cpu_budget()
    assert n == 3 and "측정 불가" in why


def test_explicit_env_overrides_dynamic_and_memory_caps(tmp_path, monkeypatch):
    if importlib.util.find_spec("xdist") is None:
        pytest.skip("xdist 없음")
    import repair_sandbox as sb
    _fake_psutil(monkeypatch, 0)
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30.0, "phys_free_gb": 20.0})
    monkeypatch.setenv("ORCA_GATE_WORKERS", "0")
    assert iv._gate_workers(tmp_path, _tests(tmp_path, 30)) == 0 and "명시" in iv._LAST_GATE_WORKERS["why"]
    monkeypatch.delenv("ORCA_GATE_WORKERS")
    assert iv._gate_workers(tmp_path, ["t"]) == 9                               # 무부하 · 목표 80% · 12 스레드
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30.0, "phys_free_gb": 4.5})
    assert iv._gate_workers(tmp_path, ["t"]) == 4 and "물리 여유" in iv._LAST_GATE_WORKERS["budget"]   # 메모리로 축소
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 30.0, "phys_free_gb": 1.5})
    assert iv._gate_workers(tmp_path, ["t"]) == 0                               # 1 < 2 → 직렬
