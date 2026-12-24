"""R375 7d710b12 (검토 N4) 교차 반례 — 변경 A 의 Stop 계약 시험 미통과는 A 의 완료/게시만 막고 무관 작업 B 의 진행·보고는 막지 않는다.
경로 전부 tmp 주입 (운영 원장·state 무수정). 기존 test_r375_stop_state_fp / test_contract_tests_guard 의 fixture 패턴 재사용."""
import contextlib
import importlib.util
import io
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SA, SB = "s-A", "s-B"
DONE = [{"id": "R1", "status": "completed", "desc": "끝난 요청"}]


def _load(name, rel):
    sp = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


@pytest.fixture()
def env(tmp_path, monkeypatch):
    sc = tmp_path / ".claude" / "scripts"
    t = sc / "tests"
    t.mkdir(parents=True)
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    for core, test in (("widget_core", "test_widget"), ("other_core", "test_other")):   # A = widget · B = other (서로 import 없음)
        (sc / f"{core}.py").write_text("x = 1\n", encoding="utf-8")
        (t / f"{test}.py").write_text(f"import {core}\n", encoding="utf-8")
    rl = _load("rl_7d71", ".claude/scripts/request-ledger.py")
    for _k in ("usage", "memory", "cpu"):   # 12-22 R375: 보류 사유의 자원 주장은 실측 대조 → 실제로 높은 상황을 주입 (PC 부하 무관 · 기대값 그대로)
        monkeypatch.setattr(rl, f"_hold_measure_{_k}", lambda _k=_k: {"state": "high", "text": f"{_k} high (주입)"})
    monkeypatch.setattr(rl, "ROOT", tmp_path)
    monkeypatch.setattr(rl, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(rl, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setattr(rl, "_gate_loop_file", lambda sid: tmp_path / f"loop-{sid}.json")
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    monkeypatch.setattr(rl, "_memory_blocked", lambda: False)
    monkeypatch.setattr(rl, "_usage_exhausted", lambda: False)
    monkeypatch.delenv("ORCH_AUTO_CONTINUE", raising=False)
    ct = _load("ct_7d71", ".claude/scripts/lib/contract_tests.py")
    return rl, ct, tmp_path


def _ledger(rl, sid):
    rl.LEDGER.write_text(json.dumps({"session_id": sid, "requests": [dict(r, session_id=sid) for r in DONE]}), encoding="utf-8")


def _stop(rl, sid, active=False):
    rl._STOP_PAYLOAD = {"session_id": sid, "hook_event_name": "Stop", **({"stop_hook_active": True} if active else {})}
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        rc = rl.cmd_gate()
    return rc, buf.getvalue()


def test_other_session_B_not_blocked_by_A_pending(env):
    rl, ct, tmp = env
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    assert ct.pending(tmp, SA)                                    # A 는 미통과 계약 시험 보유
    _ledger(rl, SB)
    assert ct.pending(tmp, SB) == {}                              # B 세션에는 A 의 미통과가 번지지 않음
    rc, err = _stop(rl, SB)
    assert rc == 0 and "test_widget" not in err                   # B 의 Stop(보고) 은 막히지 않음
    _ledger(rl, SA)
    rc, err = _stop(rl, SA)
    assert rc == 2 and "test_widget.py" in err                    # A 의 완료만 막힘


def test_same_session_block_names_only_A_and_B_report_passes_after(env):
    rl, ct, tmp = env
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/other_core.py"))
    ct.record_bash(tmp, SA, "python -m pytest .claude/scripts/tests/test_other.py", "== 2 passed in 1.0s ==")   # B 는 통과
    assert list(ct.pending(tmp, SA)) == [".claude/scripts/widget_core.py"]                                      # A 만 남음
    _ledger(rl, SA)
    rc1, err1 = _stop(rl, SA)
    assert rc1 == 2 and "test_widget.py" in err1 and "test_other.py" not in err1                                # 차단 문구 = A 만
    rc2, err2 = _stop(rl, SA, active=True)
    assert rc2 != 2 and "이미 안내함" in err2                                                                    # 같은 상태 재차단 X (B 보고 진행)
    assert ct.pending(tmp, SA)                                                                                  # 그래도 A 미완료 기록은 유지 (완료 아님)


def test_B_pass_does_not_clear_A_and_A_pass_releases(env):
    rl, ct, tmp = env
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    ct.record_bash(tmp, SA, "python -m pytest .claude/scripts/tests/test_other.py", "== 5 passed in 1.0s ==")   # 무관 시험 통과는 A 해소 아님
    assert ct.pending(tmp, SA)
    ct.record_bash(tmp, SA, "python -m pytest .claude/scripts/tests/test_widget.py", "== 1 failed in 1.0s ==")
    assert ct.pending(tmp, SA)                                                                                  # 실패 실행도 해소 아님
    ct.record_bash(tmp, SA, "python -m pytest .claude/scripts/tests/test_widget.py", "== 1 passed in 1.0s ==")
    assert ct.pending(tmp, SA) == {}
    _ledger(rl, SA)
    assert _stop(rl, SA)[0] == 0                                                                                # 통과 뒤 A 도 정상 종료


def test_new_edit_after_block_changes_state_and_blocks_again_only_for_changed(env):
    """A 를 다시 고치면(상태 지문 변경) 다시 1회 막되, 무관 B 수정 통과는 그 차단에 끼어들지 않는다."""
    rl, ct, tmp = env
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    _ledger(rl, SA)
    assert _stop(rl, SA)[0] == 2
    assert _stop(rl, SA, active=True)[0] != 2
    (tmp / ".claude/scripts/widget_core.py").write_text("x = 2\n", encoding="utf-8")
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    rc, err = _stop(rl, SA, active=True)
    assert rc == 2 and "test_widget.py" in err and "test_other.py" not in err


def test_hold_next_changes_state_so_next_candidate_is_offered_again(env):
    """12-20 gate44 실측 반례: 첫 독립 후보를 hold-next 로 보류해도 상태 지문이 같아 재진입 억제가 «그다음» 후보 안내까지
    가렸다 → 보류 목록이 지문에 들어가 보류 직후 Stop 은 다시 1회 안내(차단) · 같은 보류 상태 재진입은 종전대로 억제."""
    import time
    rl, ct, tmp = env
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    _ledger(rl, SA)
    assert _stop(rl, SA)[0] == 2
    assert _stop(rl, SA, active=True)[0] != 2                                  # 같은 상태 = 억제 (기존 계약)
    rl._auto_file(SA).write_text(json.dumps({"held": {"R375@first": {"reason": "CPU 단독 실측 · 게이트 뒤", "at": int(time.time())}}}),
                                 encoding="utf-8")
    rc, err = _stop(rl, SA, active=True)
    assert rc == 2 and "test_widget.py" in err                                 # 보류 = 상태 변화 → 다음 후보 포함 재안내
    assert _stop(rl, SA, active=True)[0] != 2                                  # 같은 보류 상태 재진입 = 다시 억제 (무한 차단 X)


@pytest.mark.parametrize("reason,ok", [
    # 245b7a38 gate47 실측 원문 = 게이트 사본과의 «파일 충돌» 만 제약 → 거부 (작업 폴더 개발은 가능)
    ("파일 충돌: 대상(gate-isolated·independent_verifier 게이트 경로)이 gate46 실패 수정분과 같은 파일이라 gate47 커밋 전 손대면 "
     "시험 판과 어긋남 · 개발 단계 불가: 같은 파일 Writer=1 · 재평가: gate47 커밋 직후", False),
    ("같은 파일이 회귀 시험 중이라 스테이징 판과 어긋남 · 개발 단계 불가", False),
    # 다른 실제 제약이 함께 있으면 허용 (기존 계약 · 자원 실측·승인)
    ("자원: CPU 단독 실측 — gate45 부하가 측정 오염 · 개발 단계 완료: 측정 스크립트 작성", True),
    ("승인 appr-1234 대기 · gate 뒤 커밋 · 개발 단계 완료: 코드 작성", True),
    # 게이트 언급 없는 진짜 파일 충돌(다른 세션 작업 중) = 허용
    ("파일 충돌: 다른 세션이 request-ledger.py 수정 중 (Writer=1)", True),
])
def test_hold_reason_gate_copy_file_conflict_rejected(env, monkeypatch, reason, ok):
    """245b7a38: gate47 DEV-IDLE 재발 원인 = 고정 사본에서 도는 게이트를 이유로 한 «파일 충돌» 보류를 원장이 받아 후보 0 → Stop 허용."""
    rl, ct, tmp = env
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SA)
    # 12-24 «설계 100개 점검» 2번: 승인 번호·다른 세션·선행 R번호는 실제 기록과 대조 → 유효 사례는 그 기록을 주입
    monkeypatch.setattr(rl, "_hold_waiting_approval_ids", lambda: {"appr-1234", "appr-1234abcd"}, raising=False)
    monkeypatch.setattr(rl, "_hold_other_session_dispatches", lambda: [{"sid": "other", "cid": "R375@x", "files": [".claude/scripts/request-ledger.py"]}], raising=False)
    monkeypatch.setattr(rl, "_hold_open_refs", lambda refs: set(refs), raising=False)
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(io.StringIO()):
        rc = rl.cmd_hold_next("R375@4f65157a51d625f3", reason, blocked=True)
    assert (rc == 0) is ok, buf.getvalue()
    if not ok:
        assert rc == 4 and "고정 사본" in buf.getvalue()


# ── 12-20 R375 7d710b12 (b50763c0): 사유 문자열 분류 ≠ 실제 차단 → 주장한 제약을 실측 사실과 대조해 기록 ──
@pytest.mark.parametrize("reason,mem,gates,appr,expect", [
    ("자원: 게이트 실행 중 CPU 경합으로 측정 오염", "normal", 1, None, {"resource": "supported"}),      # 진짜: 살아 있는 게이트
    ("자원: 메모리 부족으로 대기", "blocked", 0, None, {"resource": "supported"}),                    # 진짜: 메모리 blocked
    ("자원: CPU 부하라서 보류", "normal", 0, None, {"resource": "unverified"}),                        # 허위: 게이트 없음·메모리 정상
    ("자원: 메모리 부족", "unknown", 0, None, {"resource": "unknown"}),                               # 측정 불가 = UNKNOWN 보존
    ("승인 대기 중이라 보류", None, None, 2, {"approval": "supported"}),                               # 진짜: 대기 승인 있음
    ("승인 대기 중이라 보류", None, None, 0, {"approval": "unverified"}),                              # 허위: 대기 승인 0
    ("외부 판정 대기: ChatGPT 판정만 남음", None, None, None, {}),                                     # 주장 없음 = 대조 대상 아님(보존)
])
def test_hold_claim_facts_contrast(reason, mem, gates, appr, expect):
    rl = _load("rl_claims", ".claude/scripts/request-ledger.py")
    got = rl._hold_claim_facts(reason, mem=mem if mem is not None else "normal", gates=gates if gates is not None else 0,
                               appr=appr if appr is not None else 0)
    assert {k: v["verdict"] for k, v in got.items()} == expect, got


# ── 12-21 R375 7d710b12 재발(7b162822): 게이트·유휴 보류가 조건이 풀려도 90분 전엔 돌아오지 않던 것 → 조건 실측 해제 ──
#    합격 반례 (a)~(f) · 운영 원장·state 무수정 (경로 전부 tmp)
SID = "sess-7d71-reelig"
K1, K2 = "R375@1111aaaa2222bbbb", "R375@3333cccc4444dddd"
GATE_BG = [{"status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]


@pytest.fixture()
def rn(tmp_path, monkeypatch):
    m = _load("rl_7d71_re", ".claude/scripts/request-ledger.py")
    for _k in ("usage", "memory", "cpu"):   # 12-22 R375: 보류 사유의 자원 주장은 실측 대조 → 실제로 높은 상황을 주입 (PC 부하 무관 · 기대값 그대로)
        monkeypatch.setattr(m, f"_hold_measure_{_k}", lambda _k=_k: {"state": "high", "text": f"{_k} high (주입)"})
    (tmp_path / ".ai-collab").mkdir()
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    monkeypatch.setattr(m, "_memory_blocked", lambda: False)
    monkeypatch.setattr(m, "_usage_exhausted", lambda: False)
    monkeypatch.setattr(m, "_live_gate_reservations", lambda: 0)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.delenv("ORCH_AUTO_CONTINUE", raising=False)
    st = {"runnable": [{"id": K1, "text": f"{K1} 유휴 실측 작업"}, {"id": K2, "text": f"{K2} 다른 PC 겹침 작업"}]}
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    return m, tmp_path


def _hold(m, tmp, held):
    import time
    now = int(time.time())
    m._auto_file(SID).write_text(json.dumps({"held": {k: {"reason": r, "at": now, "blocked": True} for k, r in held.items()}}),
                                 encoding="utf-8")


DATA = {"requests": [{"id": "R9", "session_id": SID, "status": "pending", "desc": "R375 후속 개발"}]}


def _next(m, gate=False):
    return m.independent_next({"session_id": SID, "hook_event_name": "Stop", **({"background_tasks": GATE_BG} if gate else {})},
                              data=DATA)


def _events(tmp, ev):
    p = tmp / "dispatch-log.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if json.loads(x).get("event") == ev] if p.exists() else []


IDLE = "유휴 단독 실측 필요(CPU 한가할 때 1건씩) · 개발 단계 완료: 측정 스크립트"
OTHER = "다른 PC 작업·IFRS 실운영 실측과 겹침 · 재평가 = 다른 PC 완료 통보"


def test_a_gate_finished_releases_idle_hold_once_with_ack(rn):
    """(a) 게이트 실행 중 유휴 보류 → 게이트 끝남(사용자 입력 없음) → 90분 전이라도 그 후보만 복귀 · 해제 ACK 1회."""
    m, tmp = rn
    _hold(m, tmp, {K1: IDLE, K2: OTHER})
    assert K1 not in _next(m, gate=True)                           # 게이트 중 = 보류 유지
    assert _events(tmp, "reeligible") == []
    msg = _next(m, gate=False)                                     # 게이트 끝남
    assert K1 in msg and K2 not in msg, msg                        # 다른 PC 사유 보류는 유지
    assert [e["cid"] for e in _events(tmp, "reeligible")] == [K1]
    _next(m, gate=False)
    assert len(_events(tmp, "reeligible")) == 1                    # (d) 같은 해제 중복 기록 X


def test_b_no_gate_from_start_offers_measure_directly(rn):
    """(b) 처음부터 게이트 없음·보류 없음 = 바로 안내."""
    m, tmp = rn
    assert K1 in _next(m, gate=False)


@pytest.mark.parametrize("gates,mem", [(1, "normal"), (None, "normal"), (0, "unknown"), (0, "constrained"), (0, "blocked")])
def test_c_resource_still_busy_or_unknown_keeps_hold(rn, monkeypatch, gates, mem):
    """(c) 게이트 예약 남음·조회 불가(UNKNOWN)·메모리 unknown/constrained/blocked = 보류 유지 (UNKNOWN 을 정상으로 추정 X)."""
    m, tmp = rn
    monkeypatch.setattr(m, "_live_gate_reservations", lambda: gates)
    monkeypatch.setattr(m, "_memory_state", lambda: mem)
    _hold(m, tmp, {K1: IDLE})
    assert m._reeligible_holds(m._held_now(m._auto_read(SID)), False) == []
    assert _events(tmp, "reeligible") == []


@pytest.mark.parametrize("reason", [OTHER, "승인 appr-1 대기 · 유휴 실측", "검토자 판정 대기 · 유휴 실측 뒤",
                                    "외부 차단: 유료 호출 승인 전 · 단독 실측"])
def test_d_non_idle_constraints_never_released_by_gate_end(rn, reason):
    """(d) 승인·다른 PC·외부·판정 대기가 함께 적힌 보류는 게이트가 끝나도 유지 (진짜 외부·권한 차단 보존)."""
    m, tmp = rn
    _hold(m, tmp, {K1: reason})
    assert m._reeligible_holds(m._held_now(m._auto_read(SID)), False, live_gates=0, mem="normal") == []


def test_e_write_failure_keeps_hold_no_ack(rn, monkeypatch):
    """(e) 해제 기록을 못 쓰면 해제하지 않음 (보류 유지 · 다음 평가에서 다시) — 조용한 유실 X."""
    m, tmp = rn
    _hold(m, tmp, {K1: IDLE})

    real, target = m._guard_operational, m._auto_file(SID)

    def boom(p):                                                    # 보류 파일 쓰기만 차단 (다른 기록 경로는 그대로)
        if str(p) == str(target):
            raise OSError("쓰기 실패(디스크·잠금)")
        return real(p)
    monkeypatch.setattr(m, "_guard_operational", boom)
    assert K1 not in _next(m, gate=False)
    assert K1 in json.loads(m._auto_file(SID).read_text(encoding="utf-8"))["held"]


def test_f_rehold_after_release_follows_same_rules(rn):
    """(f) 해제 뒤 다시 게이트가 돌 때 같은 사유로 보류하면 다시 보류·다시 끝나면 다시 1회 해제 (조건 변화마다 재평가)."""
    m, tmp = rn
    _hold(m, tmp, {K1: IDLE})
    _next(m, gate=False)
    _hold(m, tmp, {K1: IDLE})
    assert K1 not in _next(m, gate=True)
    assert K1 in _next(m, gate=False)
    assert len(_events(tmp, "reeligible")) == 2


# 12-21 실측 반례: 계약 시험을 백그라운드로 돌리는 중(결과 미기록) Stop 이 «미실행» 으로 막아 같은 시험 재실행을 요구

def test_background_run_in_flight_not_blocked_and_not_counted_pass(env):
    rl, ct, tmp = env
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    out = tmp / "bg.output"
    out.write_text("collecting ...\n", encoding="utf-8")
    ct.record_bash(tmp, SA, "python -m pytest .claude/scripts/tests/test_widget.py",
                   f"Output is being written to: {out.as_posix()}")
    assert ct.pending(tmp, SA)                                         # 통과로 세지 않음
    assert ct.running(tmp, SA, ct.pending(tmp, SA))                    # 실행 중으로 인식
    _ledger(rl, SA)
    rc, err = _stop(rl, SA)
    assert rc != 2 and "실행 중" in err and "미실행" not in err        # 재실행 요구 X


def test_background_run_finished_failed_blocks_again(env):
    rl, ct, tmp = env
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    out = tmp / "bg.output"
    out.write_text("collecting ...\n", encoding="utf-8")
    ct.record_bash(tmp, SA, "python -m pytest .claude/scripts/tests/test_widget.py",
                   f"Output is being written to: {out.as_posix()}")
    out.write_text("== 1 failed in 1.0s ==\n[exited with code 1]\n", encoding="utf-8")
    assert ct.running(tmp, SA, ct.pending(tmp, SA)) == {}
    _ledger(rl, SA)
    rc, err = _stop(rl, SA)
    assert rc == 2 and "test_widget.py" in err


def test_background_output_without_summary_but_exited_is_not_in_flight(env):
    rl, ct, tmp = env
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    out = tmp / "bg.output"
    out.write_text("crash\n[exited with code 2]\n", encoding="utf-8")
    ct.record_bash(tmp, SA, "python -m pytest .claude/scripts/tests/test_widget.py",
                   f"Output is being written to: {out.as_posix()}")
    assert ct.running(tmp, SA, ct.pending(tmp, SA)) == {}


def test_background_run_of_other_test_does_not_release(env):
    rl, ct, tmp = env
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    out = tmp / "bg.output"
    out.write_text("collecting ...\n", encoding="utf-8")
    ct.record_bash(tmp, SA, "python -m pytest .claude/scripts/tests/test_other.py",
                   f"Output is being written to: {out.as_posix()}")
    _ledger(rl, SA)
    assert _stop(rl, SA)[0] == 2


def test_idle_measure_hold_returns_when_cpu_measured_low(rn, monkeypatch):
    """대조 (12-22): «유휴 단독 실측 필요(CPU 한가할 때)» 보류는 실측 CPU 가 낮으면(= 지금 잴 수 있음) 게이트 중이라도 후보로 복귀."""
    m, tmp = rn
    for _k in ("usage", "memory", "cpu"):
        monkeypatch.setattr(m, f"_hold_measure_{_k}", lambda _k=_k: {"state": "low", "text": f"{_k} low (주입)"})
    _hold(m, tmp, {K1: IDLE})
    assert K1 in _next(m, gate=True)


def test_own_open_dispatch_still_guided_after_contract_seen(env, monkeypatch):
    """12-22 (Stop 경로 검토 2·3): 계약 안내를 같은 상태로 이미 낸 뒤에도, 이 세션이 직접 시작해 끝내지 않은 개발 배정이 있으면
    독립 후보 안내를 끄지 않는다 (종전: _contract_seen 이면 안내 "" → 백그라운드만 돌면 Stop 허용)."""
    rl, ct, tmp = env
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SA)
    cid = "R375@0a0b0c0d0e0f0a0b"
    (tmp / ".ai-collab" / "state.json").write_text(json.dumps({"runnable": [{"id": cid, "text": f"{cid} 직접 맡은 개발"}]}), encoding="utf-8")
    ct.record_edit(tmp, SA, str(tmp / ".claude/scripts/widget_core.py"))
    _ledger(rl, SA)
    assert _stop(rl, SA)[0] == 2
    assert rl.cmd_dispatch("start", cid, agent="main") == 0
    fp_state = _stop(rl, SA, active=True)                                       # 배정 시작 뒤 첫 Stop (상태 변화 → 안내)
    again = _stop(rl, SA, active=True)                                          # 같은 상태 재진입
    assert again[0] == 2 and cid in again[1], (fp_state, again)                 # 열린 배정이 있으면 계속 안내
