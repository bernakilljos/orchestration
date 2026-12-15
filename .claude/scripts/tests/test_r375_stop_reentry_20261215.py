"""R375 INDEPENDENT-20261215-STOP-REENTRY-1451 (99c1e7a3) — 회귀 게이트 중 독립 개발 재정체.

12-15 실측 원인 (이 세션):
  ① 게이트 일꾼 11개로 commit 94.5% = memory blocked → independent_next 가 "" → Stop 허용 (안내 없음) — 읽기 lane 도 막힘
  ② «실측» 단어만으로 원장·Git 이력 분석(128b «개선후정체실측»)까지 measure → 게이트 내내 제외
  ③ cmd_gate 의 원장 없음·6시간 지남·전부 완료 조기 통과가 independent_next 보다 앞섬 (지시 1번 경로 · 이번 현상 원인으로 단정하지 않음)
운영 원장·state 는 건드리지 않는다 (경로 전부 tmp 로 주입)."""
import importlib.util
import json
import os
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"
SID = "sess-test-reentry"
GATE = [{"status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_reentry", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setattr(m, "_gate_loop_file", lambda sid: tmp_path / f"loop-{sid}.json")
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    monkeypatch.setattr(m, "_memory_blocked", lambda: False)
    monkeypatch.setattr(m, "_usage_exhausted", lambda: False)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.delenv("ORCH_AUTO_CONTINUE", raising=False)
    return m


def _state(tmp_path, runnable, criteria=None, required=None):
    st = {"runnable": runnable, "review_items_criteria": criteria or {}, "review_items_required": required or {}}
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    return st


def _ledger(rl, reqs, age_sec=0):
    rl.LEDGER.write_text(json.dumps({"session_id": SID, "requests": reqs}, ensure_ascii=False), encoding="utf-8")
    if age_sec:
        t = time.time() - age_sec
        os.utime(rl.LEDGER, (t, t))


def _gate(rl, payload):
    rl._STOP_PAYLOAD = payload
    return rl.cmd_gate()


DONE = [{"id": "R1", "status": "completed", "session_id": SID, "desc": "끝난 요청"}]
CAND = [{"id": "R375@aaaaaaaaaaaaaaaa", "text": "독립 개발 후보 A"}]


# ---- 1. cmd_gate 조기 통과 경로 ----

def test_gate_running_local_all_done_real_candidate_blocks_stop(rl, tmp_path, capsys):
    """게이트 중 + 이 세션 원장 전부 완료 + 실제 독립 후보 → 안내 + Stop 막음 (종전: done==total 조기 통과 rc 0)."""
    _state(tmp_path, CAND)
    _ledger(rl, DONE)
    assert _gate(rl, {"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}) == 2
    assert "독립 개발 후보 A" in capsys.readouterr().err


def test_gate_running_stale_or_empty_ledger_still_checks_candidates(rl, tmp_path):
    _state(tmp_path, CAND)
    _ledger(rl, DONE, age_sec=7 * 3600)                    # 6시간 넘게 안 바뀐 원장
    assert _gate(rl, {"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}) == 2
    rl.LEDGER.unlink()                                     # 원장 없음
    rl._STOP_PAYLOAD = None
    assert _gate(rl, {"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}) == 2


def test_unrelated_session_without_gate_passes_as_before(rl, tmp_path):
    """게이트 안 돌리고 열린 요청도 없는 세션 = 종전대로 통과 (무관 세션 강제 X)."""
    _state(tmp_path, CAND)
    _ledger(rl, DONE)
    assert _gate(rl, {"session_id": SID, "hook_event_name": "Stop"}) == 0
    _ledger(rl, DONE, age_sec=7 * 3600)
    rl._STOP_PAYLOAD = None
    assert _gate(rl, {"session_id": "other-session", "hook_event_name": "Stop"}) == 0


def test_all_candidates_held_or_review_only_passes(rl, tmp_path):
    """전 후보 실제 차단(판정 대기만 남음) → 안내 없음 → 통과."""
    _state(tmp_path, CAND, criteria={"aaaaaaaaaaaaaaaa": {"독립검토": {"state": "pending"}}},
           required={"aaaaaaaaaaaaaaaa": {"names": ["독립검토"]}})
    _ledger(rl, DONE)
    assert _gate(rl, {"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}) == 0


def test_user_stop_request_is_respected(rl, tmp_path):
    _state(tmp_path, CAND)
    _ledger(rl, [{"id": "R2", "status": "pending", "session_id": SID, "desc": "멈춰", "report_mode": "stop"}])
    assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE},
                               data=rl._load()) == ""


def test_repeat_without_progress_stops(rl, tmp_path):
    """같은 턴(stop_hook_active)에서 진척 없이 반복 = GATE_LOOP_MAX 뒤 "" (무한 루프 방지 유지)."""
    _state(tmp_path, CAND)
    p = {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": True, "background_tasks": GATE}
    outs = [rl.independent_next(p, data={"requests": []}) for _ in range(rl.GATE_LOOP_MAX + 1)]
    assert all(outs[:rl.GATE_LOOP_MAX]) and outs[-1] == ""


def test_state_read_failure_returns_empty(rl, tmp_path):
    (tmp_path / ".ai-collab" / "state.json").write_text("{broken", encoding="utf-8")
    assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE},
                               data={"requests": []}) == ""


# ---- 2. 경량 실측 준비 vs 유휴 필요 측정 ----

def test_light_history_measure_runs_during_gate_idle_measure_waits(rl, tmp_path):
    """«개선후정체실측»(원장·Git 이력 분석) = 일반 후보 · «…RSS…»·«…시계열…» = 게이트 중 제외 (종전: 둘 다 제외)."""
    keys = {"1111111111111111": "개선후정체실측", "2222222222222222": "독립holdout_최신성_RSS토큰",
            "3333333333333333": "PID소유권_CPU핸들commit시계열_계측부하"}
    st = _state(tmp_path, [{"id": f"R375@{k}", "text": f"후보 {n}"} for k, n in keys.items()],
                criteria={k: {n: {"state": "pending"}} for k, n in keys.items()},
                required={k: {"names": [n]} for k, n in keys.items()})
    assert rl.candidate_kind(st, "R375@1111111111111111") == ""
    assert rl.candidate_kind(st, "R375@2222222222222222") == "measure"
    assert rl.candidate_kind(st, "R375@3333333333333333") == "measure"
    msg = rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}, data={"requests": []})
    # 12-15 사용자 «시험 실행 불가 ≠ 코드 개발 불가»: 유휴 측정 후보도 빠지지 않고 뒤에서 «개발 단계만» 으로 안내 (실측은 게이트 뒤)
    assert "다음 작업 후보 개선후정체실측" in msg and "R375@2222222222222222" in msg.split("그다음:", 1)[1]   # 일반 후보 먼저 · 측정 후보는 뒤
    assert rl.candidate_kind(st, "R375@2222222222222222") == "measure"


def test_measure_only_during_gate_gives_dev_step_not_silence(rl, tmp_path):
    """종전: 게이트 중 후보가 전부 measure → 후보 0 → "" (Stop 허용 · 16:14~16:30 정체) · 지금: 개발 단계 안내."""
    st = _state(tmp_path, [{"id": "R375@2222222222222222", "text": "RSS 추세"}],
                criteria={"2222222222222222": {"독립holdout_RSS": {"state": "pending"}}},
                required={"2222222222222222": {"names": ["독립holdout_RSS"]}})
    assert rl.candidate_kind(st, "R375@2222222222222222") == "measure"
    msg = rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}, data={"requests": []})
    assert "RSS 추세" in msg and "개발 단계만" in msg and "실측은 게이트 뒤" in msg
    # 게이트가 없으면 종전처럼 실측 후보 그대로 (꼬리표 없음)
    _state(tmp_path, [{"id": "R375@2222222222222222", "text": "RSS 추세"}],
           criteria={"2222222222222222": {"독립holdout_RSS": {"state": "pending"}}},
           required={"2222222222222222": {"names": ["독립holdout_RSS"]}})


def test_own_open_dev_dispatch_is_next_action_not_busy(rl, tmp_path):
    """16:14 1521 dev start(end 없음) 가 busy 로 빠져 «할 일 없음» 근거가 됨 → 이 세션이 연 dev 배정은 계속하라고 안내.
    다른 세션이 연 배정은 종전대로 busy (중복 안내 X)."""
    _state(tmp_path, [])
    now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
    rows = [{"at": now, "sid": SID, "event": "start", "cid": "R375@1521b7a741c51805", "agent": "claude", "lane": "dev", "gen": "a"},
            {"at": now, "sid": "other-session", "event": "start", "cid": "R375@9999999999999999", "agent": "claude", "lane": "dev", "gen": "b"}]
    rl.DISPATCH_LOG.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    msg = rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}, data={"requests": []})
    assert "R375@1521b7a741c51805" in msg and "끝나지 않음" in msg and "R375@9999999999999999" not in msg
    # 끝내면(end) 더 이상 안내 X
    with rl.DISPATCH_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now, "sid": SID, "event": "end", "cid": "R375@1521b7a741c51805", "result": "done", "evidence": "x" * 10}) + "\n")
    assert "1521" not in rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}, data={"requests": []})


