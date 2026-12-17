# -*- coding: utf-8 -*-
"""Stop 검사가 오래 걸리면 멈춘 위치를 남기고, 정상이면 아무것도 쓰지 않는다 (판정값은 그대로)."""
import importlib.util
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _mod(tmp_path):
    spec = importlib.util.spec_from_file_location("rl_slow", ROOT / ".claude/scripts/request-ledger.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.ROOT = tmp_path
    return m


def _stuck_here():
    time.sleep(0.6)
    return 2


def test_slow_gate_leaves_location_and_keeps_verdict(tmp_path):
    m = _mod(tmp_path)
    assert m._with_slow_trace(_stuck_here, 0.1) == 2
    text = (tmp_path / ".claude/logs/stop-gate-slow.log").read_text(encoding="utf-8")
    assert "_stuck_here" in text and "0.1초 초과" in text


def test_fast_gate_writes_nothing(tmp_path):
    m = _mod(tmp_path)
    assert m._with_slow_trace(lambda: 0, 0.2) == 0
    time.sleep(0.4)
    assert not (tmp_path / ".claude/logs/stop-gate-slow.log").exists()
