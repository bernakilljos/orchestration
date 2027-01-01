"""12-26 결함 점검 영역4: web-control serve 가 31시간 살아 있음 (부모 죽음 · 유휴 종료 코드 있음).
원인 = 사용자 지시마다 open_control 이 서버 생존을 /health 로 확인하는데 그 확인이 last_hit 를 갱신 → 탭이 없어도 영영 유휴가 안 됨.
계약: /health 확인만으로는 유휴 시각이 늘지 않는다 (토큰이 있는 탭·API 조회만 활동)."""
import importlib.util
import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
import os as _os
SCRIPT = Path(_os.environ.get("WC_SRC") or KIT / ".claude" / "scripts" / "web-control.py")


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
    monkeypatch.setattr(wc, "_probe", lambda info: {"ok": True, "tab_age": 1e9, "ver": getattr(wc, "CODE_VER", "")} if info.get("port") == dead_port else real_probe(info))
    started = []

    def fake_spawn(rid):
        started.append(_start(wc, 60))
    monkeypatch.setattr(wc, "_spawn_server", fake_spawn)
    opened = []
    r = wc.open_control(browser=lambda url: opened.append(url) or True, wait_s=5)
    assert r.get("ok") and opened and urllib.request.urlopen(opened[-1], timeout=2).status == 200, (r, opened)


def _record_shutdown(wc, monkeypatch, wait_for=None):
    """서버 종료 요청 시각 기록 (57차 결함 1·2: False 가 «내려가는 중» 때문인지 고장인지 가르는 기준)."""
    shut = []
    real_sd = wc._Srv.shutdown

    def sd(self):
        if wait_for is not None:      # 59차 D9: 첫 확인이 끝나기 전에는 종료하지 않게 붙잡는다 (부하로 첫 확인이 늦어도 판별력 유지)
            wait_for.wait(20)
        shut.append(time.monotonic())
        return real_sd(self)
    monkeypatch.setattr(wc._Srv, "shutdown", sd)
    return shut


def test_open_touch_does_not_extend_activity(wc, monkeypatch):
    """12-26 설계 검증 8차 D9: 브라우저 열기 직전 확인(_touch)이 "/" 를 불러 last_hit 를 갱신 → 브라우저가 실패해도
    지시마다 수명이 늘었다. 열기 직전 확인은 짧은 유예만 주고 활동 시각은 늘리지 않는다.
    False(응답 없음) 는 서버 종료 요청 뒤에만 허용 (57차 결함 1: «False 면 5초 안 종료» 는 IDLE_S=1 이라 고장 판도 통과)."""
    wc.GRACE_S = 0.0
    first = threading.Event()
    shut = _record_shutdown(wc, monkeypatch, wait_for=first)
    t, info = _start(wc, 1)
    deadline = time.time() + 10          # IDLE_S 1초 · 첫 확인 뒤 몇 초 안에 종료 요청이 와야 한다
    early_false = 0
    while t.is_alive() and time.time() < deadline:
        r = wc._touch(info)
        if r is False:   # 13차: None = 응답했지만 유예 없이 내려가는 중 · False = 응답 없음
            if shut:     # 60차 D7: 판정을 신호(first.set)보다 먼저
                break
            # 61차 D11: 종료 요청 전 False = 고장(항상 False) 또는 부하로 확인이 2초 제한을 넘김 → 연속 3번이면 고장
            early_false += 1
            assert early_false < 3, "종료 요청 전에 확인이 연속 응답 없음(False)"
            continue
        early_false = 0
        first.set()
        time.sleep(0.3)
    # 61차 D10: 루프 뒤 join 동안 확인이 멈추면 «확인이 활동을 늘리는» 고장 판도 1초 뒤 꺼져 통과했다 → 기한 안 종료 요청을 직접 단언
    assert shut, "열기 직전 확인만 반복되는데 기한 안에 유휴 종료 요청이 없음 (확인이 활동 시각을 늘림)"
    first.set()
    t.join(timeout=10)
    assert not t.is_alive(), "유휴 종료 요청 뒤 서버가 끝나지 않음"


