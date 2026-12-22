"""12-22 재현: 관제 화면이 3초마다 /api/state 를 앞 요청 완료와 무관하게 다시 부르고(setInterval) 서버는 요청마다 snapshot() 을
동시에 계산 → 부하 중 snapshot 3~14초(실측) 가 겹쳐 쌓여 첫 화면이 30초 넘게 안 뜸 (브라우저 시험 3회 중 2회 실패).
기대: ① 서버는 동시에 들어온 상태 요청을 계산 1개로 합친다 ② 화면은 앞 요청이 끝나기 전 새 요청을 보내지 않는다.
WC_SRC 로 다른 판(HEAD 사본)을 불러 역검증."""
import importlib.util
import json
import os
import threading
import time
import urllib.request
from pathlib import Path

import pytest

SCRIPT = Path(os.environ.get("WC_SRC") or Path(__file__).resolve().parents[1] / "web-control.py")


@pytest.fixture
def wc(tmp_path, monkeypatch):
    for d in (".claude/state", ".claude/logs", ".ai-collab"):
        (tmp_path / d).mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("wc_overlap_under_test", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.ROOT, m.STATE = tmp_path, tmp_path / ".claude" / "state"
    m.SERVER_FILE = m.STATE / "web-control.json"
    return m


def _serve(m):
    srv = m._Srv(("127.0.0.1", 0), m._H)
    srv.token, srv.last_hit, srv.rid = "tok", time.time(), None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _slow_snapshot(m, delay, box):
    lock = threading.Lock()

    def snap(*a, **k):
        with lock:
            box["cur"] += 1
            box["max"] = max(box["max"], box["cur"])
            box["calls"] += 1
        time.sleep(delay)
        with lock:
            box["cur"] -= 1
        return {"n": box["calls"]}
    m.snapshot = snap


def test_concurrent_state_requests_share_one_computation(wc):
    box = {"cur": 0, "max": 0, "calls": 0}
    _slow_snapshot(wc, 1.0, box)
    srv = _serve(wc)
    url = f"http://127.0.0.1:{srv.server_address[1]}/api/state?t=tok"
    out = []

    def get():
        with urllib.request.urlopen(url, timeout=30) as r:
            out.append((r.status, json.loads(r.read())))
    try:
        ths = [threading.Thread(target=get) for _ in range(5)]
        for t in ths:
            t.start()
            time.sleep(0.05)
        for t in ths:
            t.join(30)
    finally:
        srv.shutdown()
    assert len(out) == 5 and all(s == 200 for s, _ in out)
    assert box["max"] == 1, f"snapshot 동시 계산 {box['max']}개"
    assert box["calls"] <= 2, f"요청 5개에 계산 {box['calls']}회 (합쳐지지 않음)"


def test_page_never_overlaps_state_requests(wc):
    pw = pytest.importorskip("playwright.sync_api")
    box = {"cur": 0, "max": 0, "calls": 0}
    _slow_snapshot(wc, 4.0, box)          # 화면 주기(3초)보다 긴 응답
    srv = _serve(wc)
    inflight, peak = [0], [0]
    try:
        with pw.sync_playwright() as p:
            try:
                b = p.chromium.launch(headless=True)
            except Exception as e:  # noqa: BLE001
                pytest.skip(f"브라우저 없음: {type(e).__name__}")
            pg = b.new_page()

            def on_req(r):
                if "/api/state" in r.url:
                    inflight[0] += 1
                    peak[0] = max(peak[0], inflight[0])

            def on_done(r):
                if "/api/state" in r.url:
                    inflight[0] -= 1
            pg.on("request", on_req)
            pg.on("requestfinished", on_done)
            pg.on("requestfailed", on_done)
            pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/?t=tok")
            pg.wait_for_timeout(10000)
            b.close()
    finally:
        srv.shutdown()
    assert peak[0] == 1, f"화면이 상태 요청을 {peak[0]}개 겹쳐 보냄"
