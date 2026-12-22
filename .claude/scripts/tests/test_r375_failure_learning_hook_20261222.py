"""R375 USER-URGENT-20261222-FAILURE-LEARNING-CLOSED-LOOP (리뷰 c8769310) ②: 워커 실패 기록 훅이 공식 PostToolUseFailure 입력
(최상위 error·tool_use_id · code.claude.com/docs/en/hooks#posttoolusefailure-input) 을 읽지 않아 exit_code 0·빈 stderr 로 기록,
저장 실패도 «기록됨» 이라 알리던 것. 원본(plugins)·복사본(.claude/hooks) 둘 다 같은 계약. 기록은 tmp 프로젝트에만."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOKS = [ROOT / "plugins" / "exec_learning" / "hooks" / "hook-worker-failure.sh", ROOT / ".claude" / "hooks" / "hook-worker-failure.sh"]
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")


def _run(hook, proj, payload):
    import os
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    r = subprocess.run([BASH, str(hook)], input=json.dumps(payload).encode("utf-8"), capture_output=True, env=env, timeout=60)
    return r.returncode, r.stdout.decode("utf-8", "replace")


def _rows(proj):
    return json.loads((proj / ".claude" / "learning" / "failure-patterns.json").read_text(encoding="utf-8"))["failures"]


@pytest.mark.parametrize("hook", HOOKS, ids=["plugins", "claude-copy"])
def test_official_failure_payload_recorded(hook, tmp_path):
    rc, out = _run(hook, tmp_path, {"session_id": "s1", "hook_event_name": "PostToolUseFailure", "tool_name": "Bash",
                                    "tool_input": {"command": "claude-auto audit"}, "tool_use_id": "toolu_X1",
                                    "error": "Exit code 7\nMissing dependency", "is_interrupt": False})
    assert rc == 0 and "기록됨" in out
    e = _rows(tmp_path)[-1]
    assert e["exit_code"] == 7 and "Missing dependency" in e["stderr_snippet"] and e["tool_use_id"] == "toolu_X1"


@pytest.mark.parametrize("hook", HOOKS, ids=["plugins", "claude-copy"])
def test_legacy_tool_response_still_read_and_unknown_code_not_zero(hook, tmp_path):
    _run(hook, tmp_path, {"tool_name": "Bash", "tool_input": {"command": "codex-auto x"}, "tool_response": {"stderr": "old", "exit_code": 3}})
    _run(hook, tmp_path, {"tool_name": "Bash", "tool_input": {"command": "gemini-auto x"}, "error": "timed out"})
    a, b = _rows(tmp_path)[-2:]
    assert a["exit_code"] == 3 and a["stderr_snippet"] == "old"
    assert b["exit_code"] is None and b["stderr_snippet"] == "timed out"      # 코드 모름 = None (0 = 성공 오기록 X)


@pytest.mark.parametrize("hook", HOOKS, ids=["plugins", "claude-copy"])
def test_save_failure_not_reported_as_recorded(hook, tmp_path):
    (tmp_path / ".claude" / "learning" / "failure-patterns.json").mkdir(parents=True)   # 파일 자리에 폴더 = 저장 불가
    rc, out = _run(hook, tmp_path, {"tool_name": "Bash", "tool_input": {"command": "claude-auto x"}, "error": "Exit code 2"})
    assert rc == 0 and "저장 실패" in out and "기록됨" not in out


@pytest.mark.parametrize("hook", HOOKS, ids=["plugins", "claude-copy"])
def test_non_worker_command_passes_without_write(hook, tmp_path):
    rc, out = _run(hook, tmp_path, {"tool_name": "Bash", "tool_input": {"command": "pytest -q"}, "error": "Exit code 1"})
    assert rc == 0 and json.loads(out) == {"continue": True}
    assert not (tmp_path / ".claude" / "learning" / "failure-patterns.json").exists()
