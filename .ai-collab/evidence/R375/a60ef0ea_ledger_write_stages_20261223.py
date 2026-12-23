"""R375@a60ef0ea — prompt-dispatch.log 의 ledger-write 구간 실로그 집계 (12-23).

구간 값은 ledger-auto-register 훅 시작부터의 누적 ms (.claude/hooks/prompt/_common.py Ctx.mark).
그래서 구간별 소요 = 이웃 표시의 차이로 계산한다:
  before_lock = lock-wait − 직전 표시 (잠금 진입 전 + 잠금 대기)
  load = load − lock-wait · apply = apply − load · save = save − apply
  after_save = ledger-write − (save 또는 apply) (잠금 해제·호출 반환)
읽기 전용 · 실행: python -X utf8 <이 파일> [로그 경로]
"""
import re
import statistics as st
import sys
from pathlib import Path

LOG = Path(sys.argv[1] if len(sys.argv) > 1 else ".claude/logs/prompt-dispatch.log")
PFX = "ledger-auto-register."


def pct(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * p / 100
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (k - lo), 1)


rows = []
for line in LOG.read_text(encoding="utf-8", errors="replace").splitlines():
    if PFX + "ledger-write.lock-wait=" not in line:
        continue
    ts = line[1:26]
    total = re.search(r"total=(\d+)ms", line)
    marks = re.findall(r"ledger-auto-register\.([\w.-]+)=(\d+)", line)
    seq = [(k, int(v)) for k, v in marks]
    d = dict(seq)
    names = [k for k, _ in seq]
    i = names.index("ledger-write.lock-wait")
    prev = seq[i - 1][1] if i > 0 else 0
    last_in = d.get("ledger-write.save", d.get("ledger-write.apply"))
    rows.append({
        "ts": ts,
        "total": int(total.group(1)) if total else None,
        "hook": int(re.search(r"ledger-auto-register=(\d+)", line).group(1)),
        "before_lock": d["ledger-write.lock-wait"] - prev,
        "load": d["ledger-write.load"] - d["ledger-write.lock-wait"],
        "apply": d["ledger-write.apply"] - d["ledger-write.load"],
        "save": (d["ledger-write.save"] - d["ledger-write.apply"]) if "ledger-write.save" in d else None,
        "after_save": d["ledger-write"] - last_in,
        "ledger_write": d["ledger-write"] - prev,
    })

print(f"표본 {len(rows)}건 · {rows[0]['ts'] if rows else '-'} ~ {rows[-1]['ts'] if rows else '-'}")
for k in ["before_lock", "load", "apply", "save", "after_save", "ledger_write", "hook", "total"]:
    xs = [r[k] for r in rows if r[k] is not None]
    if xs:
        print(f"{k:12s} n={len(xs):3d} p50={pct(xs, 50)} p95={pct(xs, 95)} max={max(xs)} mean={round(st.mean(xs), 1)}")
