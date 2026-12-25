"""12-26 결함 점검 영역 3: 무거운 시험 전 메모리 대기(_wait_memory_for_heavy)가
판정 모듈을 못 불러오면 기록 없이 None 을 돌려 «측정 불가» 와 구분되지 않던 것 → 같은 «측정 불가» 기록을 남긴다."""
import builtins
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402


def test_import_failure_records_unmeasured(monkeypatch):
    real = builtins.__import__

    def fake(name, *a, **k):
        if name == "repair_sandbox":
            raise ImportError("시험용 불러오기 실패")
        return real(name, *a, **k)

    monkeypatch.delitem(sys.modules, "repair_sandbox", raising=False)
    monkeypatch.setattr(builtins, "__import__", fake)
    res = {}
    assert iv._wait_memory_for_heavy(res) is None          # 측정 불가는 막지 않는다 (기존 계약)
    assert str(res.get("memory_wait", "")).startswith("측정 불가")
    assert "시험용 불러오기 실패" in res["memory_wait"]
