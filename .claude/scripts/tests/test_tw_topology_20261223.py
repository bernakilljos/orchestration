"""R375 TW-1 (3fec6744·b30b3fbf·e48a2308) — Digital Twin 2D 토폴로지 패널 · 격리 fixture (운영 원장·실제 브라우저 X)."""
import importlib.util
import json
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
SCRIPT = KIT / ".claude" / "scripts" / "web-control.py"
NODE_IDS = {"pc", "collab", "orch", "gate", "agents", "ledger", "github", "prop"}


@pytest.fixture
def wc(tmp_path, monkeypatch):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.delenv("ORCH_DEVICE_TYPE", raising=False)
    spec = importlib.util.spec_from_file_location("wc_tw_under_test", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.ROOT = tmp_path
    m.STATE = tmp_path / ".claude" / "state"
    m.SERVER_FILE = m.STATE / "web-control.json"
    m._resources = lambda now: {"hw": m.UNK, "llm": m.UNK, "age_s": None, "stale": True, "commit": m.UNK,
                                "admission": {}, "procs": m.UNK}          # 실측 수집 차단 (격리)
    m._device_type = lambda: {"type": m.TW_UNK, "evidence": "시험"}
    return m


def _git(head=None):
    def g(*args):
        if args == ("rev-parse", "HEAD"):
            return head
        return None
    return g


def _nodes(t):
    return {n["id"]: n for n in t["nodes"]}


def _edge(t, a, b):
    return next(e for e in t["edges"] if e["from"] == a and e["to"] == b)


def test_empty_state_all_unknown(wc):
    s = wc.snapshot(git=_git())
    t = s["topology"]
    n = _nodes(t)
    assert NODE_IDS <= set(n)
    for i in NODE_IDS:
        assert n[i]["state"] == "UNKNOWN" and n[i]["observed"] is False, i
    assert {e["state"] for e in t["edges"]} == {"unknown"}          # 관측 안 된 노드 사이 흐름 없음
    assert any(x["id"].startswith("peer") and x["state"] == "UNKNOWN" for x in t["nodes"])


def test_partial_state_real_relations(wc):
    now = time.time()
    (wc.STATE / "request-ledger.json").write_text(json.dumps({"requests": [
        {"id": "R9", "desc": "TW 패널", "classification": "execute", "status": "pending", "event_id": "e",
         "ts": "t", "ts_epoch": now}]}), encoding="utf-8")
    (wc.STATE / "active-agents.json").write_text(json.dumps([{"description": "조사", "type": "Explore", "start_ts": "x"}]),
                                                 encoding="utf-8")
    s = wc.snapshot(git=_git("abcdef1234"), now=now)
    t = s["topology"]
    n = _nodes(t)
    assert n["orch"]["observed"] and "R9" in n["orch"]["detail"]
    assert n["agents"]["state"] == "실행 1개"
    assert n["github"]["observed"] and "abcdef12" in n["github"]["state"]
    assert n["ledger"]["observed"]
    # 기록 없는 쪽은 UNKNOWN 그대로 (부분 상태를 정상으로 꾸미지 않음)
    assert n["prop"]["state"] == "UNKNOWN" and n["gate"]["state"] == "UNKNOWN" and n["collab"]["state"] == "UNKNOWN"
    assert _edge(t, "orch", "agents")["state"] == "active"
    assert _edge(t, "orch", "ledger")["state"] == "active"                # 방금 기록된 원장 요청
    assert _edge(t, "orch", "github")["state"] == "idle"                  # 이벤트 기록 없음 → 흐름 X
    assert _edge(t, "orch", "gate")["state"] == "unknown"
    assert _edge(t, "github", "prop")["state"] == "unknown"
    peer = next(x for x in t["nodes"] if x["id"].startswith("peer"))
    assert peer["state"] == "UNKNOWN" and "기록 경로 없음" in peer["detail"]


def test_old_events_do_not_animate(wc):
    now = time.time()
    (wc.STATE / "request-ledger.json").write_text(json.dumps({"requests": [
        {"id": "R1", "desc": "x", "classification": "execute", "status": "done", "event_id": "e", "ts": "t",
         "ts_epoch": now - 7200}]}), encoding="utf-8")
    (wc.STATE / "active-agents.json").write_text("[]", encoding="utf-8")
    t = wc.snapshot(git=_git("abc"), now=now)["topology"]
    assert _edge(t, "orch", "ledger")["state"] == "idle"
    assert _edge(t, "pc", "orch")["state"] == "unknown"                   # 이 PC 자원·장치 미관측


def test_device_type_user_setting(wc, monkeypatch):
    spec = importlib.util.spec_from_file_location("wc_tw_dev", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setenv("ORCH_DEVICE_TYPE", "노트북")
    assert m._device_type() == {"type": "노트북", "evidence": "사용자 설정 ORCH_DEVICE_TYPE"}
    monkeypatch.delenv("ORCH_DEVICE_TYPE")
    d = m._device_type()
    assert d["type"] in ("노트북", "데스크톱 [추정]", m.TW_UNK) and d["evidence"]


def test_topology_failure_does_not_break_snapshot(wc):
    def boom(*a, **k):
        raise RuntimeError("x")
    wc.topology = boom
    s = wc.snapshot(git=_git())
    assert s["topology"]["nodes"] == [] and "RuntimeError" in s["topology"]["error"]
    assert "stages" in s


def test_page_has_panel_and_no_external_resources(wc):
    p = wc.PAGE
    assert 'id="twin-panel"' in p and 'id="twin"' in p and "function twin(" in p and "twin(s.topology)" in p
    assert "prefers-reduced-motion" in p
    assert not re.search(r"""(?:src|href)\s*=\s*["']?(?:https?:)?//""", p, re.I)
    assert not re.search(r"@import|url\(\s*['\"]?(?:https?:)?//|<link\b|<script\s+src", p, re.I)
    assert "?." not in re.sub(r"<style>.*?</style>", "", p, flags=re.S)  # F10 optional chaining 금지


def test_served_page_and_state_include_topology(wc):
    srv = wc._Srv(("127.0.0.1", 0), wc._H)
    srv.token = "tok"
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        page = urllib.request.urlopen(base + "/?t=tok", timeout=10).read().decode("utf-8")
        assert 'id="twin-panel"' in page
        st = json.loads(urllib.request.urlopen(base + "/api/state?t=tok", timeout=30).read().decode("utf-8"))
        assert NODE_IDS <= {n["id"] for n in st["topology"]["nodes"]}
        try:
            urllib.request.urlopen(base + "/api/state?t=wrong", timeout=10)
            code = 200
        except urllib.error.HTTPError as e:
            code = e.code
        assert code == 403                                                # 토큰 계약 유지
    finally:
        srv.shutdown()
        srv.server_close()


# ── 3D 보기 (12-31 사용자 «개발관제는 왜 디지털 트윈을 안해주는거야») — 화면 스크립트를 node 로 실제 실행 ──
_STUB = r"""
const fs=require('fs');const cfg=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));const els={};let writes=0,said=0;
function el(){let h='';return {attrs:{},textContent:'',setAttribute(k,v){this.attrs[k]=v},getAttribute(k){return this.attrs[k]},addEventListener(){},
 nodes:[],querySelectorAll(){return this.nodes},querySelector(){return null},contains(x){return this.nodes.includes(x)},
 set innerHTML(v){h=v;writes++;if(this===els.twd)said++;if(this.nodes.includes(document.activeElement))document.activeElement=null;
  this.nodes=[...v.matchAll(/data-id="([^"]*)"/g)].map(m=>({getAttribute:()=>m[1],title:{textContent:''},querySelector(){return this.title},focus(){document.activeElement=this}}))},get innerHTML(){return h}}}
global.document={hidden:true,activeElement:null,getElementById:i=>els[i]||(els[i]=el()),addEventListener(){}};global.window=global;global.addEventListener=()=>{};
const store=Object.assign({},cfg.store);
Object.defineProperty(global,'localStorage',{configurable:true,get(){if(cfg.blocked)throw new Error('blocked');return {getItem:k=>k in store?store[k]:null,setItem:(k,v)=>{store[k]=v}}}});
global.matchMedia=()=>({matches:!!cfg.calm});global.setInterval=()=>0;global.fetch=()=>new Promise(()=>{});
Object.defineProperty(global,'navigator',{configurable:true,value:{sendBeacon(){return true}}});
(0,eval)(cfg.js+"\n;globalThis.__twin=twin;");
const out=[];for(const st of cfg.steps){let stopped=false;if(st.click)els[st.click].onclick();
 else if(st.key){const g=els.twin.nodes.find(x=>x.getAttribute()===st.on);g.focus();g.onkeydown({key:st.key,preventDefault(){stopped=true}})}else{writes=0;__twin(st.t)}
 out.push({stopped,titles:Object.fromEntries(els.twin.nodes.map(x=>[x.getAttribute(),x.title.textContent])),focus:document.activeElement?document.activeElement.getAttribute():null,detail:els.twd?els.twd.innerHTML:'',html:els.twin?els.twin.innerHTML:'',legend:els.twc?els.twc.innerHTML:'',writes,said,store:Object.assign({},store),pressed:els.tw3b.ariaPressed})}
fs.writeFileSync(process.argv[3],JSON.stringify(out));process.exit(0);
"""


def _run_page(wc, tmp_path, steps, **cfg):
    js = re.search(r"<script>(.*?)</script>", wc.PAGE, re.S).group(1)
    (tmp_path / "stub.js").write_text(_STUB, encoding="utf-8")
    (tmp_path / "in.json").write_text(json.dumps({"js": js, "steps": steps, **cfg}), encoding="utf-8")
    r = subprocess.run([shutil.which("node"), str(tmp_path / "stub.js"), str(tmp_path / "in.json"), str(tmp_path / "out.json")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads((tmp_path / "out.json").read_text(encoding="utf-8"))


def _topo(**over):
    n = {i: {"id": i, "label": i, "state": "완료", "detail": "d", "observed": True} for i in sorted(NODE_IDS)}
    n["peer0"] = {"id": "peer0", "label": "다른 PC", "state": "UNKNOWN", "detail": "d", "observed": False}
    n["agents"].update(state="실행 2개", count=2)
    n["prop"].update(state="1/3 현재 HEAD", count=3, done=1)
    for k, v in over.items():
        n[k].update(v)
    return {"nodes": list(n.values()), "edges": [
        {"from": "orch", "to": "agents", "label": "하위 Agent", "state": "active"},
        {"from": "orch", "to": "github", "label": "커밋", "state": "idle"},
        {"from": "peer0", "to": "orch", "label": "미수신", "state": "unknown"}]}


def _group(html, nid):
    return re.search(r'<g class="tw-n[^"]*"[^>]*data-id="%s">.*?</g>' % nid, html, re.S).group(0)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node 없음")


@needs_node
def test_3d_view_is_default_and_draws_every_node(wc, tmp_path):
    h = _run_page(wc, tmp_path, [{"t": _topo()}])[0]["html"]
    assert 'class="tw3"' in h and "NaN" not in h and "undefined" not in h
    for i in NODE_IDS | {"peer0"}:
        assert re.search(r'class="f[tlr]"', _group(h, i)), i               # 상자 글자가 아니라 입체 도형
        assert _group(h, i).count('class="hit"') == 1, i                   # 모양의 빈 곳을 눌러도 상세가 열림 (12-31 실제 클릭 실패)


@needs_node
def test_3d_counts_and_flow_follow_records_only(wc, tmp_path):
    h = _run_page(wc, tmp_path, [{"t": _topo()}])[0]["html"]
    prop, ag = _group(h, "prop"), _group(h, "agents")
    assert (prop.count('class="lit"'), prop.count('class="off"')) == (1, 2)   # 전파 3곳 중 1곳만 현재 HEAD
    assert (ag.count('class="lit"'), ag.count('class="off"')) == (2, 0)
    assert h.count("<animateMotion") == 2                                     # active 선 1개에만 흐름 점
    assert "unk" in _group(h, "peer0")[:40]


@needs_node
def test_3d_zero_agents_draws_no_lit_robot(wc, tmp_path):
    h = _run_page(wc, tmp_path, [{"t": _topo(agents={"state": "실행 0개", "count": 0})}])[0]["html"]
    assert 'class="lit"' not in _group(h, "agents")


@needs_node
def test_3d_reduced_motion_has_no_moving_dots(wc, tmp_path):
    assert "<animateMotion" not in _run_page(wc, tmp_path, [{"t": _topo()}], calm=True)[0]["html"]


@needs_node
def test_view_switch_is_remembered(wc, tmp_path):
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"click": "tw2b"}])[1]
    assert 'class="tw3"' not in o["html"] and o["html"].count("<rect") == 9 and o["store"] == {"twMode": "2d"} and o["pressed"] == "false"
    assert 'class="tw3"' not in _run_page(wc, tmp_path, [{"t": _topo()}], store={"twMode": "2d"})[0]["html"]


@needs_node
def test_blocked_storage_still_draws_and_switches(wc, tmp_path):
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"click": "tw2b"}], blocked=True)
    assert 'class="tw3"' in o[0]["html"] and 'class="tw3"' not in o[1]["html"]


