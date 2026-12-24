"""12-24 임시 검토자 «설계 100개 점검» 2번: 보류 사유 감사(_hold_reason_audit)가 글자만 보고 받아들이던 핑계 3종.
  ① 없는 승인 번호(appr-…)를 적어도 «승인 대기» 로 통과  ② «앞 작업 결과 필요» 만 적어도 «선행 의존» 으로 통과
  ③ «다른 세션» 만 적어도 «파일 충돌» 로 통과
→ 실제 기록(승인 대기 목록 · 원장 요청 상태 · 다른 세션의 진행 중 배정)과 대조. 판정 결과는 사례마다 하나.
측정은 주입 함수로 바꿔 넣는다 (운영 원장·승인 DB 무수정)."""
import importlib.util
import os
from pathlib import Path

import pytest

SCRIPT = Path(os.environ.get("HOLD_AUDIT_LEDGER") or Path(__file__).resolve().parents[1] / "request-ledger.py")
SID = "sess-hold-evidence"
LOW = {"disk": {"state": "low", "text": "디스크 여유 충분"}, "approvals": {"state": "low", "text": "대기 중 승인 요청 0건"},
       "usage": {"state": "low", "text": "사용량 13%"}, "memory": {"state": "low", "text": "RAM 61%"},
       "cpu": {"state": "low", "text": "CPU 0%"}}


@pytest.fixture()
def rl(monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_hold_evidence", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    for k, v in LOW.items():
        monkeypatch.setattr(m, f"_hold_measure_{k}", (lambda v=v: v), raising=False)
    monkeypatch.setattr(m, "_hold_waiting_approval_ids", lambda: set(), raising=False)
    monkeypatch.setattr(m, "_hold_open_refs", lambda refs: set(), raising=False)
    monkeypatch.setattr(m, "_hold_other_session_dispatches", lambda: [], raising=False)
    return m


def _cats(m, reason):
    a = m._hold_reason_audit(reason, blocked=True, facts={})
    return set(a["valid"]), [i["cat"] for i in a["invalid"]]


def test_unknown_approval_id_rejected(rl):
    valid, invalid = _cats(rl, "승인 대기: appr-deadbeef0000 사용자 승인 전 실행 불가")
    assert "승인" not in valid and "승인" in invalid


def test_waiting_approval_id_accepted(rl, monkeypatch):
    monkeypatch.setattr(rl, "_hold_waiting_approval_ids", lambda: {"appr-deadbeef0000"})
    valid, _ = _cats(rl, "승인 대기: appr-deadbeef0000 사용자 승인 전 실행 불가")
    assert "승인" in valid


def test_prior_work_without_reference_rejected(rl):
    valid, invalid = _cats(rl, "선행 의존: 앞 작업 결과 필요")
    assert "파일 충돌·선행 의존" not in valid and "파일 충돌·선행 의존" in invalid


def test_prior_work_with_open_request_accepted(rl, monkeypatch):
    monkeypatch.setattr(rl, "_hold_open_refs", lambda refs: set(refs))
    valid, _ = _cats(rl, "선행 의존: R1128 결과 필요 (bat 묶음 산출 파일)")
    assert "파일 충돌·선행 의존" in valid


def test_prior_work_with_finished_request_rejected(rl):
    valid, invalid = _cats(rl, "선행 의존: R1128 결과 필요 (bat 묶음 산출 파일)")   # _hold_open_refs = 빈 집합 = 이미 끝남
    assert "파일 충돌·선행 의존" not in valid and "파일 충돌·선행 의존" in invalid


def test_other_session_conflict_without_live_dispatch_rejected(rl):
    valid, invalid = _cats(rl, "파일 충돌: 다른 세션이 request-ledger.py 수정 중")
    assert "파일 충돌·선행 의존" not in valid and "파일 충돌·선행 의존" in invalid


def test_other_session_conflict_with_live_dispatch_accepted(rl, monkeypatch):
    monkeypatch.setattr(rl, "_hold_other_session_dispatches",
                        lambda: [{"sid": "other-sess", "cid": "R375@aaaa", "files": [".claude/scripts/request-ledger.py"]}])
    valid, _ = _cats(rl, "파일 충돌: 다른 세션이 request-ledger.py 수정 중")
    assert "파일 충돌·선행 의존" in valid


def test_other_session_conflict_on_different_file_rejected(rl, monkeypatch):
    monkeypatch.setattr(rl, "_hold_other_session_dispatches",
                        lambda: [{"sid": "other-sess", "cid": "R375@aaaa", "files": [".claude/scripts/lib/paths.py"]}])
    valid, invalid = _cats(rl, "파일 충돌: 다른 세션이 request-ledger.py 수정 중")
    assert "파일 충돌·선행 의존" not in valid and "파일 충돌·선행 의존" in invalid


def test_lookup_failure_is_not_acceptance(rl, monkeypatch):
    """조회 실패(None) = 근거 없음 (실패 경로 표 «예외 = 막는 쪽»)."""
    monkeypatch.setattr(rl, "_hold_waiting_approval_ids", lambda: None)
    valid, _ = _cats(rl, "승인 대기: appr-deadbeef0000 사용자 승인 전 실행 불가")
    assert "승인" not in valid
