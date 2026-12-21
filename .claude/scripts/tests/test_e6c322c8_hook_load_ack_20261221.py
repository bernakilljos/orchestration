"""R375 e6c322c8: 활성 Hook load ACK — 설정 파일 존재 ≠ 세션이 그 훅을 실제 실행. 격리 폴더에서만 (운영 state 안 씀)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import hook_load_ack as hla  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]


def _proj(tmp: Path, hooks: dict, local: dict = None) -> Path:
    (tmp / ".claude" / "hooks").mkdir(parents=True)
    (tmp / ".claude" / "settings.json").write_text(json.dumps({"hooks": hooks}), encoding="utf-8")
    if local is not None:
        (tmp / ".claude" / "settings.local.json").write_text(json.dumps({"hooks": local}), encoding="utf-8")
    return tmp


def _h(cmd, ev="SessionStart"):
    return {ev: [{"matcher": "", "hooks": [{"type": "command", "command": cmd}]}]}


def test_no_ack_is_unknown_not_loaded(tmp_path):
    p = _proj(tmp_path, _h('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/a.sh"'))
    (p / ".claude/hooks/a.sh").write_text("exit 0\n")
    assert hla.check(p)["status"] == "unknown"


def test_ack_then_same_settings_is_loaded(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_HOOK_ACK_KIND", "isolated")
    p = _proj(tmp_path, _h('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/a.sh"'))
    (p / ".claude/hooks/a.sh").write_text("exit 0\n")
    ack = hla.write_ack(p, "s1")
    r = hla.check(p)
    assert r["status"] == "loaded" and ack["kind"] == "isolated" and ack["count"] == 1 and ack["session_id"] == "s1"
    assert "command" not in json.dumps(ack)                     # 명령 원문 저장 X


def test_settings_changed_after_ack_needs_reload(tmp_path):
    p = _proj(tmp_path, _h('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/a.sh"'))
    (p / ".claude/hooks/a.sh").write_text("exit 0\n")
    hla.write_ack(p, "s1")
    (p / ".claude/settings.local.json").write_text(json.dumps({"hooks": _h("echo x", "Stop")}), encoding="utf-8")
    assert hla.check(p)["status"] == "reload_needed"           # local 설정도 대상


def test_missing_script_and_broken_settings_are_reported(tmp_path):
    p = _proj(tmp_path, _h('bash "$CLAUDE_PROJECT_DIR/.claude/hooks/gone.sh"'))
    (p / ".claude/settings.local.json").write_text("{broken", encoding="utf-8")
    e = hla.expected(p)
    assert e["missing"] == [".claude/hooks/gone.sh"] and e["errors"] == ["settings.local.json"]


def test_corrupt_ack_is_unknown(tmp_path):
    p = _proj(tmp_path, _h("echo x"))
    (p / ".claude/state").mkdir(parents=True)
    (p / ".claude/state" / hla.ACK_NAME).write_text("{}", encoding="utf-8")
    assert hla.check(p)["status"] == "unknown"


def test_cli_check_exit_codes(tmp_path):
    p = _proj(tmp_path, _h("echo x"))
    env = {"CLAUDE_PROJECT_DIR": str(p), "ORCH_HOOK_ACK_KIND": "isolated", "PATH": __import__("os").environ["PATH"],
           "SYSTEMROOT": __import__("os").environ.get("SYSTEMROOT", "")}
    run = lambda c: subprocess.run([sys.executable, "-X", "utf8", str(LIB / "hook_load_ack.py"), c],
                                   capture_output=True, text=True, env=env, timeout=60)
    assert run("check").returncode == 2
    assert run("ack").returncode == 0
    r = run("check")
    assert r.returncode == 0 and json.loads(r.stdout)["status"] == "loaded"


def test_ensure_state_hook_calls_ack():
    s = (ROOT / ".claude/hooks/ensure-state.sh").read_text(encoding="utf-8")
    assert "hook_load_ack.py\" ack" in s
