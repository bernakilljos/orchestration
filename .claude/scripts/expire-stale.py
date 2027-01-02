#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
expire-stale — 오래된 경험 재검증·폐기 (A4).

폐기 정책 (사용자 명시 "잘못된 경험의 폐기"):
  (나이 = 마지막 조회 last_hit_ts 와 저장 시각 ts 중 늦은 쪽)
  - 90일 전 + reusable_score >= 5 → re-verify 마크 (experience_type='STALE' · verified 무관)
  - 180일 전 + hit_count < 2 + reusable_score < 8 + verified=0 → archive (experience_type='ARCHIVED' · reusable_score=0)
  - verified=1 → re-verify 플래그만 · 즉시 archive X

사용:
  python expire-stale.py scan             # 폐기·재검증 후보 조회
  python expire-stale.py apply --confirm  # 자동 적용 (승인 필요)
"""
from __future__ import annotations
import os, sqlite3, sys
from datetime import datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))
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

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.environ.get("CLAUDE_PROJECT_DIR") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)
DB = os.path.join(ROOT, ".claude", "state", _orch_names.state_db_filename())

STALE_DAYS = 90
ARCHIVE_DAYS = 180


def _has_type(c):
    return any(r[1] == "experience_type" for r in c.execute("PRAGMA table_info(problem_solutions)"))


def _candidates(c):
    now = datetime.now()
    stale_cut = (now - timedelta(days=STALE_DAYS)).isoformat()
    archive_cut = (now - timedelta(days=ARCHIVE_DAYS)).isoformat()
    # 새로 만든 DB 에는 experience_type 열이 없다 (state_db 기본 표) → 표시 없음으로 읽는다
    kind = "COALESCE(experience_type, '')" if _has_type(c) else "''"
    # 나이 = 마지막 조회와 저장 시각(ts · 다시 검증하거나 내용을 바꾸면 갱신) 중 늦은 쪽 · 이미 처리한 행은 뺀다 (LIMIT 자리를 계속 차지하지 않게)
    age = "MAX(COALESCE(last_hit_ts, ts), COALESCE(ts, last_hit_ts))"
    # 재검증 후보 (90일+)
    to_reverify = c.execute(
        "SELECT id, problem, reusable_score, hit_count, last_hit_ts, verified "
        "FROM problem_solutions "
        f"WHERE {age} < ? AND reusable_score >= 5 "
        f"AND {kind} NOT IN ('PROMOTED','ARCHIVED','STALE') "
        f"ORDER BY {age} ASC LIMIT 100",
        (stale_cut,)
    ).fetchall()
    # archive 후보 (180일+ · low hit)
    to_archive = c.execute(
        "SELECT id, problem, reusable_score, hit_count, last_hit_ts "
        "FROM problem_solutions "
        f"WHERE {age} < ? AND hit_count < 2 AND reusable_score < 8 "
        f"AND {kind} NOT IN ('PROMOTED','ARCHIVED') "
        "AND COALESCE(verified, 0) = 0",   # verified=1 은 재검증 표시만 (위 폐기 정책)
        (archive_cut,)
    ).fetchall()
    return to_reverify, to_archive


def cmd_scan():
    with sqlite3.connect(DB) as c:
        reverify, archive = _candidates(c)
    print(f"=== 폐기·재검증 후보 ===")
    print(f"- 재검증 (last_hit {STALE_DAYS}일+): {len(reverify)}건")
    for r in reverify[:5]:
        p = (r[1] or "")[:60]
        print(f"  #{r[0]:>3} score={r[2]} hits={r[3]} last={r[4]} · {p}")
    if len(reverify) > 5:
        print(f"  ... + {len(reverify) - 5}")
    print()
    print(f"- Archive (last_hit {ARCHIVE_DAYS}일+ · hits<2 · score<8): {len(archive)}건")
    for r in archive[:5]:
        p = (r[1] or "")[:60]
        print(f"  #{r[0]:>3} score={r[2]} hits={r[3]} · {p}")


def cmd_apply(args):
    if "--confirm" not in args:
        print("[GUARD] --confirm 필요 (사용자 승인 명시)")
        sys.exit(1)
    marked = archived = 0   # 후보 수가 아니라 실제로 바뀐 행 수를 보고
    with sqlite3.connect(DB) as c:
        c.execute("BEGIN IMMEDIATE")   # 후보를 고른 뒤 검증 저장이 끼어들면 방금 검증한 행을 보관하게 된다 → 고르기와 표시를 한 잠금 안에서
        reverify, archive = _candidates(c)
        if (reverify or archive) and not _has_type(c):
            c.execute("ALTER TABLE problem_solutions ADD COLUMN experience_type TEXT")   # 표시를 남길 열 (adaptive-schema-migrate 와 같은 형)
        # 재검증: experience_type = 'STALE' 마크
        for r in reverify:
            marked += c.execute(
                "UPDATE problem_solutions SET experience_type='STALE' WHERE id=? "
                "AND (experience_type IS NULL OR experience_type NOT IN ('PROMOTED','ARCHIVED','STALE'))",
                (r[0],)
            ).rowcount
        # archive: experience_type='ARCHIVED' · reusable_score=0
        for r in archive:
            archived += c.execute(
                "UPDATE problem_solutions SET experience_type='ARCHIVED', reusable_score=0 "
                "WHERE id=? AND (experience_type IS NULL OR experience_type NOT IN ('PROMOTED','ARCHIVED'))",
                (r[0],)
            ).rowcount
    print(f"[OK] 재검증 마크 {marked}건 · Archive {archived}건")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "scan"
    args = sys.argv[2:]
    if cmd == "scan":
        cmd_scan()
    elif cmd == "apply":
        cmd_apply(args)
    else:
        print(f"unknown: {cmd}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
