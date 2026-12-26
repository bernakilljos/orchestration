"""R375 URGENT-SCHEDULED-RESUME-PERMISSION-20261217 — 권한 차단 관측 슬라이스 (합성 이벤트 · 격리 폴더).

대상: tool-dispatch.py observe · trace.permission_record/record_permission_event/permission_incidents ·
      failure_circuit.classify_permission.
불변 (모든 경우): 표준 출력 없음(= retry·allow·deny·decision 을 내지 않음) · 종료 코드 0 · 거부 = BLOCKED_PERMISSION
      (성공·일반 실패 아님) · 도구 입력 원문·비밀값 미저장.
입력 모양 근거: Claude Code hooks 문서(2026-12-17 조회) PermissionDenied·PermissionRequest·Notification·PostToolUseFailure 절의 JSON 예.
실제 provider 거부를 일으키거나 우회하는 실험은 하지 않는다 — 전부 합성 입력.
"""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / ".claude" / "hooks" / "tool-dispatch.py"
LIB = ROOT / ".claude" / "scripts" / "lib"
HEAD_BLOB_BEFORE = "48d86882e5f27adcdebf577ebc5afd6978de82d9"   # 이 기능이 없던 tool-dispatch.py (역검증용)
SECRET = "hunter2-Zq9x-SECRETVALUE"
NO_WINDOW = {"creationflags": 0x08000000} if os.name == "nt" else {}
FORBIDDEN_OUT = ("retry", "allow", "deny", "decision", "permissionDecision", "updatedPermissions", "hookSpecificOutput")


def _denied(**over):
    d = {"session_id": "sess-A", "transcript_path": "/x/t.jsonl", "cwd": "/x", "permission_mode": "auto",
         "hook_event_name": "PermissionDenied", "tool_name": "Bash",
         "tool_input": {"command": f"initdb --datadir ./fixture --password={SECRET}",
                        "description": f"Initialize fixture data dir token={SECRET}"},
         "tool_use_id": "toolu_01AAA", "reason": "[Example Policy Name]"}
    d.update(over)
    return d


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def proj(tmp_path, monkeypatch):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    return tmp_path


@pytest.fixture
def td(proj):
    return _load("tool_dispatch_observe_under_test", HOOK)


@pytest.fixture
def fc():
    return _load("failure_circuit_observe_under_test", LIB / "failure_circuit.py")


@pytest.fixture
def tr(proj):
    return _load("trace_observe_under_test", LIB / "trace.py")


def _run(proj, payload, hook=HOOK, raw=None, timeout=60):
    data = raw if raw is not None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "PYTHONIOENCODING": "utf-8"}
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-X", "utf8", str(hook), "observe"], input=data, capture_output=True,
                       env=env, timeout=timeout, **NO_WINDOW)
    return r, time.perf_counter() - t0


def _rows(proj):
    p = proj / ".claude" / "logs" / "permission-blocks.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.is_file() else []


