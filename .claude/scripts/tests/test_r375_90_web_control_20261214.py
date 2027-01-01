"""R375 90차 웹 관제 최소 수직 — 격리 fixture (운영 원장·실제 브라우저 X)."""
import importlib.util
import json
import os
import sys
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
    spec = importlib.util.spec_from_file_location("wc_under_test", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.ROOT = tmp_path
    m.STATE = tmp_path / ".claude" / "state"
    m.SERVER_FILE = m.STATE / "web-control.json"
    return m


def _ledger(m, reqs):
    (m.STATE / "request-ledger.json").write_text(json.dumps({"requests": reqs}), encoding="utf-8")


def _git(head="aaaa1111", dirty="", blobs=None):
    blobs = blobs or {}

    def g(*args):
        if args == ("rev-parse", "HEAD"):
            return head
        if args[0] == "status":
            return dirty
        if args[0] == "rev-parse" and args[1].startswith("HEAD:"):
            return blobs.get(args[1][5:])
        return None
    return g


def _runs(m, rows):
    (m.ROOT / ".claude" / "logs" / "merge-to-target-runs.jsonl").write_text(
        "\n".join(json.dumps(r) for r in rows), encoding="utf-8")


def _req(**kw):
    base = {"id": "R1", "desc": "기능 추가", "classification": "execute", "status": "pending",
            "event_id": "e1", "ts": "t", "ts_epoch": time.time()}
    base.update(kw)
    return base


def test_no_request_is_not_complete(wc):
    s = wc.snapshot(git=_git())
    assert s["request"] is None and s["close_allowed"] is False


def test_in_progress_never_closable_and_no_fake_percent(wc):
    _ledger(wc, [_req()])
    s = wc.snapshot(git=_git())
    names = [x["name"] for x in s["stages"]]
    assert names == ["요청", "수신 확인", "해석", "개발", "검증", "독립 검토", "전파", "완료"]
    assert s["progress"] is None            # 분모 미확정 → % 없음
    assert s["close_allowed"] is False


def test_partial_items_give_real_denominator(wc):
    _ledger(wc, [_req(items=[{"state": "done"}, {"state": "open"}, {"state": "na"}, {"state": "open"}])])
    s = wc.snapshot(git=_git())
    assert s["progress"] == {"done": 2, "total": 4, "pct": 50}
    assert s["close_allowed"] is False


def test_all_done_and_propagated_enables_close(wc):
    _ledger(wc, [_req(status="done", verification="PASS", items=[{"state": "done"}])])
    _runs(wc, [{"target": "A", "head": "aaaa1111", "status": "ok"},
               {"target": "B", "head": "aaaa1111", "status": "ok"}])
    s = wc.snapshot(git=_git(head="aaaa1111"))
    assert s["complete"] is True and s["close_allowed"] is True


@pytest.mark.parametrize("head,dirty,want", [("aaaa1111", None, "완료"), (None, "", "미측정")])
def test_failed_git_lookup_is_not_measured(wc, head, dirty, want):
    """git status 실패는 «변경 없음» 으로 보여 닫기가 켜졌고, HEAD 조회 실패는 대상이 «구버전 적용» 으로 보였다."""
    _ledger(wc, [_req(status="done", verification="PASS")])
    _runs(wc, [{"target": "A", "head": "aaaa1111", "status": "ok"}])
    s = wc.snapshot(git=_git(head=head, dirty=dirty))
    assert ([x["state"] for x in s["stages"] if x["name"] == "전파"], s["propagation"]["targets"][0]["state"], s["close_allowed"]) == ([wc.UNK], want, False)


@pytest.mark.parametrize("head,dirty", [("aaaa1111", None), (None, "")])
def test_recorded_failure_stays_visible_when_git_lookup_fails(wc, head, dirty):
    """기록으로 확인된 전파 실패는 git 조회가 실패해도 미측정으로 덮지 않는다."""
    _ledger(wc, [_req(status="done", verification="PASS")])
    _runs(wc, [{"target": "A", "head": "aaaa1111", "status": "failed"}])
    s = wc.snapshot(git=_git(head=head, dirty=dirty))
    assert ([x["state"] for x in s["stages"] if x["name"] == "전파"], s["close_allowed"]) == ([wc.FAIL], False)


@pytest.mark.parametrize("rows,dirty,verif", [
    ([{"target": "A", "head": "aaaa1111", "status": "failed"}], "", "PASS"),        # 전파 실패
    ([{"target": "A", "head": "old00000", "status": "ok"}], "", "PASS"),             # 구버전 적용
    ([{"target": "A", "head": "aaaa1111", "status": "ok"}], " M x.py", "PASS"),      # 커밋 전
    ([{"target": "A", "head": "aaaa1111", "status": "ok"}], "", "PARTIAL"),          # 검증 부분
    ([], "", "PASS"),                                                               # 전파 기록 없음 = 미측정
])
def test_any_gap_blocks_close(wc, rows, dirty, verif):
    _ledger(wc, [_req(status="done", verification=verif)])
    _runs(wc, rows)
    s = wc.snapshot(git=_git(head="aaaa1111", dirty=dirty))
    assert s["close_allowed"] is False


def test_stale_open_request_flagged(wc):
    _ledger(wc, [_req(ts_epoch=time.time() - 7 * 3600)])
    s = wc.snapshot(git=_git())
    assert s["request"]["stale"] is True and s["close_allowed"] is False


def test_collab_ack_version(wc):
    (wc.ROOT / ".ai-collab" / "state.json").write_text(json.dumps({"requests": {
        "R9": {"status": "PARTIAL", "answered": {".ai-collab/reviews/R9.md": "b1"}},
        "R8": {"status": "PARTIAL", "answered": {".ai-collab/reviews/R8.md": "c1"}}}}), encoding="utf-8")
    s = wc.snapshot(git=_git(blobs={".ai-collab/reviews/R9.md": "b2", ".ai-collab/reviews/R8.md": "c1"}))
    acks = {c["id"]: c["ack"] for c in s["collab"]}
    assert "보고 전" in acks["R9"] and acks["R8"] == "최신 지시에 보고함"


def test_collab_batch_lookup_reviews_and_requests(wc):
    (wc.ROOT / ".ai-collab" / "state.json").write_text(json.dumps({"requests": {
        "R9": {"status": "PARTIAL", "answered": {".ai-collab/reviews/R9.md": "b1"}},
        "R8": {"status": "PARTIAL", "answered": {".ai-collab/requests/R8.md": "c1"}}}}), encoding="utf-8")
    calls = []

    def g(*args):
        calls.append(args)
        if args[0] == "ls-tree":
            return ("100644 blob b2\t.ai-collab/reviews/R9.md\n"
                    "100644 blob c1\t.ai-collab/requests/R8.md")
        return None
    acks = {c["id"]: c["ack"] for c in wc._collab(g)}
    assert "보고 전" in acks["R9"] and acks["R8"] == "최신 지시에 보고함"
    assert sum(1 for c in calls if c[0] == "ls-tree") == 1 and not any(c[0] == "rev-parse" for c in calls)


def test_text_view_for_headless(wc):
    _ledger(wc, [_req()])
    out = wc.text_view(wc.snapshot(git=_git()))
    assert "분모 미확정" in out and "닫기: 불가" in out


def _serve(wc):
    wc.IDLE_S = 60
    t = threading.Thread(target=wc.serve, daemon=True)
    t.start()
    for _ in range(50):
        if wc.SERVER_FILE.exists():
            break
        time.sleep(0.1)
    return json.loads(wc.SERVER_FILE.read_text())


def _status(port, path, host=None, origin=None, timeout=30):
    """12-26 게이트 a37be80e: 전체 실행(일꾼 6 · gw5)에서만 `/api/state?t=<정상 토큰>` 이 5초 안에 응답 못 해 None(시간 초과)
    → 단독 재시험 통과 · 같은 꼴 보류 12-15 afb576a7·12-17 b14d866f (게이트 기록 351개 중 3개) · 정상 응답은 snapshot 에 git 조회가 들어 있음(web-control.py:72-77·1029) · 부하 때 5초를 넘긴 것이 원인이라는 것은 [추정].
    판정 대상은 상태 코드(403/200)라 응답 대기만 늘린다 (거부 경로는 즉시 403 이라 영향 없음)."""
    rq = urllib.request.Request(f"http://127.0.0.1:{port}{path}")
    if host:
        rq.add_header("Host", host)
    if origin:
        rq.add_header("Origin", origin)
    try:
        return urllib.request.urlopen(rq, timeout=timeout).status
    except Exception as e:
        code = getattr(e, "code", None)
        if code is not None:
            return code
        # 상태 코드가 없는 실패(시간 초과·연결 거부)는 None 대신 원인을 돌려 단언 메시지에 남긴다 (12-26 설계 검증)
        return "응답 없음 %s: %s (대기 %s초)" % (type(e).__name__, e, timeout)


def test_loopback_token_host_origin(wc, monkeypatch):
    _ledger(wc, [_req()])
    info = _serve(wc)
    p, t = info["port"], info["token"]
    assert _status(p, "/api/state") == 403
    assert _status(p, "/api/state?t=wrong") == 403
    assert _status(p, f"/api/state?t={t}", host="evil.example") == 403
    assert _status(p, f"/api/state?t={t}", origin="http://evil.example") == 403
    assert _status(p, f"/api/state?t={t}") == 200
    assert _status(p, f"/?t={t}") == 200


def test_reuse_server_and_no_duplicate_tab(wc, monkeypatch):
    _ledger(wc, [_req()])
    info = _serve(wc)
    monkeypatch.setattr(wc, "_pid_alive", lambda pid: True)
    spawned = []
    monkeypatch.setattr(wc, "_spawn_server", lambda rid: spawned.append(rid))
    opened = []
    r1 = wc.open_control("R1", browser=lambda u: opened.append(u) or True)
    assert r1["opened"] is True and not spawned
    _status(info["port"], f"/api/state?t={info['token']}")       # 탭이 조회 중
    r2 = wc.open_control("R1", browser=lambda u: opened.append(u) or True)
    assert r2["opened"] is False and len(opened) == 1 and not spawned


def test_browser_failure_does_not_block(wc, monkeypatch):
    _serve(wc)
    monkeypatch.setattr(wc, "_pid_alive", lambda pid: True)

    def boom(u):
        raise RuntimeError("no browser")
    r = wc.open_control("R1", browser=boom)
    assert r["ok"] is True and r["opened"] is False and "브라우저" in r["reason"]


def test_close_does_not_touch_ledger(wc):
    _ledger(wc, [_req(status="done", verification="PASS")])
    before = (wc.STATE / "request-ledger.json").read_bytes()
    wc.snapshot(git=_git())
    assert "window.close" in wc.PAGE and "/api/close" not in wc.PAGE
    assert (wc.STATE / "request-ledger.json").read_bytes() == before


def test_hook_disabled_by_env(monkeypatch, tmp_path):
    sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
    import ledger_auto_register as lar
    calls = []
    monkeypatch.setattr("subprocess.Popen", lambda *a, **k: calls.append(a))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(KIT))
    monkeypatch.setenv("ORCH_WEB_CONTROL", "0")
    lar._open_web_control("R1")
    assert calls == []
    monkeypatch.setenv("ORCH_WEB_CONTROL", "1")
    lar._open_web_control("R1")
    assert len(calls) == 1 and "open" in calls[0][0]


