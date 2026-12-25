"""12-25 로그 오류 점검 오탐: 시험 컨텍스트 차단 기록 «spool-fail:test-context» 가 오류로 세어짐.

실측: verify-after-edit.log·file-audit.log·anti-ping-pong.log 에 «[SKIP] <pytest 경로> — spool-fail:test-context» 19줄 →
프롬프트에 «ERROR ×1 (verify-after-edit.log) … spool-fail:test-context» 주입 (12-25 11:16).
이 문구 = state_db._spool_write 가 시험 컨텍스트의 운영 DB 기록을 일부러 막았다는 표시 (R802 잔여 · 보호가 동작한 것).
계약: 이 표시 줄은 오류·경고로 세지 않음 · 진짜 스풀 실패(spool-fail:OperationalError·too-large·빈 사유)는 그대로 오류.
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _mod():
    d = ROOT / ".claude" / "hooks" / "prompt"
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))
    spec = importlib.util.spec_from_file_location("sle_testctx_probe", d / "surface_log_errors.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules["sle_testctx_probe"] = m
    spec.loader.exec_module(m)
    return m


def _kinds(m, line):
    recs, _ = m._parse_lines("verify-after-edit.log", [line])
    return [r[3] for r in recs]


def test_intended_test_context_block_not_reported():
    m = _mod()
    line = "[2026-12-25T11:15:12.046204] [SKIP] c:/users/x/appdata/local/temp/pytest-of-x/p/x.py — spool-fail:test-context"
    assert _kinds(m, line) == []


def test_real_spool_failures_still_error():
    m = _mod()
    for tail in ("spool-fail:OperationalError", "spool-fail:too-large", "spool-fail:"):
        assert _kinds(m, "[2026-12-25T11:15:12] [SKIP] c:/x.py — " + tail) == ["ERROR"], tail
