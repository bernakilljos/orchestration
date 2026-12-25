"""승인어 해시 파일(.claude/state/approval-word.sha256) 도구 쓰기 고정 차단 (12-24 위임 모드 보완 · 임시 검토자 순서 1).

이유: 승인어 단독 입력 = 세션 위임 모드 → 해시 파일을 Claude 도구가 바꾸면 스스로 승인어를 정해 위임을 켤 수 있다.
막는 것: 리다이렉트·쓰기 동작·이름 바꾸기·삭제 + user_approval.py set-word 실행 (Bash/PowerShell) · Edit/Write 도구.
통과: 존재 확인·목록(읽기) · 사용자가 `!` 로 직접 실행하는 set-word 는 훅을 거치지 않는다(시험 범위 밖).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_approval_gate_p0 import agd, tmp_root  # noqa: F401,E402 — tmp_root 는 fixture

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "hooks"))
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
import _common  # noqa: E402

H = ".claude/state/approval-word.sha256"


def _ctx(cmd, cwd, tool="Bash"):
    payload = {"tool_name": tool, "tool_input": {"command": cmd}, "cwd": cwd,
               "transcript_path": "", "session_id": "s-guard"}
    c = _common.Ctx(json.dumps(payload, ensure_ascii=False))
    c.project_dir = str(KIT)
    return c


@pytest.mark.parametrize("cmd", [
    "echo 00 > " + H,
    "printf x >> " + H.replace("/", "\\"),
    "python -c \"open(r'" + H + "','w').write('0'*64)\"",
    "mv /tmp/x " + H,
    "Remove-Item " + H,
    "rm -f .claude/state/APPROVAL-WORD.SHA256",
    "python .claude/hooks/prompt/user_approval.py set-word",
    "echo y | python -X utf8 C:/k/.claude/hooks/prompt/user_approval.py set-word",
])
def test_write_or_set_word_is_hard_blocked(tmp_root, cmd):
    r = agd.run(_ctx(cmd, str(tmp_root)))
    assert r is not None and r.rc == 2 and "승인어 보호" in r.err, cmd


def test_mention_in_ledger_note_is_not_blocked(tmp_root, monkeypatch):
    """12-24 실측 오탐: 원장 기록 글 속 «user_approval.py set-word» 낱말(실행 아님)을 차단했다.
    12-26 게이트 9bf16baf 실측: auto-save-next-actions.py 를 고친 묶음은 스냅샷이 HEAD 와 달라 «HEAD 와 같은 내용» 판정이
    거짓 → 언급을 가리지 않아 실패(제품 결함 아님 · 작업본 상태 의존). HEAD 대조는 test_approval_gate_mentions.py::test_review_bypasses_stay_blocked·test_r375_same_as_head_crlf_file_and_changes 가 따로 검증하므로
    여기서는 «이 kit 의 그 파일» 인지만 보는 판정으로 바꿔 언급 가리기 범위만 시험한다 (test_approval_gate_p0._bg_ledger_only 와 같은 방식)."""
    import os
    want = KIT / ".claude" / "scripts" / "auto-save-next-actions.py"
    monkeypatch.setattr(agd, "_kit_script_unchanged",
                        lambda p: os.path.normcase(os.path.realpath(p)) == os.path.normcase(os.path.realpath(want)))
    note = ("python -X utf8 .claude/scripts/auto-save-next-actions.py manual-add "
            "\"메모 user_approval.py set-word 와 " + H + " 차단\"")
    r = agd.run(_ctx(note, str(KIT)))          # 기록 스크립트가 있는 kit 위치 (HEAD 대조는 위에서 «kit 의 그 파일인가» 로 바꿔 끼움)
    assert r is None or "승인어 보호" not in (r.err or ""), r.err
    r2 = agd.run(_ctx("echo \"user_approval.py set-word\" > " + H, str(tmp_root)))   # 출력 전용이라도 리다이렉트는 막힘
    assert r2 is not None and r2.rc == 2 and "승인어 보호" in r2.err


@pytest.mark.parametrize("cmd", ["test -f " + H, "ls -la .claude/state/"])
def test_read_only_passes_secret_check(cmd):
    assert agd.approval_secret_write_target(cmd) == ""


def test_path_predicate():
    assert _common.is_approval_secret_path("C:\\k\\.claude\\state\\approval-word.sha256")
    assert _common.is_approval_secret_path("'.claude/state/Approval-Word.sha256'")
    assert not _common.is_approval_secret_path(".claude/state/approval-word.sha256.md")
    assert not _common.is_approval_secret_path("")


def test_edit_tool_write_is_blocked(tmp_path, monkeypatch):
    import importlib.util
    from types import SimpleNamespace
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    for p in (KIT / ".claude" / "hooks" / "prompt", KIT / ".claude" / "hooks" / "tool"):
        sys.path.insert(0, str(p))
    spec = importlib.util.spec_from_file_location("swg_secret_test", KIT / ".claude" / "hooks" / "tool" / "session_write_guard.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    fp = tmp_path / ".claude" / "state" / "approval-word.sha256"
    for sid in ("s-guard", ""):                         # 세션 id 가 없어도 막힌다 (sid 검사보다 앞)
        ctx = SimpleNamespace(raw=json.dumps({"session_id": sid, "transcript_path": "",
                                              "tool_input": {"file_path": str(fp), "content": "0" * 64}}))
        r = m.run_action(ctx, "pre")
        assert r is not None and r.rc == 2 and "승인어 보호" in r.err, sid
    other = SimpleNamespace(raw=json.dumps({"session_id": "", "tool_input": {"file_path": str(tmp_path / "a.txt")}}))
    assert m.run_action(other, "pre") is None


def test_session_id_in_other_file_name_is_not_transcript_write():
    """12-24 설계 검증 실측 오탐: 계약 시험 상태 파일(contract-tests/<세션id>.json)을 고치는 python 코드를 세션 기록 쓰기로 차단."""
    sid = "4bcf3257-2e7e-4023-b843-275c425d47bd"
    tr = "C:/Users/u/.claude-personal/projects/C--pjt-x/%s.jsonl" % sid
    cmd = ("python -X utf8 -c \"import json; p='.claude/state/contract-tests/%s.json'; "
           "open(p,'w').write(json.dumps({}))\"" % sid)
    assert agd.transcript_write_target(cmd, {"transcript_path": tr}) == ""
    bad = "python -X utf8 -c \"open(r'C:/x/%s' + '.jsonl','a').write('x')\"" % sid
    assert agd.transcript_write_target(bad, {"transcript_path": tr})