def test_gate_running_with_filetime_start(wc, monkeypatch):
    """proc_start 가 FILETIME 이어도 살아 있는 게이트를 실행 중으로 (pid 재사용만 제외)."""
    import types
    started = 1797213621
    ft = str(int((started + 11644473600 + 1) * 1e7))          # 표시 1초 뒤 시작 = 같은 프로세스
    (wc.STATE / "gate-isolated.running.json").write_text(json.dumps({"tree": "t" * 40, "pid": 4242, "started": started}))
    fake = types.SimpleNamespace(pid_state=lambda pid: "alive", proc_start=lambda pid: ft)
    monkeypatch.setitem(sys.modules, "proc_lock", fake)
    assert len(wc._gate()["running"]) == 1
    fake.proc_start = lambda pid: str(int((started + 11644473600 + 600) * 1e7))   # 10분 뒤 시작 = 재사용 pid
    assert wc._gate()["running"] == []


def test_148979f9_resources_show_admission_reason_and_procs_unknown_on_failure(wc, monkeypatch):
    """148979f9 «웹관제표시»: 현재 PC admission(대기 이유)·작업 비용·프로세스 수 표시 · 측정 실패 = UNKNOWN (0·정상으로 채우지 않음)."""
    import types
    rs = types.SimpleNamespace(commit_memory=lambda: {"measured": True, "used_gb": 9, "limit_gb": 10, "percent": 90},
                               memory_admission=lambda: {"level": "blocked", "max_parallel": 0, "reason": "commit 여유 부족",
                                                         "thresholds": {"task_est_gb": 1.0}})
    iv = types.SimpleNamespace(_gate_conditions=lambda: {"python_procs": 4, "claude_procs": 2})
    monkeypatch.setitem(sys.modules, "repair_sandbox", rs)
    monkeypatch.setitem(sys.modules, "independent_verifier", iv)
    r = wc._resources(time.time())
    assert r["admission"] == {"level": "blocked", "max_parallel": 0, "reason": "commit 여유 부족", "task_est_gb": 1.0}
    assert r["procs"] == "python 4 · claude 2"

    def boom():
        raise OSError("x")
    monkeypatch.setitem(sys.modules, "repair_sandbox", types.SimpleNamespace(commit_memory=boom, memory_admission=boom))
    monkeypatch.setitem(sys.modules, "independent_verifier", types.SimpleNamespace(_gate_conditions=lambda: {"error": "AccessDenied"}))
    r = wc._resources(time.time())
    assert r["admission"]["level"] == wc.UNK and r["admission"]["reason"] == wc.UNK and r["procs"] == wc.UNK


