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


# ── 3D+ (2027-01-01 사용자 지시): 가려지면 멈추고, 메모리가 부족하면 움직임 없이 그린다 ──
def _plus(browser, level="normal", **kw):
    pg = browser.new_page(viewport={"width": 1400, "height": 900}, **kw)
    pg.add_init_script("localStorage.setItem('twMode','3d+')")
    st = _state(level, True)
    st["topology"]["nodes"][0]["state"] = "진행 중"
    st["topology"]["nodes"][1]["observed"] = True
    st["topology"]["edges"][0]["state"] = "active"                              # 캐릭터와 연결선이 모두 움직이는 상태
    pg.route("**/api/state*", lambda r: r.fulfill(json=st))
    pg.route("http://control.test/", lambda r: r.fulfill(body=wc.PAGE, content_type="text/html"))
    pg.goto("http://control.test/")
    pg.wait_for_selector("#twin svg.p3")
    return pg


_RUN = "document.getAnimations().filter(a=>a.playState==='running'&&a.effect.target.closest('#twin')).length"


def test_plus_stops_while_hidden_and_resumes(page):
    pg = _plus(page)
    before = pg.evaluate(_RUN)
    hide = "(v=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>v});document.dispatchEvent(new Event('visibilitychange'))})"
    pg.evaluate(f"{hide}(true)")
    stopped = pg.evaluate(_RUN)
    pg.evaluate(f"{hide}(false)")
    assert before >= 2 and stopped == 0 and pg.evaluate(_RUN) == before
    assert pg.evaluate("document.querySelectorAll('#twin animateMotion').length") == 0   # 클래스로 멈출 수 없는 움직임은 쓰지 않는다


@pytest.mark.parametrize("level", ["constrained", "blocked"])
def test_plus_is_still_when_memory_is_short(page, level):
    pg = _plus(page, level)
    assert pg.evaluate(_RUN) == 0 and "움직임을 껐습니다" in pg.inner_text("#twc")


def test_plus_respects_reduced_motion(page):
    assert _plus(page, reduced_motion="reduce").evaluate(_RUN) == 0


def test_leaving_plus_leaves_no_animation_or_legend(page):
    pg = _plus(page)
    pg.click("#tw2b")
    assert pg.evaluate("document.querySelectorAll('#twin .wh').length") == 0 and not pg.is_visible("#twc")
    assert pg.evaluate("document.getAnimations().filter(a=>a.effect.target.closest('.wh')).length") == 0


def test_switching_views_opens_no_tab_and_asks_no_state(page):
    pg = _plus(page)
    pg.wait_for_function("document.getElementById('res').innerText.length>0")
    seen = []
    pg.context.on("page", lambda x: seen.append("tab"))
    pg.evaluate("(()=>{const f=window.fetch;window.asked=0;window.fetch=(...a)=>{window.asked++;return f(...a)}})()")
    for _ in range(10):
        pg.evaluate("['tw2b','tw3b','tw3p'].forEach(i=>document.getElementById(i).click())")
    assert seen == [] and pg.evaluate("window.asked") <= 1                      # 주기 조회 1번은 겹칠 수 있다
    assert pg.evaluate("localStorage.getItem('twMode')") == "3d+" and pg.evaluate("document.querySelectorAll('#twin svg').length") == 1


def test_plus_stops_when_updates_fail_and_resumes(page):
    pg = _plus(page)
    before = pg.evaluate(_RUN)
    pg.route("**/api/state*", lambda r: r.fulfill(status=503, json={"error": "x"}))
    pg.evaluate("tick()")
    pg.wait_for_function("document.getElementById('head').innerText.includes('갱신 실패')")
    stopped = pg.evaluate(_RUN)
    pg.unroute("**/api/state*")
    st = _state("normal", True)
    pg.route("**/api/state*", lambda r: r.fulfill(json=st))
    pg.evaluate("tick()")
    pg.wait_for_function("!document.getElementById('head').innerText.includes('갱신 실패')")
    assert before > 0 and stopped == 0 and not pg.evaluate("document.querySelector('#twin svg').classList.contains('still')")


@pytest.mark.parametrize("read,word", [(False, "읽지 못함"), (True, "0건")])
def test_unreadable_ledgers_are_not_shown_as_zero(page, read, word):
    st = _state("normal", True)
    st["ledger_read"] = st["next"]["read"] = read
    pg = _render(page, st, 1280)
    assert word in pg.evaluate("[...document.querySelectorAll('dt')].find(e=>e.textContent==='열린 요청').nextSibling.textContent")
    assert ("읽지 못함" in pg.inner_text("#nxt")) is (not read)


@pytest.mark.parametrize("read", [False, True])
def test_unreadable_ledgers_are_not_shown_as_none(page, read):
    """보여 줄 요청이 없을 때: 원장을 읽었으면 «없음», 못 읽었으면 «미측정»."""
    st = _state("normal", True)
    st.update(request=None, progress=None, stages=[], collab=[], ledger_read=read)
    st["next"]["read"] = read
    pg = _render(page, st, 1280)
    dd = "k=>[...document.querySelectorAll('dt')].find(e=>e.textContent===k).nextSibling.textContent"
    got = [pg.inner_text("#flow"), pg.inner_text("#col"), pg.evaluate(dd, "하위 요구"), pg.evaluate(dd, "검증")]
    assert [("없음" in x, "미측정" in x) for x in got] == [(read, not read)] * 4, got


def test_plus_drawn_while_updates_fail_is_fully_visible(page):
    pg = _plus(page)
    pg.evaluate("(()=>{failHead();const t=JSON.parse(JSON.stringify(twLast));t.nodes.forEach(n=>{if(n.id==='orch')n.state='대기'});twin(t)})()")
    assert pg.evaluate("[...document.querySelectorAll('#twin .q-rest .wm')].map(e=>getComputedStyle(e).opacity)") and \
        pg.evaluate("[...document.querySelectorAll('#twin .wh .wm')].every(e=>getComputedStyle(e).opacity==='1')") and pg.evaluate(_RUN) == 0
