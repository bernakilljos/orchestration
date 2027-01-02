"""supervisor.py — 2026-10-26 외부 AI 제안 Supervisor 모듈 scaffold.

Goal → Plan → Execute → Review → Repair 상태머신. 상위 감독 계층.

상태 전환:
  PENDING → PLANNING → RUNNING → VERIFIED (완료)
                               → REPAIRING → RUNNING (재시도)
                               → FAILED (한계 도달 · 승인 요청)

사용:
  python supervisor.py create "목표 설명" [--max-retry 3] [--timeout-h 24]
  python supervisor.py advance <goal_id> <new_status>
  python supervisor.py list [--status PENDING|RUNNING|VERIFIED|FAILED]
  python supervisor.py show <goal_id>

scaffold 수준:
- goals 테이블 신설 (ensure_schema idempotent)
- 상태 전환 CAS (잘못된 전환 거부)
- tasks 와 느슨한 연결 (goal_id 로 묶어서 조회)
- 자동 재계획·에이전트 할당은 다음 단계 (이번은 상태머신·DB·CLI 만)
"""
from __future__ import annotations
import contextlib
import sys
import os
import json
import sqlite3
import time
from pathlib import Path
from datetime import datetime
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

VALID_STATES = ("PENDING", "PLANNING", "RUNNING", "VERIFIED", "REPAIRING", "FAILED", "BLOCKED")

# 허용되는 상태 전환 (A → B)
# BLOCKED = 외부 의존 (사용자 승인·권한·계정) 대기 · 나머지 goal 은 계속 진행
ALLOWED_TRANSITIONS = {
    "PENDING":   {"PLANNING", "BLOCKED", "FAILED"},
    "PLANNING":  {"RUNNING", "BLOCKED", "FAILED"},
    "RUNNING":   {"VERIFIED", "REPAIRING", "BLOCKED", "FAILED"},
    "REPAIRING": {"RUNNING", "BLOCKED", "FAILED"},
    "BLOCKED":   {"PENDING", "PLANNING", "RUNNING", "FAILED"},  # 해제 시 복귀
    "VERIFIED":  set(),  # 종결
    "FAILED":    set(),  # 종결
}

# 미완 상태 (Stop hook 이 next-actions.md 재기록 트리거)
ACTIVE_STATES = {"PENDING", "PLANNING", "RUNNING", "REPAIRING", "BLOCKED"}


