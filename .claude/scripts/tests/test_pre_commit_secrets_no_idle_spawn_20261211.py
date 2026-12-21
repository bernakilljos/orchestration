"""비밀값 검사 훅: 커밋·push 가 아닌 명령에는 프로세스를 띄우지 않고, 커밋·push 는 빠짐없이 원본에 넘긴다 (2026-12-11)."""
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
sys.path.insert(0, str(HOOKS / "prompt"))


@pytest.fixture(params=[True, False], ids=["jq", "no-jq"])
def hook(request, monkeypatch, tmp_path):
    spec = importlib.util.spec_from_file_location("pcs_1211", HOOKS / "tool" / "pre_commit_secrets.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    # jq 유무에 따라 판정이 달라지면 안 된다 (12-21: jq 없는 분기가 따옴표 뒤의 커밋을 놓쳤다)
    monkeypatch.setattr(m, "has_jq", lambda: request.param, raising=False)
    monkeypatch.setattr(m, "project_guard", lambda ctx: True)
    monkeypatch.setattr(m, "project_path", lambda ctx, *a: str(tmp_path.joinpath(*a)))
    return m


def _run(hook, raw):
    return hook.run(SimpleNamespace(raw=raw))


def _cmd(c):
    return json.dumps({"tool_name": "Bash", "tool_input": {"command": c}}, ensure_ascii=False)


@pytest.mark.parametrize("c", ["echo hi", "git status", "ls -la", "git log --oneline", "python x.py", ""])
def test_other_commands_do_not_spawn(hook, c):
    assert _run(hook, _cmd(c)) is None


@pytest.mark.parametrize("c", ["git commit -m x", "git add a && git commit -F m.txt", "cd a\ngit push origin b",
                               'VAR="a b" git commit -m "c"', "GIT_INDEX_FILE=/tmp/i git commit -m x"])
def test_commit_and_push_always_reach_the_scanner(hook, c):
    assert _run(hook, _cmd(c)) is not None


def test_unreadable_input_still_goes_to_the_scanner(hook):
    assert _run(hook, '{"tool_input": {"command": "git commit') is not None


def test_word_outside_command_does_not_spawn(hook):
    raw = json.dumps({"tool_input": {"command": "echo hi", "description": "git commit 전 확인"}})
    assert _run(hook, raw) is None
