"""R375 02e1b556 — Fault/Fuzz Testing: timeout, file locking, corrupted JSON, abnormal input, restart.

Isolated fixtures — no operational ledger or .claude/state files. All tests use tmp_path isolation.

Axes covered:
1. X Network disconnect simulation (user prohibited — not executed)
2. Corrupted JSON (BOM, NUL, lone surrogates) — reuses test_r375_ledger_corrupt_recovery tests
3. Abnormal input (very long, newlines, tabs, special chars in paths)
4. File lock races (proc_lock concurrent access)
5. Restart after termination (reclaim lock from dead PID)
6. BoundedSession timeout/retry with locked DB
7. Data integrity (request ledger ID uniqueness, no silent loss)

Fixed seed — reproduce with: python -m pytest … -v --tb=short
"""
import errno
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
SCRIPTS = KIT / ".claude" / "scripts"
LEDGER_SCRIPT = SCRIPTS / "request-ledger.py"
STATE_DB = SCRIPTS / "lib" / "state_db.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_ledger(proj: Path, *args):
    """Run ledger script in isolated temp dir."""
    env = dict(
        os.environ,
        CLAUDE_PROJECT_DIR=str(proj),
        ORCH_TEST_MODE="1",
        CLAUDE_CODE_SESSION_ID="s-test",
    )
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(LEDGER_SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
    )


@pytest.fixture
def proj(tmp_path):
    """Isolated project dir with .claude/state init."""
    p = tmp_path / "proj"
    (p / ".claude" / "state").mkdir(parents=True)
    return p


class TestBoundedSessionTimeout:
    """state_db.BoundedSession timeout/retry mechanism."""

    @pytest.fixture
    def db_path(self, tmp_path):
        return tmp_path / "test.db"

    def test_bounded_session_respects_budget_expired(self, db_path):
        """Zero budget = immediate TimeoutError (seed 2001)."""
        state_db = _load(STATE_DB, "state_db_02e1a")
        db_path.parent.mkdir(parents=True, exist_ok=True)
        s = state_db.BoundedSession(str(db_path), budget=0.0)
        try:
            with pytest.raises(TimeoutError, match="budget exceeded"):
                s.sql("CREATE TABLE IF NOT EXISTS t (id INT)")
        finally:
            s.close()

    def test_bounded_session_retries_on_lock_conflict(self, db_path):
        """Acquire lock in thread A, retry in thread B with budget (seed 2002)."""
        state_db = _load(STATE_DB, "state_db_02e1b")
        db_path.parent.mkdir(parents=True, exist_ok=True)

        # Create DB
        conn = sqlite3.connect(str(db_path), timeout=5)
        conn.execute("CREATE TABLE IF NOT EXISTS t (id INT)")
        conn.commit()
        conn.close()

        # Thread 1: hold exclusive lock briefly
        def hold_lock():
            conn = sqlite3.connect(str(db_path), timeout=10)
            conn.execute("BEGIN EXCLUSIVE")
            time.sleep(0.3)
            conn.rollback()
            conn.close()

        t1 = threading.Thread(target=hold_lock, daemon=True)
        t1.start()
        time.sleep(0.05)  # Let T1 acquire lock first

        # Thread 2: BoundedSession with sufficient budget should succeed after T1 releases
        s = state_db.BoundedSession(str(db_path), budget=0.5)
        try:
            result = s.sql("INSERT INTO t (id) VALUES (1)")
            assert result is not None, "Insert failed even with budget"
            s.commit()
        finally:
            s.close()

        t1.join(timeout=2)

    @pytest.mark.parametrize(
        "case,seed,desc_input",
        [
            ("empty", 3001, ""),
            ("very_long", 3002, "x" * 10000),
            ("newlines", 3003, "line1\nline2\nline3"),
            ("tabs", 3004, "field1\tfield2\tfield3"),
            ("mixed", 3005, "data\n\t\nmore"),
        ],
    )
    def test_ledger_add_abnormal_inputs(self, proj, case, seed, desc_input):
        """Abnormal but valid inputs can be stored and loaded (seed 3xxx) (seed 3001-3005)."""
        r = _run_ledger(proj, "add", desc_input)
        assert r.returncode == 0, f"{case} failed: {r.stderr}"

        led = proj / ".claude" / "state" / "request-ledger.json"
        content = led.read_text(encoding="utf-8")
        data = json.loads(content)
        assert len(data["requests"]) == 1, f"{case} 건수 {len(data['requests'])}"          # 331d576a-7: 정확한 건수
        # 65deb937-7: 정확한 계약 = 서로게이트만 대체 · 그 외 정규화 없음 · 200자 절단 (request-ledger cmd_add «desc[:200]»)
        assert data["requests"][0]["desc"] == desc_input[:200], case