@pytest.mark.parametrize("reason,rc", [
    ("남은 3기준 전부 미실측 · 동일 부하 측정 필요", 4),
    ("반복 동시 대기 비용 실측 — 게이트 뒤에 단독 실행", 4),
    ("시험 대기 — 게이트 끝나면 실행", 4),
    ("개발 단계 완료: 측정 스크립트 작성 · 실측은 게이트 뒤", 0),
    ("개발 단계 불가: 앞 작업 결과 파일 필요 · 실측 대기", 0),
    ("회귀와 자원 측정이 서로 오염", 0),
    ("사용자 FIFO 순서: R375 종결 뒤", 0),
])
def test_hold_next_rejects_verify_wait_without_dev_step(rl, tmp_path, reason, rc):
    """16:14~16:17 «미실측·측정 대기» 사유로 개발 단계까지 BLOCKED (6건) → 후보 0 · 검증 대기만으로는 보류 거부."""
    _state(tmp_path, [])
    assert rl.cmd_hold_next("R375@8ec5eb10864db827", reason, blocked=True) == rc


# ---- 3. 자원·토큰 차단 ----

def test_memory_blocked_still_stops_guidance(rl, tmp_path, monkeypatch):
    """메모리 blocked = 안내 없음 유지 (ebd8c22f «자원 부족은 어떤 조합에서도 안내 X» 기존 계약 · 99c1e7a3 «자원 차단 자동 우회 금지»).
    게이트 일꾼이 commit 을 채워 blocked 가 되면 개발 0 이 되는 충돌은 판정 요청으로 올림 (코드로 우회 X)."""
    _state(tmp_path, CAND)
    monkeypatch.setattr(rl, "_memory_blocked", lambda: True)
    monkeypatch.setattr(rl, "_memory_state", lambda: "blocked")
    assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE},
                               data={"requests": []}) == ""