@needs_node
def test_same_state_is_not_redrawn_but_change_is(wc, tmp_path):
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"t": _topo()}, {"t": _topo(gate={"state": "실패"})}])
    assert o[1]["writes"] == 0 and o[2]["writes"] > 0


@needs_node
def test_3d_escapes_record_text_and_shows_missing_record(wc, tmp_path):
    o = _run_page(wc, tmp_path, [{"t": _topo(orch={"label": "<img src=x>", "detail": '"><b>'})}, {"t": {"nodes": [], "edges": []}}])
    assert "<img" not in o[0]["html"] and "<b>" not in o[0]["html"]
    assert "UNKNOWN" in o[1]["html"]


# ── 관제실 디자인 (12-31 사용자 확정 시안: 실제 책상·서버가 있는 구역, 바닥을 따라가는 연결선) ──
def _with_peers(k):
    t = _topo()
    for i in range(1, k):
        t["nodes"].append({"id": f"peer{i}", "label": f"PC {i}", "state": "UNKNOWN", "detail": "d", "observed": False})
        t["edges"].append({"from": f"peer{i}", "to": "orch", "label": "미수신", "state": "unknown"})
    return t


def _tags(html):
    return [tuple(map(float, m)) for m in re.findall(r'<rect x="([-\d.]+)" y="([-\d.]+)" width="(\d+)" height="(\d+)"', html)]


