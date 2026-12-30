"""R375 USER-URGENT-20261222-FALSE-COMPLETION-REPORT (리뷰 0759f091): Stop 허용(rc 0)과 개발 완료는 다른 상태.
마지막 응답이 «전체 완료» 를 주장하는데 이 세션 원장에 남은 일이 있고 남은 것을 밝히지 않았으면 같은 상태에서 1회 막고 정정 안내.
운영 원장·state 는 건드리지 않는다 (경로 전부 tmp 로 주입) · 합성 fixture (실제 하네스 E2E 아님)."""
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"
SID = "sess-false-done"
DONE_KO = "모든 개발이 완료되었습니다."
LEFT_KO = "아직 개발할 일이 남았습니다."
BG = [{"id": "bg1", "type": "shell", "status": "running", "command": "python -m pytest x"}]


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_false_done", SCRIPT)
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
    monkeypatch.setattr(m, "independent_next", lambda payload, data: "")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.delenv("ORCH_AUTO_CONTINUE", raising=False)
    return m


def _gate(rl, reqs, msg, bg=None, sid=SID):
    rl.LEDGER.write_text(json.dumps({"session_id": SID, "requests": reqs}, ensure_ascii=False), encoding="utf-8")
    rl._STOP_PAYLOAD = {"session_id": sid, "last_assistant_message": msg, "background_tasks": bg or []}
    return rl.cmd_gate()


def _r(i, status, ver=None, sid=SID, ev="근거"):
    d = {"id": i, "status": status, "session_id": sid, "desc": f"요청 {i}"}
    if ver:
        d.update(verification=ver, evidence=ev)
    return d


@pytest.mark.parametrize("msg", [DONE_KO, "개발 다 끝났습니다", "전부 완료했습니다.", "100% 완료", "All done.",
                                 "Everything is complete.", "작업이 모두 완료됐습니다"])
def test_claim_detected(rl, msg):
    assert rl._completion_claim(msg)["claim"] is True


@pytest.mark.parametrize("msg", [LEFT_KO, "모든 개발이 완료됐나요?", "다 끝나면 보고하겠습니다.", "R1 은 완료, 3/5 완료",
                                 "일부 개발은 완료했습니다", "사용자가 \"모든 개발이 완료되었습니다\" 라고 쓴 예시", "not all done yet",
                                 "```\n모든 개발이 완료되었습니다.\n```", "개발이 아직 완료되지 않았습니다"])
def test_non_claim(rl, msg):
    assert rl._completion_claim(msg)["claim"] is False


def test_disclosure_in_other_sentence(rl):
    c = rl._completion_claim("모든 개발이 완료되었습니다. 다만 gate107 결과는 대기 중입니다.")
    assert c["claim"] and c["discloses"]


# 리뷰 격리 반례 4종 — 수정 전: 완료 문장·잔여 문장 둘 다 rc 0 · 수정 후: 완료 문장만 1회 rc 2
def test_pending_with_background_blocks_false_claim(rl):
    reqs = [_r("R1", "pending")]
    assert _gate(rl, reqs, LEFT_KO, BG) == 0
    assert _gate(rl, reqs, DONE_KO, BG) == 2


def test_partial_blocks_false_claim(rl):
    reqs = [_r("R1", "verified", "PARTIAL")]
    assert _gate(rl, reqs, LEFT_KO) == 0
    assert _gate(rl, reqs, DONE_KO) == 2


def test_deferred_blocks_false_claim(rl):
    reqs = [_r("R1", "completed"), _r("R2", "deferred")]
    assert _gate(rl, reqs, DONE_KO) == 2


def test_loop_release_pending_blocks_false_claim(rl, monkeypatch):
    monkeypatch.setattr(rl, "_gate_loop_exceeded", lambda blocking: True)
    assert _gate(rl, [_r("R1", "pending")], DONE_KO) == 2


def test_same_state_corrected_once(rl):
    reqs = [_r("R1", "verified", "PARTIAL")]
    assert _gate(rl, reqs, DONE_KO) == 2
    assert _gate(rl, reqs, DONE_KO) == 0          # 같은 상태 반복 = 1회만 (무한 차단 X)


def test_genuine_completion_passes(rl):
    assert _gate(rl, [_r("R1", "completed"), _r("R2", "completed")], DONE_KO) == 0


def test_other_session_open_not_counted(rl):
    assert _gate(rl, [_r("R1", "completed"), _r("R9", "pending", sid="other")], DONE_KO) == 0


def test_no_message_keeps_previous_behavior(rl):
    assert _gate(rl, [_r("R1", "verified", "PARTIAL")], "") == 0