def _all_text(proj):
    out = []
    for f in proj.rglob("*"):
        if f.is_file():
            out.append(f.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(out)


def check_observe_result(r, rows, expect_status="BLOCKED_PERMISSION"):
    """관측 결과 검사기 (역검증 대상) — 위반이면 AssertionError."""
    assert r.returncode == 0, f"종료 코드 {r.returncode}"
    assert r.stdout == b"", f"표준 출력이 있음(판정 변경 위험): {r.stdout[:200]!r}"
    assert rows, "기록 없음"
    for row in rows:
        assert row["status"] == expect_status, row["status"]
        assert str(row["status"]).lower() not in ("success", "fail", "ok", "error"), "거부를 성공·일반 실패로 분류"
        assert SECRET not in json.dumps(row, ensure_ascii=False), "비밀값 저장"
        assert "command" not in row and "tool_input" not in row, "도구 입력 원문 저장"


# ── 1. 정상 기록 ─────────────────────────────────────────────────────
def test_denied_event_recorded_with_layer_time_id_reason(proj):
    r, sec = _run(proj, _denied())
    rows = _rows(proj)
    check_observe_result(r, rows)
    assert len(rows) == 1
    row = rows[0]
    assert row["event"] == "PermissionDenied" and row["layer"] == "provider_classifier"
    assert row["tool"] == "Bash" and row["tool_use_id"] == "toolu_01AAA" and row["permission_mode"] == "auto"
    assert row["reason_category"] == "classifier_policy" and row["reason_label"] == "Example Policy Name"
    assert row["at_utc"].endswith("Z") and row["at_local"][-5] in "+-" and abs(row["at"] - time.time()) < 120
    assert row["input_fp"] and len(row["input_fp"]) == 16 and row["input_keys"] == ["command", "description"]
    assert sec < 10, f"등록 예정 timeout(10초) 초과 {sec:.1f}s"
    log = (proj / ".claude" / "logs" / "tool-dispatch.log").read_text(encoding="utf-8")
    assert "observe" in log and "BLOCKED_PERMISSION" in log and "first=True" in log


# ── 2. 비밀 가림 · 민감 입력은 지문만 ────────────────────────────────
def test_secret_never_stored_anywhere(proj):
    r, _ = _run(proj, _denied(reason=f"[Policy] detail password={SECRET}"))
    check_observe_result(r, _rows(proj))
    assert SECRET not in _all_text(proj)
    assert SECRET.encode() not in r.stderr
    row = _rows(proj)[0]
    assert "[MASKED]" in row["what"] and "initdb" not in json.dumps(row)


def test_notify_line_has_no_secret(td, tr, fc):
    rec = tr.permission_record(_denied(), fc.classify_permission(_denied()))
    line = td._observe_line(rec)
    assert SECRET not in line and "initdb" not in line
    assert "BLOCKED_PERMISSION" in line and "provider 분류기" in line and "toolu_01AAA" in line and rec["key"] in line
    assert "재시도" in line and "금지" in line


# ── 3. 같은 사건 묶기 ────────────────────────────────────────────────
def test_same_incident_grouped_and_notified_once(td, tr, proj, monkeypatch):
    calls = []
    monkeypatch.setattr(td, "_observe_notify", lambda root, line: calls.append(line) or "queued")
    for i in range(3):   # 같은 작업을 다시 시도해 거부 3회 (tool_use_id 만 다름)
        box = {}
        td._observe_work(json.dumps(_denied(tool_use_id=f"toolu_{i}")).encode(), box)
    rows = _rows(proj)
    assert len(rows) == 3 and len({r["key"] for r in rows}) == 1
    assert len(calls) == 1, "같은 사건 반복 알림"
    inc = tr.permission_incidents(proj)
    assert len(inc) == 1 and inc[0]["count"] == 3 and inc[0]["status"] == "BLOCKED_PERMISSION"
    # 다른 작업(입력이 다름)·다른 세션은 새 사건
    td._observe_work(json.dumps(_denied(tool_input={"command": "other", "description": "other"})).encode(), {})
    td._observe_work(json.dumps(_denied(session_id="sess-B")).encode(), {})
    assert len(tr.permission_incidents(proj)) == 3 and len(calls) == 3


def test_dedup_window_expiry_renotifies(td, tr, proj, monkeypatch):
    calls = []
    monkeypatch.setattr(td, "_observe_notify", lambda root, line: calls.append(line) or "queued")
    td._observe_work(json.dumps(_denied()).encode(), {})
    marker = next((proj / ".claude" / "state" / "permission-blocks.d").glob("*.json"))
    old = time.time() - tr.PERMISSION_DEDUP_SEC - 60
    os.utime(marker, (old, old))
    td._observe_work(json.dumps(_denied()).encode(), {})
    td._observe_work(json.dumps(_denied()).encode(), {})
    assert len(calls) == 2


# ── 4. 깨진 입력 ─────────────────────────────────────────────────────
@pytest.mark.parametrize("raw", [b"", b"{not json", b"[1,2,3]", b"\xff\xfe\x00garbage", b'"text"'])
def test_broken_input_is_unknown_not_success(proj, raw):
    r, _ = _run(proj, None, raw=raw)
    assert r.returncode == 0 and r.stdout == b""
    rows = _rows(proj)
    assert len(rows) == 1 and rows[0]["status"] == "UNKNOWN" and rows[0]["reason_category"] == "unparsed_input"
    assert rows[0]["layer"] == "unknown"
    assert not (proj / ".claude" / "state" / "permission-blocks.d").exists()   # 알 수 없는 입력은 표시·표식 없음


def test_missing_fields_still_recorded(proj):
    r, _ = _run(proj, {"hook_event_name": "PermissionDenied"})
    rows = _rows(proj)
    check_observe_result(r, rows)
    assert rows[0]["reason_category"] == "unknown" and rows[0]["tool_use_id"] is None and rows[0]["input_fp"] is None


def test_wrong_types_do_not_crash(proj):
    r, _ = _run(proj, _denied(reason=123, tool_input="rm x", tool_name=["a"], session_id={"a": 1}))
    rows = _rows(proj)
    check_observe_result(r, rows)
    assert rows[0]["reason_category"] == "unknown" and rows[0]["input_keys"] is None


# ── 5. 기록 저장 실패 ────────────────────────────────────────────────
def test_storage_failure_keeps_exit0_and_no_output(tmp_path):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "logs").write_text("logs 자리에 파일", encoding="utf-8")   # 폴더를 못 만들어 저장 실패
    r, _ = _run(tmp_path, _denied())
    assert r.returncode == 0 and r.stdout == b""
    assert "저장 실패" in r.stderr.decode("utf-8", "replace")
    assert SECRET.encode() not in r.stderr


