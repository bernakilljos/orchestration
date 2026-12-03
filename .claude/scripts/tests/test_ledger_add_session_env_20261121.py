"""11-21 바로잡기: request-ledger.py add 가 --session 없이 불려도 CLAUDE_CODE_SESSION_ID 로 세션을 남긴다.

세션 id 없는 항목은 Stop 게이트가 «옛 항목» 으로 보고 모든 세션(무관한 루프 회차 포함)의 Stop 을 막았다 (R578).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LEDGER_PY = ROOT / ".claude" / "scripts" / "request-ledger.py"


def _add(tmp_path, desc, *extra_args, sid=None):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "PYTHONUTF8": "1"}
    env.pop("ORCA_TEST_MODE", None)
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    if sid is not None:
        env["CLAUDE_CODE_SESSION_ID"] = sid
    r = subprocess.run([sys.executable, "-X", "utf8", str(LEDGER_PY), "add", desc, *extra_args], env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert r.returncode == 0, r.stderr
    p = tmp_path / ".claude" / "state" / "request-ledger.json"
    return json.loads(p.read_text(encoding="utf-8"))["requests"][-1]


def test_add_without_session_uses_env(tmp_path):
    e = _add(tmp_path, "세션 환경변수로 채우는지 보는 시험 요청", sid="sess-env-1")
    assert e.get("session_id") == "sess-env-1"


def test_explicit_session_wins(tmp_path):
    e = _add(tmp_path, "명시한 세션이 이기는지 보는 시험 요청", "--session", "sess-arg", sid="sess-env-2")
    assert e.get("session_id") == "sess-arg"


def test_no_env_no_session_stays_empty(tmp_path):
    e = _add(tmp_path, "둘 다 없으면 종전대로인지 보는 시험 요청")
    assert "session_id" not in e
