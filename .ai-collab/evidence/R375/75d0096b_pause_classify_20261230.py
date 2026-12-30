# -*- coding: utf-8 -*-
"""75d0096b: dispatch-log.jsonl 의 메모리 pause/resume 분류 (읽기 전용).
시험 = 시험 고정값(commit 25.0% · 여유 24.0GB · 물리 None%)을 가진 pause 와 그 바로 뒤 짝 resume. 실제 측정은 «물리 None%» 를 남기지 않는다.
사용: python -X utf8 75d0096b_pause_classify_20261230.py <dispatch-log.jsonl>"""
import collections
import json
import sys
from datetime import datetime

rows = [json.loads(x) for x in open(sys.argv[1], encoding="utf-8") if x.strip()]
ev = [r for r in rows if r.get("event") in ("pause", "resume") and r.get("why") == "memory"]
T = lambda r: datetime.fromisoformat(r["at"])
out, detail, last, days = collections.Counter(), collections.Counter(), None, collections.Counter()
for r in ev:
    if r["event"] == "pause":
        d = r.get("detail", "")
        kind = "시험" if d == "commit 25.0% · 여유 24.0GB · 물리 None%" else ("불명" if "None" in d or not d else "실제")
        if kind != "실제":
            detail[d] += 1
        last = (kind, r)
    else:
        kind = last[0] if last else "불명"
        if last and kind == "시험" and (T(r) - T(last[1])).total_seconds() > 5:
            kind = "불명"
        last = None
    out[kind, r["event"]] += 1
    if kind == "시험":
        days[r["at"][:10]] += 1
tot = collections.Counter()
for (k, _), n in out.items():
    tot[k] += n
print(json.dumps({"전체": len(ev), "분류": dict(tot), "세부": {f"{a}/{b}": n for (a, b), n in out.items()}, "시험_날짜별(UTC)": dict(days),
                  "실제가 아닌 detail": dict(detail), "시험_마지막": max((r["at"] for r in ev if "물리 None%" in r.get("detail", "")), default=None)}, ensure_ascii=False, indent=1))
