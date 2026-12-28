"""R375 dec173d3 (12-23 독립 판정 잔여) — «같은 worker_id 만 보내고 token 생략하면 fencing 생략».

반례: 워커 A claim → lease 만료·재시도 복구 → 같은 worker_id 로 재claim(새 token) → 옛 실행이 token 없이 완료·실패 보고.
수정: 같은 이름 재claim 을 tasks.retry_count 에 세고, 그 이력이 있는 행은 토큰 생략 완료·실패를 거부.
기존 계약(첫 claim 의 토큰 생략 완료 · 앞 소유자를 모르는 재claim 뒤 새 소유자의 토큰 생략 완료)은 그대로.

역검증: DEC173D3_TASK_STATE=<옛 task_state.py 경로> 로 돌리면 옛 판을 싣는다 (없으면 현재 판).
"""
from __future__ import annotations

import importlib.util
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
SRC = Path(os.environ.get("DEC173D3_TASK_STATE") or (LIB / "task_state.py"))
sys.path.insert(0, str(LIB))
import orch_names as _orch_names  # noqa: E402  (12-25 9bb9e8c3: DB 파일 이름은 명칭 변환기 정본 · 형제 시험 test_dec173d3_same_name_reclaim 과 같은 방식)

REAL = ("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, task_file TEXT NOT NULL, ai_assigned TEXT, worker_id TEXT, "
        "status TEXT NOT NULL, locked_at INTEGER, locked_until INTEGER, created_at INTEGER NOT NULL, "
        "completed_at INTEGER, retry_count INTEGER DEFAULT 0)")      # state_db 정본 스키마의 tasks 칸
OLD_SCHEMA = "CREATE TABLE tasks (task_id TEXT PRIMARY KEY, status TEXT, worker_id TEXT, locked_at INT, completed_at INT)"

RESET_KEEP = "UPDATE tasks SET status='pending', completed_at=NULL WHERE task_id='t'"        # supervisor._reset_tasks_for_retry 형 (worker_id 남음)
RESET_NULL = "UPDATE tasks SET worker_id=NULL, status='pending' WHERE task_id='t' AND status='locked'"   # state_db.expire_stale_locks 형


def _mk(tmp_path, monkeypatch, schema=REAL):
    spec = importlib.util.spec_from_file_location("ts_dec1_tok", SRC)
    t = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(t)
    db = tmp_path / _orch_names.state_db_filename()
    monkeypatch.setattr(t, "DB", db)
    c = sqlite3.connect(str(db), isolation_level=None)
    c.execute(schema)
    if schema == REAL:
        c.execute("INSERT INTO tasks(task_id,task_file,status,created_at) VALUES('t','f','pending',1)")
    else:
        c.execute("INSERT INTO tasks(task_id,status) VALUES('t','pending')")
    return t, c


def _row(c):
    return c.execute("SELECT status, worker_id, locked_at FROM tasks WHERE task_id='t'").fetchone()


def _reclaim(t, c, reset, w1="codex-1", w2="codex-1"):
    assert t.update("t", "locked", w1)
    old = _row(c)[2]
    c.execute(reset)
    assert t.update("t", "locked", w2)
    new = _row(c)[2]
    assert new > old
    return old, new


@pytest.mark.parametrize("final", ["completed", "failed"])
def test_same_name_reclaim_then_token_omitted_is_rejected(tmp_path, monkeypatch, final):
    t, c = _mk(tmp_path, monkeypatch)
    _old, new = _reclaim(t, c, RESET_KEEP)
    assert t.update("t", final, "codex-1") is False                    # 옛 실행의 토큰 없는 보고 = 거부
    assert _row(c)[0] == "locked"
    assert t.update("t", final, "codex-1", "") is False                # 배치가 토큰을 못 읽어 빈 값으로 넘긴 경우도 같음
    assert t.update("t", final, "codex-1", new) is True                # 현재 소유자는 토큰으로 끝낸다
    assert _row(c)[0] == final