def test_usage_exhausted_still_stops(rl, tmp_path, monkeypatch):
    _state(tmp_path, CAND)
    monkeypatch.setattr(rl, "_usage_exhausted", lambda: True)
    assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE},
                               data={"requests": []}) == ""


def test_memory_blocked_dispatch_admission_unchanged(rl, monkeypatch):
    """dispatch-start 고비용 admission 은 그대로 (자동 우회 X) · 읽기 lane 만 허용."""
    monkeypatch.setattr(rl, "_memory_state", lambda: "blocked")
    assert rl.cmd_dispatch("start", "R375@aaaaaaaaaaaaaaaa", agent="claude", lane="dev") == 5
    assert rl.cmd_dispatch("start", "R375@aaaaaaaaaaaaaaaa", agent="claude", lane="read") == 0


def _sb():
    import sys as _s
    _s.path.insert(0, str(SCRIPT.parent / "lib"))
    import repair_sandbox
    return repair_sandbox


def test_user_1215_memory_pause_is_recorded_and_shown_not_silent(rl, monkeypatch):
    """12-15 사용자 «5분이든 10분이든 메모리 부족으로 개발 중지 로 표현을 하던가»: blocked 로 멈춘 구간을 조용히 넘기지 않는다.
    ebd8c22f 유지 — 안내(계속 개발)는 여전히 "" · 대신 pause 기록 1건 + «개발 중지» 문구 · 해제 시 resume(분) 1건."""
    from datetime import datetime, timedelta, timezone
    sb = _sb()
    monkeypatch.setattr(sb, "memory_admission", lambda *a, **k: {"level": "blocked",
                        "commit": {"percent": 95.5, "free_gb": 1.15, "phys_percent": 79.9}, "thresholds": {"resume_pct": 75.0}})
    t0 = datetime(2026, 12, 15, 6, 40, tzinfo=timezone.utc)
    note = rl._note_dev_pause(True, now=t0)
    assert note.startswith("[개발 중지] 메모리 부족") and "commit 95.5%" in note and "commit ≤ 75%" in note
    note2 = rl._note_dev_pause(True, now=t0 + timedelta(minutes=7))          # 계속 blocked = 새 기록 없이 경과 분만
    ev = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in ev] == ["pause"] and "분째" in note2
    done = rl._note_dev_pause(False, now=datetime.fromisoformat(ev[0]["at"]) + timedelta(minutes=12))
    ev = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in ev] == ["pause", "resume"] and ev[1]["paused_min"] == 12 and "12분 뒤 재개" in done
    assert rl._note_dev_pause(False) == ""                                   # 닫힌 뒤 = 아무 기록 없음


