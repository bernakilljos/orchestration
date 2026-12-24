"""request-ledger 변경 명령이 예상 밖 예외로 죽으면 0 이 아닌 종료 코드 (12-23 · 12월 Fable 호출 계약 검증 6).

재현 [확인]: 원장에 requests 키가 없을 때 complete → «fatal: 'requests'» · 원장 변경 없음 · 종료 코드 0 (정상 PARTIAL 기록과 구분 불가).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"


def _run(tmp_path, body, *args):
    (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    led = tmp_path / ".claude" / "state" / "request-ledger.json"
    led.write_text(json.dumps(body), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_CURRENT_TEST"}
    env.update({"CLAUDE_PROJECT_DIR": str(tmp_path), "CLAUDE_CODE_SESSION_ID": "s-test"})
    p = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), *args], env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=120)
    return p, json.loads(led.read_text(encoding="utf-8"))


def test_mutating_command_crash_is_nonzero(tmp_path):
    p, after = _run(tmp_path, {"foo": 1}, "complete", "R1", "--evidence", "e", "--verification", "PARTIAL")
    assert after == {"foo": 1}
    assert p.returncode != 0, p.stderr


def test_read_command_crash_stays_zero(tmp_path):
    p, _ = _run(tmp_path, {"foo": 1}, "status")
    assert p.returncode == 0
