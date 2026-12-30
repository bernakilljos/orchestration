"""R338 성능·자동화 — 백그라운드 명령 결과를 기다리는 동안 Stop 원장 게이트가 매 턴 막아 '대기 중' 답만 반복하던 낭비.

2026-11-20 실측: R334 수신 뒤 게이트 차단 피드백 턴 18회 (회귀 게이트·측정이 백그라운드로 도는 동안).
이 세션이 띄운 Bash 백그라운드 명령이 아직 끝나지 않았으면 Stop 허용 (완료 처리 아님 · 끝나면 하네스 알림으로 이어짐).
Monitor·대화 본문 인용·완료된 작업·오래된 작업은 해당 없음 → 종전대로 막는다."""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r314_e2e_scenarios import LEDGER_PY, _cli, _prompt  # noqa: E402

SID = "s338"


@pytest.fixture(autouse=True)
def _no_real_usage(tmp_path, monkeypatch):
    """시험 결과가 이 PC 의 실제 사용량·메모리에 따라 바뀌지 않게."""
    monkeypatch.setenv("USAGE_RATE_CACHE", str(tmp_path / "rate.json"))
    # 12-11 회귀 실측: 옆에서 다른 시험이 메모리를 채우면 «자원 부족 = 안내 안 함» 이 되어 6건이 실패했다 (같은 조건으로 재현)
    monkeypatch.setenv("ORCH_MAX_COMMIT_PERCENT", "100")
    monkeypatch.setenv("ORCH_MIN_COMMIT_FREE_GB", "0")
    monkeypatch.setenv("ORCH_MIN_PHYS_FREE_GB", "0")
    monkeypatch.setenv("ORCH_TASK_EST_GB", "0")


def _ts(sec_ago=0):
    return datetime.fromtimestamp(time.time() - sec_ago, timezone.utc).isoformat().replace("+00:00", "Z")


def _tool_result(text, sec_ago=0):
    return {"type": "user", "timestamp": _ts(sec_ago),
            "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": text}]}}


def _notice(tid):
    return {"type": "user", "timestamp": _ts(),
            "message": {"role": "user", "content": f"<task-notification>\n<task-id>{tid}</task-id>\n<status>completed</status>"}}


def _write(tmp, rows):
    p = tmp / "transcript.jsonl"
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return str(p)


def _gate(tmp, transcript):
    return _cli(tmp, LEDGER_PY, "gate", stdin=json.dumps({"session_id": SID, "transcript_path": transcript}))