def test_user_1215_blocked_gate_session_emits_pause_but_no_guidance(rl, monkeypatch, capsys):
    """게이트 중 + 후보 있음 + memory blocked → independent_next 는 "" (계약) 이지만 _PAUSE_NOTES 에 «개발 중지» 가 남는다
    (gate 진입점이 systemMessage 로 출력). 수정 전에는 아무 흔적 없이 "" 였다 (역검증)."""
    sb = _sb()
    monkeypatch.setattr(sb, "memory_admission", lambda *a, **k: {"level": "blocked", "commit": {"percent": 95.0}, "thresholds": {"resume_pct": 75.0}})
    monkeypatch.setattr(rl, "_memory_blocked", lambda: True)
    rl._PAUSE_NOTES.clear()
    _state(rl.ROOT, CAND)
    out = rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}, data={"requests": []})
    assert out == ""
    assert rl._PAUSE_NOTES and rl._PAUSE_NOTES[0].startswith("[개발 중지]")


def test_1215_submitted_for_verdict_is_reviewer_turn(rl):
    """12-15 실측: 791c 남은 기준 근거가 «판정 요청 · c7dc7a93 보고 제출 …» 인데 «판정 대기» 만 인식해 Stop 이 계속 다음 작업으로 안내.
    수정 후 = review_only · 근거 중간에 «판정 요청» 이 섞인 일반 문장(«…후 판정 요청 예정»)은 개발 후보 유지."""
    st = {"review_items_criteria": {"k1": {"a": {"state": "pending", "evidence": "판정 요청 · c7dc7a93 보고 제출: …"},
                                           "b": {"state": "external_blocked", "evidence": "x"}},
                                    "k2": {"a": {"state": "pending", "evidence": "구현 남음 · 시험 뒤 판정 요청 예정"}}},
          "review_items_required": {}}
    assert rl.candidate_kind(st, "R375@k1") == "review_only"
    assert rl.candidate_kind(st, "R375@k2") == ""


def test_1215_pause_resume_lines_are_not_counted_as_damage(rl):
    """12-15 실측 회귀(작업본): pause/resume 줄(작업 ID 없음)이 «dispatch-log 손상 2줄» 로 세여 신규 배정이 전부 거부됐다."""
    rl.DISPATCH_LOG.write_text('{"event": "pause", "why": "memory"}\n{"event": "resume", "why": "memory", "paused_min": 2}\n'
                               '{"event": "start", "cid": "R375@k", "gen": "g1"}\nnot-json\n', encoding="utf-8")
    evs, bad = rl._dispatch_events(with_bad=True)
    assert [e["cid"] for e in evs] == ["R375@k"] and bad == 1        # 진짜 깨진 줄만 손상


