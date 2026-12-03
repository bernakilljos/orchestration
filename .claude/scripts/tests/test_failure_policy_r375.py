"""R375 개선 4 (2026-12-01): 오류 분류 → 대응(재시도·대체·보류) 단일 정책 + 같은 실패 반복 시 보류."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "lib"))
from self_healing import failure_policy, failure_signature  # noqa: E402


@pytest.mark.parametrize("text,category,action", [
    ("subprocess.TimeoutExpired: timed out after 30 seconds", "transient", "retry"),
    ("requests.exceptions.ConnectionError: ECONNRESET", "transient", "retry"),
    ("sqlite3.OperationalError: database is locked", "code", "hold"),            # db_error(코드) 가 일시(lock)보다 보수적
    ("HTTP 429 rate limit exceeded", "quota", "fallback"),
    ("MemoryError: out of memory", "resource", "hold"),
    ("PermissionError: [WinError 5] Access is denied", "permission", "hold"),
    ("ModuleNotFoundError: No module named 'yaml'", "config", "hold"),
    ("SyntaxError: invalid syntax", "code", "hold"),
    ("완전히 처음 보는 문구", "unknown", "hold"),
])
def test_category_and_action(text, category, action):
    r = failure_policy(text)
    assert (r["category"], r["action"]) == (category, action), r
    assert r["next"]


def test_repeated_transient_failure_stops_retrying():
    assert failure_policy("timed out", repeats=2)["action"] == "retry"
    r = failure_policy("timed out", repeats=3)
    assert r["action"] == "hold" and "반복" in r["next"]


def test_signature_ignores_numbers_and_paths():
    a = failure_signature("PermissionError: [Errno 13] Permission denied: 'C:\\\\x\\\\a1.txt'")
    b = failure_signature("PermissionError: [Errno 13] Permission denied: 'C:\\\\y\\\\b22.txt'")
    assert a == b


def test_diagnose_failure_cli_uses_single_policy():
    r = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "diagnose-failure.py"), "--report", "HTTP 429 quota"],
                       capture_output=True, text=True, encoding="utf-8", timeout=60)
    out = json.loads(r.stdout)
    assert out["policy"]["action"] == "fallback" and out["root_cause_candidates"]
