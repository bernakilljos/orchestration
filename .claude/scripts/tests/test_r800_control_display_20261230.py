"""12-30 R800: 관제 화면 독립 평가에서 나온 결함 — 모르는 것을 «없음·대기» 로 읽히게 적지 않는다."""
import importlib.util
import os
from pathlib import Path

import pytest

SRC = Path(os.environ.get("WC_SRC") or Path(__file__).resolve().parents[1] / "web-control.py")
spec = importlib.util.spec_from_file_location("wc_r800", SRC)
wc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wc)


@pytest.fixture(scope="module")
def page():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as p:
        try:
            b = p.chromium.launch(headless=True)
        except Exception as e:  # noqa: BLE001 — 브라우저가 없는 환경
            pytest.skip(f"브라우저 없음: {str(e)[:80]}")
        yield b
        b.close()


def _state(level, known):
    return {"kit_head": "abc", "at": "2026-12-30T00:00:00+00:00", "request": None, "note": "시험", "stages": [], "topology":
            {"nodes": [{"id": "orch", "label": "가", "state": "완료", "detail": "", "observed": True}, {"id": "pc", "label": "나", "state": "미측정", "detail": "", "observed": False}],
             "edges": [{"from": "pc", "to": "orch", "label": "실행", "state": "unknown"}]}, "closure": None, "progress": None, "ledger_open": 0,
            "agents": {"known": known, "running": [], "recent": []}, "gate": {"running": [], "last_kind": "-", "last_tree": "-", "last_at": None, "runs": None},
            "resources": {"age_s": None, "hw": "미측정", "commit": "1/2GB (50%)", "admission": {"level": level, "max_parallel": 1, "task_est_gb": 1, "reason": "1.2GB 필요"}, "procs": 1},
            "fleet": {"policy": {"head": "미측정", "at": None}, "pcs": []}, "collab": [], "propagation": {"targets": []}, "events": [], "next": {"runnable": []}, "close_allowed": False}


def _render(browser, state, width):
    pg = browser.new_page(viewport={"width": width, "height": 800})
    pg.route("**/api/state*", lambda r: r.fulfill(json=state))
    pg.route("http://control.test/", lambda r: r.fulfill(body=wc.PAGE, content_type="text/html"))
    pg.goto("http://control.test/")
    pg.wait_for_function("document.getElementById('ag').innerText.length>0")
    pg.wait_for_function("document.getElementById('res').innerText.length>0")
    return pg


def test_unknown_agent_is_not_shown_as_none(page):
    assert "실행 중인 Agent 없음" not in _render(page, _state("normal", False), 1200).inner_text("#ag")
    assert "실행 중인 Agent 없음" in _render(page, _state("normal", True), 1200).inner_text("#ag")


@pytest.mark.parametrize("level,waits", [("normal", False), ("constrained", True), ("blocked", True)])
def test_wait_reason_only_when_waiting(page, level, waits):
    assert ("대기 이유" in _render(page, _state(level, True), 1200).inner_text("#res")) is waits


def test_narrow_topology_text_is_readable(page):
    pg = _render(page, _state("normal", True), 390)
    assert pg.evaluate("(()=>{const t=document.querySelector('.tw-n text');return t.getBoundingClientRect().height})()") >= 11
    assert pg.evaluate("document.documentElement.scrollWidth<=innerWidth")