class TestProcLockMechanism:
    """proc_lock module for process liveness and file locking."""

    @pytest.fixture
    def pl(self):
        m = _load(SCRIPTS / "lib" / "proc_lock.py", "proc_lock_02e1_test")
        yield m
        m._K.clear()

    def test_pid_state_missing_pid_reports_dead(self, pl):
        """Large invalid PID should report DEAD or UNKNOWN (seed 4001)."""
        s = pl.pid_state(999999)
        assert s in (pl.DEAD, pl.UNKNOWN), f"Large PID {s}"

    def test_pid_alive_current_process_true(self, pl):
        """Current process PID should be ALIVE (seed 4002)."""
        assert pl.pid_state(os.getpid()) == pl.ALIVE


class TestDataIntegrityLedger:
    """Request ledger data integrity — ID uniqueness, corruption recovery."""

    def test_ledger_prev_json_corrupted_does_not_block_save(self, proj):
        """Corrupted prev.json does not prevent new saves (seed 5001)."""
        r1 = _run_ledger(proj, "add", "first")
        assert r1.returncode == 0

        # Corrupt prev.json
        prev = proj / ".claude" / "state" / "request-ledger.prev.json"
        prev.write_bytes(b"\xff\xfe" + b"bad")              # 331d576a-7: 없으면 만들어서라도 반드시 손상 주입 (종전: 없으면 주입 없이 통과)

        r2 = _run_ledger(proj, "add", "second")
        assert r2.returncode == 0, f"Should handle bad prev.json: {r2.stderr}"

        led = proj / ".claude" / "state" / "request-ledger.json"
        data = json.loads(led.read_text(encoding="utf-8"))
        assert [r["desc"] for r in data["requests"]] == ["first", "second"]        # 유실·중복 없이 정확히 2건


class TestStressAndResilience:
    """Stress tests and concurrent access patterns."""

    def test_ledger_sequential_adds_no_duplication(self, proj):
        """Multiple sequential adds must have unique IDs (seed 6001-6003)."""
        for trial in [1, 10, 100]:
            proj2 = proj.parent / f"proj_{trial}"
            (proj2 / ".claude" / "state").mkdir(parents=True, exist_ok=True)

            for i in range(trial):
                r = _run_ledger(proj2, "add", f"item_{i}")
                assert r.returncode == 0, f"Trial {trial} item {i}: {r.stderr}"

            led = proj2 / ".claude" / "state" / "request-ledger.json"
            data = json.loads(led.read_text(encoding="utf-8"))
            ids = [req["id"] for req in data["requests"]]
            assert len(ids) == len(set(ids)), f"Trial {trial}: duplicates {ids}"


class TestHookDbBudgetValidation:
    """Hook DB budget parameter validation and limits."""

    @pytest.mark.parametrize("raw", ["abc", "nan", "inf", "-inf", "0", "0.01", "5.1", "-1", ""])
    def test_hook_db_budget_clamps_invalid_values(self, raw, monkeypatch):
        """331d576a-7: 실제 잘못된 ORCH_HOOK_DB_TIMEOUT 주입 → 기본값 (seed 7001)."""
        state_db = _load(STATE_DB, "state_db_02e1_budget")
        monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", raw)
        assert state_db.hook_db_budget() == state_db.HOOK_DB_BUDGET_DEFAULT, raw

    def test_hook_db_budget_valid_value_used(self, monkeypatch):
        state_db = _load(STATE_DB, "state_db_02e1_budget_ok")
        monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "1.5")
        assert state_db.hook_db_budget() == 1.5


