"""R375 128b0e41 «개선후정체실측» (2026-12-15) — 정체 개선 조치 전후를 원장·Git 이력으로 잰다. 읽기 전용.

지표 (KST 일 단위):
  closed      = review_items_done(R375) 의 at 일자별 종결 수
  verified    = 하위 기준 중 현재 verified/user_accepted 인 것의 기록 시각(at) 일자별 수
  reviews     = .ai-collab/reviews/R375.md 를 바꾸고 reports/R375.md 는 안 바꾼 커밋 수 (같은 Git 계정이라 작성자 구분 불가)
  reports     = .ai-collab/reports/R375.md 를 바꾼 커밋 수
  turnaround  = 검토 커밋 → 그 뒤 첫 보고 커밋까지 분 (중앙값)
  review_wait = 보고 커밋 → 그 뒤 첫 검토 커밋까지 분 (중앙값 · 검토자 쪽 대기)
개선 조치 시점 (원장·커밋 근거): 12-06 미ACK 재전달·보고-게이트 분리(85a51e4d·641ed5fa 대응) · 12-11 승인 형식 정정·자동 반영(c57492d2) · 12-15 같은 순위 S→M→L(c734235c).
사용: python -X utf8 128b0e41_stall_after_fix_measure.py > 결과.json
"""
import json
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
KST = timezone(timedelta(hours=9))
PHASES = [("A: ~12-06", "2026-12-03", "2026-12-06"), ("B: 12-07~12-11", "2026-12-07", "2026-12-11"),
          ("C: 12-12~12-14", "2026-12-12", "2026-12-14"), ("D: 12-15", "2026-12-15", "2026-12-15")]


def day(iso):
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(KST).strftime("%Y-%m-%d")


def commits(path):
    out = subprocess.run(["git", "-C", str(ROOT), "log", "--since=2026-12-03", "--format=%H|%an|%aI", "--", path],
                         capture_output=True, text=True, encoding="utf-8", timeout=60).stdout
    rows = []
    for ln in out.splitlines():
        h, a, t = ln.split("|", 2)
        rows.append((datetime.fromisoformat(t).astimezone(KST), a, h[:8]))
    return sorted(rows)


def main():
    st = json.loads((ROOT / ".ai-collab/state.json").read_text(encoding="utf-8"))
    closed = Counter(day(v["at"]) for v in st["review_items_done"].values() if v.get("rid") == "R375" and v.get("at"))
    r375 = {k for k, v in st["review_items_seen"].items() if v.get("rid") == "R375"}
    verified = Counter(day(c["at"]) for k, cs in st["review_items_criteria"].items() if k in r375
                       for c in cs.values() if c.get("state") in ("verified", "user_accepted") and c.get("at"))
    reps = commits(".ai-collab/reports/R375.md")
    rep_h = {h for _, _, h in reps}   # 검토자·보고자가 같은 Git 계정 → 작성자로 못 가름: 보고서를 안 건드린 검토 파일 커밋 = 검토
    revs = [r for r in commits(".ai-collab/reviews/R375.md") if r[2] not in rep_h]
    ev = sorted([(t, "rev") for t, _, _ in revs] + [(t, "rep") for t, _, _ in reps])
    turn, wait = [], []
    for i, (t, k) in enumerate(ev):
        nxt = next(((t2, k2) for t2, k2 in ev[i + 1:] if k2 != k), None)
        if nxt:
            (turn if k == "rev" else wait).append((t, (nxt[0] - t).total_seconds() / 60))
    out = {"phases": []}
    for name, a, b in PHASES:
        inr = lambda d: a <= d <= b  # noqa: E731
        days = (datetime.fromisoformat(b) - datetime.fromisoformat(a)).days + 1
        tt = [m for t, m in turn if inr(t.strftime("%Y-%m-%d"))]
        ww = [m for t, m in wait if inr(t.strftime("%Y-%m-%d"))]
        out["phases"].append({
            "phase": name, "days": days,
            "closed": sum(n for d, n in closed.items() if inr(d)),
            "criteria_verified": sum(n for d, n in verified.items() if inr(d)),
            "reviews": sum(1 for t, _, _ in revs if inr(t.strftime("%Y-%m-%d"))),
            "reports": sum(1 for t, _, _ in reps if inr(t.strftime("%Y-%m-%d"))),
            "turnaround_median_min": round(statistics.median(tt)) if tt else None, "turnaround_n": len(tt),
            "review_wait_median_min": round(statistics.median(ww)) if ww else None, "review_wait_n": len(ww),
        })
    out["closed_by_day"] = dict(sorted(closed.items()))
    out["verified_by_day"] = dict(sorted(verified.items()))
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    sys.exit(main())