def test_same_name_reclaim_old_token_still_rejected_and_new_accepted(tmp_path, monkeypatch):
    t, c = _mk(tmp_path, monkeypatch)
    old, new = _reclaim(t, c, RESET_KEEP)
    assert t.update("t", "completed", "codex-1", old) is False
    assert t.update("t", "completed", "codex-1", new) is True


def test_unknown_owner_reclaim_then_argless_completion_is_rejected(tmp_path, monkeypatch):
    """소유자 미지정('unknown') 끼리 재claim — 인자 없는 옛 실행의 완료도 거부 · 토큰으로만 끝난다."""
    t, c = _mk(tmp_path, monkeypatch)
    _old, new = _reclaim(t, c, RESET_KEEP, w1="", w2="")
    assert t.update("t", "completed") is False
    assert t.update("t", "failed") is False
    assert _row(c)[0] == "locked"
    assert t.update("t", "completed", "unknown", new) is True


def test_cli_stale_run_without_token_does_not_complete(tmp_path):
    """실제 CLI (워커 배치가 부르는 경로 · CLAUDE_PROJECT_DIR 임시 폴더 — 운영 DB 미접촉)."""
    proj = tmp_path / "proj"
    (proj / ".claude" / "state").mkdir(parents=True)
    db = proj / ".claude" / "state" / _orch_names.state_db_filename()
    c = sqlite3.connect(str(db), isolation_level=None)
    c.execute(REAL)
    c.execute("INSERT INTO tasks(task_id,task_file,status,created_at) VALUES('t','f','pending',1)")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}

    def cli(*a):
        return subprocess.run([sys.executable, str(SRC), "update", "t", *a], env=env,
                              capture_output=True, text=True, timeout=60).stdout.strip()

    tok1 = cli("locked", "codex-1")
    c.execute(RESET_KEEP)
    tok2 = cli("locked", "codex-1")
    assert int(tok2) > int(tok1)
    cli("completed", "codex-1")                                         # 옛 실행: 토큰 없음
    assert _row(c)[0] == "locked"
    cli("failed", "codex-1", tok1)                                      # 옛 실행: 옛 토큰
    assert _row(c)[0] == "locked"
    cli("completed", "codex-1", tok2)
    assert _row(c)[0] == "completed"


@pytest.mark.parametrize("final", ["completed", "failed"])
@pytest.mark.parametrize("name", ["codex-1", ""])
def test_same_name_reclaim_after_owner_cleared_rejects_token_omitted(tmp_path, monkeypatch, final, name):
    """402f0735 재현: worker_id=NULL·pending 이 된 뒤 같은 이름이 재claim → 옛 실행의 토큰 없는 완료·실패 거부 · 새 토큰은 성공."""
    t, c = _mk(tmp_path, monkeypatch)
    old, new = _reclaim(t, c, RESET_NULL, w1=name, w2=name)
    who = name or "unknown"
    assert [t.update("t", final, name), t.update("t", final, who, old), _row(c)[0]] == [False, False, "locked"]
    assert t.update("t", final, who, new) is True


def test_same_name_after_other_owner_in_between_is_still_recognized(tmp_path, monkeypatch):
    t, c = _mk(tmp_path, monkeypatch)
    _reclaim(t, c, RESET_NULL, w1="codex-1", w2="codex-2")
    c.execute(RESET_NULL)
    assert t.update("t", "locked", "codex-1") and t.update("t", "completed", "codex-1") is False


def test_failed_claim_leaves_no_name_history(tmp_path, monkeypatch):
    t, c = _mk(tmp_path, monkeypatch)
    assert t.update("t", "locked", "codex-1") and t.update("t", "locked", "codex-2") is False
    assert c.execute("SELECT worker_id FROM task_claim_names").fetchall() == [("codex-1",)]


