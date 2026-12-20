"""R375 831987ac (12-20 검토 407b9507 반례 후보): 예약 행 수치 경계 — ct=±inf · bool/분수 PID·workers · 변환 OverflowError.

계약: 살아 있는(정수 PID 로 식별되는) 프로세스의 예약이 손상 = -1 UNKNOWN (합계 0 으로 읽지 않음) ·
식별 불가 쓰레기(bool·분수·비정수 PID)·죽은 프로세스·PID 재사용(생성 시각 유한값 차이) = 종전대로 건너뜀 · 함수 밖으로 예외 X."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402

LIVE = 424242


def _resv(tmp_path, monkeypatch, entries, alive=True, ct_now=1.0):
    import psutil
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    (tmp_path / "gate-reservations.json").write_text(json.dumps(entries), encoding="utf-8")   # inf → Infinity (json 기본 허용)
    monkeypatch.setattr(psutil, "pid_exists", lambda pid: alive)

    class P:
        def __init__(self, pid):
            if not alive:
                raise psutil.NoSuchProcess(pid)
            self.pid = pid

        def create_time(self):
            return ct_now

        def parents(self):
            return []
    monkeypatch.setattr(psutil, "Process", lambda pid=None: P(pid if pid is not None else 1))


@pytest.mark.parametrize("ct", [float("inf"), float("-inf")])
def test_live_row_infinite_ct_is_unknown_not_skipped(tmp_path, monkeypatch, ct):
    _resv(tmp_path, monkeypatch, {"a": {"pid": LIVE, "ct": ct, "workers": 4}})
    tot, why = iv._gate_other_reserved()
    assert tot == -1 and "UNKNOWN" in why, (tot, why)
    assert iv._live_reservations() is None


@pytest.mark.parametrize("w", [True, 2.5, float("inf"), "3.5", -1])
def test_live_row_bad_workers_is_unknown(tmp_path, monkeypatch, w):
    _resv(tmp_path, monkeypatch, {"a": {"pid": LIVE, "ct": 1.0, "workers": w}})
    tot, why = iv._gate_other_reserved()
    assert tot == -1 and "UNKNOWN" in why, (w, tot, why)


@pytest.mark.parametrize("pid", [True, 424242.5, float("inf"), "424242.5", 2 ** 70])
def test_unidentifiable_pid_is_junk_skipped_without_exception(tmp_path, monkeypatch, pid):
    _resv(tmp_path, monkeypatch, {"a": {"pid": pid, "ct": 1.0, "workers": 4}})
    assert iv._gate_other_reserved() == (0, "")
    assert iv._live_reservations() == []


def test_integral_float_pid_still_counted(tmp_path, monkeypatch):
    _resv(tmp_path, monkeypatch, {"a": {"pid": float(LIVE), "ct": 1.0, "workers": 3}})
    assert iv._gate_other_reserved()[0] == 3


def test_pid_reuse_finite_ct_mismatch_still_skipped(tmp_path, monkeypatch):
    _resv(tmp_path, monkeypatch, {"a": {"pid": LIVE, "ct": 1.0, "workers": 4}}, ct_now=500.0)
    assert iv._gate_other_reserved() == (0, "")


def test_dead_process_inf_ct_still_skipped(tmp_path, monkeypatch):
    _resv(tmp_path, monkeypatch, {"a": {"pid": LIVE, "ct": float("inf"), "workers": 4}}, alive=False)
    assert iv._gate_other_reserved() == (0, "")