@needs_node
def test_control_room_has_floor_walls_and_furniture_in_every_zone(wc, tmp_path):
    h = _run_page(wc, tmp_path, [{"t": _topo()}])[0]["html"]
    assert h.count('class="wall') == 2 and "NaN" not in h and "undefined" not in h
    for i in NODE_IDS | {"peer0"}:
        g = _group(h, i)
        assert g.count('class="rt"') == 1 and g.count('class="ft"') >= 4, i    # 구역 바닥 + 가구


@needs_node
@pytest.mark.parametrize("peers", [1, 2, 8, 9, 17])
def test_zones_do_not_overlap_with_many_pcs(wc, tmp_path, peers):
    h = _run_page(wc, tmp_path, [{"t": _with_peers(peers)}])[0]["html"]
    tags = _tags(h)
    assert len(tags) == 8 + peers and "NaN" not in h
    for i, a in enumerate(tags):
        for b in tags[i + 1:]:
            assert not (a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3])


@needs_node
def test_connection_follows_floor_and_keeps_recorded_direction(wc, tmp_path):
    t = _topo()
    t["edges"] = [{"from": "orch", "to": "ledger", "label": "기록", "state": "active"}]
    h = _run_page(wc, tmp_path, [{"t": t}])[0]["html"]
    pts = [tuple(map(float, p.split(","))) for p in re.search(r'class="tw-e active" d="M([^"]+)"', h).group(1).split(" L")]
    assert len(pts) > 2 and abs(pts[0][0]) < 94 and pts[-1][0] > 400         # 세션 구역 안 → 원장 구역 (흐름 점도 같은 길)
    for a, b in zip(pts, pts[1:]):                                             # 등각 바닥 축 방향으로만 꺾임
        assert abs(abs(b[1] - a[1]) / abs(b[0] - a[0]) - 0.5 / 0.866) < 0.01


