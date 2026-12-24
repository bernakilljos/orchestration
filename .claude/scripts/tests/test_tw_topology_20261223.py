"""R375 TW-1 (3fec6744·b30b3fbf·e48a2308) — Digital Twin 2D 토폴로지 패널 · 격리 fixture (운영 원장·실제 브라우저 X)."""
import importlib.util
import json
import re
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
