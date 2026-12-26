"""12-26 결함 점검 영역4: web-control serve 가 31시간 살아 있음 (부모 죽음 · 유휴 종료 코드 있음).
원인 = 사용자 지시마다 open_control 이 서버 생존을 /health 로 확인하는데 그 확인이 last_hit 를 갱신 → 탭이 없어도 영영 유휴가 안 됨.
계약: /health 확인만으로는 유휴 시각이 늘지 않는다 (토큰이 있는 탭·API 조회만 활동)."""
import importlib.util
import json
import threading
import time
import urllib.request
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
SCRIPT = KIT / ".claude" / "scripts" / "web-control.py"


@pytest.fixture
def wc(tmp_path, monkeypatch):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("wc_health_idle", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.ROOT = tmp_path
    m.STATE = tmp_path / ".claude" / "state"
    m.SERVER_FILE = m.STATE / "web-control.json"
    return m


def _start(wc, idle):
    wc.IDLE_S = idle
    t = threading.Thread(target=wc.serve, daemon=True)
    t.start()
    for _ in range(100):
        if wc.SERVER_FILE.exists():
            break
        time.sleep(0.05)
    return t, json.loads(wc.SERVER_FILE.read_text())


def test_health_probe_alone_does_not_keep_server_alive(wc):
    t, info = _start(wc, 1)
    deadline = time.time() + 8
    while t.is_alive() and time.time() < deadline:
        wc._probe(info)                      # open_control 이 매 지시마다 하는 생존 확인
        time.sleep(0.3)
    assert not t.is_alive(), "/health 확인만 있는데 서버가 유휴 종료되지 않음 (last_hit 가 계속 갱신됨)"


def test_tab_api_request_still_counts_as_activity(wc):
    t, info = _start(wc, 3)
    deadline = time.time() + 7
    while time.time() < deadline:      # 탭 첫 화면(토큰 있음) — 무거운 /api/state 대신 같은 활동 경로 중 가벼운 것
        urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/?t={info['token']}", timeout=30).read()
        time.sleep(0.3)
    assert t.is_alive(), "탭 조회가 이어지는데 서버가 꺼짐"
    wc.IDLE_S = 0                                # 정리: 다음 점검에서 끈다
    t.join(timeout=35)


def test_server_gone_between_probe_and_open_restarts_before_opening(wc, monkeypatch):
    """12-26 설계 검증 5차 D8: 유휴가 지났지만 점검 전인 서버에 /health 가 성공 → 여는 사이 서버가 꺼져 죽은 탭.
    확인과 열기 사이에 서버가 내려간 상황(옛 포트 응답 없음)이면 새로 띄운 서버의 주소로 열어야 한다."""
    import socket
    s0 = socket.socket()
    s0.bind(("127.0.0.1", 0))
    dead_port = s0.getsockname()[1]
    s0.close()                                   # 아무도 듣지 않는 포트 = 이미 꺼진 서버
    wc.SERVER_FILE.write_text(json.dumps({"pid": 1, "port": dead_port, "token": "old"}), encoding="utf-8")
    monkeypatch.setattr(wc, "_pid_alive", lambda pid: True)
    real_probe = wc._probe
    monkeypatch.setattr(wc, "_probe", lambda info: {"ok": True, "tab_age": 1e9} if info.get("port") == dead_port else real_probe(info))
    started = []

    def fake_spawn(rid):
        started.append(_start(wc, 60))
    monkeypatch.setattr(wc, "_spawn_server", fake_spawn)
    opened = []
    r = wc.open_control(browser=lambda url: opened.append(url) or True, wait_s=5)
    assert r.get("ok") and opened and urllib.request.urlopen(opened[-1], timeout=2).status == 200, (r, opened)


def test_open_touch_does_not_extend_activity(wc):
    """12-26 설계 검증 8차 D9: 브라우저 열기 직전 확인(_touch)이 "/" 를 불러 last_hit 를 갱신 → 브라우저가 실패해도
    지시마다 수명이 늘었다. 열기 직전 확인은 짧은 유예만 주고 활동 시각은 늘리지 않는다."""
    wc.GRACE_S = 0.0
    t, info = _start(wc, 1)
    deadline = time.time() + 8
    while t.is_alive() and time.time() < deadline:
        assert wc._touch(info) is not False or not t.is_alive()   # 13차: None = 응답했지만 유예 없이 내려가는 중
        time.sleep(0.3)
    assert not t.is_alive(), "열기 직전 확인만 반복되는데 서버가 유휴 종료되지 않음"


def test_open_touch_gives_short_grace(wc):
    """유예 안에서는 유휴 시간이 지나도 꺼지지 않는다 (확인과 브라우저 첫 요청 사이 죽은 탭 방지 · 5차 D8 계약 유지)."""
    wc.GRACE_S = 4.0
    t, info = _start(wc, 1)
    time.sleep(0.3)
    assert wc._touch(info)
    time.sleep(2.5)                              # 활동 시각은 2.8초 전 > 유휴 1초 · 유예(4초) 안
    assert t.is_alive(), "유예 안인데 서버가 꺼짐"
    t.join(timeout=10)
    assert not t.is_alive(), "유예가 끝났는데 서버가 꺼지지 않음"


def test_frequent_touch_within_grace_does_not_keep_server_alive(wc):
    """12차 F3: 유예(GRACE_S)보다 짧은 간격으로 _touch 를 부르면 매번 유예가 늘어나 서버가 끝없이 살았다."""
    wc.GRACE_S = 2.0
    t, info = _start(wc, 1)
    deadline = time.time() + 12
    while t.is_alive() and time.time() < deadline:
        wc._touch(info)
        time.sleep(1.0)
    assert not t.is_alive(), "유예 안에서 touch 만 반복되는데 서버가 계속 살아 있음"


def test_touch_after_activity_following_earlier_grace_gives_new_grace(wc):
    """13차 결함 3: 앞 유예가 활동보다 늦게 끝났으면 끝나는 시각으로 판정해 새 유예 없이 True 를 돌려줬다 →
    브라우저를 여는 사이 서버가 꺼져 첫 요청 URLError. 활동 뒤 첫 확인은 새 유예를 줘야 한다."""
    wc.GRACE_S = 4.0
    t, info = _start(wc, 3)
    time.sleep(0.2)
    assert wc._touch(info) is True
    page = f"http://127.0.0.1:{info['port']}/?t={info['token']}"
    assert urllib.request.urlopen(page, timeout=2).status == 200      # 활동
    time.sleep(3.3)                                                    # 활동 뒤 유휴 시간 지남 · 앞 유예(4초)는 아직
    assert wc._touch(info) is True
    time.sleep(3.0)                                                    # 앞 유예(≈4.2초)도 끝나고 유휴 점검(3초 주기)이 지남 · 새 유예(≈7.5초) 안
    assert t.is_alive(), "새 유예를 받았다고 했는데 서버가 꺼짐"
    assert urllib.request.urlopen(page, timeout=2).status == 200


def test_touch_without_grace_reports_and_open_control_restarts(wc, monkeypatch):
    """유예를 이미 쓰고 활동도 없고 남은 수명이 짧으면 None(유예 없음)을 알리고 서버가 바로 내려간다 → open_control 은 새 서버로 연다."""
    wc.GRACE_S = 1.0
    t, info = _start(wc, 1)
    time.sleep(0.1)
    assert wc._touch(info) is True
    time.sleep(1.6)                                                    # 유예·유휴 모두 지남 (점검 주기 전)
    assert wc._touch(info) is None
    t.join(timeout=5)
    assert not t.is_alive(), "유예 없음 응답 뒤 서버가 내려가지 않음"
    started = []
    monkeypatch.setattr(wc, "_spawn_server", lambda rid: started.append(_start(wc, 60)))
    opened = []
    r = wc.open_control(browser=lambda url: opened.append(url) or True, wait_s=5)
    assert r.get("ok") and started and urllib.request.urlopen(opened[-1], timeout=2).status == 200, (r, opened)


def test_second_touch_without_grace_does_not_kill_first_callers_grace(wc):
    """14차 결함 6: A 가 받은 유예가 남아 있는데(GRACE_S/2 미만) B 의 /touch 가 grace=false 로 서버를 바로 꺼 A 의 첫 요청이 죽었다."""
    wc.GRACE_S = 4.0
    t, info = _start(wc, 1)
    time.sleep(0.1)
    assert wc._touch(info) is True                                     # A 유예 4초 (유휴 1초는 그사이 지나 남은 수명은 유예뿐)
    time.sleep(2.3)                                                    # A 유예 남은 1.7초 < GRACE_S/2
    out = {}
    assert wc._touch(info, out) is None and out.get("wait", 0) > 0     # B 는 유예 못 받음
    time.sleep(0.3)
    assert urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/?t={info['token']}", timeout=3).status == 200, "A 첫 요청이 죽음"
    assert t.is_alive()
    assert wc._touch(info) is True, "A 활동 뒤 B 가 다시 확인하면 새 유예를 받아야 함"
    wc.IDLE_S = 0
    t.join(timeout=35)



def test_unknown_pid_state_reuses_live_server_without_spawning(wc, monkeypatch):
    """15차 결함 16: 생존 확인 불가(_pid_alive None)를 죽음으로 봐 살아 있는 서버를 두고 새 서버를 띄웠다(고아 서버)."""
    t, info = _start(wc, 60)
    monkeypatch.setattr(wc, "_pid_alive", lambda pid: None)
    started = []
    monkeypatch.setattr(wc, "_spawn_server", lambda rid: started.append(1))
    opened = []
    r = wc.open_control(browser=lambda url: opened.append(url) or True, wait_s=3)
    assert r.get("ok") and not started and opened and f":{info['port']}/" in opened[-1], (r, started, opened)


def test_tab_opened_while_waiting_for_grace_is_not_opened_again(wc, monkeypatch):
    """15차 결함 14: 다른 호출자의 유예를 기다리는 사이 그 호출자가 탭을 열었으면 다시 열지 않는다 (탭 중복)."""
    wc.SERVER_FILE.write_text(json.dumps({"pid": 1, "port": 1, "token": "x"}), encoding="utf-8")
    monkeypatch.setattr(wc, "_pid_alive", lambda pid: True)
    calls = {"probe": 0, "touch": 0}

    def probe(info):
        calls["probe"] += 1
        return {"ok": True, "tab_age": 1e9 if calls["probe"] == 1 else 0.1}

    def touch(info, out=None):
        calls["touch"] += 1
        if calls["touch"] == 1:
            if out is not None:
                out["wait"] = 0.5
            return None
        return True
    monkeypatch.setattr(wc, "_probe", probe)
    monkeypatch.setattr(wc, "_touch", touch)
    monkeypatch.setattr(wc, "_spawn_server", lambda rid: pytest.fail("새 서버를 띄우면 안 됨"))
    opened = []
    r = wc.open_control(browser=lambda url: opened.append(url) or True, wait_s=3)
    assert r.get("ok") and r.get("opened") is False and not opened, (r, opened)


def test_round18_page_load_counts_as_tab_alive(wc):
    """18차 F1: 다른 쪽 탭이 "/" 만 받고 /api/state 전이면 tab_age 가 커서 기다리던 쪽이 탭을 하나 더 열었다."""
    t, info = _start(wc, 30)
    assert wc._probe(info).get("tab_age", 1e9) >= wc.TAB_ALIVE_S        # 아직 탭 없음
    urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/?t={info['token']}", timeout=5).read()
    assert wc._probe(info).get("tab_age", 1e9) < wc.TAB_ALIVE_S         # 페이지를 받은 탭 = 살아 있는 탭
    wc.IDLE_S = 0
    t.join(timeout=35)


def test_area4_state_reuse_scales_with_compute_cost(wc, monkeypatch):
    """12-26 영역4: 탭 3초 주기 × 계산 ~0.9초 = 한 코어 31% 상주 → 재사용 창이 계산 시간에 비례해야 한다.
    0.5초 걸리는 계산 뒤 1.4초에 다시 요청하면 재계산하지 않는다 (새 판 재사용 창 2초 · 옛 판은 1초 고정이라 재계산)."""
    calls = []

    def slow(rid):
        calls.append(time.monotonic())
        time.sleep(0.5)
        return {"n": len(calls)}

    monkeypatch.setattr(wc, "snapshot", slow)
    srv = wc._Srv.__new__(wc._Srv)
    srv.rid = None
    first = srv.state_body()
    time.sleep(1.4)
    second = srv.state_body()
    assert len(calls) == 1
    assert second == first