@needs_node
def test_unknown_zone_shows_no_lit_screen(wc, tmp_path):
    t = _topo(**{i: {"state": "UNKNOWN", "observed": False, "count": 0, "done": 0} for i in NODE_IDS - {"orch"}})
    h = _run_page(wc, tmp_path, [{"t": t}])[0]["html"]
    for i in (NODE_IDS - {"orch"}) | {"peer0"}:
        assert 'class="lit"' not in _group(h, i), i


@needs_node
def test_more_than_six_shows_the_rest_as_number(wc, tmp_path):
    h = _run_page(wc, tmp_path, [{"t": _topo(agents={"state": "실행 8개", "count": 8})}])[0]["html"]
    assert _group(h, "agents").count('class="lit"') == 6 and ">+2<" in _group(h, "agents")


@needs_node
@pytest.mark.parametrize("peers", [1, 9])
def test_label_text_never_shrinks_below_11px(wc, tmp_path, peers):
    h = _run_page(wc, tmp_path, [{"t": _with_peers(peers)}])[0]["html"]
    minw, vbw = float(re.search(r"min-width:(\d+)px", h).group(1)), float(re.search(r'viewBox="\S+ \S+ (\d+)', h).group(1))
    assert 14 * minw / vbw >= 11


def test_blocked_stage_is_colored_like_the_legend(wc):
    assert re.search(r"\.실패,\.막힘\{color:var\(--bad\)\}", wc.PAGE)


def test_stages_and_legend_sit_beside_the_twin(wc):
    side = re.search(r"<aside>(.*?)</aside>", wc.PAGE, re.S).group(1)
    assert 'id="flow"' in side and "UNKNOWN" in side and wc.PAGE.count('id="flow"') == 1


def test_topology_carries_counts(wc):
    (wc.STATE / "active-agents.json").write_text(json.dumps([{"description": "a", "type": "E", "start_ts": "x"}]), encoding="utf-8")
    n = _nodes(wc.snapshot(git=_git("abc"))["topology"])
    assert n["agents"]["count"] == 1 and (n["prop"]["count"], n["prop"]["done"]) == (0, 0)


# ── 12-31 독립 판정 보완: 2D 색 = 3D·범례, 키보드 선택 뒤 포커스, 빈 응답의 이전 상세, 기록에 있는 이름 ──
@needs_node
@pytest.mark.parametrize("mode", ["2d", "3d"])
def test_state_color_is_same_in_both_views(wc, tmp_path, mode):
    t = _topo(orch={"state": "진행 중"}, gate={"state": "실패"}, ledger={"state": "열린 요청 3건"})
    h = _run_page(wc, tmp_path, [{"t": t}], store={"twMode": mode})[0]["html"]
    got = {i: re.match(r'<g class="tw-n ?([a-z]*)', _group(h, i)).group(1) for i in ("orch", "gate", "agents", "github", "ledger", "peer0")}
    assert got == {"orch": "run", "gate": "bad", "agents": "run", "github": "ok", "ledger": "", "peer0": "unk"}


def test_2d_has_the_legend_colors(wc):
    for k, v in (("ok", r"var\(--ok\)"), ("run", r"var\(--run\)"), ("bad", r"var\(--bad\)"), ("unk", "#64789a")):
        assert re.search(r"(?m)(^|})\.tw-n\.%s rect\{stroke:%s[;}]" % (k, v), wc.PAGE), k
    assert ".tw-n rect{fill:var(--in);stroke:var(--acc)" in wc.PAGE and ".tw-e{stroke:#2a8ca3" in wc.PAGE and ".tw-e.active{stroke:#22d3ee" in wc.PAGE


@needs_node
@pytest.mark.parametrize("mode", ["2d", "3d"])
@pytest.mark.parametrize("key", ["Enter", " "])
def test_keyboard_select_keeps_focus_and_does_not_scroll(wc, tmp_path, mode, key):
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"key": key, "on": "gate"}, {"t": _topo(gate={"state": "실패"})}], store={"twMode": mode})
    assert o[1]["stopped"] and o[1]["focus"] == "gate" and "<b>gate</b>" in o[1]["detail"]
    assert o[2]["focus"] == "gate" and "실패" in o[2]["detail"]               # 주기 갱신으로 다시 그려도 유지


@needs_node
def test_other_key_and_redraw_do_not_take_focus(wc, tmp_path):
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"t": _topo(gate={"state": "실패"})}, {"key": "a", "on": "gate"}])
    assert o[1]["focus"] is None and not o[2]["stopped"] and "<b>" not in o[2]["detail"]


@needs_node
@pytest.mark.parametrize("bad", [{"nodes": [], "edges": []}, {"nodes": [], "edges": [], "error": "토폴로지 계산 실패: X"}, None])
def test_empty_state_clears_old_detail(wc, tmp_path, bad):
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"key": "Enter", "on": "gate"}, {"t": bad}, {"t": _topo()}])
    assert "<b>gate</b>" in o[1]["detail"] and "<b>" not in o[2]["detail"] and "<b>gate</b>" in o[3]["detail"]


@needs_node
def test_seats_show_recorded_names_and_their_own_state(wc, tmp_path):
    t = _topo(prop={"count": 2, "done": 1, "seats": [{"name": "A<b>", "on": False}, {"name": "LONG_NAME_PROJECT", "on": True}]})
    g = _group(_run_page(wc, tmp_path, [{"t": t}])[0]["html"], "prop")
    assert re.findall(r'class="nm"[^>]*>([^<]*)<', g) == ["A&lt;b&gt;", "LONG_NAME…"]
    assert g.index('class="off"') < g.index('class="lit"')                     # 불이 켜진 자리 = 그 대상