def ensure_schema() -> None:
    DB.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(DB)) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS goals (
          goal_id INTEGER PRIMARY KEY AUTOINCREMENT,
          description TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'PENDING',
          workflow_type TEXT DEFAULT 'GENERAL',
          source_ref TEXT,
          max_retry INTEGER DEFAULT 3,
          retry_count INTEGER DEFAULT 0,
          timeout_h INTEGER DEFAULT 24,
          created_at INTEGER NOT NULL,
          updated_at INTEGER NOT NULL,
          completed_at INTEGER,
          plan TEXT,
          result TEXT,
          failure_reason TEXT
        );
        CREATE INDEX IF NOT EXISTS idx_goals_status ON goals(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS goal_tasks (
          goal_id INTEGER NOT NULL,
          task_id TEXT NOT NULL,
          sequence INTEGER DEFAULT 0,
          PRIMARY KEY (goal_id, task_id),
          FOREIGN KEY (goal_id) REFERENCES goals(goal_id)
        );
        CREATE INDEX IF NOT EXISTS idx_goal_tasks_goal ON goal_tasks(goal_id, sequence);

        CREATE TABLE IF NOT EXISTS goal_transitions (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          goal_id INTEGER NOT NULL,
          from_status TEXT,
          to_status TEXT NOT NULL,
          reason TEXT,
          actor TEXT,
          ts INTEGER NOT NULL,
          FOREIGN KEY (goal_id) REFERENCES goals(goal_id)
        );
        CREATE INDEX IF NOT EXISTS idx_goal_trans ON goal_transitions(goal_id, ts);
        """)
        # 2026-10-26 외부 AI 설계 수용: workflow_type / source_ref 선확장 (기존 테이블)
        try:
            cols = [r[1] for r in c.execute("PRAGMA table_info(goals)").fetchall()]
            if "workflow_type" not in cols:
                c.execute("ALTER TABLE goals ADD COLUMN workflow_type TEXT DEFAULT 'GENERAL'")
            if "source_ref" not in cols:
                c.execute("ALTER TABLE goals ADD COLUMN source_ref TEXT")
            if "priority" not in cols:   # 2026-11-05 V1.1 A: 0=일반 · 1=긴급 (처리 순서만 · 안전 정책 무관)
                c.execute("ALTER TABLE goals ADD COLUMN priority INTEGER DEFAULT 0")
            # 컬럼 보장 후 index 생성
            c.execute("CREATE INDEX IF NOT EXISTS idx_goals_workflow ON goals(workflow_type, status)")
        except Exception:
            pass


def create_goal(description: str, max_retry: int = 3, timeout_h: int = 24,
                workflow_type: str = "GENERAL", source_ref: str = "", priority: int = 0, conn=None) -> int:
    """workflow_type: GENERAL (일반 목표) | REPAIR (재발 자동 해결 · Diagnose→Repair→Verify)
    source_ref: REPAIR 의 경우 rule_id · improvement_id 등 추적 ref.
    priority: 0=일반 · 1=긴급 — advance_all_pending 처리 순서에만 영향.
    conn: 호출자의 열린 트랜잭션에 함께 묶을 때만 (스키마 확인·commit·close 는 호출자 몫)."""
    if conn is None:
        ensure_schema()
    now = int(time.time())
    with (contextlib.nullcontext(conn) if conn is not None else sqlite3.connect(str(DB))) as c:
        cur = c.execute(
            "INSERT INTO goals (description, status, workflow_type, source_ref, "
            "max_retry, timeout_h, created_at, updated_at, priority) "
            "VALUES (?, 'PENDING', ?, ?, ?, ?, ?, ?, ?)",
            (description, workflow_type, source_ref, max_retry, timeout_h, now, now, priority)
        )
        goal_id = cur.lastrowid
        c.execute(
            "INSERT INTO goal_transitions (goal_id, from_status, to_status, reason, actor, ts) "
            "VALUES (?, NULL, 'PENDING', ?, 'supervisor', ?)",
            (goal_id, f"workflow={workflow_type}", now)
        )
    return goal_id


def create_repair_goal(rule_id: str, category: str, total_recurrences: int, snippet: str = "") -> int:
    """재발 자동 해결 전용 goal 생성 (recurrence-tracker 에서 호출).
    외부 AI 설계: REPAIR workflow = Diagnose → Repair → Verify."""
    desc = f"[REPAIR] 재발 자동 해결 · rule={rule_id} · category={category} · 총 {total_recurrences}회"
    if snippet:
        desc += f" · 샘플: {snippet[:80]}"
    return create_goal(
        description=desc,
        max_retry=3,
        timeout_h=12,  # REPAIR 는 짧게 (12h · GENERAL 24h 보다 보수적)
        workflow_type="REPAIR",
        source_ref=f"rule:{rule_id}"
    )


def advance(goal_id: int, to_status: str, reason: str = "", actor: str = "supervisor", owner_token=None) -> bool:
    """상태 전환 CAS. 허용 안 되는 전환은 거부.
    61차 P1 fencing: owner_token(문자열) 을 주면 같은 UPDATE 안에서 현재 상태·claim 소유 토큰이 그대로일 때만 바꾼다
    (lease 를 잃은 늦은 실행 결과가 새 소유자의 상태를 덮지 않음 · 소유 확인과 상태 갱신 사이 경합 제거)."""
    if to_status not in VALID_STATES:
        return False
    ensure_schema()
    now = int(time.time())
    with sqlite3.connect(str(DB)) as c:
        row = c.execute(
            "SELECT status, retry_count, max_retry FROM goals WHERE goal_id=?",
            (goal_id,)
        ).fetchone()
        if not row:
            return False
        current, retry, max_r = row
        if to_status not in ALLOWED_TRANSITIONS.get(current, set()):
            return False  # 잘못된 전환
        # REPAIRING → RUNNING 전환 시 retry_count 증가 · max 초과 시 FAILED 강제
        new_retry = retry
        if current == "REPAIRING" and to_status == "RUNNING":
            new_retry = retry + 1
            if new_retry > max_r:
                to_status = "FAILED"
                reason = reason + f" | retry limit ({max_r}) 초과"
        completed_at = now if to_status in ("VERIFIED", "FAILED") else None
        c.execute(
            "UPDATE goals SET status=?, retry_count=?, updated_at=?, "
            "completed_at=COALESCE(?, completed_at), "
            "failure_reason=CASE WHEN ?='FAILED' THEN ? ELSE failure_reason END "
            "WHERE goal_id=?" + (" AND status=? AND executor_claim_by=?" if isinstance(owner_token, str) and owner_token else ""),
            (to_status, new_retry, now, completed_at, to_status, reason, goal_id)
            + ((current, owner_token) if isinstance(owner_token, str) and owner_token else ())
        )
        if isinstance(owner_token, str) and owner_token and c.total_changes == 0:
            return False                                  # 소유 상실·상태 변경됨 → 전환 기록 안 함
        if to_status == "FAILED":
            # 12-23 R795 Q05: FAILED 는 종결(재실행 경로 없음)인데 미시작 하위 작업이 pending 으로 영구히 남아
            #   대기 적체로 집계됐다(실기록 46건 중 42건) → 같은 트랜잭션에서 그 goal 의 pending 만 cancelled 로 닫는다
            #   (시작·완료 작업·다른 goal 작업은 그대로 · tasks 표 없는 DB 는 전환만)
            try:
                # review1052 L3: goal_tasks PK = (goal_id, task_id) → 한 작업이 여러 goal 에 걸릴 수 있다 —
                #   아직 종결 안 된 다른 goal 이 같은 작업을 쓰면 닫지 않는다 (종결 goal 끼리만 공유면 닫음)
                c.execute(
                    "UPDATE tasks SET status='cancelled', completed_at=? WHERE status='pending' "
                    "AND task_id IN (SELECT task_id FROM goal_tasks WHERE goal_id=?) "
                    "AND task_id NOT IN (SELECT gt.task_id FROM goal_tasks gt JOIN goals g ON g.goal_id=gt.goal_id "
                    "WHERE gt.goal_id<>? AND g.status NOT IN ('VERIFIED','FAILED'))", (now, goal_id, goal_id))
            except sqlite3.OperationalError as e:
                # 2027-01-02 R795 검토: 모든 오류를 넘기면 디스크 가득(SQLite 가 거래를 스스로 되돌림) 때 goal 은 그대로인데
                #   전환 기록만 남고 성공을 돌려줬다 → 표가 없을 때만 넘기고 나머지는 올려 전환 전체를 되돌린다
                if "no such table: tasks" not in str(e):
                    raise
        c.execute(
            "INSERT INTO goal_transitions (goal_id, from_status, to_status, reason, actor, ts) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (goal_id, current, to_status, reason, actor, now)
        )
    return True


def _one_goal_db_error(e: sqlite3.Error) -> bool:
    """그 goal 만의 DB 오류인가 (제약 위반·SQL 오류). 디스크 가득·잠금·읽기 전용·입출력·손상, 그리고 번호를 모르는 오류는
    모든 goal 에 걸릴 수 있는 장애로 보고 False (2027-01-02 R795 961a1ddb)."""
    code = getattr(e, "sqlite_errorcode", None)
    return code is not None and (code & 0xFF) in (1, 19)          # SQLITE_ERROR · SQLITE_CONSTRAINT


def advance_all_pending(dry_run: bool = False, auto_execute: bool = True,
                        trigger_source: str = "") -> dict:
    """모든 미완료 goal 을 다음 상태로 자동 진행 + 실제 실행 (2026-10-27 사용자 지시 "무인 자율").
    trigger_source (2026-10-27 사용자 지시 "실행 주체 식별"): scheduler · stop_hook · manual · ""
      - goal source_ref 가 "scheduler_only:..." → trigger_source=scheduler 때만 처리 (격리)
      - Hook 전체 비활성화 X · 특정 goal 만 scheduler 전용
    PENDING → PLANNING → RUNNING → (auto_execute 시 execute_goal) → VERIFIED/REPAIRING.
    - 독립 goal 병렬 처리 · BLOCKED 는 skip · Timeout 초과 FAILED
    - REPAIR workflow: verify-improvement.py 자동 호출
    - GENERAL workflow + source_ref=verify: → 자동 verify
    - GENERAL workflow + goal_tasks (decompose 완료): auto_execute 시 execute_goal 호출
    - 중복 실행 방지: 원자적 claim (DB UPDATE WHERE rowcount)
    - 한 goal 만의 DB 오류는 errors 에 남기고 다음 goal 을 계속한다 · DB 전체 장애는 그대로 올려 이번 실행을 끝낸다
    """
    ensure_schema()
    advanced = {"PENDING": 0, "PLANNING": 0, "RUNNING": 0, "REPAIRING": 0, "FAILED": 0, "BLOCKED": 0}
    details = []
    errors = []          # 이번 실행에서 DB 오류로 진행하지 못한 goal (실패한 거래만 되돌려짐 · 앞서 커밋된 전환은 남음 · 다음 주기에 다시 시도)
    executed_goals = []  # auto_execute 실행 goal_id 목록
    skipped_scheduler_only = 0  # scheduler_only goal 가 trigger != scheduler 로 skip 된 수
    with sqlite3.connect(str(DB)) as c:
        # BLOCKED 는 외부 의존 대기 — 자동 진행 스킵 (다른 goal 은 계속)
        # 2026-11-05 V1.1 A: 긴급 goal 먼저 · 같은 등급은 등록순 (실행 중인 다른 goal 은 끊지 않음 · claim 그대로)
        rows = c.execute(
            "SELECT goal_id, status, workflow_type, source_ref, timeout_h, created_at, priority "
            "FROM goals WHERE status IN ('PENDING', 'PLANNING', 'RUNNING', 'REPAIRING') "
            "ORDER BY priority DESC, created_at"
        ).fetchall()
        blocked_repair = c.execute(
            "SELECT goal_id, source_ref FROM goals WHERE status='BLOCKED' AND workflow_type='REPAIR' "
            "AND source_ref LIKE 'rule:%'").fetchall()
    now = int(time.time())
    # R375 개선 1 (2026-12-01): 긴급 0/1 두 단계 정렬 → 동적 점수 재평가 (스키마 변경 없음 · 실행 중 goal 은 끊지 않음 = 순서만)
    #   점수 = 긴급 1000 + 대기 시간(시간당 10 · 상한 1500 → 오래 기다린 일반 goal 이 계속 밀리지 않음) + 사용자 질문 300 + 재발 수리 100
    #   의존 = source_ref 의 'after:<goal_id>' — 그 goal 이 끝나기(VERIFIED·FAILED) 전에는 이번 주기에서 건너뜀 (사유 기록)
    #   동점은 기존 순서(긴급 → 등록순) 유지 (안정 정렬)
    #   54차 검토: 의존은 after:N 여러 개 전부 · 선행 FAILED = 실행하지 않고 사람 판단(보류 사유) · 없는 goal = 보류 · 순환 = 보류
    with sqlite3.connect(str(DB)) as c:
        status_of = {r[0]: r[1] for r in c.execute("SELECT goal_id, status FROM goals")}
        refs = {r[0]: r[1] for r in c.execute("SELECT goal_id, source_ref FROM goals")}
    scored = []
    for row in rows:
        score, why = _queue_score(row, now)
        scored.append((score, why, row))
    scored.sort(key=lambda x: -x[0])
    rows = []
    for score, why, row in scored:
        block = _dependency_block(row[0], refs, status_of)
        if block:
            details.append({"goal_id": row[0], "action": f"skip({block})", "score": score})
            continue
        details.append({"goal_id": row[0], "action": "queue", "score": score, "why": why})
        rows.append(row)

    def _each(step, items) -> None:
        for item in items:
            try:
                step(*item)
            except sqlite3.Error as e:
                if not _one_goal_db_error(e):
                    if errors and hasattr(e, "add_note"):
                        e.add_note(f"DB 전체 장애로 중단: {e} · 앞서 실패한 goal: " + ", ".join(f"#{x['goal_id']} {x['error']}" for x in errors))
                    raise
                errors.append({"goal_id": item[0], "error": f"{type(e).__name__}: {e}"[:200]})
                details.append({"goal_id": item[0], "action": f"error({errors[-1]['error']})"})

    # R317: 해결 시험이 통과된 재발 REPAIR 는 대기(BLOCKED)에서 재개해 같은 주기에 VERIFIED (대기 중 12h 시간 초과로 버리지 않음)
    def _resume_repair(goal_id, source_ref) -> None:
        imp = _repair_rule_verdict(source_ref[len("rule:"):], goal_id)
        if imp and not dry_run and advance(goal_id, "RUNNING", f"개선 #{imp} 해결 시험 통과 → 재개", "supervisor:auto"):
            advance(goal_id, "VERIFIED", f"개선 #{imp} 해결 시험 통과 기록(VERIFIED) 확인", "supervisor:auto")
            details.append({"goal_id": goal_id, "from": "BLOCKED", "to": "VERIFIED", "improvement": imp})
    _each(_resume_repair, blocked_repair)

    def _advance_one(goal_id, status, wtype, source_ref, timeout_h, created_at, priority) -> None:
        nonlocal skipped_scheduler_only
        # 2026-10-27 trigger_source 격리 (사용자 지시 "실행 주체 식별 격리")
        if source_ref and source_ref.startswith("scheduler_only:"):
            if trigger_source != "scheduler":
                skipped_scheduler_only += 1
                return
        if timeout_h and (now - created_at) > timeout_h * 3600:
            if not dry_run:
                advance(goal_id, "FAILED", f"timeout {timeout_h}h 초과", "supervisor:auto")
            advanced["FAILED"] += 1
            details.append({"goal_id": goal_id, "action": "FAILED(timeout)"})
            return
        # 긴급 goal 은 이 주기 안에 RUNNING 까지 진행 → 아래 실행 분기로 (whitelist·승인 게이트·claim 은 execute_goal 그대로)
        while priority and not dry_run and status in ("PENDING", "PLANNING"):
            next_status = _next_status_hook(status, wtype, source_ref, goal_id, dry_run)
            advance(goal_id, next_status, f"urgent auto advance from {status}", "supervisor:auto")
            advanced[status] = advanced.get(status, 0) + 1
            details.append({"goal_id": goal_id, "from": status, "to": next_status, "urgent": True})
            status = next_status
        # 2026-10-30 Phase 12: self-heal 이벤트 진행 중인 REPAIRING goal 은 단순 재시도 X (heal-tick 이 처리)
        if status == "REPAIRING" and _heal_active(goal_id):
            details.append({"goal_id": goal_id, "action": "skip(self_heal_event_active)"})
            return
        next_status = _next_status_hook(status, wtype, source_ref, goal_id, dry_run)
        if next_status:
            if not dry_run:
                advance(goal_id, next_status,
                        _HOOK_REASON.pop(goal_id, "") or f"auto advance from {status}", "supervisor:auto")
            advanced[status] = advanced.get(status, 0) + 1
            details.append({"goal_id": goal_id, "from": status, "to": next_status})
            return
        # 2026-10-27 사용자 지시 "RUNNING 상태에서 execute 자동 호출"
        # GENERAL workflow + RUNNING + goal_tasks 있음 + auto_execute → execute_goal
        if status == "RUNNING" and wtype == "GENERAL" and auto_execute and not dry_run:
            tok = _should_auto_execute(goal_id)
            if tok:
                # 55차 검토: 실행 단위 토큰 명시 전달 · 실행 중 lease 갱신(죽으면 만료로 회수) · 끝난 뒤 소유 확인 후에만 상태 기록
                with _LeaseKeeper(goal_id, tok) as _lk:
                    exec_result = execute_goal(goal_id, owner_token=tok)   # 61차: task 마다 소유 확인 (상실 시 남은 task 중단)
                owned = _claim_owned(goal_id, tok, raise_db=True)   # DB 장애를 «소유 상실» 로 삼키지 않는다 (01-02)
                if _lk.lost or not owned:
                    details.append({"goal_id": goal_id, "action": "skip(claim 소유 상실 — 다른 실행자 소유 · 결과 상태 기록 안 함)"})
                    return
                executed_goals.append({"goal_id": goal_id, "executed": exec_result.get("executed", 0),
                                       "verified": exec_result.get("verified", 0),
                                       "failed": exec_result.get("failed", 0)})
                unavailable = [e for e in exec_result.get("sandbox_errors", []) if "task_id" in e]   # 반영 단계 오류(phase)는 작업을 건너뛴 것이 아니다 (182회차)
                if unavailable:      # sandbox 를 못 만들어 건너뛴 작업은 대기로 남는다 — 사유도 남겨야 왜 안 나아가는지 보인다 (01-03 180회차)
                    details.append({"goal_id": goal_id, "action": "skip(sandbox 사용 불가)",
                                    "sandbox_errors": unavailable})
                # 전체 task 중 모두 verified → Goal VERIFIED · 일부 실패 → REPAIRING
                total_tasks = _count_goal_tasks(goal_id)
                all_verified = _all_tasks_verified(goal_id)
                has_unverified = _any_task_unverified(goal_id)
                if exec_result.get("apply_failed"):
                    advance(goal_id, "REPAIRING", f"auto: 검증된 변경 반영 실패 ({exec_result['apply_failed']})", "supervisor:auto", owner_token=tok)
                    details.append({"goal_id": goal_id, "from": "RUNNING", "to": "REPAIRING",
                                    "apply_failed": exec_result["apply_failed"]})
                elif total_tasks > 0 and all_verified:
                    advance(goal_id, "VERIFIED", f"auto: all {total_tasks} tasks verified", "supervisor:auto", owner_token=tok)
                    details.append({"goal_id": goal_id, "from": "RUNNING", "to": "VERIFIED",
                                    "tasks": total_tasks})
                elif exec_result.get("failed", 0) > 0:
                    advance(goal_id, "REPAIRING", f"auto: {exec_result.get('failed')} tasks failed", "supervisor:auto", owner_token=tok)
                    details.append({"goal_id": goal_id, "from": "RUNNING", "to": "REPAIRING",
                                    "failed_tasks": exec_result.get("failed"),
                                    "self_heal": _heal_enqueue(goal_id)})
                elif has_unverified:
                    # cmd exit=0 but verify fail (NOT OK · Traceback 등) → REPAIRING
                    advance(goal_id, "REPAIRING", "auto: verify failed (fail-closed)", "supervisor:auto", owner_token=tok)
                    details.append({"goal_id": goal_id, "from": "RUNNING", "to": "REPAIRING",
                                    "reason": "verify_fail"})
                # claim 해제 — 다음 사이클 재사용 (실행 완료) · 이 실행의 토큰으로만
                _release_claim(goal_id, tok)
        # REPAIRING 자동 재시도 (사용자 지시 P1 "REPAIRING 전환만으로 완료 아님")
        if status == "REPAIRING" and wtype == "GENERAL" and auto_execute and not dry_run:
            retry, max_r = _get_retry_count(goal_id)
            if retry < max_r:
                # 다음 사이클: REPAIRING → RUNNING (retry_count++) · 재시도
                advance(goal_id, "RUNNING", f"auto repair retry {retry+1}/{max_r}", "supervisor:auto")
                details.append({"goal_id": goal_id, "from": "REPAIRING", "to": "RUNNING",
                                "retry": f"{retry+1}/{max_r}"})
                # tasks 를 pending 으로 reset (재실행 가능하도록)
                _reset_tasks_for_retry(goal_id)
            else:
                advance(goal_id, "FAILED", f"auto repair exhausted {retry}/{max_r}", "supervisor:auto")
                details.append({"goal_id": goal_id, "from": "REPAIRING", "to": "FAILED",
                                "reason": "repair_exhausted"})

    _each(_advance_one, rows)
    return {"advanced": advanced, "details": details, "errors": errors, "executed_goals": executed_goals,
            "skipped_scheduler_only": skipped_scheduler_only,
            "trigger_source": trigger_source or "unspecified",
            "timestamp": now}


def _wenv(name: str, default: float) -> float:
    """정책 가중치 — 유한한 0 이상 값만 (55차 검토: inf·nan 이 그대로 들어가 점수·굶주림 상한이 깨지던 것)."""
    import math
    try:
        v = float(os.environ.get(name, ""))
        return v if math.isfinite(v) and v >= 0 else default
    except ValueError:
        return default


# 54차 검토: 고정 가중치 → 환경 변수로 정책화 (기본값은 종전과 같음 · 운영 동작 변경 없음).
#   굶주림 상한: 일반 goal 은 대기 URGENT_W / AGING_PER_H 시간(기본 100시간)이 지나면 새로 들어오는 긴급 goal 보다 앞선다
#   (긴급 goal 도 같은 속도로 나이 들므로, 먼저 온 긴급은 계속 앞서지만 «새로 계속 유입되는» 긴급은 일반 goal 을 무한히 밀지 못함).
_AGING_PER_H = _wenv("SUPERVISOR_AGING_PER_H", 10)
_AGING_CAP = _wenv("SUPERVISOR_AGING_CAP", 1500)
_URGENT_W = _wenv("SUPERVISOR_URGENT_W", 1000)
_QUESTION_W = _wenv("SUPERVISOR_QUESTION_W", 300)
_REPAIR_W = _wenv("SUPERVISOR_REPAIR_W", 100)


def starvation_bound_h(worst: bool = True) -> float | None:
    """보너스 없는 일반 goal 이 «새로 유입되는» 긴급 goal 을 앞서기까지의 최대 대기(시간).
    55차 검토: 새 긴급 goal 이 사용자 질문·재발 수리 보너스까지 받으면 상한이 더 길다 →
    worst=True(기본) = (긴급 + 질문 + 수리) / 나이 가중치 · worst=False = 긴급만 비교.
    나이 가중치 0 이거나 나이 상한이 비교 점수 이하면 앞설 수 없음 = None (정직 표시)."""
    gap = _URGENT_W + ((_QUESTION_W + _REPAIR_W) if worst else 0)
    if _AGING_PER_H <= 0 or _AGING_CAP <= gap:
        return None
    return gap / _AGING_PER_H


def _queue_score(row, now: int) -> tuple:
    """(점수, 근거 문자열) — 설명 가능한 우선순위 (R375 개선 1). row = (goal_id, status, workflow_type, source_ref, timeout_h, created_at, priority)."""
    goal_id, status, wtype, source_ref, timeout_h, created_at, priority = row
    wait_h = max(0.0, (now - int(created_at or now)) / 3600.0)
    parts = []
    score = 0.0
    if priority:
        score += _URGENT_W
        parts.append(f"긴급 +{_URGENT_W}")
    aging = min(_AGING_CAP, wait_h * _AGING_PER_H)
    if aging:
        score += aging
        parts.append(f"대기 {wait_h:.1f}h +{aging:.0f}")
    if (source_ref or "").startswith("user:") or (wtype or "").upper() == "QUESTION":
        score += _QUESTION_W
        parts.append(f"사용자 질문 +{_QUESTION_W}")
    if (wtype or "").upper() == "REPAIR":
        score += _REPAIR_W
        parts.append(f"재발 수리 +{_REPAIR_W}")
    return round(score, 1), " · ".join(parts) or "기본"


def _depends_on(source_ref) -> int:
    """source_ref 의 'after:<goal_id>' 의존 표기 → goal_id (없으면 0)."""
    import re
    m = re.search(r"(?:^|[\s,;|])after:(\d+)", source_ref or "")
    return int(m.group(1)) if m else 0


def _depends_all(source_ref) -> list:
    """54차 검토: 'after:<id>' 전부 (중복 제거·순서 유지) — 종전 _depends_on 은 첫 번째만 봤다."""
    import re
    out = []
    for m in re.finditer(r"(?:^|[\s,;|])after:(\d+)", source_ref or ""):
        g = int(m.group(1))
        if g not in out:
            out.append(g)
    return out


def _dependency_block(goal_id: int, refs: dict, status_of: dict) -> str:
    """실행을 막는 의존 사유 (없으면 '') — 없는 goal · 순환 · 선행 실패 · 선행 미완료 (선행 VERIFIED 만 통과)."""
    deps = _depends_all(refs.get(goal_id))
    if not deps:
        return ""
    # 순환: goal_id 에서 의존을 따라가다 자신으로 돌아오면 순환 (방문 상한 = goal 수)
    stack, seen = list(deps), set()
    while stack:
        g = stack.pop()
        if g == goal_id:
            return "순환 의존 — 사람 판단 필요"
        if g in seen or g not in refs:
            continue
        seen.add(g)
        stack.extend(_depends_all(refs.get(g)))
    missing = [g for g in deps if g not in status_of]
    if missing:
        return "의존 goal %s 없음 — 사람 판단 필요" % ",".join(map(str, missing))
    failed = [g for g in deps if status_of.get(g) == "FAILED"]
    if failed:
        return "선행 goal %s 실패 — 자동 진행 안 함 · 사람 판단 필요" % ",".join(map(str, failed))
    pending = [g for g in deps if status_of.get(g) != "VERIFIED"]
    if pending:
        return "의존 goal %s 미완료" % ",".join(map(str, pending))
    return ""


def _heal_module():
    import importlib.util as _ilu
    p = ROOT / ".claude" / "scripts" / "lib" / "self_healing.py"
    spec = _ilu.spec_from_file_location("_self_healing", p)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _heal_active(goal_id: int) -> bool:
    try:
        return _heal_module().has_active_event(goal_id)
    except Exception:
        return False


def _heal_enqueue(goal_id: int) -> dict:
    """실패 이벤트 영속화만 (수정 실행은 scheduler heal-tick). opt-in 없으면 no-op."""
    try:
        return _heal_module().enqueue_failure_event(goal_id)
    except Exception as e:
        return {"enqueued": False, "error": str(e)[:120]}


def _try_claim_goal(goal_id: int, worker_id: str = "supervisor:auto", lease_s: int = 300) -> bool:
    """원자적 claim (2026-10-27 사용자 지시 "원자적 claim · lease · 만료 복구").
    goals 테이블에 executor_claim_by / executor_claim_at 추가 · UPDATE WHERE rowcount 로 race 방지.
    lease_s 초과 claim 은 stale 로 간주 · 다른 워커가 take-over 가능 (만료 복구).
    반환: 토큰(참) = claim 성공 · "" = 이미 다른 워커가 처리 중. DB 오류는 올린다 — "" 로 삼키면 잠금·읽기 전용 장애가
    «다른 워커가 처리 중» 으로 보여 advance-all 이 오류 없이 끝났다 (2027-01-02 R795 961a1ddb)."""
    import sqlite3 as _s
    import uuid as _uuid
    now = int(time.time())
    stale_cutoff = now - lease_s
    # 54차 검토: 소유 토큰 — 같은 worker_id 를 여러 프로세스가 써도 claim 마다 고유 (해제는 자기 토큰일 때만)
    token = "%s#%d-%s" % (worker_id, os.getpid(), _uuid.uuid4().hex[:10])
    with _s.connect(str(DB), timeout=10, isolation_level="IMMEDIATE") as c:
        # 컬럼 lazy add (idempotent)
        cols = [r[1] for r in c.execute("PRAGMA table_info(goals)").fetchall()]
        if "executor_claim_by" not in cols:
            c.execute("ALTER TABLE goals ADD COLUMN executor_claim_by TEXT")
        if "executor_claim_at" not in cols:
            c.execute("ALTER TABLE goals ADD COLUMN executor_claim_at INTEGER DEFAULT 0")
        # UPDATE WHERE claim 없음 또는 stale · rowcount 로 결과 확인
        cur = c.execute(
            "UPDATE goals SET executor_claim_by=?, executor_claim_at=? "
            "WHERE goal_id=? AND (executor_claim_by IS NULL OR executor_claim_by='' "
            "OR executor_claim_at < ?)",
            (token, now, goal_id, stale_cutoff)
        )
        return token if cur.rowcount == 1 else ""   # 55차: 토큰 자체를 반환 (참/거짓 의미는 종전과 같음 · 전역 보관 X)


def _release_claim(goal_id: int, token=None) -> bool:
    """실행 완료 후 claim 해제 — 자기 실행 토큰일 때만. 55차 검토: goal_id 별 전역 토큰을 꺼내 쓰던 것을 없앰
    (같은 프로세스에서 lease 만료 뒤 재claim 하면 이전 실행자가 새 토큰을 꺼내 새 claim 을 풀 수 있었다) →
    호출자가 받은 토큰을 명시해 넘긴다 · 문자열 토큰이 아니면(없음·시험 대역) 해제하지 않는다. 반환 = 실제 해제 여부."""
    import sqlite3 as _s
    if not isinstance(token, str) or not token:
        return False
    try:
        with _s.connect(str(DB), timeout=10) as c:
            cur = c.execute("UPDATE goals SET executor_claim_by=NULL, executor_claim_at=0 WHERE goal_id=? AND executor_claim_by=?",
                            (goal_id, token))
            return cur.rowcount == 1
    except Exception:
        return False


def _claim_owned(goal_id: int, token, raise_db: bool = False) -> bool:
    """이 실행 토큰이 아직 claim 을 소유하나 (결과 상태 기록 직전 확인). 문자열 토큰이 아니면(시험 대역 True) 소유로 본다 ·
    조회 실패 = 소유 아님 (결과를 기록하지 않음 = 안전 쪽) · raise_db = DB 오류를 올려 호출자가 장애로 처리."""
    import sqlite3 as _s
    if not isinstance(token, str):
        return bool(token)
    try:
        with _s.connect(str(DB), timeout=10) as c:
            r = c.execute("SELECT executor_claim_by FROM goals WHERE goal_id=?", (goal_id,)).fetchone()
            return bool(r) and r[0] == token
    except Exception:
        if raise_db:
            raise
        return False


def _renew_claim(goal_id: int, token) -> bool | None:
    """lease 갱신 — 자기 토큰일 때만 executor_claim_at 을 지금으로. False = 소유 상실 · None = DB 오류(모름)."""
    import sqlite3 as _s
    if not isinstance(token, str) or not token:
        return False
    try:
        with _s.connect(str(DB), timeout=10) as c:
            cur = c.execute("UPDATE goals SET executor_claim_at=? WHERE goal_id=? AND executor_claim_by=?",
                            (int(time.time()), goal_id, token))
            return cur.rowcount == 1
    except Exception:
        return None


class _LeaseKeeper:
    """실행하는 동안 lease 를 주기적으로 갱신 (기본 lease 300초의 1/3) — 실행 프로세스가 살아 있으면 만료되지 않고,
    죽으면 갱신이 멈춰 만료 → 다른 실행자가 회수 (55차 검토: 만료 뒤 이전 실행이 계속되는 중복 실행 위험)."""

    def __init__(self, goal_id: int, token, every: float | None = None):
        self.goal_id, self.token = goal_id, token
        self.every = every if every is not None else _wenv("SUPERVISOR_LEASE_RENEW_SEC", 100)
        self._stop = None
        self.renewed = 0
        self.lost = False

    def _run(self):
        while not self._stop.wait(self.every):
            ok = _renew_claim(self.goal_id, self.token)
            if ok:
                self.renewed += 1
            elif ok is not None:                # DB 오류는 상실이 아님 — 다음 주기에 다시 갱신, 실제 소유는 실행 뒤 확인이 판정 (01-02)
                self.lost = True
                return

    def __enter__(self):
        import threading
        if isinstance(self.token, str) and self.token and self.every > 0:
            self._stop = threading.Event()
            self._t = threading.Thread(target=self._run, daemon=True)
            self._t.start()
        return self

    def __exit__(self, *a):
        if self._stop is not None:
            self._stop.set()
            self._t.join(timeout=5)
        return False


def _should_auto_execute(goal_id: int):
    """원자적 claim 시도 · 성공 시 실행 토큰(참) · 실패 시 ""(다른 워커 처리 중) — 토큰은 해제·소유 확인에 명시 전달."""
    return _try_claim_goal(goal_id)


def _count_goal_tasks(goal_id: int) -> int:
    with sqlite3.connect(str(DB)) as c:
        return c.execute("SELECT COUNT(*) FROM goal_tasks WHERE goal_id=?", (goal_id,)).fetchone()[0]


def _all_tasks_verified(goal_id: int) -> bool:
    """goal 의 모든 task 가 completed 상태 (= execute_goal 에서 verified_flag=True)."""
    with sqlite3.connect(str(DB)) as c:
        rows = c.execute(
            "SELECT t.status FROM tasks t "
            "JOIN goal_tasks gt ON gt.task_id = t.task_id "
            "WHERE gt.goal_id = ?",
            (goal_id,)
        ).fetchall()
    if not rows:
        return False
    return all(r[0] == "completed" for r in rows)


def _any_task_unverified(goal_id: int) -> bool:
    """verify 실패 (executed_unverified) 또는 failed task 하나라도 있나."""
    with sqlite3.connect(str(DB)) as c:
        rows = c.execute(
            "SELECT t.status FROM tasks t "
            "JOIN goal_tasks gt ON gt.task_id = t.task_id "
            "WHERE gt.goal_id = ?",
            (goal_id,)
        ).fetchall()
    return any(r[0] in ("executed_unverified", "failed") for r in rows)


def _get_retry_count(goal_id: int) -> tuple:
    """(retry_count, max_retry) 반환."""
    with sqlite3.connect(str(DB)) as c:
        row = c.execute("SELECT retry_count, max_retry FROM goals WHERE goal_id=?",
                        (goal_id,)).fetchone()
    return (row[0] or 0, row[1] or 3) if row else (0, 3)


def _reset_tasks_for_retry(goal_id: int) -> None:
    """repair retry 시 goal 의 task 들을 pending 으로 reset."""
    with sqlite3.connect(str(DB)) as c:
        c.execute(
            "UPDATE tasks SET status='pending', completed_at=NULL "
            "WHERE task_id IN (SELECT task_id FROM goal_tasks WHERE goal_id=?)",
            (goal_id,)
        )


_HOOK_REASON: dict = {}   # goal_id → 판정 사유 (전이 기록에 남김 · 일반 문구 대신)


def _repair_rule_verdict(rule_id: str, goal_id: int):
    """재발 규칙 REPAIR 해결 판정 — 이 goal 을 만든 재발 기록(같은 규칙 · goal 생성 ±5초)에 연결된 개선이
    시험을 실제로 돌려 통과(VERIFIED · verified=1)했을 때만 인정.
    R318: 규칙 단위로 보면 같은 규칙의 다른 원인(예: 미반영 중 붙여넣기 오탐 해결)이 진짜 지적에서 생긴 goal 까지 통과시켰다.
    같은 원인이 재발하면 recurrence-tracker 가 verified=0 · REOPENED 로 내리므로 옛 통과는 남지 않는다."""
    try:
        with sqlite3.connect(str(DB)) as c:
            row = c.execute(
                "SELECT i.improvement_id FROM goals g "
                "JOIN recurrence_events e ON e.rule_id=? "
                " AND abs(CAST(strftime('%s', e.detected_at) AS INTEGER) - g.created_at) <= 5 "
                "JOIN recurrence_improvements i ON i.improvement_id=e.improvement_id "
                "WHERE g.goal_id=? AND i.status='VERIFIED' AND i.verified=1 "
                "ORDER BY i.improvement_id DESC LIMIT 1", (rule_id, goal_id)).fetchone()
        return row[0] if row else None
    except sqlite3.Error:
        return None


def _next_status_hook(status: str, workflow_type: str, source_ref: str,
                       goal_id: int, dry_run: bool):
    """현재 상태에서 다음 자동 전환 상태 결정 (훅 호출)."""
    if status == "PENDING":
        # 2026-10-27 사용자 지시 "사람 touch 없이 자연 실행만으로 VERIFIED"
        # PENDING → PLANNING 전환 시 CMD 마커 있으면 자동 decompose (사람 decompose-impl X)
        if workflow_type == "GENERAL" and not dry_run:
            try:
                g = show_goal(goal_id)
                desc = g.get("description") or "" if g else ""
                if _parse_markers(desc) and _count_goal_tasks(goal_id) == 0:
                    decompose_goal(goal_id)
            except sqlite3.Error:   # 01-02 160회차: 삼키면 작업 없는 RUNNING 으로 넘어가 시간 초과까지 멈춤 — PENDING 에 두고 다음 주기에 다시 분해
                raise
            except Exception:
                pass
        return "PLANNING"
    if status == "PLANNING":
        return "RUNNING"
    if status == "RUNNING":
        if workflow_type == "REPAIR":
            # R317 (실전 REPAIR 5건 0% 실측): 예전엔 verify-improvement.py 에 없는 인자(--source-ref)를 넘겨
            #   항상 exit 2 → REPAIRING ↔ RUNNING 왕복만 하다 재시도 상한 FAILED (수리 작업은 한 번도 안 돎).
            #   self-heal 수리 goal 도 Agent 수리 중에 이 판정이 끼어들어 복구 성공(e43·e52)을 FAILED 로 덮었다.
            sr = source_ref or ""
            if sr.startswith("rule:"):
                imp = _repair_rule_verdict(sr[len("rule:"):], goal_id)
                if imp:
                    _HOOK_REASON[goal_id] = f"개선 #{imp} 해결 시험 통과 기록(VERIFIED) 확인"
                    return "VERIFIED"
                _HOOK_REASON[goal_id] = ("근본 원인 확정·해결 시험 통과 기록 없음 — 재시도로 바뀌지 않으므로 대기 "
                                         "(recurrence-tracker root-cause → fix-result --test 통과 시 자동 재개)")
                return "BLOCKED"
            return None  # repair:orig_goal=… 은 self_healing 이 직접 상태를 옮긴다 (가로채지 않음)
        # GENERAL workflow: verify_target 자동 verify (2026-10-27 사용자 지적 "오검증 우회 경로" fix)
        # 지원 패턴 (3가지 · flag 단독은 더 이상 VERIFIED 로 자동 전환 X):
        #   verify:cmd:<shell_command>              — exit=0 요구 · stdout 비어있지 않아야 함
        #   verify:exit:<flag_path>:<min_lines>     — flag 파일 존재 + 최소 N 라인
        #   verify:test:<pytest_or_script>          — pytest/script 실행 exit=0 + "PASS"·"OK" 포함
        # 단순 flag 존재만 (verify:<path>) 은 UNSAFE_AUTOCOMPLETE 로 간주 — 로그만 남기고 전환 X
        if source_ref and source_ref.startswith("verify:"):
            try:
                import subprocess
                payload = source_ref[len("verify:"):]
                parts = payload.split(":", 1)
                verify_type = parts[0] if len(parts) > 1 else "flag"
                verify_arg = parts[1] if len(parts) > 1 else payload

                if verify_type == "cmd":
                    # 실행 결과로 판정 · exit=0 + stdout 길이 > 0
                    if dry_run:
                        return None
                    result = subprocess.run(
                        verify_arg, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                        cwd=str(ROOT),
                        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
                    )
                    if result.returncode == 0 and (result.stdout or "").strip():
                        return "VERIFIED"
                    return "REPAIRING"  # 실패 = 재시도 trigger

                if verify_type == "exit":
                    sub = verify_arg.rsplit(":", 1)
                    path_str = sub[0]
                    min_lines = int(sub[1]) if len(sub) > 1 and sub[1].isdigit() else 1
                    flag_path = ROOT / path_str
                    if not flag_path.exists():
                        return None  # 미생성 — 수동 대기
                    try:
                        n = sum(1 for _ in open(flag_path, "r", encoding="utf-8", errors="replace"))
                    except Exception:
                        return None
                    if n >= min_lines:
                        return "VERIFIED"
                    return None  # 라인 부족 — 수동 대기

                if verify_type == "test":
                    if dry_run:
                        return None
                    cmd = f"{sys.executable} {verify_arg}" if verify_arg.endswith(".py") else verify_arg
                    result = subprocess.run(
                        cmd, shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                        cwd=str(ROOT),
                        env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
                    )
                    # P0a-B: substring 검증 제거 (2026-10-28 CRITICAL #2 fix)
                    # 기존 '"PASS" in out or "OK" in out or "passed" in out' 은 혼재 반례 (FAILED but PASS) 오탐 가능
                    # _verify_output_passed() 재사용 (word boundary + fail-closed 금지 패턴 + pytest JSON 구조 검증)
                    if _verify_output_passed(result.stdout or "", result.stderr or "", result.returncode):
                        return "VERIFIED"
                    return "REPAIRING"

                # verify:<path> (flag 단독) — UNSAFE_AUTOCOMPLETE (사용자 지시 fix)
                # 자동 VERIFIED 금지 · 로그만 남김 (실제 테스트 증거 요구)
                return None  # 수동 대기
            except Exception:
                return None
        return None  # verify_target 없음 — 수동 대기
    if status == "REPAIRING":
        return "RUNNING"
    return None


# 2026-10-27 실 구현 — decompose + execute_goal
# 사용자 지시 "P1 작업 RUNNING 유지만 하지 말고 실제 실행 자동화 완성"

import re as _re

# 허용 명령 whitelist — 외부 설정 (P0a-E · 2026-10-28 하드코딩 감사 CRITICAL #5 fix)
# 기존 하드코딩 (예시용 Self-Healing prefix 포함) → .claude/config/approved-commands.json 외부화
# fail-closed: 파일 없거나 파싱 실패 시 빈 whitelist (모든 명령 차단)
def _load_allowed_prefixes() -> tuple:
    cfg = ROOT / ".claude" / "config" / "approved-commands.json"
    if not cfg.exists():
        return ()  # fail-closed
    try:
        with open(cfg, "r", encoding="utf-8") as f:
            data = json.load(f)
        prefixes = data.get("allowed_prefixes", [])
        if not isinstance(prefixes, list):
            return ()  # fail-closed
        return tuple(p for p in prefixes if isinstance(p, str) and p)
    except Exception:
        return ()  # fail-closed (파싱 오류)


_ALLOWED_CMD_PREFIXES = _load_allowed_prefixes()

def _is_allowed_cmd(cmd: str) -> bool:
    s = cmd.strip()
    for pfx in _ALLOWED_CMD_PREFIXES:
        if s.startswith(pfx):
            return True
    return False


def _check_approval_gate(cmd: str) -> dict:
    """P0 Approval Gate — supervisor/runner 자동 실행 경로에서도 승인 게이트 호출.

    2026-10-28 사용자 지시 (전수 감사 결과):
    "Runner/Scheduler/Supervisor 코드 안 approval-gate 호출 0건 · hook 경로만" 결함 fix.

    반환:
        {"blocked": True, "category": "...", "description": "..."} — 위험 패턴 감지, 실행 금지
        {"blocked": False} — 안전, 실행 허용
    """
    try:
        gate = ROOT / ".claude" / "scripts" / "approval-gate.py"
        if not gate.exists():
            return {"blocked": False, "reason": "gate_not_found"}
        import subprocess as _sp
        # sys.executable 우선 (supervisor 가 Python 으로 돌고 있으므로 가장 확실)
        # python-path.txt 캐시는 Unix 스타일 (/c/...) 경로일 수 있어 Windows subprocess 불가
        py = sys.executable
        # approval-gate.py 는 stdout 을 utf-8 로 고정 (approval-gate.py:224) → 같은 인코딩으로 읽는다.
        #   locale(cp949) 로 읽으면 디코드 실패로 stdout 이 비어 위험 명령도 blocked=False 가 됐다 (2026-11-06 · -X utf8 아닌 호출 경로)
        r = _sp.run([py, str(gate), "detect", cmd], capture_output=True, text=True, timeout=10,
                    encoding="utf-8", errors="replace")
        # approval-gate.py 는 match 시 exit code 10 반환 · 둘 다 stdout 파싱 필요
        out = (r.stdout or "").strip()
        matched = r.returncode == 10      # 게이트가 일치를 보고했는데 출력을 못 읽으면 통과시키지 않는다
        if not out or out in ("null", "{}", ""):
            return {"blocked": True, "category": "unknown", "reason": "gate matched but output empty"} if matched \
                else {"blocked": False}
        try:
            data = json.loads(out)
        except Exception:
            return {"blocked": True, "category": "unknown", "reason": "parse_error"} if matched \
                else {"blocked": False, "reason": "parse_error"}
        if data and data.get("category"):
            return {"blocked": True, "category": data.get("category"),
                    "description": data.get("description", ""),
                    "severity": data.get("severity", "high")}
        return {"blocked": False}
    except Exception as e:
        # fail-open (gate 자체 오류 시 whitelist 가 2차 방어선)
        return {"blocked": False, "reason": f"exception:{type(e).__name__}"}


def _parse_markers(description: str) -> list:
    """description 에서 [CMD: ...] [VERIFY: ...] [FIX: ...] [TEST: ...] 마커 추출.
    GENERAL workflow:
        [CMD: <명령>] [VERIFY: <검증>]
    REPAIR workflow (Self-Healing 2026-10-28 사용자 지시):
        [FIX: <수정 명령>] [TEST: <재검증 명령>]
        → fix 실행 후 test 실행 · test 통과 시 VERIFIED
    두 패턴 혼용 가능 (한 goal 안에 N 개 task).
    """
    tasks = []
    cmd_pattern = _re.compile(r"\[CMD:\s*([^\]]+)\](?:\s*\[VERIFY:\s*([^\]]+)\])?")
    fix_pattern = _re.compile(r"\[FIX:\s*([^\]]+)\](?:\s*\[TEST:\s*([^\]]+)\])?")
    for m in cmd_pattern.finditer(description):
        cmd = (m.group(1) or "").strip()
        verify = (m.group(2) or "").strip() or None
        if cmd:
            tasks.append({"kind": "cmd", "cmd": cmd, "verify": verify})
    for m in fix_pattern.finditer(description):
        fix = (m.group(1) or "").strip()
        test = (m.group(2) or "").strip() or None
        if fix:
            tasks.append({"kind": "fix", "cmd": fix, "verify": test})
    return tasks


def _parse_natural_language(description: str) -> list:
    """자연어 요청 분해 (2026-10-29 Phase 1-D).

    [CMD:] 마커 없을 때 fallback. 사용자 지시:
      - 추측으로 실행 X · 원문 보존
      - 특정 숫자·순서·모델 하드코딩 X
      - 각 Task 에 요구사항·목표·의존·검증계약·위험 수준 기록

    분해 전략:
      ① 번호 리스트 (1./2./- /*) 분리
      ② 명령형 문장 (해줘·수정·확인·조사·만들어·분석 등) 추출
      ③ 각 조각 = 'investigate' kind task (실행 명령 X · verify=UNKNOWN · risk=unknown)

    실행 가능 명령 (cmd) 는 자연어에서 **추출 X** — 추측 금지. 조사 kind 로 등재해
    사용자/다음 세션이 명시 승인 후 cmd/verify 추가.
    """
    import re as _re2
    tasks = []
    # ① 번호 리스트 분해
    lines = description.split('\n')
    numbered_items = []
    for line in lines:
        s = line.strip()
        if not s:
            continue
        # "1. foo" · "- foo" · "* foo"
        m = _re2.match(r'^(?:\d+\.|\-|\*|•)\s*(.+)$', s)
        if m:
            numbered_items.append(m.group(1).strip())
    # ② 번호 없으면 명령형 문장 매칭
    if not numbered_items:
        # 명령형 동사 (한국어·영어)
        verb_pat = _re2.compile(
            r'[^.!?\n]{3,200}(해줘|해라|해\s|만들어|수정|확인|조사|분석|추가|구현|검증|리뷰|테스트|배포)[^.!?\n]{0,100}[.!?]?',
            _re2.IGNORECASE,
        )
        for m in verb_pat.finditer(description):
            sentence = m.group(0).strip()
            if 10 <= len(sentence) <= 300:
                numbered_items.append(sentence)
    # ③ 그래도 없으면 전체를 1개 investigate task 로
    if not numbered_items:
        text = description.strip()
        if text:
            numbered_items = [text[:300]]

    # 2026-10-29 Phase 1-D 개선 (R53): risk 로직 "그외=low" 제거 · UNKNOWN 별도 분리.
    #
    # 사용자 지적 (a3750e0 후속):
    #   "low = 그 외 규칙은 위험. 위험 키워드가 발견되지 않았다는 이유만으로 안전하다고 판단 X.
    #    unknown 을 별도 상태로 두고, 실제 도구·명령·대상 환경까지 포함해 위험도를 판정해야."
    #   "commit·push·수정 단어만 포함 → 무조건 medium 처리도 너무 단순"
    #
    # 수정 원칙:
    #   - 어휘 매칭 X → unknown (not low)
    #   - 조사·분석 명시 어휘 매칭 → low (조사 작업)
    #   - 수정·배포 어휘 매칭 → medium (실행 영향)
    #   - 삭제·프로덕션 어휘 매칭 → high (비가역)
    #   - UNKNOWN → LOW 자동 변환 금지
    #   - UNKNOWN 은 approval 필요 (안전 default)
    #   - 실제 cmd·파일·권한 평가는 cmd 추출 단계 (다음 세션 Phase 1-D 완성)
    import re as _re3
    _risk_hints = {
        "high": _re3.compile(r"(삭제|제거|포맷|초기화|revoke|disable|drop\s+table|rm\s+-rf|force\s+push|프로덕션|production)", _re3.IGNORECASE),
        "medium": _re3.compile(r"(수정|변경|생성|배포|install|deploy|commit|push|publish|migration)", _re3.IGNORECASE),
        "low": _re3.compile(r"(조사|분석|확인|점검|스캔|검사|읽|읽기|조회|탐색|파악|이해|리포트|보고)", _re3.IGNORECASE),
    }
    for item in numbered_items:
        risk = "unknown"  # default: 어휘 매칭 X → unknown (not low)
        for level in ("high", "medium", "low"):  # 우선순위: high > medium > low
            if _risk_hints[level].search(item):
                risk = level
                break
        # approval 분기:
        #   low (명시 조사) = 자동 허용
        #   medium/high (명시 위험) = 승인 필요
        #   unknown (판정 불가) = 승인 필요 (안전 default · 사용자 명시 "UNKNOWN→LOW 자동 변환 X")
        tasks.append({
            "kind": "investigate",
            "desc": item,
            "cmd": None,
            "verify": None,
            "risk": risk,
            "requires_user_approval": (risk != "low"),  # low 만 자동 허용 · unknown 포함 승인
            "risk_evaluation_note": (
                "어휘 매칭 기반 · 실제 cmd/파일/권한 평가는 cmd 추출 단계에서 재평가 필요"
                if risk == "unknown" else None
            ),
        })
    return tasks


def decompose_goal(goal_id: int) -> dict:
    """description 파싱 → tasks·goal_tasks 등록.

    2026-10-29 Phase 1-D 확장: [CMD:] 마커 없으면 자연어 분해 fallback (추측 X · 조사 task).

    흐름:
      1. [CMD:]·[FIX:] 마커 추출 (호환 유지)
      2. 매치 X → _parse_natural_language fallback (investigate kind · 승인 필요)
    """
    ensure_schema()
    g = show_goal(goal_id)
    if not g:
        return {"goal_id": goal_id, "error": "goal_not_found"}
    desc = g.get("description") or ""
    task_specs = _parse_markers(desc)
    _mode = "markers"
    if not task_specs:
        # Phase 1-D 자연어 fallback (NO_MARKERS 반환 X · investigate task 로 분해)
        task_specs = _parse_natural_language(desc)
        _mode = "natural_language"
    if not task_specs:
        return {"goal_id": goal_id, "tasks_registered": 0,
                "note": "EMPTY_DESCRIPTION", "hint": "goal description 비어있음"}

    import json as _json
    now = int(time.time())
    registered = []
    with sqlite3.connect(str(DB)) as c:
        for seq, spec in enumerate(task_specs):
            task_id = f"g{goal_id}-t{seq}"
            # 기존 등록 skip (idempotent) · 등록 오류는 올려 전부 되돌림 (01-02: 일부만 등록되면 다시 분해하지 않아 빠진 작업이 남음)
            exist = c.execute("SELECT task_id FROM tasks WHERE task_id=?", (task_id,)).fetchone()
            if exist:
                continue
            task_file = _json.dumps(spec, ensure_ascii=False)
            c.execute(
                "INSERT INTO tasks (task_id, task_file, status, created_at, retry_count) "
                "VALUES (?, ?, 'pending', ?, 0)",
                (task_id, task_file, now)
            )
            c.execute(
                "INSERT INTO goal_tasks (goal_id, task_id, sequence) VALUES (?, ?, ?)",
                (goal_id, task_id, seq)
            )
            # 2026-10-29 Phase 1-D: investigate kind 는 cmd=None 지원
            _cmd = spec.get("cmd")
            _desc = spec.get("desc") or ""
            registered.append({
                "task_id": task_id,
                "kind": spec.get("kind", "cmd"),
                "cmd": (_cmd[:80] if _cmd else None),
                "desc": _desc[:120] if _desc else None,
                "verify": (spec.get("verify") or "")[:80] if spec.get("verify") else None,
                "allowed": _is_allowed_cmd(_cmd) if _cmd else None,
                "requires_user_approval": spec.get("requires_user_approval", False),
            })
    return {"goal_id": goal_id, "tasks_registered": len(registered),
            "mode": _mode, "tasks": registered}


# P0b H6+H7: verify-patterns.json 외부 로드 (2026-10-28 다중 프레임워크)
# 하드코딩 긍정/부정 패턴 → .claude/config/verify-patterns.json
# 새 프레임워크 추가 시 JSON 만 수정 · 코드 수정 X
def _load_verify_patterns() -> dict:
    cfg = ROOT / ".claude" / "config" / "verify-patterns.json"
    if not cfg.exists():
        return {"positive_patterns": [], "negative_patterns": [], "pytest_json_pass_pattern": None}
    try:
        with open(cfg, "r", encoding="utf-8") as f:
            data = json.load(f)
        positives = []
        for p in data.get("positive_patterns", []):
            if isinstance(p, dict):
                positives.append(p.get("pattern", ""))
            elif isinstance(p, str):
                positives.append(p)
        return {
            "positive_patterns": [p for p in positives if p],
            "negative_patterns": [str(n) for n in data.get("negative_patterns", []) if n],
            "pytest_json_pass_pattern": data.get("pytest_json_pass_pattern"),
        }
    except Exception:
        return {"positive_patterns": [], "negative_patterns": [], "pytest_json_pass_pattern": None}


_VERIFY_PATTERNS = _load_verify_patterns()
# 컴파일 캐시 (성능)
_POSITIVE_RE = [_re.compile(p, _re.I) for p in _VERIFY_PATTERNS["positive_patterns"]]
_PYTEST_JSON_RE = (_re.compile(_VERIFY_PATTERNS["pytest_json_pass_pattern"], _re.DOTALL)
                   if _VERIFY_PATTERNS.get("pytest_json_pass_pattern") else None)


def _verify_output_passed(stdout: str, stderr: str, exit_code: int,
                          evidence_path: str = "", evidence_assert: str = "") -> bool:
    """검증 오탐 차단 — 종료코드 + 구조화 패턴 + 증거 파일.
    P0b H6+H7 외부화: verify-patterns.json (다중 프레임워크 pytest·unittest·cargo·jest·mocha·xunit).
    규칙:
    1. exit_code != 0 → False
    2. 설정 미로드 (fail-closed) → False
    3. pytest_json 완전 통과 → early positive
    4. 금지 패턴 매치 → False (fail-closed)
    5. 긍정 신호 매치 → 다음 단계 (증거 파일 검증)
    6. 긍정 신호 없음 → False (불명확 = fail-closed)
    """
    if exit_code != 0:
        return False
    if not _POSITIVE_RE and not _VERIFY_PATTERNS["negative_patterns"]:
        # 설정 로드 실패 → fail-closed
        return False
    combined = (stdout or "") + "\n" + (stderr or "")
    low = combined.lower()
    # pytest JSON 완전 통과 early positive (negatives substring 보다 우선)
    pytest_full_pass = _PYTEST_JSON_RE.search(combined) if _PYTEST_JSON_RE else None
    if pytest_full_pass:
        has_positive = True
    else:
        # 금지 패턴 (혼재 반례) — regex 매치 · case flag 는 각 패턴 안 (?i) 로 명시
        # (대문자 FAILED strict · 소문자 "0 failed" 는 매치 X 분리)
        for n in _VERIFY_PATTERNS["negative_patterns"]:
            try:
                if _re.search(n, combined):
                    return False
            except _re.error:
                if n.lower() in low:
                    return False
        # 긍정 신호 — 프레임워크별 패턴 (word boundary 포함)
        has_positive = any(pat.search(combined) for pat in _POSITIVE_RE)
    if not has_positive:
        return False
    # 증거 파일 체크 (지정 시 필수)
    if evidence_path:
        import os as _os
        from pathlib import Path as _P
        full = _P(ROOT) / evidence_path
        if not full.exists():
            return False
        if evidence_assert:
            try:
                content = full.read_text(encoding="utf-8", errors="replace")
                if evidence_assert not in content:
                    return False
            except Exception:
                return False
    return True


def _resume_from_verified(sb_mod, goal_id, key: str) -> str:
    """01-02 R795: 앞 실행이 일부 작업만 검증 브랜치에 올리고 멈춘 목표를 이어 갈 기준 브랜치 ("" = 없음).
    종전: 반영된 sandbox 폴더가 남아 create 가 거부 → 남은 작업이 계속 건너뜀. HEAD 에서 새로 만들면 앞 작업의 변경이 빠지고
    fast-forward 도 안 된다. 폴더·브랜치는 내용이 검증 브랜치에 모두 있고 미커밋 변경이 없을 때만 정리한다."""
    review = f"repair/verified/{key}"
    tip = sb_mod._git("log", "-1", "--format=%H %ct", f"refs/heads/{review}", "--")
    if tip.returncode != 0 or not tip.stdout.strip():
        return ""
    sha, at = tip.stdout.split()
    with sqlite3.connect(str(DB)) as c:
        row = c.execute("SELECT created_at FROM goals WHERE goal_id=?", (goal_id,)).fetchone()
    if not row or int(at) < int(row[0] or 0):
        return ""                                    # 번호만 같은 옛 목표의 브랜치
    entry = sb_mod._load_state().get(key) or {}
    applied = str(entry.get("status") or "").startswith("applied") and entry.get("applied_to") == review
    # 01-02 164회차: 브랜치를 옮긴 뒤 상태를 적기 전에 끊기면 active 로 남는다 · last_test 는 반영 직전에만 적으므로 실행 중인 새 sandbox 는 해당 없음
    if applied or (entry.get("status") == "active" and entry.get("last_test")):
        own = sb_mod._git("rev-parse", "--verify", "-q", f"refs/heads/{entry.get('branch')}")
        path = Path(str(entry.get("path") or ""))
        left = sb_mod._git("status", "--porcelain", cwd=path) if path.is_dir() else None
        if own.stdout.strip() == sha and (left is None or (left.returncode == 0 and not left.stdout.strip())):
            sb_mod.discard(key)
    return review


_APPLIED_TASK = "Supervisor-Task: "      # 반영 커밋에 남기는 작업 표시 — 반영과 DB 기록 사이에 끊겨도 반영된 작업을 안다


def _applied_tasks(sb_mod, goal_id, review: str) -> list:
    """01-02 162회차: 검증 브랜치에 이미 반영된 작업 ID. 못 읽으면 예외 — 빈 값으로 보면 같은 명령이 두 번 반영된다."""
    if not review:
        return []
    with sqlite3.connect(str(DB)) as c:
        created = int(c.execute("SELECT created_at FROM goals WHERE goal_id=?", (goal_id,)).fetchone()[0] or 0)
    log = sb_mod._git("log", f"--max-age={created}", "--format=%B", f"refs/heads/{review}", "--", check=True).stdout
    return [ln[len(_APPLIED_TASK):].strip() for ln in log.splitlines() if ln.startswith(_APPLIED_TASK)]


def _acquire_goal_sandbox(sb_mod, goal_id, base_ref: str, held: dict) -> dict:
    """한 execute_goal 안에서 goal 당 sandbox 1개 — 첫 task 가 만들고 뒤 task 는 같은 sandbox 재사용 (12-23 Fable 검증 결함 2).
    종전: task 마다 create 를 다시 불러 두 번째부터 «이미 존재» 로 건너뜀. 이번 호출 전부터 있던 sandbox 는 재사용하지 않는다
    (남은 찌꺼기일 수 있음 · fail-closed 유지 · test_phase2_e2e test_11)."""
    key = f"g{goal_id}-safe"
    if key in held:
        return {"ok": True, "path": held[key]["path"], "branch": held[key].get("branch"), "reused": True,
                "applied": held[key]["applied"]}
    review = _resume_from_verified(sb_mod, goal_id, key)
    applied = _applied_tasks(sb_mod, goal_id, review)
    r = sb_mod.create(key, base_ref=review or base_ref)
    if r.get("ok"):
        held[key] = {"path": r["path"], "branch": r.get("branch"), "applied": applied}
        r = {**r, "applied": applied}
    return r


def _verified_last_test(note: str, results=None) -> dict:
    """12-25 ce4fcf09: sandbox last_test 에 «supervisor_verified · exit 0» 를 고정으로 쓰던 것 → 실제 검증 결과로 기록.
    results(execute_goal 결과)가 있으면 details 의 검증 명령·종료 코드·검증 여부로 · 없으면 note 의 verified=a/b 로만
    (a==b>0 일 때만 0) — 근거가 없으면 exit 1 (apply_merge 가 거부)."""
    import re as _re
    if results is not None:
        det = [d for d in (results.get("details") or []) if isinstance(d, dict)]
        ran = [d for d in det if "exit_code" in d]
        ok = (bool(ran) and all(d.get("exit_code") == 0 and d.get("verified") for d in ran)
              and results.get("failed", 1) == 0 and results.get("executed", 0) > 0
              and results.get("verified") == results.get("executed"))
        cmds = [str(d.get("verify_cmd") or d.get("cmd") or "") for d in ran]
        return {"cmd": " ; ".join(c for c in cmds if c)[:400] or "(검증 명령 없음)", "exit_code": 0 if ok else 1,
                "ts": int(time.time()), "verified": results.get("verified"), "executed": results.get("executed"),
                "failed": results.get("failed"), "source": "execute_goal.details",
                "stdout_tail": f"supervisor execute_goal {note}", "stderr_tail": ""}
    m = _re.search(r"verified=(\d+)/(\d+)", note or "")
    ok = bool(m) and int(m.group(1)) == int(m.group(2)) > 0
    return {"cmd": f"(세부 결과 없음 · {note})"[:400], "exit_code": 0 if ok else 1, "ts": int(time.time()),
            "source": "note", "stdout_tail": f"supervisor execute_goal {note}", "stderr_tail": ""}


def _apply_goal_sandbox(sb_mod, key: str, note: str, results=None, tasks=()) -> dict:
    """검증 통과한 sandbox 반영 = 커밋 → 병합 → 병합 확인 (real_repair_chain 709-714 와 같은 순서 · 12-23 Fable 검증 결함 1).
    종전: 커밋 없이 apply_merge → 작업 트리 변경이 branch 에 없어 병합할 것이 없는데 ok·applied 로 기록 (수정 유실).
    반환: {ok, noop(변경 없음)} · {ok, merged_to(repair/verified/<key>), commit, needs_approval} · {ok False, reason}."""
    cm = sb_mod.commit_changes(key, f"fix(supervisor): sandbox {key} {note}"
                               + "".join(f"\n{'' if i else chr(10)}{_APPLIED_TASK}{t}" for i, t in enumerate(tasks)))
    if not cm.get("ok"):
        return {"ok": False, "reason": f"commit 실패: {cm.get('reason', '')}"[:200]}
    if not cm.get("committed"):
        return {"ok": True, "noop": True}
    sb_mod._update_entry(key, {"last_test": _verified_last_test(note, results)}, base={})
    # review1052 S2 (12-23): main 직접 병합 금지 — apply_merge(main) 은 사용자 작업 폴더에서 checkout main·merge --no-ff 를
    #   게이트·승인 없이 실행한다 (execution-contract § 3 «Git 병합 = 승인 유지»). 검증 완료 브랜치로만 올리고
    #   (checkout 없는 update-ref 경로) main 반영은 승인 대기로 남긴다.
    review_branch = f"repair/verified/{key}"
    ar = sb_mod.apply_merge(key, target_branch=review_branch)
    if not ar.get("ok"):
        return {"ok": False, "reason": str(ar.get("reason", ""))[:200]}
    target = ar.get("merged_to") or review_branch
    if sb_mod._git("merge-base", "--is-ancestor", cm["commit"], target, check=False).returncode != 0:
        return {"ok": False, "reason": f"병합 뒤 {target} 에 커밋 {cm['commit'][:12]} 없음"}
    return {"ok": True, "merged_to": target, "commit": cm["commit"], "needs_approval": "main 병합"}


def execute_goal(goal_id: int, owner_token=None) -> dict:
    """goal_tasks 조회 → tasks (JSON) 에서 cmd 추출 → runner.run → verify.
    사용자 지시 5 "허용된 명령 범위 내에서만" · _is_allowed_cmd 체크 필수.
    반환: {goal_id, executed, verified, failed, skipped_disallowed, details}."""
    ensure_schema()
    import json as _json
    import importlib.util
    runner_path = ROOT / ".claude" / "scripts" / "lib" / "runner.py"
    if not runner_path.exists():
        return {"goal_id": goal_id, "error": "runner_not_found"}
    spec = importlib.util.spec_from_file_location("_runner", runner_path)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)

    results = {"goal_id": goal_id, "executed": 0, "verified": 0, "failed": 0,
               "skipped_disallowed": 0, "details": []}
    with sqlite3.connect(str(DB)) as c:
        rows = c.execute(
            "SELECT t.task_id, t.task_file, t.status FROM tasks t "
            "JOIN goal_tasks gt ON gt.task_id = t.task_id "
            "WHERE gt.goal_id = ? AND t.status NOT IN ('completed') "
            "ORDER BY gt.sequence",
            (goal_id,)
        ).fetchall()
    _held_sandboxes: dict = {}   # 12-23: 이번 호출에서 만든 goal sandbox (뒤 task 재사용 · 호출 전부터 있던 것은 재사용 X)
    db_error = None
    sandbox_done: list = []      # sandbox 에서 검증된 작업 — 반영에 성공한 뒤에만 completed 로 적는다 (01-02)
    for task_id, task_file, status in rows:
        try:
            owned = (not isinstance(owner_token, str) or not owner_token
                     or _claim_owned(goal_id, owner_token, raise_db=True))
        except sqlite3.Error as e:   # 01-02: 남은 작업은 멈추되 아래 sandbox 처리를 마친 뒤 올린다 (먼저 올리면 sandbox 가 남아 다음 실행을 막음)
            db_error = e
            break
        if not owned:
            results["stopped_claim_lost"] = True           # 61차 P1: lease 상실 = 남은 task 부작용 실행 X (다른 실행자 소유)
            results["details"].append({"task_id": task_id, "status": "stopped_claim_lost"})
            break
        try:
            spec_obj = _json.loads(task_file) if task_file else {}
        except Exception:
            spec_obj = {}
        cmd = spec_obj.get("cmd", "")
        verify = spec_obj.get("verify")
        if not cmd or not _is_allowed_cmd(cmd):
            results["skipped_disallowed"] += 1
            # 2026-10-29 fix: cmd=None (investigate kind · 자연어 분해) 안전 처리
            # 기존 cmd[:80] 가 None 에서 TypeError (orca-10min-loop 19회 FAIL 원인)
            results["details"].append({"task_id": task_id, "status": "skipped_disallowed",
                                       "cmd": (cmd or "")[:80],
                                       "kind": spec_obj.get("kind", "cmd")})
            continue
        # P0 Approval Gate 체크 (2026-10-28 사용자 지시 — 자동 실행 경로도 Gate 통제)
        gate_result = _check_approval_gate(cmd)
        if gate_result.get("blocked"):
            results.setdefault("skipped_approval_required", 0)
            results["skipped_approval_required"] += 1
            results["details"].append({
                "task_id": task_id, "status": "skipped_approval_required",
                "cmd": cmd[:80],
                "category": gate_result.get("category"),
                "reason": gate_result.get("description", "")[:120],
            })
            # tasks 상태 — pending 유지 (수동 승인 후 재시도 가능)
            continue
        # 2026-10-29 Phase 2-B: safe_mode=True → repair_sandbox 재사용 (worktree 격리).
        # 사용자 명시: "Worktree 생성만으로 OS 수준 격리 완성 X · 경로 격리와 실행 권한 격리 구분".
        # 이번 통합 = 경로 격리만 (git worktree) · OS 수준은 다음 세션 (사용자 결정).
        safe_mode = bool(spec_obj.get("safe_mode", False))
        _sandbox_cwd, already_applied = None, False
        if safe_mode:
            try:
                sb_path = ROOT / ".claude" / "scripts" / "lib" / "repair_sandbox.py"
                if sb_path.exists():
                    import importlib.util as _ilu2
                    _spec_sb = _ilu2.spec_from_file_location("_sb", sb_path)
                    _sb = _ilu2.module_from_spec(_spec_sb)
                    _spec_sb.loader.exec_module(_sb)
                    sb_result = _acquire_goal_sandbox(_sb, goal_id, spec_obj.get("sandbox_base") or "HEAD", _held_sandboxes)
                    if sb_result.get("ok"):
                        _sandbox_cwd = sb_result["path"]
                        already_applied = task_id in sb_result["applied"]
                        results.setdefault("sandboxes", []).append({
                            "task_id": task_id, "path": _sandbox_cwd,
                            "branch": sb_result.get("branch"), "reused": bool(sb_result.get("reused")),
                        })
                    else:
                        results.setdefault("sandbox_errors", []).append({
                            "task_id": task_id, "error": str(sb_result.get("reason", ""))[:160],
                            "retryable": bool(sb_result.get("retryable")),
                        })
            except sqlite3.Error as e:   # 01-02 158회차: 이어 갈 브랜치를 정하는 목표 조회의 DB 장애 — sandbox 생성 실패로 삼키지 않는다
                db_error = e
                break
            except Exception as _sbe:
                results.setdefault("sandbox_errors", []).append({
                    "task_id": task_id, "error": str(_sbe)[:120],
                })
            # 2026-11-03: 격리를 요구했는데 sandbox 가 없으면 원본 작업 트리에서 실행하지 않는다 (fail-closed).
            #   종전: 생성 실패(이미 존재·메모리·디스크 게이트) 시 조용히 원본 폴더에서 실행했다.
            #   task 는 pending 유지 → 다음 주기에 재시도 · 사유는 details/sandbox_errors 에 남김.
            if not _sandbox_cwd:
                results.setdefault("skipped_sandbox_unavailable", 0)
                results["skipped_sandbox_unavailable"] += 1
                results["details"].append({"task_id": task_id, "status": "skipped_sandbox_unavailable",
                                           "cmd": cmd[:80]})
                continue
            if already_applied:      # 앞 실행이 검증·반영까지 하고 기록 전에 끊김 — 다시 실행하면 두 번 반영된다
                results["executed"] += 1
                results["verified"] += 1
                results["details"].append({"task_id": task_id, "status": "already_applied", "cmd": cmd[:80]})
                sandbox_done.append(task_id)
                continue
        # 실행 via runner (허용된 명령만 · shell=True 자동)
        # safe_mode=True 이고 sandbox 생성 성공 시 격리 cwd 전달 (runner.run 지원 시만)
        _run_kwargs = {"task_id": task_id, "worker_id": "supervisor", "timeout": 180}
        if _sandbox_cwd:
            _run_kwargs["cwd"] = _sandbox_cwd  # runner.run 가 cwd 를 받아 subprocess 호출
        r = runner.run(cmd, **_run_kwargs)
        exit_code = r.get("exit_code", -1)
        verified_flag = False
        kind = spec_obj.get("kind", "cmd")
        # 2026-10-29 Phase 2-A: Python callable verifier 분기 (verify_type="python").
        # spec_obj.verify_type 이 "python" 이고 verifier_id 등록되면 임의 코드 X · 등록 verifier 만.
        verify_type = spec_obj.get("verify_type", "shell")  # 기본 shell (호환 유지)
        if exit_code == 0 and verify_type == "python" and spec_obj.get("verifier_id"):
            try:
                import importlib.util as _ilu
                vreg_path = ROOT / ".claude" / "scripts" / "lib" / "verifier_registry.py"
                if vreg_path.exists():
                    _spec = _ilu.spec_from_file_location("_vreg", vreg_path)
                    _vreg = _ilu.module_from_spec(_spec)
                    _spec.loader.exec_module(_vreg)
                    _ctx = dict(spec_obj.get("verifier_ctx") or {})
                    # 2026-10-29 Phase 2-B 완결: safe_mode sandbox cwd 자동 주입.
                    # 수정은 격리 공간에서, 검증은 원본 파일에 대해 수행하는 오류 차단.
                    # ctx 안 cwd 명시 안 됐으면 sandbox cwd 사용 (명시 됐으면 사용자 의도 존중).
                    if _sandbox_cwd and not _ctx.get("cwd"):
                        _ctx["cwd"] = _sandbox_cwd
                    _ok, _note, _status = _vreg.run_verifier(spec_obj["verifier_id"], _ctx, timeout=30)
                    verify_pass = bool(_ok)
                    results["details"].append({
                        "task_id": task_id, "verifier_id": spec_obj["verifier_id"],
                        "status": _status, "note": _note[:120] if _note else None,
                    })
                    if verify_pass:
                        verified_flag = True
                    # python verify 는 continue (shell verify 분기 skip)
                    # 아래 shell 분기는 verify_type == "shell" 때만 작동
                    exit_code_shell_check = True  # 이미 처리
                else:
                    results["details"].append({"task_id": task_id, "verifier_error": "verifier_registry not found"})
                    verify_pass = False
            except Exception as _ve:
                results["details"].append({"task_id": task_id, "verifier_exception": str(_ve)[:120]})
                verify_pass = False
        if exit_code == 0 and verify and verify_type == "shell" and _is_allowed_cmd(verify):
            # verify 실행 — 2026-10-27 사용자 지적 "stdout PASS 단순 포함 오탐 차단"
            # 2026-10-29 Phase 2-B 완결: safe_mode 때 verify 도 sandbox cwd 에서 실행.
            # 원본에 아직 반영 안 된 변경(격리 공간)을 검증하기 위함.
            _verify_kwargs = {"task_id": f"{task_id}-verify", "worker_id": "supervisor", "timeout": 120}
            if _sandbox_cwd:
                _verify_kwargs["cwd"] = _sandbox_cwd
            vr = runner.run(verify, **_verify_kwargs)
            vr_exit = vr.get("exit_code", -1)
            # Self-Healing (kind=fix) 의 TEST 는 exit=0 만으로 성공 (파일 존재 cat 등 긍정 신호 없이도)
            # GENERAL (kind=cmd) 의 VERIFY 는 _verify_output_passed 로 오탐 차단
            if kind == "fix":
                verify_pass = vr_exit == 0
            else:
                verify_pass = _verify_output_passed(vr.get("stdout") or "",
                                                   vr.get("stderr") or "", vr_exit)
            if verify_pass:
                verified_flag = True
                runner.mark_verified(r.get("exec_id"), True)
                runner.mark_verified(vr.get("exec_id"), True)
        if exit_code == 0:
            results["executed"] += 1
            if verified_flag:
                results["verified"] += 1
            new_status = "completed" if verified_flag else "executed_unverified"
        else:
            results["failed"] += 1
            new_status = "failed"
        results["details"].append({
            "task_id": task_id, "cmd": cmd[:80],
            "exit_code": exit_code, "verified": verified_flag,
            "verify_cmd": (verify or "")[:80] if verify else None
        })
        if verified_flag and _sandbox_cwd:
            sandbox_done.append(task_id)     # 먼저 적으면 반영 실패·예외·강제 종료 때 변경 없이 VERIFIED 로 끝났다
            continue
        try:
            with sqlite3.connect(str(DB)) as c:
                c.execute("UPDATE tasks SET status=?, completed_at=COALESCE(?, completed_at) WHERE task_id=?",
                          (new_status, int(time.time()) if exit_code == 0 else None, task_id))
        except sqlite3.Error as e:   # 01-02 160회차: 바로 올리면 sandbox 가 남아 다음 실행이 «이미 존재» 로 계속 건너뜀
            db_error = e
            break

    # 2026-10-29 Phase 2-B 완결: safe_mode sandbox 결과 반영 (apply/discard).
    # 사용자 명시: "검증 실패 시 discard · 검증 성공 시 승인 정책에 따라 안전하게 apply ·
    #              적용 중 충돌·실패 시 원본 보호 · 테스트 종료 후 Worktree 와 branch 정리"
    #
    # 정책:
    #   - safe_mode task 가 하나라도 실행됐을 때만 발동
    #   - 모든 task verified 성공 AND failed=0 → apply_merge (main 반영)
    #   - 하나라도 fail OR unverified → discard (worktree 폐기, 원본 안전)
    #   - apply 중 충돌 → fallback discard (원본 보호 우선)
    sandboxes = results.get("sandboxes") or []
    if sandboxes:
        # 모든 task 통과 여부
        all_verified = (results["failed"] == 0
                        and results["verified"] == results["executed"]
                        and results["executed"] > 0
                        # 12-23: sandbox 를 못 얻어 건너뛴 task 가 있으면 «전부 검증» 아님 (종전: 첫 task 만 돌고 apply)
                        and not results.get("skipped_sandbox_unavailable"))
        apply_ok, apply_why = False, "사유 없음"
        try:
            sb_path = ROOT / ".claude" / "scripts" / "lib" / "repair_sandbox.py"
            import importlib.util as _ilu3
            _spec_sb2 = _ilu3.spec_from_file_location("_sb_apply", sb_path)
            _sb2 = _ilu3.module_from_spec(_spec_sb2)
            _spec_sb2.loader.exec_module(_sb2)
            applied, discarded, errors = [], [], []
            # 중복 goal_id 처리 (여러 task 가 같은 sandbox 참조 가능)
            seen = set()
            for sb in sandboxes:
                sb_goal_key = f"g{goal_id}-safe"
                if sb_goal_key in seen:
                    continue
                seen.add(sb_goal_key)
                try:
                    if all_verified:
                        ar = _apply_goal_sandbox(_sb2, sb_goal_key, f"verified={results['verified']}/{results['executed']}",
                                                 results=results, tasks=sandbox_done)
                        apply_ok, apply_why = bool(ar.get("ok")), str(ar.get("reason") or apply_why)[:120]
                        if ar.get("ok") and ar.get("noop"):
                            dr = _sb2.discard(sb_goal_key)   # 바뀐 파일 없음 = 병합할 것 없음 · sandbox 정리
                            discarded.append({"goal_id": sb_goal_key, "reason": "no_changes(변경 없음)",
                                              "discard_ok": dr.get("ok", False)})
                        elif ar.get("ok"):
                            applied.append({"goal_id": sb_goal_key, "merged_to": ar.get("merged_to"),
                                            "commit": ar.get("commit"), "needs_approval": ar.get("needs_approval")})
                        else:
                            # apply 실패 → 원본 보호 위해 discard fallback
                            errors.append({"goal_id": sb_goal_key, "apply_error": ar.get("reason", "")[:120]})
                            dr = _sb2.discard(sb_goal_key)
                            discarded.append({"goal_id": sb_goal_key, "reason": "apply_failed_fallback_discard",
                                              "discard_ok": dr.get("ok", False)})
                    else:
                        dr = _sb2.discard(sb_goal_key)
                        discarded.append({"goal_id": sb_goal_key,
                                          "reason": f"verify_failed({results['failed']}f/{results['executed']}e)",
                                          "discard_ok": dr.get("ok", False)})
                except Exception as _ae:
                    errors.append({"goal_id": sb_goal_key, "exception": f"{type(_ae).__name__}: {str(_ae)[:120]}"})
                    if all_verified and not apply_ok:            # 반영 예외도 반영 실패와 같게 — 남기면 다음 실행이 «이미 존재» 로 건너뜀
                        apply_why = f"{type(_ae).__name__}: {str(_ae)[:100]}"
                        dr = _sb2.discard(sb_goal_key)
                        discarded.append({"goal_id": sb_goal_key, "reason": "apply_failed_fallback_discard",
                                          "discard_ok": dr.get("ok", False)})
            results["sandbox_apply"] = applied
            results["sandbox_discard"] = discarded
            if errors:
                results["sandbox_apply_errors"] = errors
        except Exception as _sbe2:
            results.setdefault("sandbox_errors", []).append({
                "phase": "apply_discard", "error": f"{type(_sbe2).__name__}: {str(_sbe2)[:120]}"
            })
        if all_verified and not apply_ok:
            # 변경이 반영되지 않았으므로 «검증됨» 이 아니다 (종전: 작업이 모두 completed 라 목표가 VERIFIED 로 끝남)
            results["apply_failed"], results["verified"] = apply_why, 0
        elif apply_ok and sandbox_done:
            try:
                with sqlite3.connect(str(DB)) as c:
                    c.executemany("UPDATE tasks SET status='completed', completed_at=? WHERE task_id=?",
                                  [(int(time.time()), t) for t in sandbox_done])
            except sqlite3.Error as e:       # 작업은 대기로 남고, 다음 실행이 검증 브랜치에서 이어 간다
                db_error = db_error or e
    if db_error is not None:
        raise db_error
    return results


def status_summary() -> dict:
    """현재 goal 상태 요약 (Stop hook · statusline 용)."""
    ensure_schema()
    with sqlite3.connect(str(DB)) as c:
        rows = c.execute("SELECT status, COUNT(*) FROM goals GROUP BY status").fetchall()
    s = {state: 0 for state in VALID_STATES}
    for status, cnt in rows:
        s[status] = cnt
    s["active"] = s["PENDING"] + s["PLANNING"] + s["RUNNING"] + s["REPAIRING"]
    s["complete"] = s["VERIFIED"] + s["FAILED"]
    return s


def list_goals(status_filter: str = "") -> list:
    ensure_schema()
    with sqlite3.connect(str(DB)) as c:
        if status_filter:
            q = "SELECT goal_id, description, status, retry_count, max_retry, created_at " \
                "FROM goals WHERE status=? ORDER BY created_at DESC LIMIT 50"
            rows = c.execute(q, (status_filter,)).fetchall()
        else:
            q = "SELECT goal_id, description, status, retry_count, max_retry, created_at " \
                "FROM goals ORDER BY created_at DESC LIMIT 50"
            rows = c.execute(q).fetchall()
    return [
        {
            "goal_id": r[0], "description": r[1][:80], "status": r[2],
            "retry": f"{r[3]}/{r[4]}", "created": datetime.fromtimestamp(r[5]).isoformat(timespec='seconds')
        }
        for r in rows
    ]


def show_goal(goal_id: int) -> dict:
    ensure_schema()
    with sqlite3.connect(str(DB)) as c:
        row = c.execute(
            "SELECT goal_id, description, status, max_retry, retry_count, timeout_h, "
            "created_at, updated_at, completed_at, plan, result, failure_reason "
            "FROM goals WHERE goal_id=?", (goal_id,)
        ).fetchone()
        if not row:
            return {}
        cols = ["goal_id", "description", "status", "max_retry", "retry_count", "timeout_h",
                "created_at", "updated_at", "completed_at", "plan", "result", "failure_reason"]
        g = dict(zip(cols, row))
        trans = c.execute(
            "SELECT from_status, to_status, reason, actor, ts "
            "FROM goal_transitions WHERE goal_id=? ORDER BY ts", (goal_id,)
        ).fetchall()
        g["transitions"] = [
            {"from": t[0], "to": t[1], "reason": t[2], "actor": t[3],
             "ts": datetime.fromtimestamp(t[4]).isoformat(timespec='seconds')}
            for t in trans
        ]
        tasks = c.execute(
            "SELECT task_id, sequence FROM goal_tasks WHERE goal_id=? ORDER BY sequence",
            (goal_id,)
        ).fetchall()
        g["tasks"] = [{"task_id": t[0], "sequence": t[1]} for t in tasks]
    return g


def main(argv):
    if len(argv) < 2:
        print("usage: supervisor.py {create|advance|list|show|ensure} [args]")
        return 2
    cmd = argv[1]
    if cmd == "ensure":
        ensure_schema()
        print("[supervisor] schema ensured")
        return 0
    if cmd == "create":
        if len(argv) < 3:
            print("usage: supervisor.py create '<description>' [--max-retry N] [--timeout-h H]")
            return 2
        desc = argv[2]
        max_retry = 3
        timeout_h = 24
        for i, a in enumerate(argv):
            if a == "--max-retry" and i + 1 < len(argv):
                max_retry = int(argv[i + 1])
            elif a == "--timeout-h" and i + 1 < len(argv):
                timeout_h = int(argv[i + 1])
        gid = create_goal(desc, max_retry, timeout_h)
        print(json.dumps({"goal_id": gid, "status": "PENDING"}, ensure_ascii=False))
        return 0
    if cmd == "advance":
        if len(argv) < 4:
            print("usage: supervisor.py advance <goal_id> <new_status> [reason]")
            return 2
        gid = int(argv[2])
        to = argv[3]
        reason = argv[4] if len(argv) > 4 else ""
        ok = advance(gid, to, reason)
        print(json.dumps({"goal_id": gid, "transitioned": ok, "to": to}, ensure_ascii=False))
        return 0 if ok else 1
    if cmd == "list":
        status = ""
        if "--status" in argv:
            i = argv.index("--status")
            if i + 1 < len(argv):
                status = argv[i + 1]
        print(json.dumps(list_goals(status), ensure_ascii=False, indent=2))
        return 0
    if cmd == "show":
        if len(argv) < 3:
            print("usage: supervisor.py show <goal_id>")
            return 2
        print(json.dumps(show_goal(int(argv[2])), ensure_ascii=False, indent=2))
        return 0
    if cmd == "advance-all":
        # 2026-11-04: `--dry-run` 이 인식 안 돼 실제 실행된 사고 — 둘 다 받고, 모르는 옵션은 실행 전에 거부
        known = {"--dry", "--dry-run", "--trigger"}
        rest = argv[2:]
        unknown = [a for a in rest if a.startswith("-") and a not in known]
        # --trigger 는 값 1개 필수 · 그 외 위치 인자는 받지 않는다 (재감사 P2 · 오타가 조용히 실제 실행되지 않게)
        ti = rest.index("--trigger") if "--trigger" in rest else -1
        if ti >= 0 and (ti + 1 >= len(rest) or rest[ti + 1].startswith("-")):
            unknown.append("--trigger <값 없음>")
        stray = [a for i, a in enumerate(rest) if not a.startswith("-") and i != ti + 1]
        if ti < 0:
            stray = [a for a in rest if not a.startswith("-")]
        if unknown or stray:
            print(json.dumps({"error": f"unknown option(s): {unknown + stray}", "executed": False},
                             ensure_ascii=False))
            return 2
        dry = "--dry" in argv or "--dry-run" in argv
        trigger = ""
        if "--trigger" in argv:
            i = argv.index("--trigger")
            if i + 1 < len(argv):
                trigger = argv[i + 1]
        result = advance_all_pending(dry_run=dry, trigger_source=trigger)
        print(json.dumps(result, ensure_ascii=False, indent=2), flush=True)
        skipped = [(d["goal_id"], d["sandbox_errors"][0]["error"]) for d in result.get("details") or [] if d.get("sandbox_errors")]
        if skipped:           # 훅·10분 루프는 JSON 전체를 적지 않는다 → 사유를 한 줄로 · 일시 건너뜀이라 종료 코드는 그대로 (01-03 181회차)
            print("[supervisor] sandbox 사용 불가로 작업을 건너뜀 (대기로 둠): "
                  + " | ".join(f"#{g} {' '.join(str(why).split())}" for g, why in skipped[:3]), file=sys.stderr)
        failed = result.get("errors") or []
        if failed:            # 일부 실패 = 성공(0) 아님 · 부르는 쪽(Stop 훅·10분 루프)이 표준 오류의 마지막 줄을 기록한다
            print(f"[supervisor] goal {len(failed)}건 진행 실패 (나머지는 처리함): "
                  + " | ".join(f"#{x['goal_id']} {x['error']}" for x in failed[:3]), file=sys.stderr)
        return 1 if failed else 0
    if cmd == "summary":
        print(json.dumps(status_summary(), ensure_ascii=False, indent=2))
        return 0
    if cmd == "block":
        if len(argv) < 4:
            print("usage: supervisor.py block <goal_id> <reason>")
            return 2
        gid = int(argv[2])
        reason = argv[3]
        ok = advance(gid, "BLOCKED", reason)
        print(json.dumps({"goal_id": gid, "blocked": ok, "reason": reason}, ensure_ascii=False))
        return 0 if ok else 1
    if cmd == "active":
        # 미완료 goal 목록 (Stop hook · next-actions 재기록용)
        ensure_schema()
        with sqlite3.connect(str(DB)) as c:
            rows = c.execute(
                "SELECT goal_id, status, workflow_type, source_ref, substr(description,1,200), created_at "
                "FROM goals WHERE status IN ('PENDING','PLANNING','RUNNING','REPAIRING','BLOCKED') "
                "ORDER BY created_at"
            ).fetchall()
        out = [{"goal_id": r[0], "status": r[1], "workflow_type": r[2], "source_ref": r[3],
                "description": r[4], "created": datetime.fromtimestamp(r[5]).isoformat(timespec='seconds')}
               for r in rows]
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    if cmd == "decompose-impl":
        # 2026-10-27 실 구현 — description 안 [CMD:...] [VERIFY:...] 마커 파싱
        # NO_MARKERS 는 exit 2 (사용자 지시 "stub 처럼 보고 금지")
        gid = None
        if "--goal" in argv:
            i = argv.index("--goal")
            if i + 1 < len(argv):
                try:
                    gid = int(argv[i + 1])
                except Exception:
                    gid = None
        if gid is None:
            print(json.dumps({"error": "usage: decompose-impl --goal <id>"}, ensure_ascii=False))
            return 2
        result = decompose_goal(gid)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2 if result.get("note") == "NO_MARKERS" else 0
    if cmd == "execute":
        # 2026-10-27 실 구현 — goal_tasks → runner.run → verify (허용 명령만)
        if len(argv) < 3:
            print("usage: supervisor.py execute <goal_id>")
            return 2
        gid = int(argv[2])
        result = execute_goal(gid)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("executed", 0) > 0 else 1
    if cmd == "decompose":
        # 2026-10-27 호환성 유지 — 과거 workflow-run.py 가 호출 · 실 구현은 decompose-impl
        # 사용자 지시 2026-10-27 "stub 상태에서 실제 분해 되는 것처럼 보고하지 마"
        gid = None
        if "--goal" in argv:
            i = argv.index("--goal")
            if i + 1 < len(argv):
                try:
                    gid = int(argv[i + 1])
                except Exception:
                    gid = None
        goal = show_goal(gid) if gid else {}
        print(json.dumps({
            "goal_id": gid,
            "goal": goal,
            "tasks": [],
            "note": "STUB_NOT_IMPLEMENTED",
            "warning": "decompose 는 아직 실 구현 안 됨 · 실제 task 분해 결과 아님 · 수동 등록 필요",
            "roadmap": "P1 (3h) · roadmap in docs/ORCHESTRATION_AUDIT_2026-10-27.md § E",
            "status": "stub",
            "exit_code": 2  # non-zero · workflow-run 이 성공으로 오해하지 않도록
        }, ensure_ascii=False, indent=2))
        return 2  # stub 명시 — workflow 가 성공 처리 안 함
    print(f"unknown cmd: {cmd}")
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except Exception as e:
        print(f"[supervisor] fatal: {e}", file=sys.stderr)
        sys.exit(1)