def test_running_background_allows_stop_without_completing(tmp_path):
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    tr = _write(tmp_path, [_tool_result("Command running in background with ID: bk1abc2. Output is being written to: x")])
    g = _gate(tmp_path, tr)
    assert g.returncode == 0 and "bk1abc2" in g.stderr and "Stop 허용" in g.stderr
    led = json.loads((tmp_path / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
    assert led["requests"][-1]["status"] == "pending"                 # 완료로 바뀌지 않음


def _gate_payload(tmp, payload):
    return _cli(tmp, LEDGER_PY, "gate", stdin=json.dumps({"session_id": SID, **payload}))


def test_official_background_tasks_field_preferred(tmp_path):
    """공식 Stop 입력 background_tasks (hooks 문서 Stop input) — 있으면 그것만 본다 (대화 기록보다 우선)."""
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    running = [{"id": "task-001", "type": "shell", "status": "running", "command": "pytest"}]
    g = _gate_payload(tmp_path, {"background_tasks": running})
    assert g.returncode == 0 and "task-001" in g.stderr
    assert _gate_payload(tmp_path, {"background_tasks": [{"id": "m1", "type": "monitor", "status": "running"}]}).returncode == 2
    assert _gate_payload(tmp_path, {"background_tasks": []}).returncode == 2          # 진행 중 없음
    # 필드가 빈 배열이면 대화 기록에 시작 흔적이 있어도 공식 값을 따른다 (이미 끝난 것으로 봄)
    tr = _write(tmp_path, [_tool_result("Command running in background with ID: bk1abc2. Output")])
    assert _gate_payload(tmp_path, {"background_tasks": [], "transcript_path": tr}).returncode == 2


def test_finished_quoted_monitor_old_or_missing_keep_blocking(tmp_path):
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    cases = {
        "완료 알림 있음": [_tool_result("Command running in background with ID: bk1abc2. Output"), _notice("bk1abc2")],
        "대화 본문 인용": [{"type": "assistant", "timestamp": _ts(), "message": {"role": "assistant", "content": [
            {"type": "text", "text": "Command running in background with ID: X 라는 문장"}]}}],
        "Monitor 만": [_tool_result("Monitor started (task mon1abc, expires in 20m)")],
        "90분 넘음": [_tool_result("Command running in background with ID: old1abc. Output", sec_ago=91 * 60)],
    }
    for name, rows in cases.items():
        assert _gate(tmp_path, _write(tmp_path, rows)).returncode == 2, name
    assert _gate(tmp_path, "").returncode == 2                          # 기록 경로 없음 = 종전대로


def test_permanent_collab_wait_loop_does_not_allow_stop(tmp_path):
    """12-07 실측 결함: 상시 협업 대기 루프(ai-collab-report.py wait)는 결과를 기다리는 작업이 아니다 — 그것만 돌 때는 미완료가 있으면 막음 ·
    대기 루프 + 실제 결과 대기 작업(게이트)이 함께 돌면 종전대로 허용 · 패턴은 ORCH_STOP_IGNORE_BG_RX 로 조정."""
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    loop = {"id": "b2qvmxyv2", "type": "shell", "status": "running", "description": "협업 대기 루프 재시작",
            "command": "cd /c/pjt/orchestration_v1; python -X utf8 .claude/scripts/ai-collab-report.py wait --interval 300"}
    gate = {"id": "b2mxb0umb", "type": "shell", "status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}
    assert _gate_payload(tmp_path, {"background_tasks": [loop]}).returncode == 2                 # 감시 루프만 = 계속 일하게 막음
    g = _gate_payload(tmp_path, {"background_tasks": [loop, gate]})
    assert g.returncode == 0 and "b2mxb0umb" in g.stderr and "b2qvmxyv2" not in g.stderr         # 실제 대기 작업만 근거
    assert _gate_payload(tmp_path, {"background_tasks": [dict(loop, command="python ai-collab-report.py poll")]}).returncode == 0


# ── 12-10 사용자 지시: 기다리는 동안 독립 작업 자동 진행 (종전 = 회귀 34분 동안 개발 0분) ─────────────
GATE_BG = [{"id": "g1", "type": "shell", "status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py; echo rc"}]


def _state(tmp, **kw):
    d = tmp / ".ai-collab"
    d.mkdir(exist_ok=True)
    st = {"runnable": [{"id": "R9@aaaaaaaaaaaaaaaa", "text": "첫 작업"}, {"id": "R9@bbbbbbbbbbbbbbbb", "text": "둘째 작업"}], **kw}
    (d / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


def _stop(tmp, active=False, **kw):
    return _gate_payload(tmp, {"hook_event_name": "Stop", "stop_hook_active": active, **kw})


def test_gate_running_continues_with_next_independent_work(tmp_path):
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    _state(tmp_path)
    g = _stop(tmp_path, background_tasks=GATE_BG)
    assert g.returncode == 2 and "첫 작업" in g.stderr and "bbbbbbbb" in g.stderr
    # 첫 작업이 외부 대기·끝남으로 기록되면 그다음 작업
    # 12-22 197f1da1: 외부 대기 = 요구 기준 목록 선언 + 전부 기록 + 남은 것 전부 external_blocked (생산자 _criteria_external_only 와 같은 규칙)
    #   — 목록 없이 임의 기준 하나만 external_blocked 이면 생산자는 후보로 남긴다(8b0cb3e1 P0) → 시험 자료에 목록을 선언
    _state(tmp_path, review_items_criteria={"aaaaaaaaaaaaaaaa": {"x": {"state": "external_blocked"}}},
           review_items_required={"aaaaaaaaaaaaaaaa": {"names": ["x"]}})
    assert "둘째 작업" in _stop(tmp_path, background_tasks=GATE_BG).stderr
    _state(tmp_path, review_items_done={"aaaaaaaaaaaaaaaa": {}, "bbbbbbbbbbbbbbbb": {}})
    g = _stop(tmp_path, background_tasks=GATE_BG)
    assert g.returncode == 0 and "Stop 허용" in g.stderr                                # 할 일이 없으면 종전대로 기다림
    led = json.loads((tmp_path / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
    assert led["requests"][-1]["status"] == "pending"                                   # 완료로 바뀌지 않음


def test_no_progress_is_bounded_and_progress_or_new_turn_resets(tmp_path):
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    _state(tmp_path)
    rcs = [_stop(tmp_path, active=i > 0, background_tasks=GATE_BG).returncode for i in range(5)]
    assert rcs == [2, 2, 2, 0, 0]                                                       # 진전 없이 무한 반복 X
    _state(tmp_path, claims={"R9@aaaaaaaaaaaaaaaa": "2026-12-10T05:00:00+00:00"})
    assert _stop(tmp_path, active=True, background_tasks=GATE_BG).returncode == 0        # 4de34d67-6: claim 변경만으로는 진척 아님
    _state(tmp_path, review_items_criteria={"aaaaaaaaaaaaaaaa": {"x": {"state": "pending"}}})
    assert _stop(tmp_path, active=True, background_tasks=GATE_BG).returncode == 2        # 실제 진척(기준 상태 기록) = 다시 이어감
    for _ in range(4):
        _stop(tmp_path, active=True, background_tasks=GATE_BG)
    assert _stop(tmp_path, background_tasks=GATE_BG).returncode == 2                     # 새 턴


def test_unrelated_session_and_user_stop_are_respected(tmp_path):
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    _state(tmp_path)
    other = [{"id": "t", "type": "shell", "status": "running", "command": "npm run build"}]
    assert _stop(tmp_path, background_tasks=other).returncode == 0                      # 무관한 세션에 협업 작업 강제 X
    _prompt(tmp_path, "R9 남은 항목 수정해줘", SID)
    assert _stop(tmp_path, background_tasks=other).returncode == 2                      # 그 요청을 다루는 세션
    _prompt(tmp_path, "멈춰", SID)
    assert _stop(tmp_path, background_tasks=GATE_BG).returncode == 0


def test_yield_is_held_only_while_work_exists(tmp_path, monkeypatch):
    """대기 도구 경로 — 디스패처 등록 + 대화 기록에서 도는 게이트를 찾아 같은 판정."""
    from types import SimpleNamespace
    kit = Path(LEDGER_PY).resolve().parents[2]
    monkeypatch.syspath_prepend(str(kit / ".claude" / "hooks" / "prompt"))
    monkeypatch.syspath_prepend(str(kit / ".claude" / "hooks" / "tool"))
    import importlib.util
    spec = importlib.util.spec_from_file_location("led_y", kit / ".claude" / "scripts" / "request-ledger.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    call = {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": GATE_BG[0]["command"]}}]}}
    start = _tool_result("Command running in background with ID: g1. Output is being written to: x")
    assert [x["id"] for x in m.running_gate_tasks(_write(tmp_path, [call, start]))] == ["g1"]
    assert m.running_gate_tasks(_write(tmp_path, [call, start, _notice("g1")])) == []
    assert m.running_gate_tasks(_write(tmp_path, [start])) == []
    text = (kit / ".claude" / "hooks" / "tool-dispatch.py").read_text(encoding="utf-8")
    matcher = json.loads((kit / ".claude" / "settings.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"][0]["matcher"]
    assert '"wait_with_work", "Yield"' in text and "Yield" in matcher.split("|")
    import wait_with_work
    assert wait_with_work.run(SimpleNamespace(project_dir=str(tmp_path / "none"), raw="{}")) is None   # 판정 실패 = 막지 않음


def test_wait_check_speaks_only_to_the_main_session(tmp_path, monkeypatch):
    """하위 에이전트의 Yield 에는 메인 세션의 남은 작업을 지시하지 않는다 (12-30: 쓰기 금지 점검 에이전트가 막힘)."""
    from types import SimpleNamespace
    hooks = Path(LEDGER_PY).resolve().parents[2] / ".claude" / "hooks"
    monkeypatch.syspath_prepend(str(hooks / "prompt"))
    monkeypatch.syspath_prepend(str(hooks / "tool"))
    import wait_with_work
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    (tmp_path / ".claude" / "scripts" / "request-ledger.py").write_text("def running_gate_tasks(p): return []\ndef independent_next(p): return 'WORK'\n", encoding="utf-8")
    run = lambda **k: wait_with_work.run(SimpleNamespace(project_dir=str(tmp_path), raw=json.dumps(k)))
    assert run(tool_name="Yield") is not None
    assert run(tool_name="Yield", agent_id="a1") is None


def test_hold_next_skips_only_constrained_work_for_this_session(tmp_path, monkeypatch):
    """지금만 못 하는 작업(자원·의존성)은 사유를 적고 건너뜀 — 나머지는 계속 · 전부 보류면 대기 허용 · 다른 세션·상태 파일에 영향 없음."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    # 12-22 R375: 보류 사유의 «자원» 주장은 실측 대조 → 하위 프로세스에는 기존 임계 환경 변수로 «메모리 높음» 구간을 주입 (PC 부하 무관 · 기대값 그대로)
    monkeypatch.setenv("ORCH_MEM_CONSTRAINED_PERCENT", "1")
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    _state(tmp_path)
    before = (tmp_path / ".ai-collab" / "state.json").read_bytes()
    a, b = "R9@aaaaaaaaaaaaaaaa", "R9@bbbbbbbbbbbbbbbb"
    assert _cli(tmp_path, LEDGER_PY, "hold-next", a, "--reason", "짧음").returncode == 2                     # 사유 없는 건너뛰기 X
    assert _cli(tmp_path, LEDGER_PY, "hold-next", a, "--reason", "회귀와 자원 측정이 서로 오염").returncode == 0
    g = _stop(tmp_path, background_tasks=GATE_BG)
    assert g.returncode == 2 and "둘째 작업" in g.stderr and "첫 작업" not in g.stderr
    assert _cli(tmp_path, LEDGER_PY, "hold-next", b, "--reason", "외부 조건: 다른 PC 실측 증거 도착 전 · 개발 단계 불가: 외부 PC 필요").returncode == 0   # 12-24: 대상 없는 «앞 작업» = 거부
    assert _stop(tmp_path, background_tasks=GATE_BG).returncode == 0
    assert (tmp_path / ".ai-collab" / "state.json").read_bytes() == before
    f = next((tmp_path / ".claude" / "state").glob("auto-continue-*.json"))
    d = json.loads(f.read_text(encoding="utf-8"))
    d["held"][a]["at"] -= 91 * 60
    f.write_text(json.dumps(d), encoding="utf-8")
    assert "첫 작업" in _stop(tmp_path, background_tasks=GATE_BG).stderr                                       # 기한이 지나면 다시 후보


def test_usage_limit_stops_auto_continue_but_unknown_does_not(tmp_path):
    """사용량 한도 임박 = 자동 진행 강제 X · 낮음·리셋 지남·오래된 값·없음 = 종전대로 이어감 · 요청은 미완료 그대로."""
    import os
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    _state(tmp_path)
    f, now = tmp_path / "rate.json", time.time()

    def rc(pct, reset=3600, age=0):
        f.write_text(json.dumps({"rate_limits": {"five_hour": {"used_percentage": pct, "resets_at": now + reset}}}), encoding="utf-8")
        os.utime(f, (now - age, now - age))
        return _stop(tmp_path, background_tasks=GATE_BG).returncode
    assert rc(100) == 0
    assert (rc(40), rc(100, reset=-10), rc(100, age=3 * 3600)) == (2, 2, 2)
    # 12-16 실측: 위임 2단계(95%)를 멈춤으로 써서 주간 97% 동안 게이트 대기마다 개발이 멈춤 → 멈춤선 = 99% (사용자 12-15)
    assert (rc(95), rc(97), rc(98.9)) == (2, 2, 2)
    assert rc(99) == 0
    f.unlink()
    assert _stop(tmp_path, background_tasks=GATE_BG).returncode == 2
    led = json.loads((tmp_path / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
    assert led["requests"][-1]["status"] == "pending"


def test_old_ledger_still_blocks_owner_session_but_not_others(tmp_path):
    """5e8dcebb: 6시간 넘게 안 바뀐 원장 — 이 세션의 미완료가 있으면 긴 작업으로 보고 막고, 남의·소유자 모르는 세션만 지난 작업으로 통과 (상태는 그대로)."""
    import os
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    led = tmp_path / ".claude" / "state" / "request-ledger.json"
    old = time.time() - 7 * 3600
    os.utime(led, (old, old))
    before = led.read_bytes()
    assert _gate_payload(tmp_path, {"session_id": SID}).returncode == 2
    other = _gate_payload(tmp_path, {"session_id": "other"})
    assert other.returncode == 0 and "지난 작업" in other.stderr
    assert _gate_payload(tmp_path, {"session_id": ""}).returncode == 0
    assert led.read_bytes() == before


def test_candidate_started_by_another_session_is_not_offered(tmp_path):
    """0ba3b013: 다른 세션이 방금 착수한 후보는 안내에서 빼고 다음 후보를 줌 · 내 착수·오래된 착수·손상 기록은 그대로 안내."""
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    a = "R9@aaaaaaaaaaaaaaaa"
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def first(owner, at):
        _state(tmp_path, claims={a: at}, claim_owner={a: owner})
        return _stop(tmp_path, background_tasks=GATE_BG).stderr
    assert "첫 작업" not in first({"sid": "other"}, now) and "둘째 작업" in first({"sid": "other"}, now)
    assert "첫 작업" in first({"sid": SID}, now)
    assert "첫 작업" in first({"sid": "other"}, "2000-01-01T00:00:00+00:00")
    assert "첫 작업" in first("깨짐", now)


def test_failed_cancelled_lost_notice_and_resumed_session(tmp_path):
    """5e8dcebb (검토 ac9357d0): 백그라운드 작업이 실패·취소로 끝나거나 · 알림을 못 받거나 · 다른 작업과 함께 돌거나 · 세션이 다시 열려도
    미완료 요청은 그대로 남고, «기다리는 중» 이 아니면 막는다 (완료로 바뀌거나 사라지지 않음)."""
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    led = tmp_path / ".claude" / "state" / "request-ledger.json"
    start = lambda i, ago=0: _tool_result("Command running in background with ID: %s. Output" % i, sec_ago=ago)

    def end(i, status):
        n = _notice(i)
        n["message"]["content"] = n["message"]["content"].replace("completed", status)
        return n
    for status in ("failed", "killed", "stopped"):
        assert _gate(tmp_path, _write(tmp_path, [start("bg1"), end("bg1", status)])).returncode == 2, status
    g = _gate(tmp_path, _write(tmp_path, [start("bg1"), start("bg2"), end("bg1", "failed")]))       # 하나 실패 · 다른 하나는 진행 중
    assert g.returncode == 0 and "bg2" in g.stderr and "bg1" not in g.stderr
    lost = _write(tmp_path, [start("bg3")])                                                        # 완료 알림을 못 받음
    assert _gate_payload(tmp_path, {"background_tasks": [], "transcript_path": lost}).returncode == 2   # 공식 값 = 이미 끝남 → 바로 이어서
    assert _gate(tmp_path, _write(tmp_path, [start("bg3", 91 * 60)])).returncode == 2              # 공식 값이 없어도 90분 뒤엔 풀림
    assert _gate_payload(tmp_path, {"hook_event_name": "Stop", "source": "resume"}).returncode == 2    # 다시 연 세션 = 같은 id 로 이어서
    d = json.loads(led.read_text(encoding="utf-8"))
    assert d["requests"][-1]["status"] == "pending" and d["requests"][-1]["session_id"] == SID


def test_ebd8_every_setting_combination_of_auto_continue(tmp_path, monkeypatch):
    """ebd8c22f (검토 ac9357d0 «설정 조합·정상 오차단»): 자동 이어하기에 영향을 주는 설정·상태 6가지의 전체 조합(576) —
    ① 사용자 멈춤·끔·한도·자원·남의 점유는 어떤 조합에서도 안내하지 않음(권한 우회 0) ② 그 밖의 정상 조합은 하나도 막히지 않음(오차단 0)."""
    import importlib.util
    import itertools
    _prompt(tmp_path, "R9 로그인 버그 고쳐줘", SID)
    spec = importlib.util.spec_from_file_location("rl_ebd8", LEDGER_PY)
    rl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rl)
    monkeypatch.setattr(rl, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    # 12-22: R996 협업 미처리 후보는 실제 저장소 ROOT 의 대기 파일을 읽음 → 작업 폴더에 미처리 리뷰가 있으면 이 시험만 실패(격리 게이트는 통과) · 설정 조합 계약만 보도록 격리
    monkeypatch.setattr(rl, "_collab_pending_lines", lambda *a, **k: [])
    monkeypatch.setattr(rl, "_dev_backlog", lambda *a, **k: [])          # 같은 이유: 실제 next-actions.md «미착수» 조각(작업 폴더 상태)을 읽음
    base = json.loads(rl.LEDGER.read_text(encoding="utf-8"))
    a, now = "R9@aaaaaaaaaaaaaaaa", datetime.now(timezone.utc).isoformat(timespec="seconds")
    auto = (None, "1", "0", "잘못된 값")
    modes = (None, "stop", "each", "final_once")
    bgs = (GATE_BG, [], None)
    claims = ("none", "mine", "other")
    wrong, offered, total = [], 0, 0
    for au, mode, bg, cl, mem, used in itertools.product(auto, modes, bgs, claims, (False, True), (False, True)):
        monkeypatch.delenv("ORCH_AUTO_CONTINUE", raising=False)
        if au is not None:
            monkeypatch.setenv("ORCH_AUTO_CONTINUE", au)
        monkeypatch.setattr(rl, "_memory_state", lambda m=mem: "blocked" if m else "normal")      # 4de34d67-2·3: 3분류 판정으로 바뀜
        monkeypatch.setattr(rl, "_usage_state", lambda u=used: "exhausted" if u else "normal")
        data = json.loads(json.dumps(base))
        if mode:
            data["requests"][-1]["report_mode"] = mode
        own = {"none": {}, "mine": {a: {"sid": SID}}, "other": {a: {"sid": "other"}}}[cl]
        _state(tmp_path, runnable=[{"id": a, "text": "첫 작업"}], claims={a: now} if own else {}, claim_owner=own)
        payload = {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": False}
        if bg is not None:
            payload["background_tasks"] = bg
        got = bool(rl.independent_next(payload, data))
        want = au in (None, "1") and mode not in ("stop", "each") and cl != "other" and not mem and not used
        total += 1
        offered += got
        if got != want:
            wrong.append((au, mode, "gate" if bg else bg, cl, mem, used, got))
    assert total == 4 * 4 * 3 * 3 * 2 * 2 and offered > 0
    assert not wrong, (len(wrong), wrong[:8])


def test_ebd8_auto_continue_setting_contract(monkeypatch, capsys):
    """631b9bfd ebd8c22f: 허용값만 켜짐·꺼짐으로 해석 · 잘못된 값은 꺼짐(안내 없음) + 이유 출력 · 없음·빈 값 = 기본 켜짐."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("rl_ebd8c", LEDGER_PY)
    rl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rl)
    cases = {None: (True, ""), "": (True, ""), "1": (True, ""), " TRUE ": (True, ""), "on": (True, ""), "yes": (True, ""),
             "0": (False, ""), "false": (False, ""), "OFF": (False, ""), "no": (False, "")}
    for v, want in cases.items():
        monkeypatch.delenv("ORCH_AUTO_CONTINUE", raising=False)
        if v is not None:
            monkeypatch.setenv("ORCH_AUTO_CONTINUE", v)
        assert rl.auto_continue_setting() == want, v
    for bad in ("2", "잘못된 값", "yes please", "-1", "enable"):
        monkeypatch.setenv("ORCH_AUTO_CONTINUE", bad)
        on, why = rl.auto_continue_setting()
        assert not on and why == bad, bad
        assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop"}, {"requests": []}) == ""
        assert "허용값이 아님" in capsys.readouterr().err


def test_memory_shortage_really_stops_auto_continue(tmp_path, monkeypatch):
    """자원 부족이면 안내하지 않는다 — 위 공용 준비가 실제 메모리를 가리므로 여기서 부족 조건을 직접 만들어 확인."""
    _prompt(tmp_path, "로그인 버그 고쳐줘", SID)
    _state(tmp_path)
    assert "[병렬 진행]" in _stop(tmp_path, background_tasks=GATE_BG).stderr
    monkeypatch.setenv("ORCH_MIN_PHYS_FREE_GB", "1000")
    assert "[병렬 진행]" not in _stop(tmp_path, background_tasks=GATE_BG).stderr


def test_usage_stop_line_is_separate_from_offload_level(monkeypatch):
    """12-16: 위임 단계(90·95)와 멈춤선(99)은 별개 — 95%↑ 는 위임 2단계지만 멈춤 아님 · 환경 변수로 멈춤선 조정."""
    import importlib
    import sys as _s
    _s.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
    import usage_offload as uo
    assert uo.level_of({"seven_day": 97.0})[0] == 2 and not uo.stop_reached({"seven_day": 97.0})
    assert uo.stop_reached({"seven_day": 99.0, "five_hour": 10.0}) and not uo.stop_reached({})
    monkeypatch.setenv("USAGE_STOP_PCT", "96")
    uo2 = importlib.reload(uo)
    try:
        assert uo2.stop_reached({"seven_day": 97.0})
    finally:
        monkeypatch.delenv("USAGE_STOP_PCT")
        importlib.reload(uo)


def test_81_edit_note_depends_on_gate_vs_own_background(tmp_path):
    """81차 영역4 #3: 직접 띄운 백그라운드 pytest 는 작업 폴더를 그대로 읽는다 — 게이트일 때만 «작업 폴더를 고쳐도 됨»."""
    a, b = tmp_path / "gate", tmp_path / "own"
    for d in (a, b):
        d.mkdir()
        _prompt(d, "R9 로그인 버그 고쳐줘", SID)   # 비게이트 경로 = 이 세션 원장과 연결된 후보만
        _state(d)
    g = _stop(a, background_tasks=GATE_BG)
    assert "[병렬 진행]" in g.stderr and "작업 폴더를 고쳐도 됨" in g.stderr
    own = [{"id": "b1", "type": "shell", "status": "running", "command": "python -X utf8 -m pytest -q tests/test_x.py"}]
    g = _stop(b, background_tasks=own)
    assert "[병렬 진행]" in g.stderr and "작업 폴더를 고쳐도 됨" not in g.stderr and "끝난 뒤 고침" in g.stderr


def test_82_gate_plus_own_background_mentions_both(tmp_path):
    """82차 D9: 게이트와 직접 띄운 pytest 가 함께 돌면 «고쳐도 됨» 만 안내하지 않는다 (직접 시험 몫 함께)."""
    _prompt(tmp_path, "R9 로그인 버그 고쳐줘", SID)
    _state(tmp_path)
    own = {"id": "b1", "type": "shell", "status": "running", "command": "python -X utf8 -m pytest -q tests/test_x.py"}
    g = _stop(tmp_path, background_tasks=GATE_BG + [own])
    assert "[병렬 진행]" in g.stderr and "고정된 복사본" in g.stderr and "끝난 뒤 고침" in g.stderr


def test_83_gate_plus_subagent_is_not_called_own_test(tmp_path):
    """83차 #13: 게이트와 하위 에이전트(코드 리뷰)가 함께 돌 때 하위 에이전트를 «직접 띄운 백그라운드 시험» 으로 안내했다."""
    _prompt(tmp_path, "R9 로그인 버그 고쳐줘", SID)
    _state(tmp_path)
    sub = {"id": "a1", "type": "subagent", "status": "running", "description": "코드 리뷰"}
    g = _stop(tmp_path, background_tasks=GATE_BG + [sub])
    assert "[병렬 진행]" in g.stderr and "고정된 복사본" in g.stderr and "직접 띄운 백그라운드 시험" not in g.stderr