def test_open_touch_during_shutdown_finally_is_not_failure(wc, monkeypatch):
    """게이트 f1bb87e2 반례: serve_forever 가 끝난 뒤 finally 가 느리면 _touch 는 False 인데 스레드는 살아 있다 → 정상 종료 과정.
    57차 결함 2: 지연 시간(2.5초)에 기대면 부하 때 흔들림 → finally 를 이벤트로 붙잡아 결정적으로 재현."""
    wc.GRACE_S = 0.0
    shut = _record_shutdown(wc, monkeypatch)
    release = threading.Event()
    real = wc._read_json

    def held(*a, **k):
        if shut:                       # 종료 요청 뒤(= serve 의 finally) 만 붙잡는다
            release.wait(20)
        return real(*a, **k)
    monkeypatch.setattr(wc, "_read_json", held)
    t, info = _start(wc, 1)
    deadline = time.time() + 15
    alive_when_false = None
    while time.time() < deadline:
        if shut and wc._touch(info) is False:
            alive_when_false = t.is_alive()
            break
        time.sleep(0.2)
    release.set()
    t.join(timeout=10)
    assert (alive_when_false, t.is_alive()) == (True, False)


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
    t, info = _start(wc, 30)                                           # 유휴 점검은 30초 뒤에 처음 돈다 (1로 시작하면 여유가 0.3초라 느린 CI 에서 먼저 꺼짐)
    time.sleep(0.5)                                                    # 점검 스레드가 30초 대기에 들어간 뒤
    wc.IDLE_S = 1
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
        return {"ok": True, "tab_age": 1e9 if calls["probe"] == 1 else 0.1, "ver": getattr(wc, "CODE_VER", "")}   # 같은 판 서버 흉내 (12-26 영역4 지문)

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


def test_round21_failed_state_compute_not_repeated_within_window(wc, monkeypatch):
    """21차: 상태 계산이 예외로 끝나면 결과를 저장하지 않아 요청마다 다시 계산(3초 주기 30%) → 실패도 재사용 창 동안 재계산 X (대신 내주지 않고 실패)."""
    calls = []

    def boom(rid):
        calls.append(1)
        time.sleep(0.5)
        raise ValueError("x")

    monkeypatch.setattr(wc, "snapshot", boom)
    srv = wc._Srv.__new__(wc._Srv)
    srv.rid = None
    with pytest.raises(ValueError):
        srv.state_body()
    time.sleep(1.2)
    with pytest.raises(RuntimeError, match="재시도 대기"):   # 2회차 = 재계산 없이 대기 실패 (W1: 넓은 Exception 단언 분리)
        srv.state_body()
    assert len(calls) == 1


def test_round22_no_reuse_cap_keeps_compute_share(wc, monkeypatch):
    """22차 C: 15초 상한은 계산 3.75초↑에서 «계산 ≤ 20%» 를 깨뜨렸다(10초 계산 → 39.6%) → 상한 없이 창 = 계산 × 4 (값 시각은 화면 머리글에 표시)."""
    calls = []
    monkeypatch.setattr(wc, "snapshot", lambda rid: calls.append(1) or {"n": len(calls)})
    srv = wc._Srv.__new__(wc._Srv)
    srv.rid = None
    srv._state_cache = (time.monotonic() - 16.0, b"old", 10.0)   # 10초 계산 · 16초 전 → 창 40초 안
    assert srv.state_body() == b"old"
    assert calls == []


def test_round22_first_request_right_after_boot_computes(wc, monkeypatch):
    """22차 D: 초기값 시각 0.0 이면 monotonic 이 1초 미만인 부팅 직후 첫 요청을 «실패 기록» 으로 읽어 계산 없이 실패했다."""
    monkeypatch.setattr(wc, "snapshot", lambda rid: {"ok": 1})
    monkeypatch.setattr(wc.time, "monotonic", lambda: 0.5)
    srv = wc._Srv.__new__(wc._Srv)
    srv.rid = None
    assert json.loads(srv.state_body()) == {"ok": 1}