def test_d65d_gate_kind_and_stopped_marker(wc, monkeypatch):
    """d65df684 «상태 구분 표시»: 기록된 결과만으로 정상·timeout·자원부족·실패 구분 · 프로세스 없는 실행 표시 + 그 트리 결과 없음 = 중단."""
    K = wc._gate_kind
    assert K({}) == wc.UNK
    assert K({"status": "pass"}) == "정상"
    assert K({"status": "unverified", "reason": "시험 실행 오류 (rc=-1) — 시간 초과 2400s"}) == "timeout"
    assert K({"status": "blocked", "reason": "메모리 보류 — commit 여유 부족"}) == "자원부족"
    assert K({"status": "regression", "reason": "신규 실패 2"}) == "실패(신규 회귀)"
    (wc.STATE / "gate-isolated.running.json").write_text(json.dumps({"pid": 999999, "tree": "abcdef1234567890", "started": 1}), encoding="utf-8")
    monkeypatch.setattr(wc, "_pid_alive", lambda pid: False)
    g = wc._gate()
    assert g["stopped"] == [{"tree": "abcdef123456", "since": 1}] and g["running"] == []
    (wc.STATE / "regression-gate.abcdef123456.json").write_text("{}", encoding="utf-8")   # 결과 있음 = 정상 종료 뒤 남은 표시
    assert wc._gate()["stopped"] == []