def test_own_dispatch_waiting_for_its_background_job_is_not_nagged(rl, tmp_path):
    """12-15 실측: 자기 배정이 자기 백그라운드 관측(10분) 결과를 기다리는데 Stop 마다 «계속 개발» 반복 → waiting beat + 백그라운드 실행 중 = 안내 X ·
    백그라운드가 끝났으면(목록에 running 없음) 다시 안내 (결과 처리)."""
    _state(tmp_path, [])
    now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
    rows = [{"at": now, "sid": SID, "event": "start", "cid": "R375@fc9d6559024bb150", "agent": "claude", "lane": "dev", "gen": "a"},
            {"at": now, "sid": SID, "event": "beat", "cid": "R375@fc9d6559024bb150", "lane": "dev", "gen": "a", "waiting": True}]
    rl.DISPATCH_LOG.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    bg = GATE + [{"status": "running", "command": "python observer.py --seconds 600"}]
    assert "fc9d" not in rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": bg}, data={"requests": []})
    done_bg = [{"status": "completed", "command": "python observer.py --seconds 600"}]
    assert "fc9d" in rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": done_bg}, data={"requests": []})


# ---- 12-15 P0: 열린 사용자 요청이 있는데 후보 0 → 미착수 멈춤 (17:21~22 실측) ----

OPEN = [{"id": "R857", "status": "pending", "session_id": SID, "desc": "개발하고 push하기전에 안되는 부분있는지 증명"},
        {"id": "R899", "status": "pending", "session_id": SID, "desc": "가장 최근 요청 (백그라운드가 처리 중 · r338 계약)"}]


def test_p0_single_latest_request_waits_per_r338_contract(rl, tmp_path):
    """열린 요청이 가장 최근 1건뿐 = 백그라운드가 그 일을 처리 중 → 기존 r338 계약대로 안내 없음."""
    _state(tmp_path, [])
    _ledger(rl, OPEN[1:])
    assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE},
                               data=rl._load()) == ""


def test_p0_open_user_request_is_next_work_when_no_runnable(rl, tmp_path):
    """runnable 0 + 게이트 중 + 이 세션 열린 요청 → 그 요청을 다음 작업으로 안내 (종전: 후보 0 → 미전달 문서·멈춤 허용)."""
    _state(tmp_path, [])
    _ledger(rl, OPEN)
    out = rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}, data=rl._load())
    assert "R857" in out and "지금 착수" in out and "멈춰도 됨" not in out


def test_p0_blocked_with_evidence_or_approval_is_not_nagged(rl, tmp_path):
    """근거 있는 BLOCKED(verified)·승인 대기·완료 요청은 후보 아님 (정상 대기 → 기존대로 멈춤 허용)."""
    _state(tmp_path, [])
    _ledger(rl, [{"id": "R841", "status": "verified", "verification": "BLOCKED", "session_id": SID, "desc": "x"},
                 {"id": "R850", "status": "approval_required", "session_id": SID, "desc": "y"}] + DONE)
    assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE},
                               data=rl._load()) == ""