# f632f79c: 정기 점검 대기로 개발 중단 — 실제 결과 대기 백그라운드가 없으면 마지막 열린 요청도 다음 작업 후보
@pytest.fixture()
def rl_real(rl, monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("rl_false_done_real", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for k in ("ROOT", "LEDGER", "DISPATCH_LOG", "_auto_file", "_gate_loop_file", "_memory_state", "_usage_state",
              "_memory_blocked", "_usage_exhausted"):
        monkeypatch.setattr(m, k, getattr(rl, k))
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps({"runnable": []}), encoding="utf-8")
    return m


SINGLE = [_r("R1", "pending")]
WAIT = [{"id": "w1", "type": "shell", "status": "running", "command": "python -X utf8 .claude/scripts/ai-collab-report.py wait --interval 300"},
        {"id": "m1", "type": "monitor", "status": "running", "command": "tail -f x"}]


def test_single_open_request_without_real_background_continues(rl_real):
    """단일 열린 요청 · 백그라운드 없음 (cron 만 있음) → 수정 전 "" (멈춤) · 수정 후 R1 착수 안내."""
    out = rl_real.independent_next({"session_id": SID, "background_tasks": [], "session_crons": [{"id": "c1"}]}, {"requests": SINGLE})
    assert "R1" in out


def test_watch_loop_and_monitor_are_not_result_wait(rl_real):
    out = rl_real.independent_next({"session_id": SID, "background_tasks": WAIT}, {"requests": SINGLE})
    assert "R1" in out


def test_real_background_keeps_r338_wait(rl_real):
    """실제 결과 대기(시험 실행) 중 단일 요청 = 그 작업 결과 대기 (r338 계약 유지)."""
    out = rl_real.independent_next({"session_id": SID, "background_tasks": BG}, {"requests": SINGLE})
    assert "R1" not in out


def test_user_stop_still_respected(rl_real):
    reqs = [dict(_r("R1", "pending"), report_mode="stop")]
    assert rl_real.independent_next({"session_id": SID, "background_tasks": []}, {"requests": reqs}) == ""


# 12-22 사용자 «개발을 왜 멈춰»: 판정 대기 key 만 첫 후보로 나와 손 보류 없으면 3회 반복 상한 → 멈춤 → 선택기가 동적으로 건너뜀
def test_judge_waiting_review_key_skipped_for_real_dev_item(rl_real, tmp_path):
    k = "f" * 16
    (tmp_path / ".ai-collab" / "reviews").mkdir(exist_ok=True)
    (tmp_path / ".ai-collab" / "reports").mkdir(exist_ok=True)
    (tmp_path / ".ai-collab" / "reviews" / "R375.md").write_text(f"#### 2026-12-20 10:00 판정\n- {k}: 연결 증거 제출 필요.\n", encoding="utf-8")
    (tmp_path / ".ai-collab" / "reports" / "R375.md").write_text(f"## 2026-12-22 13:00 보고\n| {k[:8]} | 증거 | 종결해 주세요 |\n", encoding="utf-8")
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps({"runnable": [
        {"id": f"R375@{k}", "text": "판정 대기 key"}, {"id": "R375#6", "text": "Linux 실패 분류"}]}), encoding="utf-8")
    data = {"session_id": SID, "requests": [{"id": "R1", "status": "pending", "session_id": SID, "desc": "R375 이어서"}]}
    out = rl_real.independent_next({"session_id": SID, "background_tasks": []}, data)
    assert "Linux 실패 분류" in out and "판정 대기 key" not in out    # 안내는 후보 설명(text)으로 나옴


def test_a3_7_loop_state_guard_error_not_swallowed(tmp_path, monkeypatch):
    """12-27 결함 점검 영역3 #7: 반복 차단 상태 파일 쓰기의 보호 장치(_guard_operational → LedgerError)를
    except Exception 이 삼켜 시험이 운영 상태 폴더에 쓰려 해도 드러나지 않았다 → OSError 만 무시."""
    import os as _os
    src = _os.environ.get("RL_SRC") or str(SCRIPT)
    spec = importlib.util.spec_from_file_location("rl_a3_7", src)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    op = SCRIPT.parents[1] / "state" / "zz-a3-7-never-written.json"   # 운영 상태 폴더(TEMP 밖) — 보호 장치가 막아야 함
    monkeypatch.setattr(m, "_gate_loop_file", lambda sid: op)
    monkeypatch.setattr(m, "_stop_hook_payload", lambda: {"session_id": "s-a3-7"})
    monkeypatch.delenv("LEDGER_ALLOW_OPERATIONAL_WRITE", raising=False)
    with pytest.raises(m.LedgerError):
        m._gate_loop_exceeded([{"id": "R1", "status": "pending"}])
    assert not op.exists()


@pytest.mark.parametrize("broken,name", [("_completion_claim", "완료 주장"), ("_stop_reentry_file", "원인 미증명"), ("_false_completion_block", "마지막 응답")])
def test_check_that_cannot_run_passes_but_leaves_a_trace(rl, tmp_path, monkeypatch, capsys, broken, name):
    """검사가 오류로 돌지 못하면 흔적 없이 통과해 계속 꺼져 있어도 몰랐다 — 막지는 않는다."""
    def boom(*a):
        raise RuntimeError("시험 오류 \udcff")
    monkeypatch.setattr(rl, broken, boom)
    msg = "시험 1건이 실패했습니다. 원인은 미확인이며 일시적인 문제로 추정합니다." if broken == "_stop_reentry_file" else LEFT_KO
    assert _gate(rl, [], msg) == 0
    err, log = capsys.readouterr().err, tmp_path / ".claude/logs/stop-gate-loop.log"
    assert f"{name} 검사를 돌리지 못함" in err and f"{name} 검사를 돌리지 못함" in log.read_text(encoding="utf-8")
