"""12-25 실측(세션 116ad088): 리뷰가 선행 의존(유료 승인·앞 Q)으로 외부 차단을 인정한 협업 항목(R798~R801·R803)이
리뷰 뒤 응답이 문서뿐이라 응답 계약상 계속 pending 으로 남고, Stop [병렬 진행] 이 매 턴 «미처리 → 읽고 실행» 으로 재안내했다.
보완: 후보와 같은 BLOCKED 취소 규칙으로 «R<n>#collab» 를 기록하면 그 요청 번호 줄만 안내에서 뺀다 (_collab_unblocked).
운영 원장은 건드리지 않는다 (경로 전부 tmp). 각 단언의 기대값은 하나."""
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"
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
