"""R375@1521 session lifecycle 격리 시험 — Stop 게이트·세션 수명주기.

축 (가능한 것만, 기존 중복 제외):
- (a) 세션 clear 후 다른 세션 항목 미영향
- (b) 6시간+ 오래된 기록 처리 [스켈톤]
- (c) gate_loop_exceeded 반복 차단 해제 [스켈톤]
- (e) 손상 원장 복구 · 보존 [스켈톤]
- (f) 정상 완료 → gate 0

기존 시험: test_r335_report_mode.py(g) · test_r338_background_wait.py(d) · test_r384_ledger_tidy.py(h)
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LEDGER_PY = ROOT / ".claude" / "scripts" / "request-ledger.py"


def _env(tmp):
    """요청 원장 테스트 환경."""
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp), "PYTHONUTF8": "1"}
    env.pop("ORCA_TEST_MODE", None)
    return env


def _cli(tmp, *args, stdin=None):
    """request-ledger.py CLI 호출."""
    (tmp / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(LEDGER_PY), *args],
        env=_env(tmp),
        input=stdin,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
        cwd=str(tmp)
    )


def _ledger_data(tmp):
    """현재 원장 읽기."""
    p = tmp / ".claude" / "state" / "request-ledger.json"
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def _gate(tmp, session_id: str = "s"):
    """Stop 게이트 호출."""
    return _cli(tmp, "gate", stdin=json.dumps({"session_id": session_id}))


# ─────────────────────────────────────────────────────────────────────────────
# 축 (a): 세션 clear 후 다른 세션 항목 미영향
# ─────────────────────────────────────────────────────────────────────────────

def test_session_clear_does_not_affect_other_session(tmp_path):
    """세션 A: add·add → clear · 세션 B: add → 세션 B 만 존재."""
    # 세션 A: 항목 2개 추가
    assert _cli(tmp_path, "add", "task-a1", "--session", "s-a").returncode == 0
    assert _cli(tmp_path, "add", "task-a2", "--session", "s-a").returncode == 0

    d1 = _ledger_data(tmp_path)
    assert len(d1["requests"]) == 2

    # 세션 A: clear
    assert _cli(tmp_path, "clear").returncode == 0

    # 원장 비어있음
    d2 = _ledger_data(tmp_path)
    assert d2 is None or not d2.get("requests")

    # 세션 B: 항목 1개 추가
    assert _cli(tmp_path, "add", "task-b1", "--session", "s-b").returncode == 0

    # 세션 B 항목만
    d3 = _ledger_data(tmp_path)
    assert len(d3["requests"]) == 1
    assert d3["requests"][0]["desc"] == "task-b1"


# ─────────────────────────────────────────────────────────────────────────────
# 축 (b): 6시간+ 오래된 기록 처리 [스켈톤 — 시계 주입 불가·시간 경과 위험]
# → 기존 test_r335_report_mode.py 에서 일부 다루어짐
# ─────────────────────────────────────────────────────────────────────────────

def test_stale_ledger_6h_old_unmodified_passes(tmp_path):
    """331d576a-9 (b): 시계 주입 = 원장 mtime 을 7시간 전으로 (실제 대기 X) — 소유자가 다른 세션이면 지난 작업 통과(0) ·
    이 세션이 소유한 미완료면 6시간이 넘어도 차단(2) (5e8dcebb)."""
    assert _cli(tmp_path, "add", "긴 작업", "--session", "s-own").returncode == 0
    led = tmp_path / ".claude" / "state" / "request-ledger.json"
    old = led.stat().st_mtime - 7 * 3600
    os.utime(led, (old, old))
    assert _gate(tmp_path, "s-other").returncode == 0
    os.utime(led, (old, old))
    assert _gate(tmp_path, "s-own").returncode == 2


def test_gate_loop_exceeds_allows_stop_after_max(tmp_path):
    """331d576a-9 (c): 같은 미완료로 stop_hook_active 차단이 GATE_LOOP_MAX(3) 번 이어지면 다음은 반복 해제(0) · 항목은 미완료 그대로.
    기존 근거 nodeid: test_phase17_ops_fixes.py::test_fb80_concurrent_sessions_do_not_clobber_gate_loop_state"""
    assert _cli(tmp_path, "add", "끝나지 않는 일", "--session", "s-loop").returncode == 0
    rcs = [_cli(tmp_path, "gate", stdin=json.dumps({"session_id": "s-loop", "stop_hook_active": True})).returncode for _ in range(4)]
    assert rcs[:3] == [2, 2, 2] and rcs[3] == 0, rcs
    assert _ledger_data(tmp_path)["requests"][0]["status"] == "pending"          # 해제 ≠ 완료


def test_corrupt_ledger_recovered_and_preserved(tmp_path):
    """331d576a-9 (e): 손상 원장 → Stop 차단(2) · 손상 파일은 지우지 않고 그대로 보존 (바이트 동일) ·
    기존 근거 nodeid: test_r375_ledger_corrupt_recovery_20261213.py::test_minor_damage_does_not_drop_items_or_reuse_id"""
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    (st / "request-ledger.json").write_bytes(b"{broken-ledger")
    assert _gate(tmp_path, "s-c").returncode == 2
    assert (st / "request-ledger.json").read_bytes() == b"{broken-ledger"


# ─────────────────────────────────────────────────────────────────────────────
# 축 (f): 정상 완료 → gate 0
# ─────────────────────────────────────────────────────────────────────────────

def test_all_requests_completed_gate_allows_stop(tmp_path):
    """R1·R2 → 모두 complete → gate 0 (통과)."""
    # 항목 2개 추가
    r1 = _cli(tmp_path, "add", "task-1", "--session", "s-done")
    assert r1.returncode == 0

    r2 = _cli(tmp_path, "add", "task-2", "--session", "s-done")
    assert r2.returncode == 0

    d = _ledger_data(tmp_path)
    ids = [r["id"] for r in d["requests"]]

    # 모두 complete
    for rid in ids:
        rc = _cli(tmp_path, "complete", rid, "--evidence", "test passed", "--verification", "PASS").returncode; assert rc == 0, f"complete {rid} failed with rc={rc}"

    # gate 호출
    rc = _gate(tmp_path, "s-done").returncode
    assert rc == 0, f"완료 → gate 통과, got rc={rc}"


def test_empty_ledger_gate_allows_stop(tmp_path):
    """원장 없음 → gate 0."""
    rc = _gate(tmp_path, "s-empty").returncode
    assert rc == 0


def test_incomplete_request_gate_blocks_stop(tmp_path):
    """R1 pending → gate 2 (차단)."""
    _cli(tmp_path, "add", "unfinished", "--session", "s-pending")

    rc = _gate(tmp_path, "s-pending").returncode
    assert rc == 2, f"미완료 → gate 차단, got rc={rc}"


# ─────────────────────────────────────────────────────────────────────────────
# 보조: 세션 필터링 (session_id 기반)
# ─────────────────────────────────────────────────────────────────────────────

def test_gate_filters_by_session_id(tmp_path):
    """세션 s-a: 미완료 · 세션 s-b: 미완료 · s-b 로 gate → s-a 무시 → gate 2 (s-b 미완 차단)."""
    # 세션 s-a: 추가
    _cli(tmp_path, "add", "task-a", "--session", "s-a")

    # 세션 s-b: 추가
    _cli(tmp_path, "add", "task-b", "--session", "s-b")

    # 세션 s-b 로 gate 호출 → s-b 의 미완료만 차단
    rc = _gate(tmp_path, "s-b").returncode

    # s-b 미완료 → gate 2
    assert rc == 2, f"다른 세션 무시하고 s-b 미완료로 차단, got rc={rc}"


def test_gate_other_session_only_open_passes(tmp_path):
    """331d576a-9 양성 대조: 다른 세션(s-a)만 미완료 → s-b 의 gate 는 통과(0) — 위 시험의 2 가 세션 필터 덕인지 확인."""
    _cli(tmp_path, "add", "task-a", "--session", "s-a")
    rc = _gate(tmp_path, "s-b").returncode
    assert rc == 0, rc


# ─────────────────────────────────────────────────────────────────────────────
# 운영 원장 미사용 검증
# ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture(autouse=True)
def _protect_operational_ledger():
    """운영 원장 미사용 확인."""
    kit_ledger = ROOT / ".claude" / "state" / "request-ledger.json"

    before_mtime = None
    before_size = None
    if kit_ledger.exists():
        stat = kit_ledger.stat()
        before_mtime = stat.st_mtime
        before_size = stat.st_size

    yield

    if kit_ledger.exists():
        stat = kit_ledger.stat()
        assert before_mtime is None or (stat.st_mtime == before_mtime and stat.st_size == before_size), \
            "운영 원장이 수정됨"
    else:
        assert before_mtime is None, "운영 원장이 삭제됨"
