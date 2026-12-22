"""R375 ce4fcf09 후속 (12-22 실측): 게이트 예약 표에 죽은 행이 지워지지 않고 쌓임.
운영 파일 25행 = 죽은 PID 22 · PID 재사용 1(생성 시각 불일치) · 살아 있는 2 — 합계 계산은 살아 있는 행만 세지만
강제 종료·시간 초과로 _gate_release 를 못 거친 행이 영구히 남아 PID 재사용 때마다 조회 비용·오판 여지를 키움.
_gate_reserve(잠금 안)가 쓸 때 «확실히 죽은» 행(PID 없음·생성 시각 불일치)만 지운다.
살아 있는 행·형식이 깨진 행·조회 거부(살아 있을 수 있음)는 그대로 둔다 (예약 누락 방지 · UNKNOWN 경계 보존)."""
from __future__ import annotations

import json
import subprocess
import sys
import time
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
    iv._LAST_GATE_WORKERS.clear()
    yield tmp_path
    iv._LAST_GATE_WORKERS.clear()


def _dead_pid() -> int:
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    for _ in range(50):
        if not psutil.pid_exists(p.pid):
            return p.pid
        time.sleep(0.05)
    pytest.skip("종료한 PID 가 아직 보임")


def test_reserve_prunes_dead_and_reused_rows_only(tmp_path):
    live = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        lct = psutil.Process(live.pid).create_time()
        dead = _dead_pid()
        tbl = {
            str(dead): {"pid": dead, "ct": 1.0, "workers": 3, "kind": "gate"},
            str(live.pid): {"pid": live.pid, "ct": lct, "workers": 2, "kind": "pytest"},
            "reused": {"pid": live.pid, "ct": lct - 1000.0, "workers": 4, "kind": "gate"},   # 같은 PID · 다른 생성 시각 = 재사용
            "bad": {"pid": "x", "workers": 1},                                                 # 형식 손상 = 종전 계약대로 보존
        }
        f = tmp_path / "gate-reservations.json"
        f.write_text(json.dumps(tbl), encoding="utf-8")
        with iv._GateResvLock(wait=5.0):
            assert iv._gate_reserve(1) is True
        out = json.loads(f.read_text(encoding="utf-8"))
        assert str(dead) not in out and "reused" not in out
        assert str(live.pid) in out and "bad" in out and str(iv.os.getpid()) in out
        assert iv._gate_other_reserved()[0] == 2                     # 합계는 종전과 같음 (살아 있는 행만)
    finally:
        live.kill()
        live.wait()


def test_reserve_keeps_rows_when_lookup_denied(tmp_path, monkeypatch):
    """조회 거부(AccessDenied) = 살아 있을 수 있음 → 지우지 않는다."""
    f = tmp_path / "gate-reservations.json"
    f.write_text(json.dumps({"77": {"pid": 77, "ct": 5.0, "workers": 2, "kind": "gate"}}), encoding="utf-8")
    real = psutil.Process

    class Denied:
        def __init__(self, pid=None):
            if pid == 77:
                raise psutil.AccessDenied(pid)
            self._p = real(pid) if pid is not None else real()

        def __getattr__(self, a):
            return getattr(self._p, a)

    monkeypatch.setattr(psutil, "pid_exists", lambda p: True)
    monkeypatch.setattr(psutil, "Process", Denied)
    with iv._GateResvLock(wait=5.0):
        assert iv._gate_reserve(1) is True
    assert "77" in json.loads(f.read_text(encoding="utf-8"))