def test_p0_request_status_change_is_progress_and_loop_guard_kept(rl, tmp_path):
    """답만 하고 손 안 대면 GATE_LOOP_MAX 뒤 멈춤 허용(무한 반복 방지 유지) + 로그에 «미착수 종료» · 요청 상태가 바뀌면 다시 셈."""
    _state(tmp_path, [])
    _ledger(rl, OPEN)
    p = {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": True, "background_tasks": GATE}
    outs = [rl.independent_next(p, data=rl._load()) for _ in range(rl.GATE_LOOP_MAX + 1)]
    assert all(outs[:rl.GATE_LOOP_MAX]) and outs[-1] == ""
    log = (rl.LEDGER.parent.parent / "logs" / "stop-gate-loop.log").read_text(encoding="utf-8")
    assert "미착수 종료" in log and "R857" in log
    _ledger(rl, [{**OPEN[0], "status": "implemented"}, OPEN[1]])  # 실제 진척 = 상태 변화
    assert "R857" in rl.independent_next(p, data=rl._load())


@pytest.mark.parametrize("reason,rc", [
    ("남은 3기준 전부 미실측 · 동일 부하 측정 필요", 4),
    ("반복 동시 대기 비용 실측 — 게이트 뒤에 단독 실행", 4),
    ("시험 대기 — 게이트 끝나면 실행", 4),
    ("개발 단계 완료: 측정 스크립트 작성 · 실측은 게이트 뒤", 0),
    ("개발 단계 불가: 앞 작업 결과 파일 필요 · 실측 대기", 0),
    ("회귀와 자원 측정이 서로 오염", 0),
    ("사용자 FIFO 순서: R375 종결 뒤", 0),
])
def test_hold_next_rejects_verify_wait_without_dev_step(rl, tmp_path, reason, rc):
    """16:14~16:17 «미실측·측정 대기» 사유로 개발 단계까지 BLOCKED (6건) → 후보 0 · 검증 대기만으로는 보류 거부."""
    _state(tmp_path, [])
    assert rl.cmd_hold_next("R375@8ec5eb10864db827", reason, blocked=True) == rc


# ---- 3. 자원·토큰 차단 ----

def test_memory_blocked_still_stops_guidance(rl, tmp_path, monkeypatch):
    """메모리 blocked = 안내 없음 유지 (ebd8c22f «자원 부족은 어떤 조합에서도 안내 X» 기존 계약 · 99c1e7a3 «자원 차단 자동 우회 금지»).
    게이트 일꾼이 commit 을 채워 blocked 가 되면 개발 0 이 되는 충돌은 판정 요청으로 올림 (코드로 우회 X)."""
    _state(tmp_path, CAND)
    monkeypatch.setattr(rl, "_memory_blocked", lambda: True)
    monkeypatch.setattr(rl, "_memory_state", lambda: "blocked")
    assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE},
                               data={"requests": []}) == ""


def test_usage_exhausted_still_stops(rl, tmp_path, monkeypatch):
    _state(tmp_path, CAND)
    monkeypatch.setattr(rl, "_usage_exhausted", lambda: True)
    assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE},
                               data={"requests": []}) == ""


def test_memory_blocked_dispatch_admission_unchanged(rl, monkeypatch):
    """dispatch-start 고비용 admission 은 그대로 (자동 우회 X) · 읽기 lane 만 허용."""
    monkeypatch.setattr(rl, "_memory_state", lambda: "blocked")
    assert rl.cmd_dispatch("start", "R375@aaaaaaaaaaaaaaaa", agent="claude", lane="dev") == 5
    assert rl.cmd_dispatch("start", "R375@aaaaaaaaaaaaaaaa", agent="claude", lane="read") == 0


def _sb():
    import sys as _s
    _s.path.insert(0, str(SCRIPT.parent / "lib"))
    import repair_sandbox
    return repair_sandbox


def test_user_1215_memory_pause_is_recorded_and_shown_not_silent(rl, monkeypatch):
    """12-15 사용자 «5분이든 10분이든 메모리 부족으로 개발 중지 로 표현을 하던가»: blocked 로 멈춘 구간을 조용히 넘기지 않는다.
    ebd8c22f 유지 — 안내(계속 개발)는 여전히 "" · 대신 pause 기록 1건 + «개발 중지» 문구 · 해제 시 resume(분) 1건."""
    from datetime import datetime, timedelta, timezone
    sb = _sb()
    monkeypatch.setattr(sb, "memory_admission", lambda *a, **k: {"level": "blocked",
                        "commit": {"percent": 95.5, "free_gb": 1.15, "phys_percent": 79.9}, "thresholds": {"resume_pct": 75.0}})
    t0 = datetime(2026, 12, 15, 6, 40, tzinfo=timezone.utc)
    note = rl._note_dev_pause(True, now=t0)
    assert note.startswith("[개발 중지] 메모리 부족") and "commit 95.5%" in note and "commit ≤ 75%" in note
    note2 = rl._note_dev_pause(True, now=t0 + timedelta(minutes=7))          # 계속 blocked = 새 기록 없이 경과 분만
    ev = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in ev] == ["pause"] and "분째" in note2
    done = rl._note_dev_pause(False, now=datetime.fromisoformat(ev[0]["at"]) + timedelta(minutes=12))
    ev = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in ev] == ["pause", "resume"] and ev[1]["paused_min"] == 12 and "12분 뒤 재개" in done
    assert rl._note_dev_pause(False) == ""                                   # 닫힌 뒤 = 아무 기록 없음