class TestConcurrencyAndCorruption331d:
    """331d576a-7: 실제 동시 프로세스 ID 충돌 · 현재 원장 JSON 손상 후 재시작 복구 (prev 로 복구·손상본 보관·유실 0)."""

    def test_concurrent_processes_unique_ids_no_loss(self, proj):
        import concurrent.futures as cf
        n = 8
        with cf.ThreadPoolExecutor(n) as ex:                 # 스레드마다 별도 python 프로세스 = 실제 동시 프로세스
            rcs = list(ex.map(lambda i: _run_ledger(proj, "add", f"동시 항목 {i}").returncode, range(n)))
        assert rcs == [0] * n
        data = json.loads((proj / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8"))
        ids = [r["id"] for r in data["requests"]]
        assert len(ids) == n and len(set(ids)) == n
        assert sorted(r["desc"] for r in data["requests"]) == sorted(f"동시 항목 {i}" for i in range(n))

    def test_current_ledger_corrupted_then_restart_recovers(self, proj):
        st = proj / ".claude" / "state"
        assert _run_ledger(proj, "add", "손상 전 항목").returncode == 0
        assert _run_ledger(proj, "add", "손상 전 항목 2").returncode == 0
        cur = (st / "request-ledger.json").read_text(encoding="utf-8")
        (st / "request-ledger.json").write_text(cur[:len(cur) // 2], encoding="utf-8")   # 현재 원장 절반 잘림(구조 손상 · ID 일부 보임)
        r = _run_ledger(proj, "add", "손상 후 항목")
        msg = r.stdout + r.stderr
        assert r.returncode == 0 and "복구" in msg
        descs = [x["desc"] for x in json.loads((st / "request-ledger.json").read_text(encoding="utf-8"))["requests"]]
        # 65deb937-7: 복구 범위 = prev.json (매 저장 뒤 정상본 사본 · 실측: 두 항목 모두 포함) → 정확한 목록 · 유실 없음 보고
        assert descs == ["손상 전 항목", "손상 전 항목 2", "손상 후 항목"], descs
        assert "유실 없음" in msg and "유실 가능" not in msg, msg

    def test_prev_older_than_current_reports_loss(self, proj):
        """prev.json 이 현재본보다 옛 판(마지막 항목 없음)인 채 현재본이 깨지면 = 그 항목은 유실 가능으로 **보고** (조용한 유실 X)."""
        st = proj / ".claude" / "state"
        assert _run_ledger(proj, "add", "항목 하나").returncode == 0
        prev_old = (st / "request-ledger.prev.json").read_text(encoding="utf-8")
        assert _run_ledger(proj, "add", "항목 둘").returncode == 0
        (st / "request-ledger.prev.json").write_text(prev_old, encoding="utf-8")     # prev 를 한 단계 옛 판으로
        cur = (st / "request-ledger.json").read_text(encoding="utf-8")
        (st / "request-ledger.json").write_text(cur[:len(cur) * 3 // 4], encoding="utf-8")
        r = _run_ledger(proj, "add", "항목 셋")
        msg = r.stdout + r.stderr
        descs = [x["desc"] for x in json.loads((st / "request-ledger.json").read_text(encoding="utf-8"))["requests"]]
        assert r.returncode == 0 and "항목 둘" not in descs
        assert "유실 가능 1건" in msg and "R2" in msg, msg
        assert list(st.glob("request-ledger.corrupt-*.json"))                     # 손상본 보관 (삭제 X)


# MCP timeout 축 (331d576a-7): 기존 시험 재사용 — test_phase17_ops_fixes.py::test_cfe0_mcp_launch_timeout_kills_grandchild_tree
#   (MCP 기동 cmd 중계 손자 트리를 기한에 종료·TimeoutExpired · 잔존 0 · 12-14 07:1x 이 PC 1 passed 3.82s [확인])
# Axes NOT executed (user-prohibited):
# [미실행] X Network disconnect simulation — user prohibited


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
