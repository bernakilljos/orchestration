#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
promote-experience — 검증된 경험을 CORE 승격 (A3).

승격 조건 (사용자 명시 "검증된 개선만" · 2026-12-04 R375 87차):
  1. problem_solutions 중 등급 정본(_common.experience_tier) = verified
     (근거 + 만든 세션이 아닌 세션의 근거 있는 success 기록 · 최근 결과 success) AND reusable_score >= 8
     — 종전 hit_count >= 3 은 노출 수라 재사용 입증이 아니었다
  2. recurrence_improvements 중 status='VERIFIED' AND verified=1

승격 효과:
  - experience_type 를 'PROMOTED' 또는 'CORE' 로 마크
  - solution 복사하여 memory 또는 reference 로 전파 (사용자 승인 후만)

사용:
  python promote-experience.py list       # 승격 후보 조회
  python promote-experience.py mark ID    # 수동 마크 (사용자 승인)
  python promote-experience.py auto       # 자동 후보 전체 마크 (--confirm 필요)
"""
from __future__ import annotations
import os, sqlite3, sys
from datetime import datetime

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.environ.get("CLAUDE_PROJECT_DIR") or os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
)
DB = os.path.join(ROOT, ".claude", "state", "orca.db")


def _tier_fn():
    hp = os.path.join(ROOT, ".claude", "hooks", "prompt")
    if hp not in sys.path:
        sys.path.insert(0, hp)
    from _common import experience_tier   # 등급 정본 (경험 주입·lookup_history·search 와 같은 계약)
    return experience_tier


def _candidates():
    tier = _tier_fn()
    with sqlite3.connect(DB) as c:
        # 1) problem_solutions — 87차: 종전 verified=1·score≥8·hits≥3 은 노출 수(hits)와 수동 깃발로 승격했다 →
        #    등급 정본이 «verified»(근거 + 다른 세션의 근거 있는 성공 기록 · 최근 결과 success) 인 것만 · 보관·폐기·이미 승격 제외
        rows = c.execute(
            "SELECT id, problem, reusable_score, hit_count, verified, experience_type, solution, files_modified, commands_run, "
            "COALESCE(apply_count,0), session_id FROM problem_solutions "
            "WHERE reusable_score >= 8 AND (experience_type IS NULL OR experience_type NOT IN ('PROMOTED','CORE','ARCHIVED','STALE')) "
            "ORDER BY hit_count DESC"
        ).fetchall()
        sol_rows = [r[:6] for r in rows
                    if tier(r[4], r[1], r[6], r[7], r[8], r[9], r[5], eid=r[0], origin_session=r[10]) == "verified"]
        # 2) recurrence_improvements verified
        imp_rows = c.execute(
            "SELECT improvement_id, rule_id, pre_metric, post_metric, status "
            "FROM recurrence_improvements WHERE verified=1 AND status='VERIFIED'"
        ).fetchall()
    return sol_rows, imp_rows


def cmd_list():
    sol_rows, imp_rows = _candidates()
    print(f"=== 승격 후보 · solutions {len(sol_rows)} + improvements {len(imp_rows)} ===")
    print()
    print(f"[solutions] 등급 verified(근거 + 다른 세션 성공 기록) · score≥8 · 승격·보관 아님")
    for r in sol_rows:
        p = (r[1] or "")[:60]
        print(f"  #{r[0]:>3} score={r[2]} hits={r[3]} · {p}")
    print()
    print(f"[improvements] verified=1 · VERIFIED")
    for r in imp_rows:
        print(f"  #{r[0]:>3} rule={r[1]} pre={r[2]:.1f}→post={r[3]:.1f}")


def cmd_mark(args):
    sid = int(args[0])
    if sid not in {r[0] for r in _candidates()[0]} and "--force" not in args:
        # 87차: 수동 마크도 같은 계약 — 근거·독립 성공 기록 없는 승격 차단 (사용자 명시 --force 만 예외)
        print(f"[GUARD] solution #{sid} 는 등급 verified 가 아님 (근거 + 다른 세션의 근거 있는 성공 기록 필요) · 승격 안 함")
        sys.exit(1)
    now = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(DB) as c:
        c.execute(
            "UPDATE problem_solutions SET experience_type='PROMOTED', ts = ? WHERE id = ?",
            (now, sid)
        )
    print(f"[OK] solution #{sid} → PROMOTED")


def cmd_auto(args):
    if "--confirm" not in args:
        print("[GUARD] --confirm 필요 (사용자 승인 명시)")
        print("예: python promote-experience.py auto --confirm")
        sys.exit(1)
    sol_rows, _ = _candidates()
    now = datetime.now().isoformat(timespec="seconds")
    marked = 0
    with sqlite3.connect(DB) as c:
        for r in sol_rows:
            c.execute(
                "UPDATE problem_solutions SET experience_type='PROMOTED', ts=? WHERE id=?",
                (now, r[0])
            )
            marked += 1
    print(f"[OK] {marked} solutions → PROMOTED")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    args = sys.argv[2:]
    if cmd == "list":
        cmd_list()
    elif cmd == "mark":
        cmd_mark(args)
    elif cmd == "auto":
        cmd_auto(args)
    else:
        print(f"unknown: {cmd}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
