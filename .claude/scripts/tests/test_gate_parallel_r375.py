"""회귀 동시 실행 (12-10 사용자 결정 «3개씩») — 조건이 안 맞으면 직렬 · 실패를 놓치지 않음 · 시험을 빼지 않음."""
import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402
import repair_sandbox as sb  # noqa: E402


@pytest.fixture
def repo(tmp_path, monkeypatch):
    t = tmp_path / "tests"
    t.mkdir()
    for i in range(iv.GATE_PARALLEL_MIN_FILES):
        (t / f"test_f{i}.py").write_text(f"def test_a():\n    assert {i} != 7\n\n\ndef test_b():\n    pass\n", encoding="utf-8")
    monkeypatch.delenv("ORCA_GATE_WORKERS", raising=False)
    monkeypatch.setattr(iv.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 40, "free_gb": 20, "phys_free_gb": 8})
    monkeypatch.setattr(importlib.util, "find_spec", lambda n, *a: object())
    return tmp_path


def test_three_by_default_and_serial_when_not_safe(repo, monkeypatch):
    # 12-14 사용자 «쓰레드도 80프로까지» (6f5c90de): 기본 = 고정 3 이 아니라 CPU 동적 예산 (_gate_cpu_budget) — 예산 값을 고정해 나머지 규칙 검증
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (3, "시험 고정"))
    assert iv._gate_workers(repo, ["tests"]) == 3
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (7, "시험 고정"))
    assert iv._gate_workers(repo, ["tests"]) == 7                               # 기본 = 동적 예산 그대로
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (3, "시험 고정"))
    assert iv._gate_workers(repo, ["tests/test_f1.py"]) == 0                    # 작은 묶음
    for v, want in (("0", 0), ("1", 0), ("2", 2), ("abc", 3), ("-4", 0), ("99", 4)):
        monkeypatch.setenv("ORCA_GATE_WORKERS", v)
        assert iv._gate_workers(repo, ["tests"]) == want, v
    monkeypatch.delenv("ORCA_GATE_WORKERS")
    for cm in ({"percent": 85, "phys_free_gb": 8}, {"percent": 40, "phys_free_gb": 1}, {}, {"percent": None, "phys_free_gb": 8}):
        monkeypatch.setattr(sb, "commit_memory", lambda cm=cm: cm)
        assert iv._gate_workers(repo, ["tests"]) == 0, cm
    monkeypatch.setattr(sb, "commit_memory", lambda: {"percent": 40, "phys_free_gb": 8})
    monkeypatch.setattr(importlib.util, "find_spec", lambda n, *a: None)        # 병렬 도구 없는 PC
    assert iv._gate_workers(repo, ["tests"]) == 0


def test_parallel_finds_the_same_failure_as_serial(repo, monkeypatch):
    monkeypatch.undo()
    if importlib.util.find_spec("xdist") is None:
        pytest.skip("병렬 도구 없음 — 이 PC 는 직렬")
    got = {}
    for n in (0, 3):
        monkeypatch.setattr(iv, "_gate_workers", lambda *a, n=n: n)
        fails, summary, rc = iv._pytest_failures(repo, ["tests"], 120)
        got[n] = (fails, rc, "1 failed" in summary and f"{iv.GATE_PARALLEL_MIN_FILES * 2 - 1} passed" in summary)
    assert got[0] == got[3] == ({"tests/test_f7.py::test_a"}, 1, True), got
