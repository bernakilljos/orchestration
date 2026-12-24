"""R375 dec173d3 (12-23 독립 판정 9f12eb40 잔여) — «같은 worker_id 만 보내고 token 생략하면 fencing 생략» 재현.

현재 계약(test_durable_residual_20261218:144 · test_idempotent_ids_ownership_20261218:119)은
«소유 worker 면 토큰 없이 완료 True» 이다 → 이 파일은 계약을 바꾸지 않고 결함만 고정한다.
- test_stale_instance_with_old_token_rejected: 이미 지켜짐 (통과)
- test_stale_same_name_without_token_rejected: 결함 재현 (xfail strict · 계약 결정 뒤 고치면 XPASS→실패로 알려 줌)
"""
from __future__ import annotations

import importlib.util
import sqlite3
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import orch_names as _orch_names  # noqa: E402  (12-23 3490ba71: DB 파일 이름은 명칭 변환기 정본 · 물리 전환 뒤에도 같은 경로)


@pytest.fixture
def reclaimed(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("ts_dec1", LIB / "task_state.py")
    t = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(t)
    monkeypatch.setattr(t, "DB", tmp_path / _orch_names.state_db_filename())
    c = sqlite3.connect(t.DB)
    c.execute("CREATE TABLE tasks(task_id TEXT PRIMARY KEY, status TEXT, worker_id TEXT, locked_at INT, completed_at INT, retry_count INTEGER DEFAULT 0)")   # 정본 스키마의 retry_count 칸 (재claim 이력)
    c.execute("INSERT INTO tasks(task_id,status) VALUES('x','pending')")
    c.commit()
    assert t.update("x", "locked", "codex-1")
    old = c.execute("SELECT locked_at FROM tasks WHERE task_id='x'").fetchone()[0]
    c.execute("UPDATE tasks SET status='pending' WHERE task_id='x'")       # lease 만료 복구 (시험 임시 DB)
    c.commit()
    assert t.update("x", "locked", "codex-1")                            # 같은 이름 새 인스턴스가 재claim
    new = c.execute("SELECT locked_at FROM tasks WHERE task_id='x'").fetchone()[0]
    assert new > old
    return t, c, old


def test_stale_instance_with_old_token_rejected(reclaimed):
    t, c, old = reclaimed
    assert t.update("x", "completed", "codex-1", old) is False
    assert c.execute("SELECT status FROM tasks WHERE task_id='x'").fetchone()[0] == "locked"


# 12-23 수정: 같은 이름 재claim 이력(tasks.retry_count)이 있으면 토큰 생략 완료 거부 — xfail 해제 (첫 claim 의 토큰 생략 호환은 그대로)
def test_stale_same_name_without_token_rejected(reclaimed):
    t, c, _old = reclaimed
    assert t.update("x", "completed", "codex-1") is False
