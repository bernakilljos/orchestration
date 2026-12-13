"""aa1fc0d9 P0 ROADMAP-EXECUTION-LINK: 외부 정식 요청(R791~R803)이 원장 명시 연결([R791] → R804)돼 있어도
state.requests 에 없어 열린 큐·실행 후보·배정에 한 번도 오르지 못하던 것 (실측 12-14: 13/13 미등록 · 원장 하위 항목 0).
+ 번호 충돌: 로컬 자동 번호 원장 R791(사용자 프롬프트)과 협업 R791 이 섞이면 안 됨."""
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "ai-collab-report.py"


@pytest.fixture()
def acr(monkeypatch):
    spec = importlib.util.spec_from_file_location("acr_link_aa1f", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _ledger(*reqs):
    return {"requests": list(reqs)}


def test_explicit_link_maps_to_collab_id_and_collision_skipped(acr, monkeypatch):
    led = _ledger(
        {"id": "R791", "desc": "로컬 사용자 프롬프트 (자동 번호)", "status": "pending", "verification": "PARTIAL",
         "items": [{"i": 1, "text": "다른 일", "state": "open", "owner": "claude"}]},
        {"id": "R804", "desc": "[R791] Q01 — 성능", "status": "verified", "verification": "PARTIAL",
         "items": [{"i": 1, "text": "P0 R791 Q01 실측", "state": "open", "owner": "claude"}]})
    st = {"requests": {"R791": {"linked": {"ledger_id": "R804", "blob": "b" * 40, "items_open": 1}, "status": "PARTIAL"}}}
    monkeypatch.setattr(acr, "_load", lambda path, default: led)
    monkeypatch.setattr(acr, "_state", lambda: st)
    q = acr._open_queue()
    assert [(rid, [x["text"] for x in items]) for rid, _s, items, _u in q] == [("R791", ["P0 R791 Q01 실측"])]


def test_unlinked_request_not_in_queue(acr, monkeypatch):
    """연결 기록이 없으면 종전대로 (명시 연결만으로 큐에 오르지 않음 · 수신 등록은 link 명령으로만)."""
    led = _ledger({"id": "R804", "desc": "[R791] Q01", "status": "verified", "verification": "PARTIAL",
                   "items": [{"i": 1, "text": "P0 x", "state": "open", "owner": "claude"}]})
    monkeypatch.setattr(acr, "_load", lambda path, default: led)
    monkeypatch.setattr(acr, "_state", lambda: {"requests": {}})
    assert acr._open_queue() == []


def test_linked_item_priority_from_text(acr):
    """항목 글의 P<n> 순위 — 명시 연결 실행 과제가 순위 10 에 묻혀 runnable 상위에 못 들던 것."""
    q = [("R791", "PARTIAL", [{"i": 1, "text": "P0 R791 Q01", "owner": "claude"}], False),
         ("R798", "PARTIAL", [{"i": 1, "text": "R798 Q08 선행 의존", "owner": "claude"}], False)]
    c = acr._candidates(q, [])
    assert [x[1] for x in c] == ["R791#1", "R798#1"] and c[0][0][0] == 0 and c[1][0][0] == 10


def test_link_requires_single_explicit_and_open_items(acr, monkeypatch, capsys):
    monkeypatch.setattr(acr, "_remote_ref", lambda: "origin/main")
    monkeypatch.setattr(acr, "_git", lambda *a: "c" * 40)
    saved = {}
    monkeypatch.setattr(acr, "_state", lambda: {"requests": {}})
    monkeypatch.setattr(acr, "_save_state", lambda st: saved.update(st))
    monkeypatch.setattr(acr, "_load", lambda p, d: _ledger({"id": "R804", "desc": "[R791] a", "items": []},
                                                              {"id": "R805", "desc": "[R791] b", "items": []}))
    assert acr.cmd_link("R791") == 2 and "2건" in capsys.readouterr().err            # 명시 연결 중복 = 모호 → 거부
    monkeypatch.setattr(acr, "_load", lambda p, d: _ledger({"id": "R804", "desc": "[R791] a", "items": []}))
    assert acr.cmd_link("R791") == 2 and "열린 하위 항목 0" in capsys.readouterr().err
    monkeypatch.setattr(acr, "_load", lambda p, d: _ledger({"id": "R804", "desc": "[R791] a", "verification": "PARTIAL",
                                                              "items": [{"i": 1, "text": "x", "state": "open"}]}))
    assert acr.cmd_link("R791") == 0
    assert saved["requests"]["R791"]["linked"]["ledger_id"] == "R804" and "head_commit" not in saved["requests"]["R791"]


def test_link_remote_lookup_failure_is_unknown(acr, monkeypatch, capsys):
    monkeypatch.setattr(acr, "_remote_ref", lambda: "")
    assert acr.cmd_link("R791") == 4 and "UNKNOWN" in capsys.readouterr().err