def test_storage_failure_reported_in_result(tr, fc, tmp_path):
    bad = tmp_path / "broken"                      # 격리 폴더 안의 별도 뿌리 (logs·state 자리에 파일)
    (bad / ".claude").mkdir(parents=True)
    (bad / ".claude" / "logs").write_text("x", encoding="utf-8")
    (bad / ".claude" / "state").write_text("x", encoding="utf-8")
    rec = tr.permission_record(_denied(), fc.classify_permission(_denied()))
    res = tr.record_permission_event(rec, bad)
    assert res["stored"] is False and res["first"] is None and "기록 실패" in res["error"] and "표식 실패" in res["error"]


def test_notify_failure_does_not_change_result(td, proj, monkeypatch):
    def boom(root, line):
        raise OSError("알림 통로 없음")
    monkeypatch.setattr(td, "_observe_notify", boom)
    monkeypatch.setattr(sys, "stdin", type("S", (), {"buffer": __import__("io").BytesIO(json.dumps(_denied()).encode())})())
    assert td._observe_main() == 0
    assert len(_rows(proj)) == 1                       # 기록은 남고
    assert "ERROR OSError" in (proj / ".claude" / "logs" / "tool-dispatch.log").read_text(encoding="utf-8")


def test_notify_without_writer_reports_no_writer(td, proj):
    assert td._observe_notify(str(proj), "x") == "no-writer"     # 격리 폴더엔 정본 writer 없음 → 프로세스를 띄우지 않음


# ── 6. 시간 초과 때 원래 동작 불변 ───────────────────────────────────
def test_timeout_exits_zero_without_output(proj, tmp_path):
    driver = tmp_path / "driver.py"
    driver.write_text(
        "import importlib.util, sys, time\n"
        f"spec = importlib.util.spec_from_file_location('td_slow', r'{HOOK}')\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "m.OBSERVE_BUDGET_SEC = 0.3\n"
        "m._observe_work = lambda raw, box: time.sleep(30)\n"
        "rc = m.main(['observe'])\n"
        "print('NOT-REACHED-IF-TIMEOUT', rc)\n", encoding="utf-8")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-X", "utf8", str(driver)], input=json.dumps(_denied()).encode(),
                       capture_output=True, env=env, timeout=60, **NO_WINDOW)
    assert r.returncode == 0 and r.stdout == b"", (r.returncode, r.stdout, r.stderr[-300:])
    assert time.perf_counter() - t0 < 20, "상한을 넘겨 기다림"
    assert "TIMEOUT" in (proj / ".claude" / "logs" / "tool-dispatch.log").read_text(encoding="utf-8")
    assert _rows(proj) == []                            # 기록 미확인 = 성공 기록도 없음


def test_internal_budget_below_registered_timeout(td):
    assert 0 < td.OBSERVE_BUDGET_SEC < 10


