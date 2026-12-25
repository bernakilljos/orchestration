"""R375#6 (12-25 CI 실측): Linux 3.11~3.14 참고 단계에 숨은 실패
test_51067034_resv_fairness_20261220.py::test_dead_lock_waiter_proceeds_after_other_reservation_holder_dies (assert None == 0).
원인: _live_reservations 는 pid + 생성 시각만 맞으면 살아 있다고 본다 → 리눅스에서 죽었지만 거둬지지 않은 프로세스(좀비)는
생성 시각 조회가 그대로 되어 «살아 있는 예약» 으로 남고, 대기자가 상한까지 기다린 뒤 None. Windows 는 좀비가 없어 통과.
보완: 좀비 상태 = 죽은 예약. 실제 리눅스 없이도 돌도록 psutil 상태값을 주입. 각 단언의 기대값은 하나."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import psutil
import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import independent_verifier as iv  # noqa: E402


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    yield tmp_path


@pytest.fixture
def proc():
    p = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(120)"],
                         creationflags=0x08000000 if os.name == "nt" else 0)
    yield p
    p.kill()
    p.wait()


def _book(tmp_path, p):
    ct = psutil.Process(p.pid).create_time()
    (tmp_path / "gate-reservations.json").write_text(
        json.dumps({"other": {"pid": p.pid, "ct": ct, "workers": 3}}), encoding="utf-8")


def test_zombie_reservation_is_dead(tmp_path, monkeypatch, proc):
    _book(tmp_path, proc)
    real = psutil.Process.status
    monkeypatch.setattr(psutil.Process, "status",
                        lambda self: psutil.STATUS_ZOMBIE if self.pid == proc.pid else real(self))
    assert iv._gate_other_reserved() == (0, "")


def test_running_reservation_still_counted(tmp_path, proc):
    _book(tmp_path, proc)
    assert iv._gate_other_reserved()[0] == 3


def test_status_query_denied_is_unknown_not_zero(tmp_path, monkeypatch, proc):
    """상태 조회 거부 = 살아 있는 예약 누락 방지 (종전 20fd33ee 계약: 조회 거부 = UNKNOWN)."""
    _book(tmp_path, proc)
    real = psutil.Process.status

    def deny(self):
        if self.pid == proc.pid:
            raise psutil.AccessDenied(self.pid)
        return real(self)
    monkeypatch.setattr(psutil.Process, "status", deny)
    assert iv._live_reservations() is None


@pytest.mark.skipif(os.name == "nt", reason="좀비는 POSIX 전용")
def test_real_zombie_on_posix(tmp_path):
    p = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(120)"])
    _book(tmp_path, p)
    p.kill()
    try:
        import time
        time.sleep(0.3)                     # 거두지 않음 = 좀비
        assert iv._gate_other_reserved() == (0, "")
    finally:
        p.wait()