def test_d65d_restart_and_interrupted_runs_are_distinguished(wc, monkeypatch):
    """12-17: 재시작(같은 트리 시작 2번 이상)·중단(시작 기록만 있고 결과 없음)·자원부족을 실제 시작 기록으로 구분 · 기록 없음 = 미관측."""
    assert wc._gate_runs(set()) is None
    log = wc.ROOT / ".claude" / "logs" / "gate-reuse.log"
    rows = [{"at": 1, "event": "run", "tree": "aaa"}, {"at": 2, "event": "run", "tree": "bbb"}, {"at": 3, "event": "busy", "tree": "bbb"},
            {"at": 4, "event": "run", "tree": "aaa"}, {"at": 5, "event": "run", "tree": "ccc"}]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\n{깨진 줄", encoding="utf-8")
    (wc.STATE / "regression-gate.aaa.json").write_text(json.dumps({"status": "blocked", "reason": "메모리 보류"}), encoding="utf-8")
    got = {r["tree"]: r for r in wc._gate_runs({"ccc"})}
    assert (got["aaa"]["state"], got["aaa"]["starts"], got["aaa"]["restarted"]) == ("자원부족", 2, True)
    assert (got["bbb"]["state"], got["bbb"]["restarted"]) == ("중단(결과 없음)", False)
    assert got["ccc"]["state"] == "실행 중"
    assert "x.restarted" in wc.PAGE


@pytest.mark.parametrize("res,want", [
    ({"status": "regression", "reason": "신규 실패 test_memory_admission.py"}, "실패(신규 회귀)"),
    ({"status": "regression", "reason": "신규 실패 test_x.py::test_시간 초과_rc=-1"}, "실패(신규 회귀)"),
    ({"status": "blocked", "reason": "전체 실행에서만 실패하고 … : t.py::test_timeout_rc=-1 자원 예약", "full_only_failures": ["t"]}, "보류(전체 실행에서만 실패)"),
    ({"status": "blocked", "reason": "시험 실행 오류 (rc=-2) — 메모리 95%"}, "자원부족"),
    ({"status": "blocked", "reason": "메모리 91% · commit 여유 1.0GB · 물리 여유 0.5GB — 600초 대기 후에도 절대 여유 부족"}, "자원부족"),
    ({"status": "blocked", "reason": "전체 게이트 시간 예산 소진", "status_before_deadline_check": "pass"}, "timeout"),
    ({"status": "blocked", "reason": "스테이징 안 된 수정이 남은 코드 파일 — admission.py"}, "보류(사유 확인 필요)"),
    ({"status": "blocked"}, "보류(사유 미기록)"),
])
def test_gate_kind_is_not_fooled_by_test_or_file_names(wc, res, want):
    """판정 5ec74d3b 반례: 실패 시험·파일 이름의 낱말이 원인으로 표시되면 안 됨."""
    assert wc._gate_kind(res) == want


def test_old_pass_does_not_hide_a_newer_interrupted_run(wc, monkeypatch):
    """판정 5ec74d3b 반례: 같은 트리 이전 PASS + 새 시작 후 중단 = 정상이 아니라 중단."""
    (wc.ROOT / ".claude" / "logs" / "gate-reuse.log").write_text(
        "\n".join(json.dumps({"at": a, "event": "run", "tree": "aaa"}) for a in (100, 900)), encoding="utf-8")
    f = wc.STATE / "regression-gate.aaa.json"
    f.write_text(json.dumps({"status": "pass", "tested_at": 101, "gate_timing": {"finished_at": "1970-01-01T00:05:00+00:00"}}), encoding="utf-8")
    assert wc._gate_runs(set())[0]["state"] == "중단(이전 결과만 있음)"
    (wc.STATE / "gate-isolated.running.json").write_text(json.dumps({"pid": 999999, "tree": "aaa", "started": 900}), encoding="utf-8")
    monkeypatch.setattr(wc, "_pid_alive", lambda pid: False)
    assert [x["tree"] for x in wc._gate()["stopped"]] == ["aaa"]
    f.write_text(json.dumps({"status": "pass", "gate_timing": {"finished_at": "1970-01-01T00:16:00+00:00"}}), encoding="utf-8")
    assert wc._gate_runs(set())[0]["state"] == "정상" and wc._gate()["stopped"] == []


@pytest.mark.parametrize("desc,extra,state,closable", [
    ("기능 추가", {}, "미측정", False),                            # 협업 원장은 있는데 연결 없음 = 모름 (완료 아님)
    ("abcd1234 보완", {}, "대기", False),                         # 판정 전 항목 key
    ("ffff0000 보완", {}, "완료", True),                          # 승인된 항목 key
    ("R8 처리", {}, "대기", False),
    ("기능 추가", {"review_key": "ffff0000" + "0" * 8}, "완료", True),
])
def test_unlinked_request_is_not_treated_as_review_not_needed(wc, desc, extra, state, closable):
    """판정 5ec74d3b(3fec6744): 연결 기록 없음을 «해당 없음» 으로 보아 완료되던 것."""
    seen = {"abcd1234" + "0" * 8: {"rid": "R8"}, "ffff0000" + "0" * 8: {"rid": "R8"}}
    (wc.ROOT / ".ai-collab" / "state.json").write_text(json.dumps({
        "requests": {"R8": {"status": "REVIEW"}}, "review_items_seen": seen, "review_items_done": {"ffff0000" + "0" * 8: {"at": "x"}}}), encoding="utf-8")
    _ledger(wc, [_req(status="done", verification="PASS", desc=desc, **extra)])
    _runs(wc, [{"target": "A", "head": "aaaa1111", "status": "ok"}])
    s = wc.snapshot(git=_git(head="aaaa1111"))
    assert {x["name"]: x["state"] for x in s["stages"]}["독립 검토"] == state
    assert s["close_allowed"] is closable


@pytest.mark.parametrize("raw,state,closable", [
    ('{"requests": {"R8": {"status": "REV', "미측정", False),       # 쓰다 잘린 원장
    ("[1]", "미측정", False),
    (None, "해당 없음", True),                                      # 협업을 쓰지 않는 저장소 (종전 그대로)
])
def test_unreadable_collab_ledger_blocks_close(wc, raw, state, closable):
    """읽지 못한 협업 원장을 «원장 없음» 으로 보아 검토 대기 중인 요청이 완료되던 것."""
    if raw is not None:
        (wc.ROOT / ".ai-collab" / "state.json").write_text(raw, encoding="utf-8")
    _ledger(wc, [_req(status="done", verification="PASS", desc="R8 처리")])
    _runs(wc, [{"target": "A", "head": "aaaa1111", "status": "ok"}])
    s = wc.snapshot(git=_git(head="aaaa1111"))
    assert {x["name"]: x["state"] for x in s["stages"]}["독립 검토"] == state
    assert s["close_allowed"] is closable


def test_shared_legacy_key_does_not_close_a_new_item(wc):
    """옛 절단 키를 두 항목이 함께 쓰면 옛 완료 기록으로 새 지시를 완료로 보지 않음 (판정 8f06b91e M02-04 종류)."""
    a, b = "a" * 16, "b" * 16
    seen = {a: {"rid": "R8", "legacy": "old1"}, b: {"rid": "R8", "legacy": "old1"}}
    assert wc._item_done(a, seen, {"old1": {"at": "x"}}) is None
    assert wc._item_done(a, {a: seen[a]}, {"old1": {"at": "x"}}) == {"at": "x"}
    assert wc._item_done(b, seen, {"old1": {"at": "x"}, b: {"at": "y"}}) == {"at": "y"}


def test_request_text_is_masked_before_display(wc):
    fake = "pass" + "word=" + "Zq9xT7mK2pLw4RvB"
    assert "Zq9xT7mK2pLw4RvB" not in wc._short("접속 " + fake + " 확인")
    assert wc._short("평범한 요청") == "평범한 요청"


def test_closure_counts_come_from_review_ledger_only(wc):
    """12-17 화면 개선: 종결 수 = 가장 최근 보고 요청의 검토 항목 원장 그대로 · 기록 없음 = None (비율을 만들지 않음)."""
    assert wc.snapshot(git=_git())["closure"] is None
    st = {"requests": {"R7": {"reported_at": "2026-12-01"}, "R8": {"reported_at": "2026-12-09"}},
          "review_items_seen": {"a" * 16: {"rid": "R8"}, "b" * 16: {"rid": "R8", "legacy": "old1"}, "c" * 16: {"rid": "R8"}, "d" * 16: {"rid": "R7"}},
          "review_items_done": {"a" * 16: {"at": "2026-12-09T01:00:00+00:00"}, "old1": {"at": "2026-12-08T01:00:00+00:00"}, "d" * 16: {"at": "x"}}}
    (wc.ROOT / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    c = wc.snapshot(git=_git())["closure"]
    assert (c["id"], c["done"], c["total"], c["pct"]) == ("R8", 2, 3, 66)
    assert [r["key"] for r in c["recent"]] == ["aaaaaaaa", "bbbbbbbb"]


def _collab_state(m, acked, blob="b1"):
    (m.ROOT / ".ai-collab/state.json").write_text(json.dumps({"acked": acked, "requests": {"R9": {
        "status": "PARTIAL", "answered": {".ai-collab/reviews/R9.md": blob}, "head_commit": "c" * 40, "report": "reports/R9.md"}}}), encoding="utf-8")


@pytest.mark.parametrize("acked,want", [({}, "미측정"), ({"blob": "b1", "at": "2026-12-17T00:00:00+00:00"}, "새 판 미수신"), ({"blob": "b2"}, "읽음 확인")])
def test_3fec_directive_receipt_is_separate_from_report(wc, acked, want):
    """지시 판 b2 · 보고는 b1 에 함: 읽음 확인과 보고 여부를 따로 보인다."""
    _collab_state(wc, {".ai-collab/reviews/R9.md": acked} if acked else {})
    c, = wc._collab(_git(blobs={".ai-collab/reviews/R9.md": "b2"}))
    assert c["received"] == want and c["ack"] == "새 지시 있음 · 아직 보고 전"


@pytest.mark.parametrize("url,ok", [("https://github.com/a/b.git", True), ("https://user:secret@github.com/a/b.git", False),
                                    ("git@github.com:a/b.git", False), ("https://evil.example/a/b", False), (None, False)])
def test_3fec_evidence_links_only_for_plain_github_remote(wc, url, ok):
    _collab_state(wc, {})
    g = _git(blobs={".ai-collab/reviews/R9.md": "b1"})
    c, = wc._collab(lambda *a: url if a[0] == "remote" else g(*a))
    assert bool(c["links"]) is ok and "secret" not in json.dumps(c)
    if ok:
        assert c["links"]["커밋"] == "https://github.com/a/b/commit/" + "c" * 40


def test_3fec_registered_target_without_record_is_shown_as_not_received(wc):
    """등록만 되고 적용 기록이 없는 대상이 빠지면 «전부 적용» 으로 보인다 (고치기 전 실패)."""
    _runs(wc, [{"target": "/x/a", "head": "aaaa1111", "status": "ok"}])
    (wc.STATE / "merge-targets.paused-until-R1.txt").write_text("# 설명\n/x/a\n/x/b\n", encoding="utf-8")
    _ledger(wc, [_req(status="completed", verification="PASS")])
    s = wc.snapshot(git=_git())
    assert {t["target"]: t["state"] for t in s["propagation"]["targets"]} == {"a": wc.DONE, "b": "미수신"}
    assert next(x for x in s["stages"] if x["name"] == "전파")["state"] == wc.WAIT and not s["complete"]


def test_held_target_shows_reason_and_unregistered_target_is_dropped(wc):
    """디스크 부족으로 미룬 대상이 사유 없이 «skipped» 로, 등록에서 뺀 대상의 옛 실패가 계속 «실패» 로 보이던 것."""
    (wc.STATE / "merge-targets.txt").write_text("/x/a\n/x/b\n", encoding="utf-8")
    _runs(wc, [{"target": "/x/gone", "head": "aaaa1111", "status": "failed", "rc": 2, "reason": "옛 실패"},
               {"target": "/x/a", "head": "aaaa1111", "status": "skipped", "rc": 0},
               {"target": "/x/b", "head": "aaaa1111", "status": "skipped", "rc": 2, "held": "volume", "reason": "여유 8.0GB < 10GB"}])
    _ledger(wc, [_req(status="completed", verification="PASS")])
    head = wc.snapshot(git=_git())
    got = {t["target"]: (t["state"], t["reason"]) for t in head["propagation"]["targets"]}
    st = next(x for x in head["stages"] if x["name"] == "전파")
    assert (got, st["state"]) == ({"a": (wc.DONE, ""), "b": ("보류", "여유 8.0GB < 10GB")}, wc.WAIT)


@pytest.mark.parametrize("reg, rows, want", [
    ("# 모두 뺌\n", [{"target": "/x/a", "head": "aaaa1111", "status": "failed"}], {}),
    ("/x/a\n", [{"target": "/x/a", "head": "aaaa1111", "status": "ok"}, {"target": "/x/a", "head": "aaaa1111", "status": "skipped", "rc": 2, "held": "volume"}], {"a": "완료"}),
    ("/x/a\n", [{"target": "/x/a", "head": "aaaa1111", "status": "skipped", "rc": 2, "reason": "메모리 부족"}], {"a": "보류"}),
    ("/x/a\n", [{"target": "/x/a", "head": "aaaa1111", "status": "skipped", "rc": 0, "reason": "경로 없음"}], {"a": "실패"}),
    ("/x/a\n", [{"target": "/x/a", "status": "skipped", "rc": 2, "held": "volume"}], {"a": "보류"}),
    (None, [{"target": "/x/a", "head": "aaaa1111", "status": "failed"}], {"a": "실패"})])
def test_target_list_empty_missing_or_already_applied(wc, reg, rows, want):
    """목록이 0개인 것과 목록 파일이 없는 것을 구분하지 않아 뺀 대상의 실패가 보이던 것 · 이미 적용된 커밋을 «보류» 로 보이던 것."""
    if reg is not None:
        (wc.STATE / "merge-targets.txt").write_text(reg, encoding="utf-8")
    _runs(wc, rows)
    assert {t["target"]: t["state"] for t in wc._propagation("aaaa1111")["targets"]} == want


def test_record_cut_inside_a_letter_does_not_hide_the_rest(wc):
    _runs(wc, [{"target": "/x/a", "head": "aaaa1111", "status": "ok"}])
    p = wc.ROOT / ".claude/logs/merge-to-target-runs.jsonl"
    p.write_bytes("{\"reason\": \"가".encode()[:-1] + b"\n" + p.read_bytes())
    assert wc._propagation("aaaa1111")["targets"][0]["state"] == wc.DONE


def test_3fec_fleet_shows_policy_match_trend_and_other_pc_not_received(wc):
    tpl = wc.ROOT / "setup/templates/vscode-settings.template.json"
    tpl.parent.mkdir(parents=True)
    tpl.write_text(json.dumps({"python.x": "__PYTHON_PATH__", "a": 1, "b": [1]}), encoding="utf-8")
    f = wc._fleet(lambda *a: "abc1234 2026-12-04T19:33:49+09:00", {})
    assert f["policy"]["head"] == "abc1234" and f["pcs"][0]["auto_dev"] == "미수신" and f["pcs"][0]["trend"] == []
    ap = wc.STATE / "vscode-template-applied.json"
    ap.write_text(json.dumps({"python.x": "C:/py", "a": 1, "b": [1]}), encoding="utf-8")
    assert wc._fleet(lambda *a: None, {})["pcs"][0]["auto_dev"] == "정책과 같음"
    ap.write_text(json.dumps({"python.x": "C:/py", "a": 2}), encoding="utf-8")
    rows = [{"at": i, "sec_all": 9, "during": {"cpu_avg": i, "peak_pct": 50}} for i in range(8)] + [{"at": 9, "during": {"cpu_avg": None, "peak_pct": None}}]
    (wc.ROOT / ".claude/logs/regression-gate-history.jsonl").write_text("깨진 줄\n" + "\n".join(map(json.dumps, rows)), encoding="utf-8")
    me, other = wc._fleet(lambda *a: None, {"admission": {"max_parallel": 4}})["pcs"]
    assert (me["auto_dev"], me["diff"], me["parallel"]) == ("정책과 다름", 2, 4)
    assert [t["cpu"] for t in me["trend"]] == [2, 3, 4, 5, 6, 7]                # 미측정 회차는 0 으로 세지 않고 뺌
    assert (other["name"], other["auto_dev"], other["parallel"], other["trend"]) == ("다른 PC", "미수신", "미수신", [])


def test_page_renders_in_real_browser_without_overflow_or_script_injection(wc):
    """실제(숨김) 브라우저로 세 폭 렌더 — 가로 넘침·스크립트 오류 0 · 원장 글자가 태그로 실행되지 않음 · 한국어 상태."""
    pw = pytest.importorskip("playwright.sync_api")
    _ledger(wc, [_req(desc='<img src=x onerror="window.hacked=1"> 5 < 6 & "x" 매우긴단어' + "가" * 80)])
    (wc.STATE / "band-hw.json").write_text(json.dumps({"ts": time.time(), "hw": "CPU 12%(8스레드) · RAM 95%(15/16GB)"}), encoding="utf-8")
    srv = wc._Srv(("127.0.0.1", 0), wc._H)
    srv.token, srv.last_hit = "tok", time.time()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pw.sync_playwright() as p:
            try:
                b = p.chromium.launch(headless=True)
            except Exception as e:  # noqa: BLE001
                pytest.skip(f"브라우저 없음: {type(e).__name__}")
            for w in (1920, 1366, 420):
                pg, err = b.new_page(viewport={"width": w, "height": 800}), []
                pg.on("pageerror", lambda e, err=err: err.append(str(e)))
                pg.goto(f"http://127.0.0.1:{srv.server_address[1]}/?t=tok")
                pg.wait_for_selector(".st", timeout=30000)
                assert pg.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth"), w
                assert not err and pg.evaluate("window.hacked === undefined") and pg.locator("#req img").count() == 0
                body = pg.inner_text("body")
                assert "5 < 6" in body and "pending" not in body and "협업 검토 항목 기록 없음" in body
                assert "자동 개발 환경" in body and "미수신" in body
                assert pg.locator("#res .bar.max").count() >= 1             # RAM 95% = 위험 색
            b.close()
    finally:
        srv.shutdown()


def test_unreadable_criteria_are_counted_as_not_met(wc):
    """읽을 수 없는 기준을 빼면 «1/1 충족» 이 된다 · 기준이 아예 없는 요청만 표시하지 않는다."""
    st = {"review_items_seen": {k: {"rid": r} for k, r in (("a", "R1"), ("b", "R2"), ("c", "R2"), ("d", "R3"))},
          "review_items_criteria": {"a": {"x": "글자"}, "b": {"x": {"state": "verified"}, "y": "글자"}, "c": "글자", "d": {}}}
    assert wc._criteria_count(st) == {"R1": {"met": 0, "user": 0, "total": 1}, "R2": {"met": 1, "user": 0, "total": 3}}


def test_orphan_count_separates_residents_and_is_unknown_on_failure(wc, monkeypatch):
    """12-29 3fec6744: 부모가 끝난 프로세스 수 · 일부러 떼어 띄운 상주는 따로 · 못 재면 0 이 아니라 UNKNOWN."""
    import types
    root = str(wc.ROOT)
    rows = {10: ("python.exe", 5, 100, ["python", root + "/x.py"]), 11: ("python.exe", 20, 100, ["python", root + "/y.py"]),        # 부모 없음 · 부모 있음
            12: ("python.exe", 5, 100, ["python", root + "/external-watchdog.py"]), 13: ("git.exe", 21, 100, ["git", "-C", root]),   # 상주 · 번호 재사용
            14: ("bash.exe", 5, 100, ["bash", "/elsewhere"]), 15: ("chrome.exe", 5, 100, [root]), 16: ("node.exe", 5, 100, None),   # 다른 폴더 · 다른 앱 · 접근 거부
            20: ("claude.exe", 1, 50, []), 21: ("claude.exe", 1, 900, [])}

    class P:
        def __init__(self, pid):
            self.pid, self.info = pid, {"name": rows[pid][0], "create_time": rows[pid][2]}

        def cmdline(self):
            if rows[self.pid][3] is None:
                raise ps.Error()
            return rows[self.pid][3]

        def cwd(self):
            return "/elsewhere"
    ps = types.SimpleNamespace(Error=type("E", (Exception,), {}), Process=P, process_iter=lambda a: [P(i) for i in rows])
    ps.NoSuchProcess = type("N", (ps.Error,), {})
    monkeypatch.setitem(sys.modules, "psutil", ps)
    monkeypatch.setitem(sys.modules, "runner", types.SimpleNamespace(ppid_snapshot=lambda: {k: v[1] for k, v in rows.items()}))
    assert wc._orphans() == "고아 2 (상주 1 제외 · 확인 못 한 것 1)"
    rows[12] = ("python.exe", 5, 100, ["python", "-m", "pytest", root + "/external-watchdog.py"])      # 상주 이름을 인자로 받은 고아 시험은 상주가 아니다
    assert wc._orphans() == "고아 3 (상주 0 제외 · 확인 못 한 것 1)"
    rows[12] = ("python.exe", 5, 100, ["python", root + "/test_worker_watchdog.py"])      # 이름이 비슷한 고아 시험도 상주가 아니다
    assert wc._orphans() == "고아 3 (상주 0 제외 · 확인 못 한 것 1)"
    rows[12] = ("powershell.exe", 5, 100, ["powershell", "-WindowStyle", "Hidden", "-File", root + "/watchdog-start.ps1"])
    assert wc._orphans() == "고아 2 (상주 1 제외 · 확인 못 한 것 1)"
    rows[12] = ("python.exe", 5, 100, ["python", root + "/run_test.py", "-f", "status-push"])      # -f 는 powershell 의 것만 스크립트 이름이다
    assert wc._orphans() == "고아 3 (상주 0 제외 · 확인 못 한 것 1)"
    other = "C:/other" if sys.platform == "win32" else "/other"
    rows[12] = ("python.exe", 5, 100, ["python", other + "/web-control.py", root + "/x"])      # 이름은 같지만 다른 폴더의 것
    assert wc._orphans() == "고아 3 (상주 0 제외 · 확인 못 한 것 1)"
    rows[12] = ("python.exe", 5, 100, ["python", "../other/web-control.py", root + "/x"])      # 상대 경로는 그 프로세스의 폴더 기준
    assert wc._orphans() == "고아 3 (상주 0 제외 · 확인 못 한 것 1)"
    rows[12] = ("python.exe", 5, 100, ["python", root + "/../elsewhere/web-control.py"])      # 글자로는 이 폴더로 시작해도 밖의 것
    assert wc._orphans() == "고아 3 (상주 0 제외 · 확인 못 한 것 1)"
    rows[12] = ("python.exe", 5, 100, ["python", "--check-hash-based-pycs", "never", root + "/web-control.py"])      # 옵션의 값은 스크립트가 아니다
    assert wc._orphans() == "고아 2 (상주 1 제외 · 확인 못 한 것 1)"
    for i in (10, 12, 13):
        rows[i] = (*rows[i][:3], None)
    assert wc._orphans() == f"{wc.UNK} (확인 못 한 것 4 · 상주 0)"        # 하나도 못 봤으면 «0» 이 아니다

    def boom():
        raise OSError("x")
    monkeypatch.setitem(sys.modules, "runner", types.SimpleNamespace(ppid_snapshot=boom))
    assert wc._orphans() == wc.UNK


def test_orphan_count_does_not_hold_the_status_page(wc, monkeypatch):
    """전체 프로세스 조회(2~3초)가 화면 갱신을 막지 않는다 — 첫 값 전에는 UNKNOWN, 그 뒤 60초 동안 다시 재지 않음."""
    import threading
    go, n = threading.Event(), []
    monkeypatch.setattr(wc, "_ORPHAN", {"at": None, "text": None, "busy": False})
    monkeypatch.setattr(wc, "_orphans", lambda: (n.append(1), go.wait(10), "고아 0")[-1])
    first = [wc._orphans_cached(), wc._orphans_cached()]
    go.set()
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon and "work" in t.name:
            t.join(10)
    assert (first, wc._orphans_cached(), len(n)) == ([f"{wc.UNK} (재는 중)"] * 2, "고아 0", 1)


@pytest.mark.parametrize("base,state,reason", [("aaaa1111", "완료", "이 PC 보다 새 커밋"), ("0000ffff", "구버전 적용", ""), (None, "구버전 적용", "")])
def test_target_with_a_newer_commit_is_not_called_old(wc, base, state, reason):
    """이 PC 가 pull 하기 전이면 더 새 판을 받은 대상이 «구버전 적용» 으로 보였다 · 갈라졌거나 모르는 커밋은 종전대로."""
    _runs(wc, [{"target": "/x/a", "head": "bbbb2222", "status": "ok"}])
    t, = wc._propagation("aaaa1111", lambda *a: base if a[0] == "merge-base" else None)["targets"]
    assert (t["state"], t["reason"]) == (state, reason)


def test_old_paused_list_is_ignored_when_the_real_list_exists(wc):
    (wc.STATE / "merge-targets.txt").write_text("/x/a\n", encoding="utf-8")
    (wc.STATE / "merge-targets.paused-until-R1.txt").write_text("/x/a\n/x/gone\n", encoding="utf-8")
    _runs(wc, [{"target": t, "head": "aaaa1111", "status": "ok"} for t in ("/x/a", "/x/gone")])
    assert [t["target"] for t in wc._propagation("aaaa1111")["targets"]] == ["a"]


@pytest.mark.parametrize("head,want", [("aaaa1111", "1개 대상 현재 HEAD 적용"), ("bbbb2222", "1개 대상 현재 HEAD 적용 (1개는 이 PC 보다 새 커밋)")])
def test_summary_says_when_a_target_is_ahead_of_this_pc(wc, head, want):
    _ledger(wc, [_req(status="done", verification="PASS")])
    _runs(wc, [{"target": "/x/a", "head": head, "status": "ok"}])
    g = _git()
    s = wc.snapshot(git=lambda *a: "aaaa1111" if a[0] == "merge-base" else g(*a))
    assert next(x for x in s["stages"] if x["name"] == "전파")["detail"] == want