def test_topology_seats_come_from_records(wc):
    (wc.STATE / "active-agents.json").write_text(json.dumps([{"description": "a", "type": "Explore", "start_ts": "x"}, {"description": "b", "start_ts": "x"}]), encoding="utf-8")
    n = _nodes(wc.snapshot(git=_git("abc"))["topology"])
    assert [x["name"] for x in n["agents"]["seats"]] == ["Explore", "Agent"] and n["prop"]["seats"] == []


@needs_node
def test_zone_light_only_for_recorded_state(wc, tmp_path):
    t = _topo()
    h = _run_page(wc, tmp_path, [{"t": t}])[0]["html"]
    for n in t["nodes"]:
        assert ('class="pl"' in _group(h, n["id"])) == bool(n["observed"]), n["id"]
    used = set(re.findall(r"url\(#(\w+)\)", wc.PAGE))
    assert used and used <= set(re.findall(r'id="(\w+)"', h)), used - set(re.findall(r'id="(\w+)"', h))   # 없는 색을 가리키면 그 면이 사라짐
    assert "<filter" not in h                                                   # 그림자는 그라데이션만 (다시 그리기 비용)


# ── 3D+ AI 오피스 (2027-01-01 사용자 지시): 2D·3D 는 그대로 두고 고르는 보기 하나 추가 · 캐릭터는 기록된 상태만 ──
def _plus(wc, tmp_path, t, **cfg):
    return _run_page(wc, tmp_path, [{"t": t}], store={"twMode": "3d+"}, **cfg)[0]["html"]


def _who(html):
    return re.findall(r'data-role="(\w+)" data-pose="(\w+)"', html)


def _zone(html, nid):
    """구역 하나 전체 — 캐릭터 묶음이 안에 있어 첫 </g> 에서 끊지 않는다."""
    return next(p for p in html.split('<g class="tw-n')[1:] if 'data-id="%s"' % nid in p[:200])


def _seats(*names):
    return {"state": f"실행 {len(names)}개", "count": len(names), "seats": [{"name": n, "on": True} for n in names]}


@needs_node
def test_plus_is_opt_in_and_remembered(wc, tmp_path):
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"click": "tw3p"}, {"click": "tw3b"}, {"click": "tw3p"}, {"click": "tw2b"}])
    assert ['class="wh ' in x["html"] for x in o] == [False, True, False, True, False]
    assert [x["store"].get("twMode") for x in o] == [None, "3d+", "3d", "3d+", "2d"]
    assert o[2]["html"] == o[0]["html"]                                         # 다녀와도 3D 화면은 그대로


@needs_node
@pytest.mark.parametrize("bad", ["", "3D+", "4d", "<img>", "null"])
def test_unknown_saved_view_starts_in_3d(wc, tmp_path, bad):
    h = _run_page(wc, tmp_path, [{"t": _topo()}], store={"twMode": bad})[0]["html"]
    assert 'class="tw3"' in h and 'class="wh ' not in h


@needs_node
def test_plus_keeps_every_zone_and_record(wc, tmp_path):
    h = _plus(wc, tmp_path, _topo())
    assert "NaN" not in h and "undefined" not in h and "<image" not in h
    for i in NODE_IDS | {"peer0"}:
        assert _group(h, i).count('class="hit"') == 1, i
    assert len(_tags(h)) == 9 and "휴게실" in h
    used = set(re.findall(r"url\(#(\w+)\)", h))
    assert used <= set(re.findall(r'id="(\w+)"', h))


@needs_node
def test_plus_draws_codex_only_when_recorded(wc, tmp_path):
    assert "codex" not in [r for r, _ in _who(_plus(wc, tmp_path, _topo(agents=_seats("general-purpose"))))]
    h = _plus(wc, tmp_path, _topo(agents=_seats("general-purpose", "codex-auto", "code-reviewer", "qa")))
    assert _who(_zone(h, "agents")) == [("worker", "type"), ("codex", "type"), ("worker", "review"), ("worker", "test")]
    assert _who(_zone(_plus(wc, tmp_path, _topo(agents=_seats())), "agents")) == []


@needs_node
@pytest.mark.parametrize("state,pose", [("pending", "type"), ("completed", "cheer"), ("BLOCKED", "alert"), ("approval_required", "alert"), ("대기", "rest"), ("처음 보는 값", "idle")])
def test_plus_orchestrator_pose_follows_record(wc, tmp_path, state, pose):
    h = _plus(wc, tmp_path, _topo(orch={"state": state}))
    assert [p for r, p in _who(h) if r == "orch"] == [pose]
    assert ("orch" in [r for r, _ in _who(_zone(h, "orch"))]) is (pose != "rest")   # 대기 = 자리를 비우고 휴게실


@needs_node
@pytest.mark.parametrize("edge,pose", [("active", "type"), ("idle", "rest"), ("unknown", "unk"), (None, "unk")])
def test_plus_claude_works_only_with_open_request(wc, tmp_path, edge, pose):
    t = _topo(orch={"state": "진행 중"})
    if edge:
        t["edges"].append({"from": "pc", "to": "orch", "label": "실행", "state": edge})
    assert [p for r, p in _who(_plus(wc, tmp_path, t)) if r == "claude"] == [pose]


