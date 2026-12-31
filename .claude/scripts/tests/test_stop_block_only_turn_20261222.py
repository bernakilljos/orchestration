"""2026-12-22 R375 «19:34 예약 무진척» 반례 — 원장 게이트가 Stop 을 허용해도 이번 턴 개발 행위 0 + 실행 가능한 후보가 남으면 막는다.

실측 (세션 4bcf3257, 원장 판정은 request-ledger.py 그대로):
  A 19:04~19:09 «기다리는 중» 1줄 답 ×3 → 같은 안내 반복 해제 → 통과 (tool-dispatch.log rc=0 ×4)
  B 19:13~19:19 hold-next --blocked 만 12회 → 보류마다 반복 횟수 0 초기화 → 후보 소진 시 통과
  C 19:26~19:40 예약 1줄 답 → 계약 안내 재진입이 독립 후보 안내를 끄고 백그라운드 실행 중 = 통과 (rc=0 ×5)
대조군: 개발한 턴 · 사용자 «멈춰» · 후보 0 · 메모리 blocked · 사용량 소진 · 자동 이어하기 꺼짐 · 승인 사유 보류 · 반복 상한.

시험 대상 파일 = 환경 변수 NODEV_TD_PATH (역검증 때 HEAD 판) · 기본은 작업본 tool-dispatch.py.
운영 상태는 건드리지 않는다: 임시 ROOT 에 가짜 원장 모듈·state.json·가짜 원장 게이트(항상 통과)를 두고 _stop_main 만 실행.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
HOOKS = KIT / ".claude" / "hooks"
TD = Path(os.environ.get("NODEV_TD_PATH") or (HOOKS / "tool-dispatch.py"))
SID = "sess-nodev-1"

FAKE_LEDGER = textwrap.dedent('''
    import json, os
    from pathlib import Path
    _C = json.loads((Path(__file__).resolve().parents[2] / ".claude" / "state" / "fake-ledger.json").read_text(encoding="utf-8"))
    GATE_PASS_STATUS = {"completed", "deferred", "out_of_scope", "invalid_registration"}
    def auto_continue_setting(): return (_C.get("auto", True), "")
    def _load(): return {"requests": _C.get("requests", [])}
    def _user_allows_stop(r): return bool(r.get("stop"))
    def _memory_blocked(): return bool(_C.get("mem_blocked"))
    def _usage_exhausted(): return bool(_C.get("usage_out"))
    def dispatch_running(): return _C.get("running", {})
    def dispatch_review_wait(): return set(_C.get("review_wait", []))
    def _auto_read(sid): return {"held": _C.get("held", {})}
    def _held_now(seen, view=True): return dict(seen.get("held") or {})
    def _candidate_open(st, cid): return True
    def _claimed_by_other(st, cid, sid): return cid in _C.get("claimed", [])
    def candidate_kind(st, cid): return _C.get("kinds", {}).get(cid, "")
    def review_wait_keys(rid): return set(_C.get("judge_keys", []))
    if "recent_blocked" in _C:
        def dispatch_recent_blocked(): return set(_C["recent_blocked"])
''')

DRIVER = textwrap.dedent('''
    import importlib.util, sys
    td_path, root, hooks = sys.argv[1], sys.argv[2], sys.argv[3]
    sys.path[:0] = [hooks, hooks + "/tool", hooks + "/prompt"]   # 역검증 사본(HEAD 판)이 다른 폴더에 있어도 kit 공용 모듈 사용
    sp = importlib.util.spec_from_file_location("td_under_test", td_path)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    m.ROOT = root
    m.STOP_SYNC = [("stop-request-ledger-gate", "python", ".claude/hooks/fake_gate.py", (), 20, None)]
    m.STOP_ASYNC = []
    m._stop_detach_async = lambda *a, **k: None
    sys.exit(m._stop_main("stop"))
''')


def _row(**kw):
    return json.dumps(kw, ensure_ascii=False) + "\n"


def _cron(ts, uuid):
    return _row(type="user", isMeta=True, wakeupSource="schedule_wakeup", promptSource="system", uuid=uuid, timestamp=ts,
                message={"role": "user", "content": "[10분 주기 R375 협업 점검] 새 내용 없으면 짧게 1줄만 남기고 하던 작업 계속"})


def _human(ts, uuid, text):
    return _row(type="user", uuid=uuid, timestamp=ts, message={"role": "user", "content": text})


def _hook_fb(ts):
    return _row(type="user", isMeta=True, rowSource="hook", hookText=True, timestamp=ts,
                message={"role": "user", "content": "Stop hook feedback:\n[병렬 진행] 다음 작업 R375@aaaa1111 지금 시작"})


def _tool(ts, name, inp):
    return _row(type="assistant", timestamp=ts, message={"role": "assistant", "content": [
        {"type": "tool_use", "id": "t" + ts[-6:], "name": name, "input": inp}]})


def _text(ts, s):
    return _row(type="assistant", timestamp=ts, message={"role": "assistant", "content": [{"type": "text", "text": s}]})


def _notify(ts):
    return _row(type="queue-operation", operation="enqueue", timestamp=ts,
                content="<task-notification>\n<task-id>bx1</task-id>\n<status>completed</status>\n</task-notification>")


HOLD = "python -X utf8 .claude/scripts/request-ledger.py hold-next R375@{k} --blocked --reason \"{r}\""


def _setup(tmp: Path, rows: list, cfg: dict) -> dict:
    (tmp / ".claude" / "scripts").mkdir(parents=True)
    (tmp / ".claude" / "state").mkdir(parents=True)
    (tmp / ".claude" / "hooks").mkdir(parents=True)
    (tmp / ".claude" / "logs").mkdir(parents=True)
    (tmp / ".ai-collab").mkdir()
    (tmp / ".claude" / "scripts" / "request-ledger.py").write_text(FAKE_LEDGER, encoding="utf-8")
    (tmp / ".claude" / "hooks" / "fake_gate.py").write_text("import sys; sys.stdin.read(); sys.exit(0)\n", encoding="utf-8")
    (tmp / ".claude" / "state" / "fake-ledger.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    runnable = cfg.get("runnable", ["R375@aaaa1111", "R375@bbbb2222", "R375@cccc3333"])
    (tmp / ".ai-collab" / "state.json").write_text(json.dumps({"runnable": [{"id": c} for c in runnable]}), encoding="utf-8")
    tp = tmp / "transcript.jsonl"
    tp.write_text("".join(rows), encoding="utf-8")
    (tmp / "driver.py").write_text(DRIVER, encoding="utf-8")
    return {"session_id": SID, "transcript_path": str(tp), "hook_event_name": "Stop", "stop_hook_active": False}


def _stop(tmp: Path, payload: dict, env_extra: dict | None = None):
    env = {k: v for k, v in os.environ.items() if k != "ORCH_STOP_NO_DEV_TURN"}
    env.update({"CLAUDE_PROJECT_DIR": str(tmp), **(env_extra or {})})
    p = subprocess.run([sys.executable, "-X", "utf8", str(tmp / "driver.py"), str(TD), str(tmp), str(HOOKS)],
                       input=json.dumps(payload).encode("utf-8"), capture_output=True, timeout=120, env=env)
    return p.returncode, p.stderr.decode("utf-8", "replace")


# 실측 B (19:13 예약 → 보류만 반복) — 사유 글자 «pytest.ini»·«dispatch-start --help» 조회는 개발 아님 (15310·15533 오인 반례)
def _rows_hold_only():
    return [_text("2026-12-22T10:00:00.000Z", "이전 턴 개발"), _tool("2026-12-22T10:00:01.000Z", "Edit", {"file_path": "x.py"}),
            _cron("2026-12-22T10:13:09.102Z", "u-cron-b"),
            _tool("2026-12-22T10:13:40.000Z", "Bash", {"command": "python -X utf8 .claude/scripts/request-ledger.py dispatch-start --help"}),
            _tool("2026-12-22T10:13:50.000Z", "Bash", {"command": HOLD.format(k="aaaa1111", r="자원(CPU): 부하 78%")}),
            _hook_fb("2026-12-22T10:14:07.000Z"),
            _tool("2026-12-22T10:16:29.000Z", "Bash", {"command": HOLD.format(k="bbbb2222", r="파일 충돌: tests/conftest.py·pytest.ini")}),
            _hook_fb("2026-12-22T10:16:39.000Z"),
            _text("2026-12-22T10:16:40.000Z", "다음 후보도 90분 동안 진행 불가로 기록했습니다.")]


def test_hold_only_turn_blocked(tmp_path):
    held_at = 1797934400   # 10:13:20Z 이후 (이번 턴 보류)
    pl = _setup(tmp_path, _rows_hold_only(), {"held": {"R375@aaaa1111": {"at": held_at, "reason": "자원(CPU): 부하 78%"},
                                                       "R375@bbbb2222": {"at": held_at + 60, "reason": "파일 충돌: pytest.ini"}}})
    rc, err = _stop(tmp_path, pl)
    assert rc == 2, err
    assert "개발 없는 종료 차단" in err and "보류 2건" in err and "R375@aaaa1111" in err


# 실측 C (19:28 예약 1줄 답 · 도구 0) — 이 세션이 연 메인 개발 배정이 남아 있음
def test_cron_one_line_turn_blocked(tmp_path):
    rows = [_tool("2026-12-22T10:26:20.000Z", "Edit", {"file_path": "m.py"}),
            _cron("2026-12-22T10:28:09.000Z", "u-cron-c"),
            _text("2026-12-22T10:28:13.098Z", "원격에 새 판정이나 보완 요구는 없습니다.")]
    pl = _setup(tmp_path, rows, {"runnable": [], "running": {"R375@4b7ec129": {"sid": SID, "lane": "dev", "agent": "claude-main"}}})
    rc, err = _stop(tmp_path, pl)
    assert rc == 2, err
    assert "R375@4b7ec129" in err


# 실측 A (19:05 완료 알림 뒤 «기다리는 중» 1줄) — 알림이 턴 경계 · 앞 턴의 개발은 이번 턴 개발이 아님
def test_waiting_after_notification_blocked(tmp_path):
    rows = [_cron("2026-12-22T10:04:34.589Z", "u-cron-a"), _tool("2026-12-22T10:04:40.000Z", "Write", {"file_path": "a.py"}),
            _notify("2026-12-22T10:05:29.080Z"), _text("2026-12-22T10:05:30.000Z", "gate113 결과를 기다리는 중입니다.")]
    pl = _setup(tmp_path, rows, {})
    rc, err = _stop(tmp_path, pl)
    assert rc == 2, err


def test_control_dev_turn_passes(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u1"),
            _tool("2026-12-22T10:20:10.000Z", "Bash", {"command": HOLD.format(k="aaaa1111", r="승인: 유료 호출")}),
            _tool("2026-12-22T10:21:15.000Z", "Edit", {"file_path": "merge-to-target.py"}),
            _tool("2026-12-22T10:21:22.000Z", "Bash", {"command": "timeout 900 python -X utf8 -m pytest -q tests/t.py"})]
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, {}))
    assert rc == 0, err


def test_control_test_run_only_counts_as_dev(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u1"),
            _tool("2026-12-22T10:20:10.000Z", "Bash", {"command": "cd .claude/scripts && timeout 1800 python -X utf8 -m pytest -q tests/a.py"})]
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, {}))
    assert rc == 0, err


def test_control_user_stop_passes(tmp_path):
    rows = [_human("2026-12-22T10:20:00.000Z", "u1", "멈춰"), _text("2026-12-22T10:20:01.000Z", "멈춥니다.")]
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, {"requests": [{"id": "R1", "session_id": SID, "status": "pending", "stop": True}]}))
    assert rc == 0, err


def test_control_no_candidates_passes(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u1"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, {"runnable": []}))
    assert rc == 0, err


def test_control_all_candidates_busy_claimed_judge_or_held_before_turn(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u1"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    cfg = {"runnable": ["R375@aaaa1111", "R375@bbbb2222", "R375@cccc3333", "R375@dddd4444", "R375@eeee5555"],
           "review_wait": ["R375@aaaa1111"], "claimed": ["R375@bbbb2222"], "judge_keys": ["cccc3333"],
           "kinds": {"R375@dddd4444": "review_only"},
           "held": {"R375@eeee5555": {"at": 1000, "reason": "자원(CPU) 앞 턴 보류"}}}
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, cfg))
    assert rc == 0, err


def test_control_hard_hold_this_turn_not_counted(tmp_path):
    rows = [_cron("2026-12-22T10:13:09.102Z", "u1"),
            _tool("2026-12-22T10:16:46.000Z", "Bash", {"command": HOLD.format(k="aaaa1111", r="승인: 유료 모델 호출 비용 승인 대기")})]
    cfg = {"runnable": ["R375@aaaa1111"], "held": {"R375@aaaa1111": {"at": 1797934606, "reason": "승인: 유료 모델 호출 비용 승인 대기"}}}
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, cfg))
    assert rc == 0, err


def test_control_memory_usage_auto_off_pass(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u1"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    for cfg in ({"mem_blocked": True}, {"usage_out": True}, {"auto": False}):
        d = tmp_path / ("c" + str(len(list(tmp_path.iterdir()))))
        d.mkdir()
        rc, err = _stop(d, _setup(d, rows, cfg))
        assert rc == 0, (cfg, err)


def test_kill_switch_passes(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u1"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, {}), {"ORCH_STOP_NO_DEV_TURN": "0"})
    assert rc == 0, err


def test_loop_cap_then_pass_with_log(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u-loop"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    pl = _setup(tmp_path, rows, {})
    rcs = []
    for i in range(3):
        rcs.append(_stop(tmp_path, {**pl, "stop_hook_active": i > 0})[0])
    assert rcs == [2, 2, 0], rcs
    log = (tmp_path / ".claude" / "logs" / "stop-gate-loop.log").read_text(encoding="utf-8")
    assert "미착수 종료" in log and SID in log
    # 새 지시가 오면 다시 센다
    with open(pl["transcript_path"], "a", encoding="utf-8") as f:
        f.write(_cron("2026-12-22T10:30:00.000Z", "u-loop-2"))
    assert _stop(tmp_path, pl)[0] == 2


# ── 리뷰 615431f6 «기존 자동 재개 계약» 완료 기준 시나리오 (정상·역검증) ──────────────────────────────
# 회귀 중: 게이트가 백그라운드로 도는 중이어도 독립 후보가 있으면 «기다리는 중» 답으로 끝내지 않는다 (execution-contract § 2)
def test_regression_running_still_blocked(tmp_path):
    rows = [_cron("2026-12-22T10:04:34.589Z", "u-r"), _text("2026-12-22T10:04:59.000Z", "gate113 결과를 기다리는 중입니다(b00bx1lbz).")]
    pl = _setup(tmp_path, rows, {})
    pl["background_tasks"] = [{"id": "b00bx1lbz", "type": "shell", "status": "running",
                               "command": "python -X utf8 .claude/scripts/gate-isolated.py > gate.log"}]
    rc, err = _stop(tmp_path, pl)
    assert rc == 2, err


# 첫 후보 차단(승인 사유) → 다른 적격 후보가 남으면 그 후보를 안내 (첫 후보에서 멈추지 않음)
def test_first_candidate_hard_blocked_next_named(tmp_path):
    rows = [_cron("2026-12-22T10:13:09.102Z", "u-f"),
            _tool("2026-12-22T10:16:46.000Z", "Bash", {"command": HOLD.format(k="aaaa1111", r="승인: 유료 호출 비용 승인 대기")})]
    cfg = {"held": {"R375@aaaa1111": {"at": 1797934606, "reason": "승인: 유료 호출 비용 승인 대기"}}}
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, cfg))
    assert rc == 2, err
    assert "R375@bbbb2222" in err and "R375@aaaa1111" not in err.split("남음:")[1].splitlines()[0]


# 세션 재시작·압축 재개: 이어받은 요약 지시도 턴 경계 → 요약 전 개발은 이번 턴 개발이 아님 · 재개 뒤 무진척이면 막음
def test_resume_summary_is_boundary(tmp_path):
    rows = [_tool("2026-12-22T10:09:00.000Z", "Edit", {"file_path": "x.py"}),
            _human("2026-12-22T10:10:43.315Z", "u-resume", "This session is being continued from a previous conversation ..."),
            _text("2026-12-22T10:10:50.000Z", "이어서 기다립니다.")]
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, {}))
    assert rc == 2, err


# 이벤트 중복: 같은 Stop·같은 완료 알림이 거듭 와도 같은 턴 상한(NO_DEV_TURN_MAX) 뒤엔 통과 — 무한 모델 호출 없음
#   (공식 문서: Stop 차단 연속 상한 8 · CLAUDE_CODE_STOP_HOOK_BLOCK_CAP — 원장 3 + 이 검사 2 = 5 로 그 안)
def test_duplicate_events_bounded(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u-d"), _notify("2026-12-22T10:21:00.000Z"),
            _row(type="queue-operation", operation="enqueue", timestamp="2026-12-22T10:21:00.000Z",
                 content="<task-notification>\n<task-id>bx1</task-id>\n<status>completed</status>\n</task-notification>"),
            _text("2026-12-22T10:21:01.000Z", "대기")]
    pl = _setup(tmp_path, rows, {})
    rcs = [_stop(tmp_path, {**pl, "stop_hook_active": True})[0] for _ in range(4)]
    assert rcs == [2, 2, 0, 0], rcs


# 종료된(다른) 소유자: 다른 세션이 연 배정은 이 세션 후보가 아님 · 남은 후보 0 이면 통과
def test_other_session_dispatch_not_counted(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u-o"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    cfg = {"runnable": [], "running": {"R375@4b7ec129": {"sid": "other-session", "lane": "dev", "agent": "claude-main"},
                                       "R375@5555aaaa": {"sid": SID, "lane": "dev", "agent": "subagent:x"}}}
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, cfg))
    assert rc == 0, err


# 회귀 반례 (test_update_notice end_to_end 실측): 상태는 CLAUDE_PROJECT_DIR 기준 — kit ROOT 의 후보로 다른 프로젝트 Stop 을 막지 않음
def test_uses_project_dir_not_kit_root(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u-p"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    kit_like = tmp_path / "kit"
    kit_like.mkdir()
    pl = _setup(kit_like, rows, {})                 # 후보가 있는 쪽 = 디스패처 ROOT
    proj = tmp_path / "proj"
    (proj / ".claude").mkdir(parents=True)          # 원장·state.json 없는 격리 프로젝트
    env = {k: v for k, v in os.environ.items() if k != "ORCH_STOP_NO_DEV_TURN"}
    env["CLAUDE_PROJECT_DIR"] = str(proj)
    p = subprocess.run([sys.executable, "-X", "utf8", str(kit_like / "driver.py"), str(TD), str(kit_like), str(HOOKS)],
                       input=json.dumps(pl).encode("utf-8"), capture_output=True, timeout=120, env=env)
    assert p.returncode == 0, p.stderr.decode("utf-8", "replace")
    assert not list((kit_like / ".claude" / "state").glob("no-dev-turn-*.json"))   # 다른 프로젝트 상태에 쓰지 않음


# 12-22 22:30 실측 반례: 이 세션이 Opus 하위 에이전트에 맡긴 배정(agent="opus-gate-rechunk")을 «메인 개발 배정» 으로 세어
#   «개발 없는 종료 차단» 후보 첫 줄에 계속 올림 — 위임 판정이 실행자 앞머리(subagent|agent|...)만 보고 모델명·원시 agent id 를 놓침
import pytest  # noqa: E402


@pytest.mark.parametrize("agent", ["opus-gate-rechunk", "sonnet-impl", "fable-04046372", "a8d4a4152221d2a6e"])
def test_delegated_model_agent_dispatch_not_counted(tmp_path, agent):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u-m"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    cfg = {"runnable": [], "running": {"R375@c5b529f1": {"sid": SID, "lane": "dev", "agent": agent}}}
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, cfg))
    assert rc == 0, err


@pytest.mark.parametrize("agent", ["main", "claude", "opusx"])
def test_main_owned_dispatch_still_counted(tmp_path, agent):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u-n"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    cfg = {"runnable": [], "running": {"R375@c5b529f1": {"sid": SID, "lane": "dev", "agent": agent}}}
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, cfg))
    assert rc != 0 and "R375@c5b529f1" in err, (rc, err)


# 12-22 22:55 실측 반례: 메인이 맡은 배정을 자기 백그라운드 측정 결과 대기(dispatch-beat --result waiting)로 표시했는데
#   «개발 없는 종료 차단» 이 그 배정을 후보 첫 줄로 계속 올림 — 원장 independent_next 의 own_open 은
#   «waiting + 실행 중 백그라운드» 를 빼는데 이 차단은 그 조건을 보지 않았다 (같은 기준 불일치)
def test_waiting_main_dispatch_with_running_bg_not_counted(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u-w"), _text("2026-12-22T10:20:01.000Z", "측정 결과 대기")]
    cfg = {"runnable": [], "running": {"R375@5b3bc151": {"sid": SID, "lane": "dev", "agent": "main", "waiting": True}}}
    pl = _setup(tmp_path, rows, cfg)
    pl["background_tasks"] = [{"status": "running", "type": "bash", "command": "python measure.py"}]
    rc, err = _stop(tmp_path, pl)
    assert rc == 0, err


def test_waiting_main_dispatch_without_bg_still_counted(tmp_path):
    """대조군: 대기 표시만 있고 실제 백그라운드 작업이 없으면 기다릴 것이 없다 → 계속 후보."""
    rows = [_cron("2026-12-22T10:20:00.000Z", "u-x"), _text("2026-12-22T10:20:01.000Z", "측정 결과 대기")]
    cfg = {"runnable": [], "running": {"R375@5b3bc151": {"sid": SID, "lane": "dev", "agent": "main", "waiting": True}}}
    pl = _setup(tmp_path, rows, cfg)
    pl["background_tasks"] = [{"status": "running", "type": "monitor", "command": "tail -f x"}]
    rc, err = _stop(tmp_path, pl)
    assert rc != 0 and "R375@5b3bc151" in err, (rc, err)


# 12-25 실측: dispatch-end cancelled «BLOCKED: 외부/사용자 결정» 으로 기록한 R375@3eb9e34e·23538762·R344#1 을
# 원장 independent_next 는 빼는데 Stop 훅 _runnable_left 는 다시 «실행 가능한 후보» 로 셈 → 같은 기준으로 맞춤
def test_recent_blocked_cancel_not_counted(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u1"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    cfg = {"runnable": ["R375@aaaa1111", "R375@bbbb2222"], "recent_blocked": ["R375@aaaa1111", "R375@bbbb2222"]}
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, cfg))
    assert rc == 0, err


def test_recent_blocked_only_some_rest_still_blocked(tmp_path):
    rows = [_cron("2026-12-22T10:20:00.000Z", "u1"), _text("2026-12-22T10:20:01.000Z", "새 내용 없음")]
    cfg = {"runnable": ["R375@aaaa1111", "R375@bbbb2222"], "recent_blocked": ["R375@aaaa1111"]}
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, cfg))
    assert rc == 2, err
    assert "R375@bbbb2222" in err and "R375@aaaa1111" not in err


# 01-01 실측(세션 7885c357 43944~43976): 하위 에이전트 보고를 받아 고치는 도중에 같은 완료 알림이 처리(remove)로 한 번 더 적혀
#   «개발 0건 · 도구 0회» 로 막음 → 처리 기록과 작업 도중의 알림은 턴 경계가 아니다
@pytest.mark.parametrize("op,mid,rc_want", [("remove", True, 0), ("enqueue", True, 0), ("enqueue", False, 2), ("remove", False, 0)])
def test_notice_during_the_work_does_not_reset_the_turn(tmp_path, op, mid, rc_want):
    edit = json.loads(_tool("2026-12-22T10:20:01.000Z", "Edit", {"file_path": "x.py"}))
    edit["message"]["stop_reason"] = "tool_use"
    done = json.loads(_text("2026-12-22T10:20:02.000Z", "고쳤습니다"))
    done["message"]["stop_reason"] = "end_turn"
    notice = {**json.loads(_notify("2026-12-22T10:20:03.000Z")), "operation": op}
    rows = [_cron("2026-12-22T10:20:00.000Z", "u-w"), *(_row(**r) for r in ([edit, notice, done] if mid else [edit, done, notice]))]
    rc, err = _stop(tmp_path, _setup(tmp_path, rows, {}))
    assert rc == rc_want, err
