"""R375 c5b529f1 (12-19): 게이트 일꾼 수 CPU 부하 = 0.5초 표본 gate_cpu_samples 번의 중앙값 · 정책 없음·오류 = 1번(종전).
실측 근거: 같은 부하(바쁜 프로세스 4)에서 0.5초 표본 1번이면 일꾼 2·3·4·3 진동."""
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402


def _fake(monkeypatch, seq, policy):
    calls = []
    ps = types.ModuleType("psutil")
    ps.Error = Exception

    class P:
        def cpu_affinity(self):
            return list(range(10))
    ps.Process = P
    it = iter(seq)

    def cpu_percent(interval=None):
        calls.append(interval)
        return next(it)
    ps.cpu_percent = cpu_percent
    monkeypatch.setitem(sys.modules, "psutil", ps)
    monkeypatch.setattr(iv, "_gate_avail_threads", lambda: 10)
    monkeypatch.setattr(iv, "_gate_policy", lambda: policy)
    return calls


def test_median_of_samples_removes_single_spike(monkeypatch):
    calls = _fake(monkeypatch, [10.0, 70.0, 20.0], {"gate_cpu_target_pct": 80, "gate_cpu_samples": 3})
    n, why = iv._gate_cpu_budget()
    assert len(calls) == 3 and "현재 부하 20%" in why and n == 6      # 10×(80−20)/100 · 튀는 70 무시


@pytest.mark.parametrize("bad", [None, 0, 10, "x", 1])
def test_missing_or_bad_policy_keeps_single_sample(monkeypatch, bad):
    pol = {"gate_cpu_target_pct": 80}
    if bad is not None:
        pol["gate_cpu_samples"] = bad
    calls = _fake(monkeypatch, [70.0, 10.0, 10.0], pol)
    n, why = iv._gate_cpu_budget()
    assert len(calls) == 1 and "현재 부하 70%" in why and n == 1      # 종전 동작 그대로


def test_failing_sample_falls_back_unknown(monkeypatch):
    calls = _fake(monkeypatch, [10.0], {"gate_cpu_target_pct": 80, "gate_cpu_samples": 3})   # 두 번째 표본에서 StopIteration
    n, why = iv._gate_cpu_budget()
    assert "[UNKNOWN]" in why and len(calls) == 2