@needs_node
def test_plus_unknown_is_neither_resting_nor_working(wc, tmp_path):
    h = _plus(wc, tmp_path, _topo(**{i: {"state": "UNKNOWN", "observed": False, "count": 0, "done": 0} for i in NODE_IDS}))
    assert {p for _, p in _who(h)} == {"unk"} and "명 대기" not in h and 'class="wz"' not in h


# 서버가 실제로 보내는 게이트 글자 (_gate_kind) → 동작
KINDS = {"진행 중": "test", "정상": "cheer", "실패(신규 회귀)": "alert", "실패(문법)": "alert", "실패(성능)": "alert", "timeout": "alert", "자원부족": "alert",
         "보류(비밀값 검사가 막음)": "alert", "기존 실패만": "idle", "건너뜀": "idle", "미측정": None}


def test_gate_words_in_this_file_are_the_real_ones(wc):
    assert set(wc._KIND.values()) - set(KINDS) == {"보류(동반 파일 누락)"} and wc.RUN in KINDS and wc.UNK in KINDS


@needs_node
def test_plus_gate_worker_follows_result(wc, tmp_path):
    got = {s: _who(_zone(_plus(wc, tmp_path, _topo(gate={"state": s})), "gate")) for s in KINDS}
    assert got == {k: [("worker", v)] if v else [] for k, v in KINDS.items()}


@needs_node
def test_plus_same_state_is_not_redrawn(wc, tmp_path):
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"t": _topo()}, {"t": _topo(gate={"state": "실패"})}], store={"twMode": "3d+"})
    assert o[1]["writes"] == 0 and o[2]["writes"] > 0


@needs_node
def test_plus_measured_number_change_keeps_the_drawing(wc, tmp_path):
    """설명 속 숫자(CPU %)만 바뀌면 그림은 그대로 두고 글만 바꾼다 (동일 상태 재렌더 금지 — 움직임이 처음으로 돌아가지 않게)."""
    a, b, c = (_topo(pc={"detail": f"CPU {v}%"}) for v in (87, 86, 87))
    o = _run_page(wc, tmp_path, [{"t": a}, {"key": "Enter", "on": "pc"}, {"t": b}, {"t": c}], store={"twMode": "3d+"})
    assert [x["html"] == o[1]["html"] for x in o[2:]] == [True, True]
    assert ["CPU 86%" in o[2]["detail"], "CPU 87%" in o[3]["detail"]] == [True, True]
    assert [o[2]["titles"]["pc"], o[3]["titles"]["pc"]] == ["CPU 86%", "CPU 87%"] and o[3]["focus"] == "pc"


@needs_node
@pytest.mark.parametrize("peers", [1, 2, 4, 9])
def test_plus_lounge_takes_a_free_cell(wc, tmp_path, peers):
    h = _plus(wc, tmp_path, _with_peers(peers))
    floor = re.compile(r'class="rg" points="([^"]+)"')
    spots = floor.findall(h)
    assert len(spots) == len(set(spots)) == 9 + peers                          # 구역 8 + 다른 PC + 휴게실, 겹치는 자리 없음


@needs_node
@pytest.mark.parametrize("key", ["Enter", " "])
def test_plus_keyboard_detail_names_the_character(wc, tmp_path, key):
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"key": key, "on": "gate"}], store={"twMode": "3d+"})[1]
    assert o["stopped"] and o["focus"] == "gate" and "<b>gate</b>" in o["detail"] and "Worker 완료" in o["detail"] and 'id="twd" aria-live="polite"' in wc.PAGE


@needs_node
def test_plus_escapes_record_text(wc, tmp_path):
    h = _plus(wc, tmp_path, _topo(agents=_seats("<img src=x>codex")))
    assert "<img" not in h and ("codex", "type") in _who(h)


def _real(wc, tmp_path, status, age=0, raw=None, **req):
    """실제 원장 → topology() → 화면까지."""
    now = time.time()
    (wc.STATE / "request-ledger.json").write_text(raw if raw is not None else json.dumps({"requests": [
        {"id": "R9", "desc": "x", "classification": "execute", "status": status, "event_id": "e", "ts": "t", "ts_epoch": now - age, **req}]}), encoding="utf-8")
    wc._device_type = lambda: {"type": "노트북", "evidence": "시험"}
    return dict(_who(_plus(wc, tmp_path, wc.snapshot(git=_git("abc"), now=now)["topology"])))


@needs_node
@pytest.mark.parametrize("status,claude,orch", [
    ("pending", "type", "type"), ("verified", "type", "type"), ("completed", "rest", "idle"), ("deferred", "rest", "rest"), ("blocked", "rest", "alert"),
    ("approval_required", "rest", "alert"), ("out_of_scope", "rest", "idle"), ("invalid_registration", "rest", "idle")])
def test_plus_claude_types_only_while_work_is_running(wc, tmp_path, status, claude, orch):
    got = _real(wc, tmp_path, status)
    assert (got["claude"], got["orch"]) == (claude, orch)


@needs_node
def test_plus_stale_request_is_not_shown_as_working(wc, tmp_path):
    got = _real(wc, tmp_path, "pending", age=wc.STALE_S + 60)
    assert (got["claude"], got["orch"]) == ("old", "old")                       # 모르는 것을 «대기» 로 쉬게 하지 않는다


@needs_node
@pytest.mark.parametrize("ver,claude,orch", [("PASS", "type", "type"), ("PARTIAL", "type", "type"), ("FAIL", "rest", "alert"), ("BLOCKED", "rest", "alert")])
def test_plus_failed_check_is_not_shown_as_working(wc, tmp_path, ver, claude, orch):
    got = _real(wc, tmp_path, "verified", verification=ver)
    assert (got["claude"], got["orch"]) == (claude, orch)