def test_user_1215_blocked_gate_session_emits_pause_but_no_guidance(rl, monkeypatch, capsys):
    """게이트 중 + 후보 있음 + memory blocked → independent_next 는 "" (계약) 이지만 _PAUSE_NOTES 에 «개발 중지» 가 남는다
    (gate 진입점이 systemMessage 로 출력). 수정 전에는 아무 흔적 없이 "" 였다 (역검증)."""
    sb = _sb()
    monkeypatch.setattr(sb, "memory_admission", lambda *a, **k: {"level": "blocked", "commit": {"percent": 95.0}, "thresholds": {"resume_pct": 75.0}})
    monkeypatch.setattr(rl, "_memory_blocked", lambda: True)
    rl._PAUSE_NOTES.clear()
    _state(rl.ROOT, CAND)
    out = rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}, data={"requests": []})
    assert out == ""
    assert rl._PAUSE_NOTES and rl._PAUSE_NOTES[0].startswith("[개발 중지]")


def test_1215_submitted_for_verdict_is_reviewer_turn(rl):
    """12-15 실측: 791c 남은 기준 근거가 «판정 요청 · c7dc7a93 보고 제출 …» 인데 «판정 대기» 만 인식해 Stop 이 계속 다음 작업으로 안내.
    수정 후 = review_only · 근거 중간에 «판정 요청» 이 섞인 일반 문장(«…후 판정 요청 예정»)은 개발 후보 유지."""
    st = {"review_items_criteria": {"k1": {"a": {"state": "pending", "evidence": "판정 요청 · c7dc7a93 보고 제출: …"},
                                           "b": {"state": "external_blocked", "evidence": "x"}},
                                    "k2": {"a": {"state": "pending", "evidence": "구현 남음 · 시험 뒤 판정 요청 예정"}}},
          "review_items_required": {}}
    assert rl.candidate_kind(st, "R375@k1") == "review_only"
    assert rl.candidate_kind(st, "R375@k2") == ""


def test_1215_pause_resume_lines_are_not_counted_as_damage(rl):
    """12-15 실측 회귀(작업본): pause/resume 줄(작업 ID 없음)이 «dispatch-log 손상 2줄» 로 세여 신규 배정이 전부 거부됐다."""
    rl.DISPATCH_LOG.write_text('{"event": "pause", "why": "memory"}\n{"event": "resume", "why": "memory", "paused_min": 2}\n'
                               '{"event": "start", "cid": "R375@k", "gen": "g1"}\nnot-json\n', encoding="utf-8")
    evs, bad = rl._dispatch_events(with_bad=True)
    assert [e["cid"] for e in evs] == ["R375@k"] and bad == 1        # 진짜 깨진 줄만 손상


def test_own_dispatch_waiting_for_its_background_job_is_not_nagged(rl, tmp_path):
    """12-15 실측: 자기 배정이 자기 백그라운드 관측(10분) 결과를 기다리는데 Stop 마다 «계속 개발» 반복 → waiting beat + 백그라운드 실행 중 = 안내 X ·
    백그라운드가 끝났으면(목록에 running 없음) 다시 안내 (결과 처리)."""
    _state(tmp_path, [])
    now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat()
    rows = [{"at": now, "sid": SID, "event": "start", "cid": "R375@fc9d6559024bb150", "agent": "claude", "lane": "dev", "gen": "a"},
            {"at": now, "sid": SID, "event": "beat", "cid": "R375@fc9d6559024bb150", "lane": "dev", "gen": "a", "waiting": True}]
    rl.DISPATCH_LOG.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    bg = GATE + [{"status": "running", "command": "python observer.py --seconds 600"}]
    assert "fc9d" not in rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": bg}, data={"requests": []})
    done_bg = [{"status": "completed", "command": "python observer.py --seconds 600"}]
    assert "fc9d" in rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": done_bg}, data={"requests": []})


