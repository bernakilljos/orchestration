"""R375 883e0afc 보완 (리뷰 2026-12-22 073af4ee «실제 이벤트 원자료와 기준 대조 잔여»).

사용: python -X utf8 883e0afc_raw_events_check.py — 읽기 전용 (운영 로그를 읽기만 한다).
- 원자료: .claude/logs/orca-10min-loop.log 의 «시작 보류 · blocked» 줄 전부.
- 기준: lib/repair_sandbox.admission_thresholds() 를 그대로 불러 쓴다 (값 하드코딩 X).
- 이벤트마다 로그에 찍힌 used/limit/pct/free 로 admission_now 와 같은 식을 다시 계산해
  ① commit 여유 부족 (free − task_est×margin < min_free) ② 상한 초과 (pct > block_pct)
  ③ 회복 대기 (직전 blocked · pct > block_pct − gap) 중 무엇에 해당하는지 판정하고,
  로그가 적은 사유와 같은지 대조한다. 물리 RAM 여유는 로그에 없어 [미측정].
결과: 같은 폴더 883e0afc_raw_events_20261222.jsonl (이벤트별) · 요약은 표준 출력."""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import repair_sandbox  # noqa: E402

LOG = ROOT / ".claude" / "logs" / "orca-10min-loop.log"
OUT = Path(__file__).with_name("883e0afc_raw_events_20261222.jsonl")
PAT = re.compile(r"^\[(?P<ts>[^\]]+)\].*?commit\) 부족: (?P<used>[\d.]+)/(?P<limit>[\d.]+)GB \((?P<pct>[\d.]+)%\)"
                 r" · 여유 (?P<free>[\d.]+)GB.*?· blocked · 새로 시작 가능 0 · (?P<why>[^(]+?)\s*\(")


def main() -> None:
    t = repair_sandbox.admission_thresholds()
    need = t["task_est_gb"] * t["margin"]
    rows, unparsed = [], 0
    for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        if "시작 보류 · blocked" not in line:
            continue
        m = PAT.search(line)
        if not m:
            unparsed += 1
            continue
        pct, free, limit = float(m["pct"]), float(m["free"]), float(m["limit"])
        low = free - need < t["min_free_gb"]
        over = pct > t["block_pct"]
        held = pct > t["block_pct"] - t["gap"]
        logged = m["why"].strip()
        if logged.startswith("commit 여유 부족"):
            expect_ok = low
        elif logged.startswith("회복 대기"):
            expect_ok = (not low and not over) and held
        else:
            expect_ok = over
        rows.append({"ts": m["ts"], "used_gb": float(m["used"]), "limit_gb": limit, "pct": pct, "free_gb": free,
                     "logged_reason": logged, "calc_low_commit": low, "calc_over_block": over,
                     "calc_in_recovery_band": held,
                     "effective_cap_pct": round(min(t["block_pct"], 100 * (1 - (t["min_free_gb"] + need) / limit)), 1),
                     "matches_policy": expect_ok})
    with OUT.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    c = Counter(r["logged_reason"].split(" (")[0] for r in rows)
    mism = [r for r in rows if not r["matches_policy"]]
    print(json.dumps({"thresholds": {k: t[k] for k in ("task_est_gb", "margin", "min_free_gb", "block_pct", "gap")},
                      "need_gb": need, "events": len(rows), "unparsed": unparsed, "by_reason": c,
                      "policy_mismatch": len(mism), "mismatch_sample": mism[:3],
                      "first": rows[0]["ts"] if rows else None, "last": rows[-1]["ts"] if rows else None,
                      "free_min": min((r["free_gb"] for r in rows), default=None),
                      "free_max_commit_reason": max((r["free_gb"] for r in rows if r["calc_low_commit"]), default=None)},
                     ensure_ascii=False, indent=1))


CHAIN_OUT = Path(__file__).with_name("883e0afc_recovery_chain_20261222.jsonl")
METRIC = re.compile(r"^\[(?P<ts>[^\]]+)\].*?Metrics:.*?commit [\d.]+/[\d.]+GB \((?P<pct>[\d.]+)%\)")
REASON = re.compile(r"· blocked · 새로 시작 가능 0 · (?P<why>[^(]+?)\s*\(")


def loops() -> list:
    """10분 루프 회차별 (시각, commit %, blocked 사유 또는 None) — START 줄로 회차를 끊는다."""
    out, cur = [], None
    for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=== 10-Min Loop START ===" in line:
            if cur:
                out.append(cur)
            cur = {"ts": line[1:line.find("]")], "pct": None, "blocked": None}
        elif cur is None:
            continue
        elif (m := METRIC.search(line)):
            cur["pct"] = float(m["pct"])
        elif "시작 보류 · blocked" in line and (r := REASON.search(line)):
            cur["blocked"] = r["why"].strip()
    if cur:
        out.append(cur)
    return out


def recovery_chain() -> dict:
    """리뷰 4001930c: 회복 대기 이벤트마다 ① 직전 회차 상태 ② 그 뒤 처음 풀린(blocked 아님) 회차와 그때 % 를 잇는다.
    기대: 직전 회차는 blocked(상한 초과·commit 부족·회복 대기) · 해제 회차 % ≤ block_pct − gap."""
    t = repair_sandbox.admission_thresholds()
    release = t["block_pct"] - t["gap"]
    L = loops()
    rows = []
    for i, c in enumerate(L):
        if not (c["blocked"] or "").startswith("회복 대기"):
            continue
        prev = L[i - 1] if i else None
        nxt = next((x for x in L[i + 1:] if x["pct"] is not None and not x["blocked"]), None)
        rows.append({"ts": c["ts"], "pct": c["pct"],
                     "prev_ts": prev and prev["ts"], "prev_state": prev and (prev["blocked"] or "통과"),
                     "prev_pct": prev and prev["pct"],
                     "resume_ts": nxt and nxt["ts"], "resume_pct": nxt and nxt["pct"],
                     "prev_blocked": bool(prev and prev["blocked"]),
                     "resume_below_release": bool(nxt and nxt["pct"] <= release)})
    with CHAIN_OUT.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return {"loops": len(L), "recovery_events": len(rows), "release_pct": release,
            "prev_state": Counter((r["prev_state"] or "없음").split(" (")[0] for r in rows),
            "prev_not_blocked": [r["ts"] for r in rows if not r["prev_blocked"]],
            "no_resume_yet": [r["ts"] for r in rows if not r["resume_ts"]],
            "resume_above_release": [(r["ts"], r["resume_pct"]) for r in rows if r["resume_ts"] and not r["resume_below_release"]]}


if __name__ == "__main__":
    main()
    print(json.dumps({"recovery_chain": recovery_chain()}, ensure_ascii=False, indent=1, default=list))