@needs_node
@pytest.mark.parametrize("age,pose", [(10, "cheer"), (30 * 86400, "idle")])
def test_plus_old_pass_is_not_celebrated(wc, tmp_path, age, pose):
    (wc.STATE / "regression-gate.json").write_text(json.dumps({"status": "pass", "tree": "b", "at": time.time() - age}), encoding="utf-8")
    assert _real(wc, tmp_path, "pending")["worker"] == pose


@needs_node
@pytest.mark.parametrize("ago,pose", [(5, "cheer"), (3600, "idle")])
def test_plus_gate_cheer_follows_finish_time(wc, tmp_path, ago, pose):
    """게이트가 남기는 at·tested_at 은 시작 시각 (실측 63~89분 소요) — 방금 끝난 통과는 끝난 시각으로 판단한다."""
    from datetime import datetime, timezone
    end = time.time() - ago
    (wc.STATE / "regression-gate.json").write_text(json.dumps({
        "status": "pass", "tree": "b", "at": int(end - 4300), "tested_at": int(end - 4300),
        "gate_timing": {"finished_at": datetime.fromtimestamp(end, timezone.utc).isoformat()}}), encoding="utf-8")
    assert _real(wc, tmp_path, "pending")["worker"] == pose


@needs_node
@pytest.mark.parametrize("age,pose", [(10, "cheer"), (30 * 86400, "idle")])
def test_plus_old_completion_is_not_celebrated(wc, tmp_path, age, pose):
    from datetime import datetime
    got = _real(wc, tmp_path, "completed", age=age, completed_at=datetime.fromtimestamp(time.time() - age).isoformat(timespec="seconds"))
    assert got["orch"] == pose


@needs_node
@pytest.mark.parametrize("raw,bad", [('{"requests": [', True), ('{"requests": []}', False)])
def test_unreadable_ledger_is_not_called_empty(wc, raw, bad):
    (wc.STATE / "request-ledger.json").write_text(raw, encoding="utf-8")
    s = wc.snapshot(git=_git("abc"))
    assert ("읽지 못함" in s["note"]) is bad and ("읽지 못함" in _nodes(s["topology"])["orch"]["detail"]) is bad


@needs_node
@pytest.mark.parametrize("roles,want", [(["qa"] * 6 + ["codex:codex-rescue"], "codex"), (["codex"] * 6 + ["qa"], "worker")])
def test_plus_every_recorded_role_gets_a_seat(wc, tmp_path, roles, want):
    h = _zone(_plus(wc, tmp_path, _topo(agents={"state": "실행 7개", "count": 7, "seats": [{"name": r, "on": True} for r in roles[:6]], "roles": roles})), "agents")
    assert [r for r, _ in _who(h)].count(want) == 1 and len(_who(h)) == 6
    names = re.findall(r'class="nm ag"[^>]*>([^<]*)<', h)
    assert len(names) == 6 and names[5][:2] == roles[6][:2]                     # 이름표도 앉은 사람 것


@needs_node
@pytest.mark.parametrize("mode", ["2d", "3d", "3d+"])
def test_detail_is_not_rewritten_when_text_is_same(wc, tmp_path, mode):
    """aria-live 칸 — 다른 구역만 바뀌었는데 다시 쓰면 같은 글을 또 읽는다."""
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"t": _topo(github={"state": "kit bbb"})}, {"t": _topo(github={"state": "kit ccc"})}], store={"twMode": mode})
    assert [x["said"] for x in o] == [o[0]["said"]] * 3
    o = _run_page(wc, tmp_path, [{"t": _topo()}, {"key": "Enter", "on": "gate"}, {"t": _topo(github={"state": "kit bbb"})}, {"t": _topo(github={"state": "kit ccc"})}], store={"twMode": mode})
    assert [x["said"] - o[0]["said"] for x in o] == [0, 1, 1, 1]               # 고른 구역이 있어도 글이 같으면 다시 쓰지 않음


@pytest.mark.parametrize("raw,word", [('{"requests": [', "읽지 못함"), ("{}", "읽지 못함"), (None, "없음"), ('{"requests": []}', "있음")])
def test_ledger_zone_tells_unreadable_from_missing(wc, raw, word):
    if raw is not None:
        (wc.STATE / "request-ledger.json").write_text(raw, encoding="utf-8")
    (wc.ROOT / ".ai-collab").mkdir()
    (wc.ROOT / ".ai-collab" / "state.json").write_text("{}", encoding="utf-8")
    wc._device_type = lambda: {"type": "노트북", "evidence": "시험"}
    n = _nodes(wc.snapshot(git=_git("abc"))["topology"])["ledger"]
    assert f"요청 원장 {word}" in n["detail"] and ("UNKNOWN" in n["state"]) is (word != "있음")     # 없어도 0건이라 단정하지 않음 (현재 요청 칸의 «미측정» 과 같은 기준)


def test_missing_records_are_not_described_as_none(wc):
    """기록 파일이 없으면 «요청 없음»·«Agent 없음» 이라 단정하지 않는다 — 읽은 뒤 비어 있을 때만 그렇게 쓴다."""
    s = wc.snapshot(git=_git("abc"))
    n = _nodes(s["topology"])
    assert [s["note"], n["orch"]["detail"]] == ["이 PC 요청 원장이 없음"] * 2
    assert [n["collab"]["detail"], n["agents"]["detail"]] == ["협업 원장이 없거나 읽지 못함", "Agent 기록 없음"]
    (wc.STATE / "request-ledger.json").write_text('{"requests": []}', encoding="utf-8")
    (wc.ROOT / ".ai-collab").mkdir()
    (wc.ROOT / ".ai-collab" / "state.json").write_text('{"requests": {}}', encoding="utf-8")
    s = wc.snapshot(git=_git("abc"))
    assert [s["note"], _nodes(s["topology"])["collab"]["detail"]] == ["이 PC 원장에 실행 요청 없음", "보고한 협업 요청 없음"]


