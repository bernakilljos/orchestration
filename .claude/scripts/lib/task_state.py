"""task_state.py — 2026-10-26 P1-1 완결용 상태머신 helper.

워커 .bat (codex-auto·gemini-auto·haiku-auto) 가 task pick-up / 완료 / 실패 시 호출.
orca.db.tasks 테이블 상태 전환: pending → locked → completed / failed.

사용:
  python task_state.py update <task_id> locked [worker_id]
  python task_state.py update <task_id> completed [worker_id]   # worker_id 를 주면 소유 worker 만 성공 (CAS) · 없으면 소유자 없는 locked·비 locked 만 (12-19 dec173d3)
  python task_state.py update <task_id> failed [worker_id]
  (12-23 dec173d3: 같은 worker 이름으로 재claim 된 적 있는 작업은 토큰 생략 완료·실패 거부 — 첫 claim 만 토큰 생략 호환 · fence_state())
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


def _has_reclaim_col(c) -> bool:
    """tasks.retry_count (state_db 정본 스키마) 가 있는가 — 없으면 같은 이름 재claim 을 기록할 곳이 없다 (fence_state = unknown)."""
    return any(r[1] == "retry_count" for r in c.execute("PRAGMA table_info(tasks)"))


# 12-28 dec173d3 (402f0735 정정): 앞 소유자를 지운(worker_id NULL · expire_stale_locks 형) 뒤 같은 이름이 다시 claim 하면 tasks 행만으로는
#   같은 이름인지 알 수 없어 옛 실행의 토큰 없는 완료가 통과했다 → claim 한 이름을 따로 남긴다 (다른 이름이 이어받은 행의 토큰 생략 호환은 그대로).
#   | 만드는 시점 | 정상 | 예외 | 강제 종료 | 다음 실행이 보는 것 |
#   | claim 과 같은 트랜잭션 | (작업, 이름) 1줄 유지 | claim 과 함께 취소 | claim 과 함께 취소 | 줄이 있으면 같은 이름 재claim → 토큰 필수 |
_CLAIM_NAMES = "CREATE TABLE IF NOT EXISTS task_claim_names (task_id TEXT NOT NULL, worker_id TEXT NOT NULL, PRIMARY KEY (task_id, worker_id))"


def fence_state(task_id: str) -> str:
    """토큰 없는 완료·실패가 이 행에서 통하는지의 근거를 명시 상태로 (읽기 전용 · R375 dec173d3 12-23).
    token_required = 같은 이름 재claim 이력 있음 · legacy = 이력 없음(앞 소유자 모름 포함 · 토큰 생략 호환)
    unknown = retry_count 칸 없는 옛 스키마(이력을 알 수 없음 · 종전 동작) · missing = DB·행 없음"""
    if not DB.exists() or not task_id:
        return "missing"
    try:
        with sqlite3.connect(str(DB)) as c:
            if not _has_reclaim_col(c):
                return "unknown" if c.execute("SELECT 1 FROM tasks WHERE task_id=?", (task_id,)).fetchone() else "missing"
            r = c.execute("SELECT COALESCE(retry_count, 0) FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            return "missing" if not r else ("token_required" if r[0] > 0 else "legacy")
    except Exception:
        return "missing"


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
                # 2026-12-23 dec173d3 잔여: 같은 worker 이름의 재claim(앞 claim 흔적 locked_at 있음 + 남아 있는 worker_id 가 같음)을
                #   retry_count 에 센다 → 그 뒤 토큰 없는 완료·실패는 거부 (옛 실행과 새 실행을 이름만으로 구분 못 함).
                #   앞 소유자가 지워진 재claim(worker_id NULL)은 이름 이력(task_claim_names)으로 같은 이름만 센다 · 다른 이름 = 기존 호환
                named = _has_reclaim_col(c)
                if named:
                    c.execute(_CLAIM_NAMES)
                bump = (", retry_count=COALESCE(retry_count, 0) + "
                        "(CASE WHEN (locked_at IS NOT NULL AND worker_id=?) OR EXISTS (SELECT 1 FROM task_claim_names n "
                        "WHERE n.task_id=tasks.task_id AND n.worker_id=?) THEN 1 ELSE 0 END) ") if named else " "
                wid = worker_id or "unknown"
                cur = c.execute(
                    "UPDATE tasks SET status=?, worker_id=?, "
                    "locked_at=MAX(?, COALESCE(locked_at, 0) + 1)" + bump +
                    "WHERE task_id=? AND status='pending'",
                    (status, wid, now) + ((wid, wid) if named else ()) + (task_id,),
                )
                if named and cur.rowcount > 0:
                    c.execute("INSERT OR IGNORE INTO task_claim_names (task_id, worker_id) VALUES (?, ?)", (task_id, wid))
                return cur.rowcount > 0
            elif status in ("completed", "failed") and worker_id:
                # 2026-12-18 R375: 소유 worker CAS — 남이 claim 한 작업을 completed/failed 로 바꾸지 못함 (locked 상태 + 같은 worker 만)
                sql = ("UPDATE tasks SET status=?, completed_at=? "
                       "WHERE task_id=? AND status='locked' AND worker_id=?")
                args = [status, now, task_id, worker_id]
                if claim_token not in (None, ""):      # fencing: 이번 claim 의 토큰이 아니면 (lease 만료 뒤 재claim) 거부
                    sql += " AND locked_at=?"
                    args.append(int(claim_token))
                elif _has_reclaim_col(c):              # 12-23 dec173d3: 토큰 생략은 같은 이름 재claim 이력이 없는 행만 (첫 claim 호환)
                    sql += " AND COALESCE(retry_count, 0)=0"
                cur = c.execute(sql, args)
                return cur.rowcount > 0
            elif status in ("completed", "failed"):
                # 인자 없는 기존 호출 호환 · 단 이미 completed 인 작업을 늦은 호출이 되돌리거나 완료 시각을 덮지 않는다
                # 2026-12-19 R375 dec173d3 (검토 판정 6118651d): 명시적 소유자가 claim 한 locked 행은 토큰·worker 없는
                #   완료·실패를 거부 — 호환은 소유자 없음이 입증된 locked(worker_id 빈 값·NULL·claim 때 worker 미지정 'unknown')
                #   와 locked 가 아닌 행(pending·failed 등)만. 생산 호출부(codex/gemini/haiku-auto)는 모두 worker+토큰 전달.
                #   12-23: 소유자 미지정('unknown') 끼리 재claim 한 행도 옛 실행과 구분 불가 → 재claim 이력 없는 locked 만 호환
                #   (그 행은 `completed unknown <claim_token>` 으로 끝낸다)
                fence = " AND COALESCE(retry_count, 0)=0" if _has_reclaim_col(c) else ""
                cur = c.execute(
                    "UPDATE tasks SET status=?, completed_at=? WHERE task_id=? AND status!='completed' "
                    "AND (status!='locked' OR (COALESCE(worker_id, '') IN ('', 'unknown')" + fence + "))",
                    (status, now, task_id),
                )
                return cur.rowcount > 0
            else:
                # 12-28 dec173d3 (3d2a1090): pending 등으로 되돌리기가 소유자 확인 없이 남의 실행 중·완료 작업을 덮던 것 →
                #   실행 중(locked)은 이번 claim 의 worker+토큰이 맞을 때만 · completed 는 되돌리지 않음 · 그 밖의 행은 종전대로
                try:
                    tok = int(claim_token) if claim_token not in (None, "") else -1
                except (TypeError, ValueError):
                    tok = -1
                cur = c.execute(
                    "UPDATE tasks SET status=? WHERE task_id=? AND status!='completed' "
                    "AND (status NOT IN ('locked', 'running') OR (worker_id=? AND locked_at=?))",
                    (status, task_id, worker_id or None, tok),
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
