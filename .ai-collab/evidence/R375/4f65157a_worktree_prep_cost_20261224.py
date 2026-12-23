"""R375 4f65157a 잔여 «새 작업트리 비용 표본» — 실제 게이트 결과 파일의 prep_sec·worktree_created 집계 (읽기 전용).

gate-isolated.py 362행(12-20)부터 게이트 결과에 worktree 준비 시간(생성·트리 펼치기)을 남긴다.
실행: python -X utf8 .ai-collab/evidence/R375/4f65157a_worktree_prep_cost_20261224.py  (저장소 최상위에서)
출력: 같은 폴더 4f65157a_worktree_prep_cost_20261224.json (경로는 파일 이름만)
"""
import glob
import json
import os
import statistics as st
from datetime import datetime
from pathlib import Path

rows = []
for p in sorted(glob.glob(".claude/state/**/*.json", recursive=True)):
    if os.path.basename(p) == "regression-gate.json":
        continue                     # 최신 결과의 복사본 (같은 표본 이중 집계 방지)
    try:
        if os.path.getsize(p) > 5_000_000:
            continue
        text = open(p, encoding="utf-8").read()
    except (OSError, UnicodeDecodeError):
        continue
    if '"prep_sec"' not in text:
        continue
    try:
        data = json.loads(text)
    except ValueError:
        continue

    def walk(o):
        if isinstance(o, dict):
            if "prep_sec" in o:
                rows.append({"file": os.path.basename(p), "prep_sec": o.get("prep_sec"),
                             "worktree_created": o.get("worktree_created"),
                             "file_mtime": datetime.fromtimestamp(os.path.getmtime(p)).strftime("%Y-%m-%d %H:%M")})
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(data)


def summary(flag):
    v = [r["prep_sec"] for r in rows if r["worktree_created"] is flag and isinstance(r["prep_sec"], (int, float))]
    if not v:
        return {"n": 0}
    return {"n": len(v), "min": round(min(v), 2), "median": round(st.median(v), 2), "max": round(max(v), 2)}


events = {}
log = Path(".claude/logs/gate-reuse.log")
if log.is_file():
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            ev = json.loads(line).get("event")
        except ValueError:
            continue
        events[ev] = events.get(ev, 0) + 1

out = {"reuse_log_events": events, "total": len(rows), "created": summary(True), "reused": summary(False), "unknown": summary(None), "rows": rows}
Path(__file__).with_suffix(".json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
print(json.dumps({k: out[k] for k in ("reuse_log_events", "total", "created", "reused", "unknown")}, ensure_ascii=False))
