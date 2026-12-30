"""12-26 결함 점검 N4: hold-next 의 모든 거부 분기가 dispatch-log 에 hold_rejected 를 남긴다 (stderr 만이던 3분기).
사유 원문은 12-26 10:12·10:14 실제 거부 기록 (bash_commands.log) 그대로."""
import importlib.util
import os
from pathlib import Path

import pytest

SCRIPT = Path(os.environ.get("HOLD_AUDIT_LEDGER") or Path(__file__).resolve().parents[1] / "request-ledger.py")


@pytest.fixture()
def rl(monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_hold_logged", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    seen = []
    monkeypatch.setattr(m, "_dispatch_append", lambda row: seen.append(row))
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-hold-logged")
    return m, seen


@pytest.mark.parametrize("reason", [
    "5종 전파 시험·게이트 뒤 착수",                                    # 검증 대기만
    "회귀 게이트 도는 중 같은 파일 수정 · 게이트 뒤 커밋",              # 게이트 파일 충돌만
    "지금은 다른 걸 먼저 하고 싶어서 잠시 미룸",                       # 제약 없음
])
def test_every_reject_branch_is_logged(rl, reason):
    m, seen = rl
    rc = m.cmd_hold_next("R375@8df4da0f136b7be5", reason)
    assert rc == 4
    assert [r["event"] for r in seen] == ["hold_rejected"]
    assert seen[0]["cid"] == "R375@8df4da0f136b7be5"


@pytest.mark.parametrize("cid", ["R1166", "R375@8df4da0f136b7be5", "R375#5"])
def test_every_offered_id_form_is_accepted(rl, monkeypatch, cid):
    """12-30: Stop 안내가 내는 후보 ID 는 보류·착수 명령이 그대로 받아야 한다 (번호만 있는 사용자 요청 포함)."""
    m, seen = rl
    assert m.cmd_hold_next(cid, "지금은 다른 걸 먼저 하고 싶어서 잠시 미룸") == 4        # 형식(2)이 아니라 사유 판정까지 감
    monkeypatch.setattr(m, "_dispatch_events", lambda with_bad=False: ([], 1))       # 기록 손상 = 형식 검사 바로 다음 판정(4)
    assert m._cmd_dispatch_locked("start", cid, "claude", "", "", "", "") == 4
    assert [r["cid"] for r in seen] == [cid]


@pytest.mark.parametrize("cid", ["", "1166", "R", "R1166@", "R1166 x", "R1166@a-b"])
def test_broken_id_is_still_rejected(rl, cid):
    m, seen = rl
    assert m.cmd_hold_next(cid, "외부 결정 대기라서 지금 못 함") == 2 and seen == []
