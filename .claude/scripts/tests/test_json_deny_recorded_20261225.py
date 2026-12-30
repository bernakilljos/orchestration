"""JSON 거부(rc 0 + permissionDecision=deny) 차단도 차단 기록에 남김 (12-25 영역 2 실측).

결함: tool-dispatch 가 rc 2 차단만 permission-blocks.jsonl·§78 추적에 기록 → secret-scan·block_dangerous_bash 의 JSON 거부는 0건
(12-24 23:4x 실제 차단 «커밋 위치를 확정할 수 없어 비밀값 검사 불가» 누락). 계약: JSON 거부도 기록 · 통과 명령은 기록 안 함 · 응답은 그대로.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
DISPATCH = Path(os.environ.get("TD_SRC") or KIT / ".claude" / "hooks" / "tool-dispatch.py")
sys.path[:0] = [str(KIT / ".claude" / "hooks"), str(KIT / ".claude" / "hooks" / "prompt")]


def _load():
    import importlib.util
    spec = importlib.util.spec_from_file_location("td_json_deny", DISPATCH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_json_deny_names_unit():
    td = _load()
    from _common import Result
    deny = json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny"}})
    allow = json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"}})
    res = [("a", Result(0, deny, "")), ("b", Result(0, allow, "")), ("c", None), ("d", Result(2, deny, "")),
           ("e", Result(0, "not json\n" + deny, ""))]
    assert td._json_deny_names(res) == ["a", "e"]


def _deny(reason="J 사유"):
    return json.dumps({"hookSpecificOutput": {"permissionDecision": "deny", "permissionDecisionReason": reason}}, ensure_ascii=False)


@pytest.mark.parametrize("rows,want", [
    ([("a", 2, "", "오류 사유")], "오류 사유"),
    ([("a", 2, "출력 사유", " ")], "출력 사유"),
    ([("a", 2, "", ""), ("b", 2, "", "둘째")], "둘째"),
    ([("a", 0, _deny(), "")], "J 사유"),
    ([("a", 0, json.dumps(json.loads(_deny()), indent=2, ensure_ascii=False), "")], "J 사유"),
    ([("a", 0, '{"hookSpecificOutput": "permissionDecision"}', "")], ""),
    ([("a", 0, "permissionDecision 설명", "")], ""),
])
def test_block_reason(rows, want):
    td = _load()
    from _common import Result
    assert td._block_reason([(n, Result(rc, out, err)) for n, rc, out, err in rows]) == want


def test_label_is_masked_before_it_is_cut():
    """120자 경계에 걸친 토큰의 앞부분도 남지 않는다."""
    td = _load()
    tr = td._observe_lib("trace")
    token = "gh" + "p_" + "Ab1" * 12
    label = td._why_label("x" * 100 + " " + token)
    rec = tr.permission_record({"tool_name": "Bash"}, {"reason_label": label})
    assert token[:8] not in rec["reason_label"]


def _fire(cmd, proj):
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": cmd},
               "cwd": str(proj), "session_id": "t-json-deny", "tool_use_id": "toolu_t_json_deny"}
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj), "ORCHESTRATION_ROOT": str(proj)}
    r = subprocess.run([sys.executable, "-X", "utf8", str(DISPATCH), "pre"], input=json.dumps(payload),
                       capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    log = proj / ".claude" / "logs" / "permission-blocks.jsonl"
    return r, (log.read_text(encoding="utf-8").count("\n") if log.exists() else 0)


@pytest.fixture
def proj(tmp_path):
    (tmp_path / "plugins").mkdir()
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    return tmp_path


def test_json_denied_command_is_recorded(proj):
    r, n = _fire("grep -E 'a{1,99999}' README.md", proj)
    assert '"deny"' in r.stdout            # 응답은 그대로 거부
    assert n == 1


def test_json_denied_command_keeps_its_reason(proj):
    _fire("grep -E 'a{1,99999}' README.md", proj)
    rec = json.loads((proj / ".claude" / "logs" / "permission-blocks.jsonl").read_text(encoding="utf-8").splitlines()[-1])
    assert bool(rec["reason_label"]) is True


def test_allowed_command_not_recorded(proj):
    r, n = _fire("ls -la", proj)
    assert '"deny"' not in r.stdout and n == 0
