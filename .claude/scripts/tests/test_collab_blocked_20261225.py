"""12-25 실측(세션 116ad088): 리뷰가 선행 의존(유료 승인·앞 Q)으로 외부 차단을 인정한 협업 항목(R798~R801·R803)이
리뷰 뒤 응답이 문서뿐이라 응답 계약상 계속 pending 으로 남고, Stop [병렬 진행] 이 매 턴 «미처리 → 읽고 실행» 으로 재안내했다.
보완: 후보와 같은 BLOCKED 취소 규칙으로 «R<n>#collab» 를 기록하면 그 요청 번호 줄만 안내에서 뺀다 (_collab_unblocked).
운영 원장은 건드리지 않는다 (경로 전부 tmp). 각 단언의 기대값은 하나."""
import importlib.util
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPT = Path(os.environ.get("RL_SRC") or Path(__file__).resolve().parents[1] / "request-ledger.py")      # RL_SRC = 이전 판 역검증
LINES = ["지시 R798: 미처리 → 읽고 실행 (`.ai-collab/requests/R798.md`)",
         "리뷰 R798: 판정 changes_requested → 지적 사항 수정·시험·push·보고",
         "지시 R7981: 미처리 → 읽고 실행 (`.ai-collab/requests/R7981.md`)",
         "리뷰 R375: 판정 changes_requested → 지적 사항 수정·시험·push·보고"]
HARD = "BLOCKED: 외부/사용자 결정: 리뷰가 Q07 유료 승인 전 구현 금지를 명시 · 재평가 조건 = 사용자 승인"


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_cb25", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    for k in ("usage", "memory", "cpu"):
        monkeypatch.setattr(m, f"_hold_measure_{k}", lambda k=k: {"state": "low", "text": f"{k} low (주입)"})
    return m


def _end(m, cid, ev, mins_ago=1):
    at = (datetime.now(timezone.utc) - timedelta(minutes=mins_ago)).isoformat()
    row = {"at": at, "event": "end", "cid": cid, "result": "cancelled", "evidence": ev,
           "hard": sorted(m._HARD_HOLD_CATS & set(m._hold_reason_audit(ev, True).get("valid") or ()))}
    with open(m.DISPATCH_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def test_blocked_collab_rid_removed(rl):
    _end(rl, "R798#collab", HARD)
    assert rl._collab_unblocked(LINES) == [LINES[2], LINES[3]]


def test_no_record_keeps_all(rl):
    assert rl._collab_unblocked(LINES) == LINES


def test_soft_reason_keeps_all(rl):
    _end(rl, "R798#collab", "BLOCKED: 나중에")
    assert rl._collab_unblocked(LINES) == LINES


def test_expired_record_keeps_all(rl, monkeypatch):
    monkeypatch.setenv("ORCH_BLOCKED_CANCEL_TTL_MIN", "5")
    _end(rl, "R798#collab", HARD, mins_ago=10)
    assert rl._collab_unblocked(LINES) == LINES


def test_candidate_key_record_does_not_hide_collab(rl):
    _end(rl, "R798@aaaaaaaaaaaaaaaa", HARD)               # 후보 key 막힘 ≠ 협업 항목 막힘
    assert rl._collab_unblocked(LINES) == LINES


def test_lookup_error_keeps_all(rl, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("주입")
    monkeypatch.setattr(rl, "dispatch_recent_blocked", boom)
    assert rl._collab_unblocked(LINES) == LINES


# ── 12-28 결함 점검 D1: 협업 막힘이 90분마다 풀려 새 리뷰가 없는데도 같은 지시를 다시 안내 (stop-gate-loop.log collab-pending 37회) ──
def _doc(m, kind, rid, mins_ago):
    f = m.ROOT / ".ai-collab" / kind / f"{rid}.md"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("원문", encoding="utf-8")
    t = (datetime.now(timezone.utc) - timedelta(minutes=mins_ago)).timestamp()
    os.utime(f, (t, t))


def test_unchanged_docs_keep_block_after_ttl(rl):
    _doc(rl, "requests", "R798", 600)
    _doc(rl, "reviews", "R798", 500)
    _end(rl, "R798#collab", HARD, mins_ago=200)
    assert rl._collab_unblocked(LINES) == [LINES[2], LINES[3]]


def test_new_review_after_block_reoffers(rl):
    _doc(rl, "requests", "R798", 600)
    _doc(rl, "reviews", "R798", 100)
    _end(rl, "R798#collab", HARD, mins_ago=200)
    assert rl._collab_unblocked(LINES) == LINES


def test_new_request_after_block_reoffers(rl):
    _doc(rl, "requests", "R798", 100)
    _doc(rl, "reviews", "R798", 500)
    _end(rl, "R798#collab", HARD, mins_ago=200)
    assert rl._collab_unblocked(LINES) == LINES


def test_block_reoffered_after_one_day(rl):
    _doc(rl, "requests", "R798", 5000)
    _end(rl, "R798#collab", HARD, mins_ago=25 * 60)
    assert rl._collab_unblocked(LINES) == LINES


def test_resource_claim_not_extended(rl):
    _doc(rl, "requests", "R798", 600)
    at = (datetime.now(timezone.utc) - timedelta(minutes=200)).isoformat()
    rl.DISPATCH_LOG.write_text(json.dumps({"at": at, "event": "end", "cid": "R798#collab", "result": "cancelled",
                                           "evidence": "BLOCKED: 자원(메모리) 부족", "hard": ["자원(메모리)"]}, ensure_ascii=False) + "\n",
                               encoding="utf-8")
    assert rl._collab_unblocked(LINES) == LINES


def test_candidate_key_ttl_unchanged(rl):
    _doc(rl, "requests", "R798", 600)
    _end(rl, "R798@aaaaaaaaaaaaaaaa", HARD, mins_ago=200)     # 일반 후보는 종전 90분 그대로
    assert rl.dispatch_recent_blocked() == set()


def test_accepted_hold_is_not_offered_again(rl, tmp_path, monkeypatch):
    """01-01 실측: Stop 안내가 권한 hold-next 를 «잠시 보류» 로 접수하고도 바로 다음 Stop 이 같은 지시를 다시 «읽고 실행» 으로 내밀었다."""
    state = tmp_path / ".claude" / "state"
    state.mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    (tmp_path / ".ai-collab" / "state.json").write_text("{}", encoding="utf-8")
    (state / "ai-collab-pending.json").write_text(json.dumps({"ok": True, "at": datetime.now(timezone.utc).isoformat(), "lines": LINES}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(rl, "LEDGER", state / "request-ledger.json")
    monkeypatch.setattr(rl, "_auto_file", lambda sid: state / f"auto-{sid}.json")
    monkeypatch.setattr(rl, "_dev_backlog", lambda *a, **k: [])
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    stop = {"session_id": "s1", "hook_event_name": "Stop", "background_tasks": [{"id": "g", "type": "shell", "status": "running", "command": "python gate-isolated.py"}]}
    assert LINES[0] in rl.independent_next(stop, {"requests": []})
    assert rl.cmd_hold_next("R798#collab", "외부/사용자 결정: 남은 항목은 사용자 유료 승인이 필요함") == 0
    said = rl.independent_next(stop, {"requests": []})
    assert (LINES[0] in said, LINES[2] in said) == (False, True)


def test_stop_text_tells_how_to_record(rl):
    assert "dispatch-start R<n>#collab" in rl.COLLAB_BLOCK_HINT