@pytest.mark.parametrize("raw", ["[1]", '"x"', "3"])
def test_wrong_shaped_collab_file_is_unknown_not_a_crash(wc, raw):
    (wc.ROOT / ".ai-collab").mkdir()
    (wc.ROOT / ".ai-collab" / "state.json").write_text(raw, encoding="utf-8")
    (wc.STATE / "request-ledger.json").write_text(json.dumps({"requests": [{"id": "R9", "desc": "x", "classification": "execute", "status": "pending"}]}), encoding="utf-8")
    wc._device_type = lambda: {"type": "노트북", "evidence": "시험"}
    assert _nodes(wc.snapshot(git=_git("abc"))["topology"])["collab"]["observed"] is False


@needs_node
def test_plus_broken_ledger_is_unknown_not_resting(wc, tmp_path):
    (wc.ROOT / ".ai-collab").mkdir()
    (wc.ROOT / ".ai-collab" / "state.json").write_text('{"requests": {', encoding="utf-8")
    got = _real(wc, tmp_path, "", raw='{"requests": [')
    assert got["orch"] == got["claude"] == got["chatgpt"] == "unk"


@needs_node
def test_plus_legend_tells_each_state_in_words(wc, tmp_path):
    steps = [{"t": _topo(agents={"state": "실행 7개", "count": 7, "seats": [{"name": "a", "on": True}] * 6, "roles": ["a"] * 6 + ["codex-auto"]})},
             {"t": _topo(**{i: {"state": "UNKNOWN", "observed": False, "count": 0} for i in NODE_IDS})}, {"t": {"nodes": [], "edges": []}}]
    o = [re.sub("<[^>]+>", "|", x["legend"]) for x in _run_page(wc, tmp_path, steps, store={"twMode": "3d+"})]
    assert "Codex · 작업 중" in o[0] and "Orchestrator · 완료" in o[0]           # 7번째 Agent 도 센다
    assert "Codex · 실행 기록 없음" in re.sub("<[^>]+>", "|", _run_page(wc, tmp_path, [{"t": _topo(agents=_seats())}], store={"twMode": "3d+"})[0]["legend"])
    assert "Claude · UNKNOWN" in o[1] and "Codex · UNKNOWN" in o[1] and "Worker · UNKNOWN" in o[1] and o[2] == ""


@pytest.mark.parametrize("head,collab,prop", [("aaaa1111", "최신 보고", "1/1 현재 HEAD"), (None, "UNKNOWN", "UNKNOWN")])
def test_failed_git_lookup_leaves_zones_unknown(wc, head, collab, prop):
    """git 조회가 실패하면 협업은 «최신 보고», 전파는 «0/1 현재 HEAD» 로 확인한 것처럼 보였다."""
    (wc.ROOT / ".ai-collab").mkdir()
    (wc.ROOT / ".ai-collab" / "state.json").write_text(json.dumps({"requests": {"R9": {"status": "PARTIAL", "answered": {".ai-collab/reviews/R9.md": "b1"}}}}), encoding="utf-8")
    (wc.ROOT / ".claude" / "logs" / "merge-to-target-runs.jsonl").write_text(json.dumps({"target": "A", "head": "aaaa1111", "status": "ok"}), encoding="utf-8")
    git = lambda *a: None if not head else head if a == ("rev-parse", "HEAD") else "b1" if a[:1] == ("rev-parse",) else "" if a[0] == "status" else None
    n = _nodes(wc.snapshot(git=git)["topology"])
    assert (n["collab"]["state"], n["prop"]["state"]) == (collab, prop)


def test_recorded_failure_keeps_the_zone_when_head_is_unknown(wc):
    """성공 기록이 있는 다른 대상을 확인 못 한다고 기록된 실패까지 UNKNOWN 으로 가리지 않는다."""
    (wc.ROOT / ".claude" / "logs" / "merge-to-target-runs.jsonl").write_text(
        "\n".join(json.dumps({"target": t, "head": "aaaa1111", "status": st}) for t, st in (("A", "failed"), ("B", "ok"))), encoding="utf-8")
    n = _nodes(wc.snapshot(git=_git(None))["topology"])["prop"]
    assert (n["observed"], n["state"]) == (True, "실패 1개 · 미측정 1개")


def test_header_says_unmeasured_when_head_is_unknown(wc):
    assert "kit 미측정 ·" in wc.text_view(wc.snapshot(git=_git(None)))


@needs_node
@pytest.mark.parametrize("mode", ["2d", "3d", "3d+"])
def test_failed_gate_zone_has_the_failure_color(wc, tmp_path, mode):
    got = {s: re.match(r'<g class="tw-n ?([a-z]*)', _group(_run_page(wc, tmp_path, [{"t": _topo(gate={"state": s})}], store={"twMode": mode})[0]["html"], "gate")).group(1)
           for s in wc._KIND.values() if s.startswith("실패") or s == "기존 실패만"}
    assert got == {"실패(신규 회귀)": "bad", "실패(문법)": "bad", "실패(성능)": "bad", "기존 실패만": ""}
