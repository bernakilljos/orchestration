#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""mark-applied — hit (검색됨) vs apply (실제 적용) 구분 (2026-10-19 #2).

사용자 명시: "검색됐다는 것과 실제 적용했다는 것은 다름"

사용:
  python mark-applied.py <id>                                              # apply_count++ (적용함 · 성공 판정 아님)
  python mark-applied.py <id> --result success|fail --evidence "<커밋·시험>"   # 적용 + 결과 기록 (87차)
  python mark-applied.py stats                                             # hit vs apply 비율 통계

87차: 적용 횟수(apply_count)는 성공 증거가 아니다 — 결과(success/fail)·근거·기록한 세션·해결책 판 지문을
  .claude/state/experience-outcomes.jsonl 에 한 줄씩 남긴다 (운영 DB 스키마 변경 없음). 등급 정본 _common.experience_tier 가
  «만든 세션이 아닌 세션의 근거 있는 success» 를 검증완료 조건으로 읽는다.
"""
from __future__ import annotations
import json, os, platform, sqlite3, sys
from datetime import datetime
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


def _fingerprint(solution, files, commands) -> str:
    hp = os.path.join(ROOT, ".claude", "hooks", "prompt")
    if hp not in sys.path:
        sys.path.insert(0, hp)
    from _common import content_fingerprint   # 정본 지문 (등급 판정과 같은 함수)
    return content_fingerprint(solution, files, commands)


def mark(sid: int, result: str = "", evidence: str = "", outcomes_path: str = "") -> int:
    if result and result not in ("success", "fail"):
        print("--result 는 success 또는 fail", file=sys.stderr)
        return 2
    if result and not evidence.strip():
        print("--result 에는 --evidence <커밋 SHA·시험 명령·결과> 가 필요 (근거 없는 성공 기록 금지)", file=sys.stderr)
        return 2
    now = datetime.now().isoformat(timespec="seconds")
    with sqlite3.connect(DB) as c:
        row = c.execute("SELECT session_id, solution, files_modified, commands_run FROM problem_solutions WHERE id=?",
                        (sid,)).fetchone()
        if not row:
            print(f"solution #{sid} 없음", file=sys.stderr)
            return 2
        c.execute(
            "UPDATE problem_solutions SET apply_count = COALESCE(apply_count,0) + 1, last_apply_ts=? WHERE id=?",
            (now, sid)
        )
    if result:
        rec = {"id": sid, "fingerprint": _fingerprint(row[1], row[2], row[3]), "result": result,
               "session_id": os.environ.get("CLAUDE_CODE_SESSION_ID", ""), "origin_session": row[0] or "",
               "evidence": evidence.strip()[:500], "ts": now,
               # 12-19 R375 d09a9756: 성공한 환경을 함께 남긴다 (promote-experience._env_now 와 같은 키) — 종전엔 env 가 없어
               #   경험 후보의 환경 일치 확인이 한 번도 실행되지 않았다
               "env": {"platform": platform.system().lower(), "python": "%d.%d" % sys.version_info[:2]}}
        p = outcomes_path or os.path.join(ROOT, ".claude", "state", "experience-outcomes.jsonl")
        with open(p, "a", encoding="utf-8") as f:               # 덧붙이기만 (기존 결과 보존)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        same = rec["session_id"] and rec["session_id"] == rec["origin_session"]
        print(f"[OK] solution #{sid} apply_count++ · 결과 {result} 기록"
              + (" (만든 세션과 같은 세션 = 독립 성공으로 세지 않음)" if same else ""))
    else:
        print(f"[OK] solution #{sid} apply_count++ ({now}) · 결과 미기록 = 성공 판정 아님")
    return 0


def stats():
    with sqlite3.connect(DB) as c:
        rows = c.execute(
            "SELECT COUNT(*), SUM(hit_count), SUM(apply_count) FROM problem_solutions"
        ).fetchone()
        total, hits, applies = rows[0], rows[1] or 0, rows[2] or 0
        # 적용률 (apply/hit) — 검색된 것 중 실제 적용된 비율
        ratio = (applies / hits * 100) if hits else 0
        # 적용된 적 있는 solution 수
        with_apply = c.execute("SELECT COUNT(*) FROM problem_solutions WHERE apply_count > 0").fetchone()[0]
    print(f"=== Hit vs Apply 구분 (2026-10-19 #2) ===")
    print(f"- 총 solutions: {total}")
    print(f"- 누적 hit (검색됨): {hits}")
    print(f"- 누적 apply (실제 적용): {applies}")
    print(f"- 적용률 (apply/hit): {ratio:.1f}%")
    print(f"- 적용된 solution 수: {with_apply}/{total}")
    print()
    print("note: 검색만 됐다 ≠ 적용 성공 · apply_count 가 신뢰 지표")


def main():
    args = sys.argv[1:]
    if not args or args[0] == "stats":
        stats()
    else:
        opts = dict(zip(args[1::2], args[2::2]))
        try:
            sid = int(args[0])
        except ValueError:
            print(f"ID 숫자 필요: {args[0]}", file=sys.stderr)
            sys.exit(2)
        sys.exit(mark(sid, opts.get("--result", ""), opts.get("--evidence", "")))


if __name__ == "__main__":
    main()