def test_round22_state_failure_is_http_503_with_reason(wc, monkeypatch):
    """22차 B: 상태 계산 예외가 do_GET 밖으로 나가 연결만 끊겨(RemoteDisconnected) 화면이 «서버 응답 없음» 으로 오판 → 503 + 사유 JSON."""
    def boom(rid):
        raise ValueError("계산 깨짐")
    monkeypatch.setattr(wc, "snapshot", boom)
    srv = wc._Srv(("127.0.0.1", 0), wc._H)
    srv.token = "tok"
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with pytest.raises(urllib.error.HTTPError) as ei:
            urllib.request.urlopen(f"http://127.0.0.1:{srv.server_address[1]}/api/state?t=tok", timeout=10)
        assert ei.value.code == 503
        assert "ValueError: 계산 깨짐" in json.loads(ei.value.read())["error"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_round24_retry_wait_keeps_original_cause(wc, monkeypatch):
    """24차 D1: 실패 창 안의 다음 요청·동시 대기 요청은 «재시도 대기 중» 만 받아 원래 원인(ValueError …)이 화면에서 사라졌다."""
    def boom(rid):
        raise ValueError("계산 깨짐")
    monkeypatch.setattr(wc, "snapshot", boom)
    srv = wc._Srv.__new__(wc._Srv)
    srv.rid = None
    with pytest.raises(ValueError):
        srv.state_body()
    with pytest.raises(RuntimeError) as ei:
        srv.state_body()
    assert "재시도 대기 중" in str(ei.value) and "ValueError: 계산 깨짐" in str(ei.value)


def test_round24_page_distinguishes_compute_failure_from_other_http_errors(wc):
    """24차 D2·D3: 403·404 도 «상태 계산 실패» 로 보였고, 실패 중 머리글이 이전 값임을 알리지 않았다."""
    page = wc.PAGE
    assert "r.status===503" in page
    assert "관제 서버 응답 이상 (HTTP " in page
    assert "갱신 실패 (아래는 이전 값)" in page


_TICK_HARNESS = r"""
const els={};
function el(id){if(!els[id])els[id]={textContent:'',innerHTML:'',disabled:false,querySelector:()=>null,querySelectorAll:()=>[]};return els[id]}
const document={hidden:false,getElementById:el,addEventListener(){}};const window={};
let script=[];let abortT=null;globalThis.setTimeout=(f,ms)=>{abortT=f;return 1};globalThis.clearTimeout=()=>{abortT=null};
globalThis.fetch=async(u,o)=>{const s=script.shift();if(s.kind==='neterr')throw new TypeError('Failed to fetch');
 if(s.kind==='hang')return new Promise((res,rej)=>{o.signal.addEventListener('abort',()=>rej(new Error('aborted')));queueMicrotask(()=>abortT&&abortT())});
 return {ok:s.status>=200&&s.status<300,status:s.status,json:async()=>{if(s.body===undefined)throw new SyntaxError('Unexpected end of JSON input');return JSON.parse(s.body)}}};
TICK
(async()=>{const steps=JSON.parse(require('fs').readFileSync(process.argv[2],'utf8'));const out=[];
 for(const s of steps){script.push(s);await tick();out.push({head:$('head').textContent,req:$('req').textContent})}
 console.log(JSON.stringify(out))})();
"""


def _ticks(wc, tmp_path, steps):
    """화면 스크립트의 tick() 을 node 로 실제 실행 (문자열 존재 확인이 아니라 순서별 머리글·안내 문구)."""
    import shutil, subprocess
    node = shutil.which("node")
    assert node, "node 없음 — 화면 스크립트 실행 시험 불가"
    page = wc.PAGE
    src = page[page.index("<script>") + len("<script>"):page.index("$('close').onclick")]
    good = json.loads(json.dumps(wc.snapshot(None), default=str))
    js = tmp_path / "tick.js"
    js.write_text(_TICK_HARNESS.replace("TICK", src), encoding="utf-8")
    real = []
    for x in steps:
        if x == "ok":
            x = {"status": 200, "body": json.dumps(good)}
        elif x == "render":
            b = dict(good); b.pop("stages", None); x = {"status": 200, "body": json.dumps(b)}
        real.append(x)
    sf = tmp_path / "steps.json"
    sf.write_text(json.dumps(real), encoding="utf-8")
    r = subprocess.run([node, str(js), str(sf)], capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return json.loads(r.stdout.decode("utf-8"))


def test_round25_render_error_after_ok_response_not_reported_as_no_response(wc, tmp_path):
    """25차 #2: 200 응답 뒤 화면 그리기 오류가 «관제 서버 응답 없음» 으로 보였다."""
    o = _ticks(wc, tmp_path, ["ok", "render"])
    assert o[1]["req"].startswith("화면 표시 오류 — ") and o[1]["head"].endswith(" · 일부 표시 오류"), o


def test_round26_network_error_after_render_error_marks_previous_value(wc, tmp_path):
    """26차 #3: 화면 표시 오류 뒤 네트워크 오류가 나면 머리글에 «갱신 실패 (아래는 이전 값)» 이 붙지 않았다."""
    o = _ticks(wc, tmp_path, ["ok", "render", {"kind": "neterr"}])
    assert o[2]["head"].endswith(" · 일부 표시 오류 · 갱신 실패 (아래는 이전 값)"), o
    assert o[2]["req"] == "관제 서버 응답 없음 — 작업은 계속됨", o


def test_round27_ok_status_with_broken_body_is_bad_response_not_no_response(wc, tmp_path):
    """27차 W4: 200 인데 본문이 JSON 이 아니면(프록시 오류·잘림) 서버는 응답했는데 «관제 서버 응답 없음» 으로 보였다."""
    o = _ticks(wc, tmp_path, ["ok", {"status": 200, "body": "<html>proxy error"}])
    assert o[1]["req"] == "관제 서버 응답 이상 (본문 해석 실패) — 화면 다시 열기 필요 · 작업은 계속됨", o
    assert o[1]["head"].endswith(" · 갱신 실패 (아래는 이전 값)"), o


def test_round27_first_tick_failure_does_not_claim_previous_values(wc, tmp_path):
    """27차 W6: 한 번도 값을 받지 못했는데 머리글이 «아래는 이전 값» 이라고 했다."""
    o = _ticks(wc, tmp_path, [{"kind": "neterr"}, "ok", {"kind": "neterr"}])
    assert o[0]["head"].endswith(" · 갱신 실패 (아직 값 없음)"), o
    assert "갱신 실패" not in o[1]["head"], o
    assert o[2]["head"].endswith(" · 갱신 실패 (아래는 이전 값)"), o


def test_round30_hung_request_is_aborted_and_reported_as_no_response(wc, tmp_path):
    """30차 D5: fetch 에 시간 제한이 없어 서버가 응답 없이 멈추면 busy 가 영원히 true · «응답 없음» 이 끝까지 안 나왔다."""
    o = _ticks(wc, tmp_path, ["ok", {"kind": "hang"}, "ok"])
    assert o[1]["req"] == "관제 서버 응답 없음 — 작업은 계속됨" and o[1]["head"].endswith(" · 갱신 실패 (아래는 이전 값)"), o
    assert "갱신 실패" not in o[2]["head"], o
    assert "signal:ac.signal" in wc.PAGE and "ac.abort()" in wc.PAGE


@pytest.mark.parametrize("body", ["null", "{}", "[]"])
def test_round30_wrong_shape_body_is_bad_response_with_previous_value(wc, tmp_path, body):
    """30차 D6: 본문이 null·{} 이면 «화면 표시 오류» 로 분류되고 머리글을 못 바꿨는데 이전 값 표시가 없었다 ({} 는 kit undefined 가 새 값처럼 보임)."""
    o = _ticks(wc, tmp_path, ["ok", {"status": 200, "body": body}])
    assert o[1]["req"] == "관제 서버 응답 이상 (본문 해석 실패) — 화면 다시 열기 필요 · 작업은 계속됨", o
    assert o[1]["head"].endswith(" · 갱신 실패 (아래는 이전 값)") and "undefined" not in o[1]["head"], o
    first = _ticks(wc, tmp_path, [{"status": 200, "body": body}])
    assert first[0]["head"].endswith(" · 갱신 실패 (아직 값 없음)"), first


def _fake_server(body: dict):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            data = json.dumps(body).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):
            pass
    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


@pytest.mark.parametrize("ver,spawn", [(None, 1), ("000000000000", 1), ("SAME", 0)])
def test_old_version_server_is_not_reused(wc, monkeypatch, ver, spawn):
    """12-26 결함 점검 23:41 영역4: 옛 판 서버(지문 없음·다름)를 계속 /health 로 불러 51시간 살려 둠 → 새로 띄워야 한다 (WC_SRC 로 옛 판 역검증)."""
    import os
    body = {"ok": True, "tab_age": 0.0}          # 탭이 살아 있다고 답함 → 같은 판이면 그 서버를 그대로 씀
    if ver:
        body["ver"] = wc.CODE_VER if ver == "SAME" else ver
    s = _fake_server(body)
    try:
        wc.SERVER_FILE.write_text(json.dumps({"pid": os.getpid(), "port": s.server_address[1], "token": "x"}))
        calls = []
        monkeypatch.setattr(wc, "_spawn_server", lambda rid: calls.append(rid))
        wc.open_control(browser=lambda url: True, wait_s=0.5)
        assert len(calls) == spawn, calls
    finally:
        s.shutdown()


def test_77_r5a_server_exits_when_code_on_disk_changes(wc):
    """77차 R5-a: 옛 탭이 계속 조회해도 디스크 코드가 바뀐 옛 판 서버는 스스로 내려가야 한다 (WC_SRC 로 옛 판 역검증)."""
    t, info = _start(wc, 2)
    wc.CODE_VER = "000000000000"             # 실행 중 서버의 지문 ≠ 디스크 파일 = 코드가 바뀐 상황
    deadline = time.time() + 10
    while t.is_alive() and time.time() < deadline:
        try:                                  # 옛 탭의 활동 (같은 판이면 서버를 살려 두는 경로)
            urllib.request.urlopen(f"http://127.0.0.1:{info['port']}/?t={info['token']}", timeout=5).read()
        except Exception:
            pass
        time.sleep(0.3)
    alive = t.is_alive()
    wc.IDLE_S = 0
    assert not alive, "디스크 코드가 바뀌었는데 탭 활동으로 옛 서버가 계속 삶"


# ── 12-29 3fec6744: 관제 탭이 지시마다 하나씩 쌓이던 것 ──
def _mark_tab(info, state, tid="t1", n=1, token=None, origin=None):
    import urllib.error
    import urllib.request
    rq = urllib.request.Request(f"http://127.0.0.1:{info['port']}/tab?t={token or info['token']}&id={tid}&n={n}&s={state}", data=b"", method="POST")
    if origin:
        rq.add_header("Origin", origin)
    try:
        with urllib.request.urlopen(rq, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def _open(wc, monkeypatch, opened, **kw):
    monkeypatch.setattr(wc, "_pid_alive", lambda pid: True)
    return wc.open_control("R1", browser=lambda u: opened.append(u) or True, **kw)


def test_hidden_tab_is_reused_and_closed_tab_is_not(wc, monkeypatch):
    """가려진 탭은 조회를 쉬어 15초 뒤 «탭 없음» 이 됐고, 지시마다 새 탭이 열렸다."""
    _t, info = _start(wc, 60)
    opened = []
    _mark_tab(info, "hidden")
    assert (_open(wc, monkeypatch, opened)["opened"], opened) == (False, [])
    _mark_tab(info, "bye", n=2)
    assert _open(wc, monkeypatch, opened)["opened"] is True and len(opened) == 1


def test_late_older_notice_and_bad_notice_are_ignored(wc):
    _t, info = _start(wc, 60)
    assert [_mark_tab(info, "bye", n=5), _mark_tab(info, "hidden", n=4)] == [204, 204]
    assert wc._probe(info)["tab_open"] is False
    assert [_mark_tab(info, "hidden", token="x"), _mark_tab(info, "hidden", origin="http://evil.example"), _mark_tab(info, "??")] == [403, 403, 400]
    assert wc._probe(info)["tab_open"] is False


def test_hidden_notice_after_closing_does_not_revive_the_tab(wc, monkeypatch):
    """보이던 탭을 닫을 때 닫힘 뒤에 가려짐이 오면 4시간 동안 열린 탭으로 남아 새 탭이 열리지 않았다."""
    _t, info = _start(wc, 60)
    opened = []
    [_mark_tab(info, s, n=n) for n, s in enumerate(("seen", "bye", "hidden"), 1)]
    assert _open(wc, monkeypatch, opened)["opened"] is True and len(opened) == 1
    _mark_tab(info, "seen", n=4)                 # 뒤로 가기로 되살아난 탭은 다시 센다
    _mark_tab(info, "hidden", n=5)
    assert wc._probe(info)["tab_open"] is True


@pytest.mark.parametrize("order,sent", [
    (["pagehide", "hide"], ["seen", "bye"]), (["hide", "pagehide"], ["seen", "hidden", "bye"]),
    (["pagehide", "hide", "pageshow", "hide"], ["seen", "bye", "seen", "hidden"]),
])
def test_page_sends_closed_last_in_either_event_order(wc, tmp_path, order, sent):
    import shutil
    import subprocess
    node = shutil.which("node")
    assert node, "node 없음 — 화면 스크립트 실행 시험 불가"
    page = wc.PAGE
    src = page[page.index("const TAB="):page.index("tick();setInterval(tick,3000);")]
    js = tmp_path / "t.js"
    js.write_text("""const L={},out=[],T='k';const document={hidden:false,addEventListener:(n,f)=>L[n]=f};
const addEventListener=(n,f)=>L[n]=f,tick=()=>{};Object.defineProperty(globalThis,'navigator',{value:{sendBeacon:u=>out.push(u.split('&s=')[1])},configurable:true});
SRC
for(const e of ORDER){if(e==='hide'){document.hidden=true;L.visibilitychange()}else if(e==='pagehide')L.pagehide({persisted:false});else{document.hidden=false;L.pageshow({persisted:true})}}
console.log(JSON.stringify(out));""".replace("SRC", src).replace("ORDER", json.dumps(order)), encoding="utf-8")
    r = subprocess.run([node, str(js)], capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    assert json.loads(r.stdout) == sent


def test_closed_records_are_dropped_before_a_hidden_tab(wc):
    """새로고침이 남긴 닫힘 기록이 50개를 넘으면 살아 있는 가려진 탭의 기록이 먼저 지워졌다."""
    srv = wc._Srv(("127.0.0.1", 0), wc._H)
    try:
        srv.tab_mark("live", 1, "hidden")
        [srv.tab_mark("t%d" % i, 1, "bye") for i in range(60)]
        assert (srv.tab_open(), len(srv.tabs)) == (True, 50)
    finally:
        srv.server_close()


def test_broken_tab_records_are_not_inherited(wc):
    good = {"a": [1, "hidden", 5.0]}
    assert wc._good_tabs({**good, "b": [1, "hidden", "x"], "c": ["1", "hidden", 5.0], "d": [1, "??", 5.0], "e": [1], "f": None}) == good
    assert [wc._good_tabs(x) for x in (None, [], "x")] == [{}, {}, {}]


def test_two_callers_open_one_tab(wc, monkeypatch):
    _t, _info = _start(wc, 60)
    opened, th = [], []
    for _ in range(4):
        th.append(threading.Thread(target=lambda: _open(wc, monkeypatch, opened)))
    [x.start() for x in th]
    [x.join(30) for x in th]
    assert len(opened) == 1


@pytest.mark.parametrize("dead_record", [False, True], ids=["서버없음", "재시작직후"])
def test_callers_without_a_server_start_one_and_open_one_tab(wc, monkeypatch, dead_record):
    """12-30 판정 b4a1da4e: 서버가 없거나 막 죽은 때 동시에 부르면 저마다 서버를 띄워 탭도 저마다 열렸다."""
    wc.IDLE_S = 60
    if dead_record:
        wc.SERVER_FILE.write_text(json.dumps({"pid": 999999, "port": 9, "token": "x" * 32}), encoding="utf-8")
    spawned, opened = [], []

    def spawn(rid):
        spawned.append(rid)
        threading.Timer(0.5, lambda: threading.Thread(target=wc.serve, daemon=True).start()).start()      # 실제로도 뜨는 데 시간이 걸린다
    monkeypatch.setattr(wc, "_spawn_server", spawn)
    monkeypatch.setattr(wc, "_pid_alive", lambda pid: pid != 999999)
    res = []
    th = [threading.Thread(target=lambda: res.append(wc.open_control("R1", browser=lambda u: opened.append(u) or True))) for _ in range(4)]
    [x.start() for x in th]
    [x.join(40) for x in th]
    assert (len(spawned), len(opened), [r["ok"] for r in res]) == (1, 1, [True] * 4)


def _stop(wc, t, info):
    wc.CODE_VER, old = "000000000000", wc.CODE_VER      # 디스크 코드가 바뀐 것처럼 해 스스로 내려가게 한다
    t.join(20)
    wc.CODE_VER = old
    assert not t.is_alive()


def test_restarted_server_keeps_the_address_and_the_open_tab(wc, monkeypatch):
    """서버가 내려갔다 다시 뜨면 주소가 바뀌어, 열려 있던 탭은 죽고 새 탭이 또 열렸다."""
    t, info = _start(wc, 1)
    _mark_tab(info, "hidden")
    _stop(wc, t, info)
    _t2, info2 = _start(wc, 60)
    opened = []
    r = _open(wc, monkeypatch, opened)
    assert ((info2["port"], info2["token"]), r["opened"], opened) == ((info["port"], info["token"]), False, [])


def test_address_in_use_or_after_reboot_starts_fresh(wc, monkeypatch):
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(1)
    port = s.getsockname()[1]
    wc._last_file().write_text(json.dumps({"port": port, "token": "k" * 32, "tabs": {"a": [1, "hidden", time.time()]}, "at": time.time()}), encoding="utf-8")
    try:
        _t, info = _start(wc, 60)
        assert info["port"] != port and info["token"] != "k" * 32 and wc._probe(info)["tab_open"] is False
    finally:
        s.close()
    monkeypatch.setattr(wc, "_boot_time", lambda: time.time() + 5)
    assert wc._last_server() == {}


def test_page_tells_hidden_and_closed(wc):
    assert all(x in wc.PAGE for x in ("mark(document.hidden?'hidden':'seen')", "pagehide", "mark('bye')", "sendBeacon"))


def test_prompt_hook_opens_no_browser_during_tests(monkeypatch, tmp_path):
    """시험이 실제 훅을 돌리면 사용자 브라우저에 탭이 열리고, 시험 폴더가 지워진 뒤 죽은 탭만 남았다."""
    import sys
    sys.path.insert(0, str(SCRIPT.parents[1] / "hooks" / "prompt"))
    import ledger_auto_register as lar
    calls = []
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: calls.append(a))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(SCRIPT.parents[2]))
    monkeypatch.delenv("ORCH_WEB_CONTROL", raising=False)
    monkeypatch.setenv("ORCH_RUN_CONTEXT", "test")
    lar._open_web_control("R1")
    n = len(calls)
    monkeypatch.delenv("ORCH_RUN_CONTEXT")
    lar._open_web_control("R1")
    assert (n, len(calls)) == (0, 1)