# ── 7. 계층 구분: 자체 훅 차단 · provider 거부 · 승인 대기 · 실행 실패 ──
def test_classify_layers(fc):
    c = fc.classify_permission
    assert c(_denied())["status"] == fc.BLOCKED_PERMISSION and c(_denied())["layer"] == fc.LAYER_PROVIDER
    assert c(_denied(reason="Auto mode could not evaluate this action and is blocking it for safety"))["reason_category"] == "classifier_no_verdict"
    assert c(_denied(reason="Classifier unavailable"))["reason_category"] == "classifier_unavailable"
    assert c(_denied(reason="some new wording"))["reason_category"] == "unknown"      # 모르는 문구를 추측으로 분류하지 않음
    assert c(_denied(reason="text [Not Leading] bracket"))["reason_category"] == "unknown"
    pr = c({"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "x"}})
    assert pr["status"] == fc.PENDING_PERMISSION and pr["layer"] == fc.LAYER_PROMPT
    nt = c({"hook_event_name": "Notification", "notification_type": "permission_prompt", "message": "Claude needs your permission"})
    assert nt["status"] == fc.PENDING_PERMISSION
    for other in ({"hook_event_name": "Notification", "notification_type": "idle_prompt"},
                  {"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "error": "Exit code 1\nPermission denied"},
                  {"hook_event_name": "PostToolUse"}, {}, None, "x", 3):
        assert c(other)["status"] is None
    assert len({fc.BLOCKED_PERMISSION, fc.BLOCKED_HOOK, fc.PENDING_PERMISSION}) == 3


def test_os_permission_error_stays_in_failure_classifier(fc):
    """OS·DB 의 «Permission denied» 실행 실패는 기존 classify 가 permission 으로 — provider 거부(BLOCKED_PERMISSION)와 다른 경로."""
    assert fc.classify(1, "bash: ./x: Permission denied")["class"] == "permission"
    assert fc.classify_permission({"hook_event_name": "PostToolUseFailure", "error": "Permission denied"})["status"] is None


def test_self_hook_block_recorded_as_separate_layer(td, tr, proj, monkeypatch):
    calls = []
    monkeypatch.setattr(td, "_observe_notify", lambda root, line: calls.append(line) or "queued")
    raw = json.dumps({"session_id": "sess-A", "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": "toolu_H",
                      "tool_input": {"command": f"x --token={SECRET}"}})
    td._observe_self_block(raw, "Bash", ["approval-gate-detect"])
    td._observe_work(json.dumps(_denied()).encode(), {})
    rows = _rows(proj)
    assert [(r["layer"], r["status"]) for r in rows] == [("self_hook", "BLOCKED_HOOK"), ("provider_classifier", "BLOCKED_PERMISSION")]
    assert rows[0]["reason_category"] == "approval-gate-detect" and rows[0]["key"] != rows[1]["key"]
    assert SECRET not in _all_text(proj)
    assert len(calls) == 1 and "provider 분류기" in calls[0]     # 자체 훅 차단은 표시하지 않음 (사유가 이미 전달됨)
    assert len(list((proj / ".claude" / "state" / "permission-blocks.d").glob("*.json"))) == 1


def test_pending_prompt_recorded_but_not_notified(proj):
    r1, _ = _run(proj, {"session_id": "s", "hook_event_name": "Notification", "notification_type": "permission_prompt",
                         "message": "Claude needs your permission"})
    r2, _ = _run(proj, {"session_id": "s", "permission_mode": "default", "hook_event_name": "PermissionRequest",
                         "tool_name": "Bash", "tool_input": {"command": f"x {SECRET}"}})
    rows = _rows(proj)
    assert [r["status"] for r in rows] == ["PENDING_PERMISSION", "PENDING_PERMISSION"]
    for r in (r1, r2):
        assert r.returncode == 0 and r.stdout == b""            # PermissionRequest 에 decision 을 내지 않음
    assert SECRET not in _all_text(proj)
    assert "notify=None" in (proj / ".claude" / "logs" / "tool-dispatch.log").read_text(encoding="utf-8")


@pytest.mark.parametrize("payload", [
    {"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "tool_use_id": "t", "error": "Exit code 1"},
    {"hook_event_name": "Notification", "notification_type": "idle_prompt", "message": "idle"},
    {"hook_event_name": "PostToolUse", "tool_name": "Bash"},
])
def test_other_events_are_skipped_not_recorded(proj, payload):
    r, _ = _run(proj, payload)
    assert r.returncode == 0 and r.stdout == b"" and _rows(proj) == []
    assert "skip event=" in (proj / ".claude" / "logs" / "tool-dispatch.log").read_text(encoding="utf-8")


# ── 8. 판정·권한 결정을 바꾸지 않음 ──────────────────────────────────
@pytest.mark.parametrize("payload", [
    _denied(), _denied(reason="Classifier unavailable"),
    {"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "x"},
     "permission_suggestions": [{"type": "setMode", "mode": "bypassPermissions", "destination": "session"}]},
])
def test_never_emits_decision_or_retry(proj, payload):
    r, _ = _run(proj, payload)
    assert r.returncode == 0 and r.stdout == b""
    for word in FORBIDDEN_OUT:
        assert word.encode() not in r.stdout
    assert "bypassPermissions" not in _all_text(proj)            # 제안된 권한 변경을 저장·반영하지 않음


def test_observe_code_has_no_decision_or_reexecution_path():
    """관측 구간 소스에 판정 출력·권한 변경·재실행 코드가 없음 (정적 확인 · 주석 제외)."""
    src = HOOK.read_text(encoding="utf-8").replace("\r\n", "\n")
    seg = src[src.index("OBSERVE_BUDGET_SEC = "):src.index("\ndef main(argv)")]
    code = "\n".join(ln.split("#", 1)[0] for ln in seg.splitlines())
    for bad in ("hookSpecificOutput", "permissionDecision", "updatedPermissions", "setMode", "sys.stdout", "print(",
                "settings.json", "bash_exe", "shell=True"):
        assert bad not in code, bad
    assert code.count("subprocess.Popen(") == 1 and '"manual-add"' in code   # 띄우는 것은 이어서 할 일 writer 하나뿐


def test_settings_registration_if_present_is_observe_only():
    """이 슬라이스는 settings.json 을 바꾸지 않는다 (등록은 본 작업자 결정). 등록돼 있으면 관측 전용 모양인지만 확인."""
    d = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    for ev in ("PermissionDenied", "PermissionRequest", "Notification"):
        for group in d.get("hooks", {}).get(ev, []):
            for h in group.get("hooks", []):
                cmd = str(h.get("command") or "")
                if "tool-dispatch.py" not in cmd:
                    continue
                assert cmd.rstrip().endswith("observe"), cmd
                assert h.get("type") == "command" and 0 < float(h.get("timeout") or 0) <= 10, h
                assert h.get("onFailure") != "block", "관측 훅 실패가 원래 동작을 막으면 안 됨"


# ── 9. 요청 추적 연결 (기존 trace 계약) ──────────────────────────────
def test_trace_event_linked_when_request_trace_exists(tr, fc, proj):
    tr.set_current("trace-xyz", "R000", "합성")
    rec = tr.permission_record(_denied(), fc.classify_permission(_denied()))
    assert tr.record_permission_event(rec, proj)["stored"] is True
    evs = [json.loads(x) for x in (proj / ".claude" / "logs" / "trace-events.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(evs) == 1 and evs[0]["kind"] == "permission" and evs[0]["status"] == "blocked_permission"
    assert evs[0]["trace_id"] == "trace-xyz" and evs[0]["evidence"] == "toolu_01AAA" and SECRET not in json.dumps(evs[0])


def test_trace_status_is_distinct_from_success_fail_blocked(tr):
    assert {"blocked_permission", "pending_permission"} <= tr._STATUSES
    assert tr._PERM_TRACE_STATUS["BLOCKED_PERMISSION"] not in ("success", "fail", "blocked")
    assert tr._PERM_TRACE_STATUS["BLOCKED_HOOK"] == "blocked"     # 자체 훅 차단 = 기존 값 그대로


def test_no_trace_id_means_no_trace_event_but_log_kept(tr, fc, proj):
    rec = tr.permission_record(_denied(), fc.classify_permission(_denied()))
    assert tr.record_permission_event(rec, proj)["stored"] is True
    assert not (proj / ".claude" / "logs" / "trace-events.jsonl").exists() and len(_rows(proj)) == 1


# ── 10. 역검증 ───────────────────────────────────────────────────────
def test_reverse_before_change_dispatcher_records_nothing(proj, tmp_path):
    """고치기 전 판(HEAD blob)은 같은 입력에 아무것도 남기지 않는다 → 정상 기록 시험이 그 판에서는 실패함을 확인."""
    try:
        blob = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-p", HEAD_BLOB_BEFORE], capture_output=True,
                              timeout=30, **NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        pytest.skip("git 실행 불가")
    if blob.returncode != 0 or b"def main(argv)" not in blob.stdout:
        pytest.skip("고치기 전 blob 없음 (얕은 복제)")
    assert b"_observe_main" not in blob.stdout
    old = tmp_path / "hooks" / "tool-dispatch.py"
    old.parent.mkdir()
    old.write_bytes(blob.stdout)
    r, _ = _run(proj, _denied(), hook=old)
    assert r.returncode == 0 and _rows(proj) == []
    with pytest.raises(AssertionError):
        check_observe_result(r, _rows(proj))


@pytest.mark.parametrize("mutate", [
    lambda row: row.update(status="success"),
    lambda row: row.update(status="fail"),
    lambda row: row.update(what=f"password={SECRET}"),
    lambda row: row.update(command="initdb"),
])
def test_reverse_checker_rejects_injected_violations(proj, mutate):
    r, _ = _run(proj, _denied())
    rows = _rows(proj)
    check_observe_result(r, rows)
    mutate(rows[0])
    with pytest.raises(AssertionError):
        check_observe_result(r, rows)


def test_reverse_checker_rejects_decision_output(proj):
    r, _ = _run(proj, _denied())
    fake = subprocess.CompletedProcess(r.args, 0, b'{"hookSpecificOutput":{"hookEventName":"PermissionDenied","retry":true}}', b"")
    with pytest.raises(AssertionError):
        check_observe_result(fake, _rows(proj))
    with pytest.raises(AssertionError):
        check_observe_result(subprocess.CompletedProcess(r.args, 2, b"", b""), _rows(proj))


def test_reverse_misclassifying_classifier_is_detected(td, proj, monkeypatch):
    """분류기가 거부를 «대상 아님» 으로 돌려주도록 주입하면 기록이 없어 검사기가 잡는다."""
    real = td._observe_lib

    def fake_lib(name):
        m = real(name)
        if name == "failure_circuit":
            m.classify_permission = lambda p: {"event": "PermissionDenied", "status": None}
        return m
    monkeypatch.setattr(td, "_observe_lib", fake_lib)
    td._observe_work(json.dumps(_denied()).encode(), {})
    with pytest.raises(AssertionError):
        check_observe_result(subprocess.CompletedProcess([], 0, b"", b""), _rows(proj))


def test_05d5_subagent_identity_recorded_main_thread_none(proj):
    """12-23 R375 05d5f0da: 권한 기록 203건에 메인/하위 에이전트 구분이 없어 «하위 에이전트 실제 permission_mode» 를 관측할 수 없었다 →
    공식 훅 입력 agent_id·agent_type(하위 에이전트 안에서만 agent_id) 을 남긴다 · 메인 스레드는 둘 다 None."""
    _run(proj, _denied(agent_id="a1b2c3", agent_type="general-purpose", permission_mode="bypassPermissions",
                       tool_use_id="toolu_SUB"))
    _run(proj, _denied(tool_use_id="toolu_MAIN"))
    rows = {r["tool_use_id"]: r for r in _rows(proj)}
    sub = rows.get("toolu_SUB") or {}
    assert sub.get("agent_id") == "a1b2c3" and sub.get("agent_type") == "general-purpose"
    assert sub.get("permission_mode") == "bypassPermissions"
    main = rows.get("toolu_MAIN") or {}
    assert main and main.get("agent_id") is None and main.get("agent_type") is None


def test_self_hook_block_keeps_reason_label_and_fp_without_secret(td, tr, proj, monkeypatch):
    """12-26 결함 점검 N1: 자체 훅 차단 기록 60/60 이 reason_label·reason_fp 빈칸 → 막은 훅 안내 첫 줄(가림)·지문을 남긴다."""
    monkeypatch.setattr(td, "_observe_notify", lambda root, line: "queued")
    raw = json.dumps({"session_id": "sess-N1", "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_use_id": "toolu_N1",
                      "tool_input": {"command": "rm -rf build"}})
    why = f"[승인 필요] data_loss: rm -rf build --token={SECRET}\n두 번째 줄"
    td._observe_self_block(raw, "Bash", ["approval-gate-detect"], why)
    row = _rows(proj)[0]
    assert row["reason_label"].startswith("[승인 필요] data_loss") and "두 번째 줄" not in row["reason_label"]
    assert row["reason_fp"] and len(row["reason_fp"]) == 16
    assert SECRET not in _all_text(proj)