# ---- 12-15 P0: 열린 사용자 요청이 있는데 후보 0 → 미착수 멈춤 (17:21~22 실측) ----

OPEN = [{"id": "R857", "status": "pending", "session_id": SID, "desc": "개발하고 push하기전에 안되는 부분있는지 증명"},
        {"id": "R899", "status": "pending", "session_id": SID, "desc": "가장 최근 요청 (백그라운드가 처리 중 · r338 계약)"}]


def test_p0_single_latest_request_waits_per_r338_contract(rl, tmp_path):
    """열린 요청이 가장 최근 1건뿐 = 백그라운드가 그 일을 처리 중 → 기존 r338 계약대로 안내 없음."""
    _state(tmp_path, [])
    _ledger(rl, OPEN[1:])
    assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE},
                               data=rl._load()) == ""


def test_p0_open_user_request_is_next_work_when_no_runnable(rl, tmp_path):
    """runnable 0 + 게이트 중 + 이 세션 열린 요청 → 그 요청을 다음 작업으로 안내 (종전: 후보 0 → 미전달 문서·멈춤 허용)."""
    _state(tmp_path, [])
    _ledger(rl, OPEN)
    out = rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE}, data=rl._load())
    assert "R857" in out and "지금 착수" in out and "멈춰도 됨" not in out


def test_p0_blocked_with_evidence_or_approval_is_not_nagged(rl, tmp_path):
    """근거 있는 BLOCKED(verified)·승인 대기·완료 요청은 후보 아님 (정상 대기 → 기존대로 멈춤 허용)."""
    _state(tmp_path, [])
    _ledger(rl, [{"id": "R841", "status": "verified", "verification": "BLOCKED", "session_id": SID, "desc": "x"},
                 {"id": "R850", "status": "approval_required", "session_id": SID, "desc": "y"}] + DONE)
    assert rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": GATE},
                               data=rl._load()) == ""


def test_p0_request_status_change_is_progress_and_loop_guard_kept(rl, tmp_path):
    """답만 하고 손 안 대면 GATE_LOOP_MAX 뒤 멈춤 허용(무한 반복 방지 유지) + 로그에 «미착수 종료» · 요청 상태가 바뀌면 다시 셈."""
    _state(tmp_path, [])
    _ledger(rl, OPEN)
    p = {"session_id": SID, "hook_event_name": "Stop", "stop_hook_active": True, "background_tasks": GATE}
    outs = [rl.independent_next(p, data=rl._load()) for _ in range(rl.GATE_LOOP_MAX + 1)]
    assert all(outs[:rl.GATE_LOOP_MAX]) and outs[-1] == ""
    log = (rl.LEDGER.parent.parent / "logs" / "stop-gate-loop.log").read_text(encoding="utf-8")
    assert "미착수 종료" in log and "R857" in log
    _ledger(rl, [{**OPEN[0], "status": "implemented"}, OPEN[1]])  # 실제 진척 = 상태 변화
    assert "R857" in rl.independent_next(p, data=rl._load())


@pytest.mark.parametrize("reason,rc", [("나중에 하는 게 좋겠음", 4), ("일단 보류해 두고 진행", 4),
                                       ("앞 작업 결과 파일이 필요함", 0), ("메모리 85% · 무거운 실행 대기", 0),
                                       ("appr-1234abcd 승인 대기 중", 0)])
def test_p0_hold_reason_needs_real_constraint(rl, tmp_path, reason, rc):
    assert rl.cmd_hold_next("R375@cccccccccccccccc", reason) == rc
