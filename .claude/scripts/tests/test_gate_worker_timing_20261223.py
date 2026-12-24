"""12-23 711faa90·24c25790 계측 잔여: xdist 일꾼별 수집 완료 시각(worker_collection_sec) · pytest 마지막 단계 시각(unconfigure_sec)
을 게이트 기록에 남긴다 (기존 collection_sec·session_sec 불변 · 임시 시험 묶음 + 자식 pytest · 운영 파일 미접촉)."""
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("xdist")
_H = Path(__file__).resolve().parent / "test_xdist_gate_hardening_20261222.py"
_spec = importlib.util.spec_from_file_location("xgh", _H)
xgh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(xgh)


def test_xdist_records_per_worker_collection_and_unconfigure(tmp_path, monkeypatch):
    failed, summary, rc, cmd, ev = xgh._gate_run(monkeypatch, xgh._project(tmp_path, crash=False), workers=2)
    assert rc == 0, summary
    wc = ev.get("worker_collection_sec")
    assert isinstance(wc, dict) and len(wc) == 2, wc                       # 일꾼 2개 각각
    assert all(0 <= v <= ev["session_sec"] for v in wc.values()), (wc, ev["session_sec"])
    assert max(wc.values()) == pytest.approx(ev["collection_sec"], abs=0.05)   # 기존 값 = 마지막 일꾼 (불변)
    assert isinstance(ev.get("unconfigure_sec"), (int, float)) and ev["unconfigure_sec"] >= ev["session_sec"], ev


def test_serial_run_unconfigure_recorded(tmp_path, monkeypatch):
    failed, summary, rc, cmd, ev = xgh._gate_run(monkeypatch, xgh._project(tmp_path, crash=False), workers=0)
    assert rc == 0, summary
    assert ev.get("worker_collection_sec") in ({}, None)                   # 직렬 = 일꾼 없음
    assert isinstance(ev.get("unconfigure_sec"), (int, float)) and ev["unconfigure_sec"] >= ev["session_sec"], ev
