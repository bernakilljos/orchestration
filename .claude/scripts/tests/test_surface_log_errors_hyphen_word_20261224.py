"""12-24 로그 오류 점검 오탐: 정상 실행 줄의 «worker=failure-repro» 가 오류로 세어짐.

실측: runner.log 9466~9474 — 재현 3회 모두 rc=0 인데 프롬프트에 «ERROR ×3 (runner.log) … START exec#927» 주입.
원인: surface_log_errors.ERR_RE 끝 경계가 영숫자·밑줄만 막아, 하이픈으로 이어진 낱말 «failure-repro» 의 «failure» 가 걸림.
계약: 하이픈으로 이어진 이름(작업자·작업 이름)은 오류 아님 · 진짜 오류(FAILED·ERROR·«FAIL -»·«ERROR:»)는 그대로 오류.
"""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _mod():
    d = ROOT / ".claude" / "hooks" / "prompt"
    if str(d) not in sys.path:
        sys.path.insert(0, str(d))   # 기존 시험(test_hookio_r3_log_scan_cache)과 같은 적재 방식 · _common 의존
    p = d / "surface_log_errors.py"
    spec = importlib.util.spec_from_file_location("sle_hyphen_probe", p)
    m = importlib.util.module_from_spec(spec)
    sys.modules["sle_hyphen_probe"] = m
    spec.loader.exec_module(m)
    return m


def test_hyphenated_worker_name_is_not_error():
    m = _mod()
    line = "[2026-12-24T10:55:19] START exec#927 task=repro:6235c6f5eb50ed6d worker=failure-repro policy=OK cmd=python -m pytest"
    assert not m.ERR_RE.search(line), m.ERR_RE.search(line)


def test_hyphenated_prefix_name_is_not_error():
    m = _mod()
    assert not m.ERR_RE.search("[2026-12-24T10:00:00] task=error-budget-check rc=0")


def test_real_errors_still_match():
    m = _mod()
    for line in (
        "[2026-12-24T10:00:00] END exec#1 rc=1 FAILED",
        "[2026-12-24T10:00:00] ERROR: 재개 큐 기록 실패",
        "[2026-12-24T10:00:00] [ERROR] 쓰기 실패 — 권한",
        "[2026-12-24T10:00:00] FAIL - timeout",
        "Traceback (most recent call last):",
        "[2026-12-24T10:00:00] test failed",
    ):
        assert m.ERR_RE.search(line), line


def test_statusline_count_same_judgment(tmp_path):
    """같은 종류(D21): 상태줄 «오류» 집계(statusline_context._recent_log_issues_raw:1094)도 같은 정규식 → 같은 오탐."""
    import time
    sd = ROOT / ".claude" / "scripts"
    if str(sd) not in sys.path:
        sys.path.insert(0, str(sd))
    spec = importlib.util.spec_from_file_location("slc_hyphen_probe", sd / "statusline_context.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    logs = tmp_path / ".claude" / "logs"
    logs.mkdir(parents=True)
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    (logs / "runner.log").write_text(
        f"[{now}] START exec#927 task=repro:abc worker=failure-repro policy=OK cmd=python -m pytest\n"
        f"[{now}] END   exec#927 rc=0 timed_out=False\n", encoding="utf-8")
    crit, errs, warns, _rep, _top = m._recent_log_issues_raw(str(tmp_path))
    assert errs == 0, (errs, _top)
    (logs / "runner.log").write_text(f"[{now}] END exec#928 rc=1 FAILED\n", encoding="utf-8")
    assert m._recent_log_issues_raw(str(tmp_path))[1] == 1