def test_return_to_pending_needs_current_owner(tmp_path, monkeypatch):
    """3d2a1090: update(id, "pending") 이 소유자 확인 없이 실행 중·완료 작업을 되돌리던 것."""
    t, c = _mk(tmp_path, monkeypatch)
    assert t.update("t", "locked", "codex-1")
    tok = _row(c)[2]
    assert [t.update("t", "pending"), t.update("t", "pending", "codex-2", tok), t.update("t", "pending", "codex-1"),
            t.update("t", "pending", "codex-1", tok - 1), t.update("t", "pending", "codex-1", "x"), _row(c)[0]] == [False] * 5 + ["locked"]
    assert t.update("t", "pending", "codex-1", tok) is True
    assert t.update("t", "locked", "codex-1") and t.update("t", "failed", "codex-1", _row(c)[2])
    assert t.update("t", "pending") is True                             # 실패한 작업의 재대기는 종전대로
    assert t.update("t", "locked", "codex-1") and t.update("t", "completed", "codex-1", _row(c)[2])
    assert (t.update("t", "pending"), _row(c)[0]) == (False, "completed")


# ── 기존 계약 보존 (옛 판·새 판 모두 통과해야 함) ─────────────────────────────
def test_first_claim_token_omitted_still_completes(tmp_path, monkeypatch):
    t, c = _mk(tmp_path, monkeypatch)
    assert t.update("t", "locked", "w1") and t.update("t", "completed", "w1") is True


def test_reclaim_by_other_name_after_owner_cleared_keeps_token_omitted_compat(tmp_path, monkeypatch):
    """expire_stale_locks 형(worker_id NULL) 복구 뒤 다른 이름이 재claim — 새 소유자의 토큰 생략 완료는 기존대로 True,
    옛 이름의 늦은 완료는 이름 CAS 로 거부 (test_durable_residual_20261218 과 같은 계약)."""
    t, c = _mk(tmp_path, monkeypatch)
    _reclaim(t, c, RESET_NULL, w1="codex-1", w2="codex-2")
    assert t.update("t", "completed", "codex-1") is False
    assert t.update("t", "completed", "codex-2") is True


def test_argless_legacy_on_unowned_first_claim_and_non_locked_rows_unchanged(tmp_path, monkeypatch):
    t, c = _mk(tmp_path, monkeypatch)
    assert t.update("t", "failed") is True                              # pending 행의 인자 없는 호출 = 종전대로
    c.execute("UPDATE tasks SET status='pending' WHERE task_id='t'")
    assert t.update("t", "locked") and t.update("t", "completed") is True


# ── 명시 상태 ────────────────────────────────────────────────────────────────
def test_fence_state_names_each_case(tmp_path, monkeypatch):
    t, c = _mk(tmp_path, monkeypatch)
    assert t.fence_state("none") == "missing"
    assert t.update("t", "locked", "codex-1") and t.fence_state("t") == "legacy"
    c.execute(RESET_NULL)
    assert t.update("t", "locked", "codex-1") and t.fence_state("t") == "token_required"   # 12-28 402f0735: 소유자가 지워져도 같은 이름 재claim 은 센다
    c.execute(RESET_KEEP)
    assert t.update("t", "locked", "codex-1") and t.fence_state("t") == "token_required"


def test_schema_without_reclaim_column_is_reported_unknown_and_keeps_old_behaviour(tmp_path, monkeypatch):
    """retry_count 칸이 없는 옛 표: 이력을 적을 곳이 없다 → unknown 으로 드러내고 종전 동작 (claim·완료가 깨지지 않음)."""
    t, c = _mk(tmp_path, monkeypatch, OLD_SCHEMA)
    old, new = _reclaim(t, c, RESET_KEEP)
    assert t.fence_state("t") == "unknown"
    assert t.update("t", "completed", "codex-1", old) is False          # 토큰 fencing 은 그대로
    assert t.update("t", "completed", "codex-1", new) is True


def test_running_row_is_not_returned_to_pending_without_owner(tmp_path, monkeypatch):
    """12-28 설계 검증 결함 10: 실행 중(running) 행도 소유자 없이 되돌리지 않는다 (locked 와 같은 조건)."""
    t, c = _mk(tmp_path, monkeypatch)
    c.execute("UPDATE tasks SET status='running', worker_id='codex-1' WHERE task_id='t'")
    c.commit()
    assert (t.update("t", "pending"), _row(c)[0]) == (False, "running")
