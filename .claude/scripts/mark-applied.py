#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""mark-applied — hit (검색됨) vs apply (실제 적용) 구분 (2026-10-19 #2).

사용자 명시: "검색됐다는 것과 실제 적용했다는 것은 다름"

사용:
  python mark-applied.py <id>                                              # apply_count++ (적용함 · 성공 판정 아님)
  python mark-applied.py <id> --result success|fail --evidence "<커밋·시험>"   # 적용 + 결과 기록 (87차)
  python mark-applied.py rec:<재발기록 번호> --result success|fail --evidence "…"   # 재발기록(recurrence_improvements)을 보고 고친 결과 (12-29 e580e73d)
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
    if not os.path.exists(os.path.join(hp, "_common.py")):     # 대상 폴더에 훅이 없으면 이 스크립트와 같은 판의 정본 사용
        hp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks", "prompt")
    if hp not in sys.path:
        sys.path.insert(0, hp)
    from _common import content_fingerprint   # 정본 지문 (등급 판정과 같은 함수)
    return content_fingerprint(solution, files, commands)


def _append(path, rec: dict) -> None:
    """결과 한 줄을 덧붙인다 (근거의 비밀값은 가림) — 앞 기록이 도중에 끊겨 줄바꿈이 없으면 먼저 줄을 바꾼다 (안 그러면 이번 기록까지 읽을 수 없는 줄이 된다)."""
    from redact import mask
    rec = {**rec, "evidence": mask(rec.get("evidence", ""))}
    with open(path, "ab+") as f:
        half = b""
        if f.seek(0, 2):
            f.seek(-1, 2)
            half = b"" if f.read(1) == b"\n" else b"\n"
        f.write(half + (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8"))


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
        _append(p, rec)                                         # 덧붙이기만 (기존 결과 보존)
        same = rec["session_id"] and rec["session_id"] == rec["origin_session"]
        print(f"[OK] solution #{sid} apply_count++ · 결과 {result} 기록"
              + (" (만든 세션과 같은 세션 = 독립 성공으로 세지 않음)" if same else ""))
    else:
        print(f"[OK] solution #{sid} apply_count++ ({now}) · 결과 미기록 = 성공 판정 아님")
    return 0


def mark_recurrence(imp_id: int, result: str, evidence: str) -> int:
    """재발기록 재사용 결과를 같은 결과 파일에 id «rec:N» 으로 덧붙인다 (해결책 번호와 섞이지 않음 · DB 는 읽기만).
    지문 = 원인 + 해결 이력 → 다시 재발하거나 새로 고치면 옛 결과를 물려받지 않는다. success 는 지금 VERIFIED 인 기록만."""
    if result not in ("success", "fail") or not evidence.strip():
        print("재발기록에는 --result success|fail 과 --evidence <커밋 SHA·시험 명령·결과> 가 필요", file=sys.stderr)
        return 2
    from pathlib import Path
    if not os.path.exists(DB):
        print(f"재발기록 {imp_id} 없음", file=sys.stderr)
        return 2
    c = sqlite3.connect(Path(DB).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        row = c.execute("SELECT root_cause, improvement_plan, status, problem_summary FROM recurrence_improvements WHERE improvement_id=?", (imp_id,)).fetchone()
        org = c.execute("SELECT session_id FROM recurrence_events WHERE improvement_id=? ORDER BY id LIMIT 1", (imp_id,)).fetchone()
    except sqlite3.Error as e:
        print(f"재발기록 조회 실패: {e}", file=sys.stderr)
        return 2
    finally:
        c.close()
    if not row:
        print(f"재발기록 {imp_id} 없음", file=sys.stderr)
        return 2
    if result == "success" and row[2] != "VERIFIED":
        print(f"재발기록 {imp_id} 는 지금 {row[2]} — 확정된 해결이 아니라 재사용 성공으로 적지 않음", file=sys.stderr)
        return 2
    rec = {"id": f"rec:{imp_id}", "fingerprint": _fingerprint(row[0], row[1], ""), "result": result,
           "session_id": os.environ.get("CLAUDE_CODE_SESSION_ID", ""), "origin_session": (org[0] if org else "") or "",
           "solver_session": next((p[7:] for p in (row[3] or "").split("|") if p.startswith("solver=")), ""),
           "evidence": evidence.strip(), "ts": datetime.now().isoformat(timespec="seconds"),
           "env": {"platform": platform.system().lower(), "python": "%d.%d" % sys.version_info[:2]}}
    _append(os.path.join(ROOT, ".claude", "state", "experience-outcomes.jsonl"), rec)
    print(f"[OK] 재발기록 {imp_id} · 재사용 결과 {result} 기록")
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
        if args[0].startswith("rec:") and args[0][4:].isdigit():
            sys.exit(mark_recurrence(int(args[0][4:]), opts.get("--result", ""), opts.get("--evidence", "")))
        try:
            sid = int(args[0])
        except ValueError:
            print(f"ID 숫자 필요: {args[0]}", file=sys.stderr)
            sys.exit(2)
        sys.exit(mark(sid, opts.get("--result", ""), opts.get("--evidence", "")))


if __name__ == "__main__":
    main()
