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


if __name__ == "__main__":
    main()
