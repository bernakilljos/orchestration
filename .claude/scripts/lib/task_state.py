"""task_state.py — 2026-10-26 P1-1 완결용 상태머신 helper.

워커 .bat (codex-auto·gemini-auto·haiku-auto) 가 task pick-up / 완료 / 실패 시 호출.
orca.db.tasks 테이블 상태 전환: pending → locked → completed / failed.

사용:
  python task_state.py update <task_id> locked [worker_id]
  python task_state.py update <task_id> completed [worker_id]   # worker_id 를 주면 소유 worker 만 성공 (CAS) · 없으면 소유자 없는 locked·비 locked 만 (12-19 dec173d3)
  python task_state.py update <task_id> failed [worker_id]
  python task_state.py update <task_id> completed <worker_id> <claim_token>   # 2026-12-18 fencing: claim 때의 locked_at 과 같을 때만
  (locked 성공 시 claim_token(=locked_at) 을 stdout 에 한 줄 출력 · 매 재claim 마다 단조 증가 ·
   행이 있는데 claim 못 하면 rc 3 = 실행하지 말 것 · 워커 배치 3개는 이 토큰을 completed/failed 에 넘긴다)

best-effort: DB 없거나 UPDATE 실패해도 silently return (워커 자체는 방해 X).
"""
from __future__ import annotations
import sys
import os
import sqlite3
import time
from pathlib import Path
try:
    from . import orch_names as _orch_names
except ImportError:
    import os as _os_on, sys as _sys_on
    _sys_on.path.insert(0, _os_on.path.dirname(_os_on.path.abspath(__file__)))
    try:
      import orch_names as _orch_names
    except ImportError:  # 단독 사본(orch_names.py 없이 복사) — 정본 lib/orch_names 와 같은 값 (R375 1c068c37)
      class _orch_names:
        @staticmethod
        def state_db_filename():
          return "orca.db"
        @staticmethod
        def state_db_path(root):
          from pathlib import Path as _P
          return _P(root) / ".claude" / "state" / _orch_names.state_db_filename()

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[3])
DB = _orch_names.state_db_path(ROOT)


def update(task_id: str, status: str, worker_id: str = "", claim_token=None) -> bool:
    """Returns True if row affected, False if no-op or error.
    2026-10-26 CAS: locked 는 pending 상태에서만 성공 (race condition 방지)."""
    if not DB.exists() or not task_id:
        return False
    now = int(time.time())
    try:
        with sqlite3.connect(str(DB)) as c:
            if status == "locked":
                # CAS (compare-and-swap): pending → locked 만 허용 · 이미 locked/completed 면 no-op
                # 2026-12-18 fencing: 재claim 마다 locked_at 이 엄격히 증가 (같은 초·같은 worker 이름의 재claim 도 옛 claim 과 구분)
                cur = c.execute(
                    "UPDATE tasks SET status=?, worker_id=?, "
                    "locked_at=MAX(?, COALESCE(locked_at, 0) + 1) "
                    "WHERE task_id=? AND status='pending'",
                    (status, worker_id or "unknown", now, task_id),
                )
                return cur.rowcount > 0
            elif status in ("completed", "failed") and worker_id:
                # 2026-12-18 R375: 소유 worker CAS — 남이 claim 한 작업을 completed/failed 로 바꾸지 못함 (locked 상태 + 같은 worker 만)
                sql = ("UPDATE tasks SET status=?, completed_at=? "
                       "WHERE task_id=? AND status='locked' AND worker_id=?")
                args = [status, now, task_id, worker_id]
                if claim_token not in (None, ""):      # fencing: 이번 claim 의 토큰이 아니면 (lease 만료 뒤 재claim) 거부
                    sql += " AND locked_at=?"
                    args.append(int(claim_token))
                cur = c.execute(sql, args)
                return cur.rowcount > 0
            elif status in ("completed", "failed"):
                # 인자 없는 기존 호출 호환 · 단 이미 completed 인 작업을 늦은 호출이 되돌리거나 완료 시각을 덮지 않는다
                # 2026-12-19 R375 dec173d3 (검토 판정 6118651d): 명시적 소유자가 claim 한 locked 행은 토큰·worker 없는
                #   완료·실패를 거부 — 호환은 소유자 없음이 입증된 locked(worker_id 빈 값·NULL·claim 때 worker 미지정 'unknown')
                #   와 locked 가 아닌 행(pending·failed 등)만. 생산 호출부(codex/gemini/haiku-auto)는 모두 worker+토큰 전달.
                cur = c.execute(
                    "UPDATE tasks SET status=?, completed_at=? WHERE task_id=? AND status!='completed' "
                    "AND (status!='locked' OR COALESCE(worker_id, '') IN ('', 'unknown'))",
                    (status, now, task_id),
                )
                return cur.rowcount > 0
            else:
                cur = c.execute(
                    "UPDATE tasks SET status=? WHERE task_id=?",
                    (status, task_id),
                )
                return cur.rowcount > 0
    except Exception:
        return False


if __name__ == "__main__":
    if len(sys.argv) < 4:
        sys.exit(0)  # best-effort — silent
    cmd = sys.argv[1]
    task_id = sys.argv[2]
    status = sys.argv[3]
    worker_id = sys.argv[4] if len(sys.argv) > 4 else ""
    token = sys.argv[5] if len(sys.argv) > 5 else None
    if cmd == "update":
        ok = update(task_id, status, worker_id, token)
        if ok and status == "locked":
            try:
                with sqlite3.connect(str(DB)) as _c:
                    _r = _c.execute("SELECT locked_at FROM tasks WHERE task_id=?", (task_id,)).fetchone()
                print(_r[0] if _r else "")
            except Exception:
                pass
        elif not ok and status == "locked" and DB.exists():
            # 18b6beed 독립 판정(dec173d3): 워커 배치가 claim 결과를 버리고 실행하던 것 — DB 에 행이 있는데 pending 이 아니면
            # (다른 워커 소유·완료) rc 3 → 호출부가 실행하지 않는다. DB·행 없음은 rc 0 (종전 파일 잠금 흐름 · 토큰 없음)
            try:
                with sqlite3.connect(str(DB)) as _c:
                    if _c.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone():
                        sys.exit(3)
            except sqlite3.Error:
                pass
    sys.exit(0)
