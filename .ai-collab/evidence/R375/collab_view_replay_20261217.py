#!/usr/bin/env python3
"""view(lib/collab_view.py) 실제 이력 재생 — 최근 N 개 검토 판마다 그 커밋의 state.json 으로 다시 만들고 누락을 독립 계산으로 대조 (읽기 전용).
사용: python -X utf8 .ai-collab/evidence/R375/collab_view_replay_20261217.py [판 수=12] · 표준 출력 JSON"""
import importlib.util
import json
import os
import subprocess
import sys
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PATH = ".ai-collab/reviews/R375.md"


def load(name, rel):
    s = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


def git(*a):
    return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True,
                          creationflags=0x08000000 if os.name == "nt" else 0).stdout.decode("utf-8", "replace")


def main(n):
    mod, cv = load("acr", ".claude/scripts/ai-collab-report.py"), load("cv", ".claude/scripts/lib/collab_view.py")
    led = cv.ledger_items(json.loads(mod.LEDGER.read_text(encoding="utf-8"))) if mod.LEDGER.is_file() else {}
    rows, prev = [], None
    for c in reversed(git("log", "--format=%H", f"-n{n + 1}", mod._remote_ref(), "--", PATH).split()):
        text, st = git("show", f"{c}:{PATH}"), json.loads(git("show", f"{c}:.ai-collab/state.json") or "null")
        blob = git("rev-parse", f"{c}:{PATH}").strip()
        if prev is None:
            prev = text
            continue
        rids = {p.rsplit("/", 1)[-1][:-3] for p in git("ls-tree", "-r", "--name-only", c, "--", ".ai-collab/reviews").split()}
        row = {"commit": c[:8], "full": len(text)}
        try:
            tracemalloc.start()
            t0, c0 = time.perf_counter(), time.process_time()
            v = cv.build(text, st, mod, "R375", blob, prev, rids, led)
            row.update(wall_ms=round((time.perf_counter() - t0) * 1000), cpu_ms=round((time.process_time() - c0) * 1000),
                       py_peak_mb=round(tracemalloc.get_traced_memory()[1] / 1e6, 1))
            tracemalloc.stop()
            # 독립 계산: 기존 큐가 내는 열린 key 전부가 보기에 있는가 · 직전 판에 없던 줄이 전부 보기에 있는가
            seen, done = st["review_items_seen"], st.get("review_items_done") or {}
            opened = [k for k, x in seen.items() if x.get("rid") == "R375" and k not in done and x.get("legacy") not in done]
            norm = mod._norm_text(v["text"])
            old = {mod._norm_text(x) for x in prev.split("\n")}
            new = [x for x in (mod._norm_text(y) for y in text.split("\n")) if x and x not in old]
            # 제목에 사용자 결정·제약이 있는 절의 줄이 (원장 key 줄 표시 말고) 빠졌는가
            keep = [s for s in v["sections"] if s["head"] and cv.KEEP_RX.search(s["head"])]
            lost = [ln for s in keep for ln in s["text"].split("\n") if mod._norm_text(ln) and mod._norm_text(ln) not in norm
                    and not (mod._REVIEW_ITEM_RX.match(ln) or mod._REVIEW_NUM_RX.match(ln))]
            row.update(view=len(v["text"]), ratio=round(len(v["text"]) / len(text), 3), open=len(opened),
                       open_missing=[k for k in opened if k not in v["text"] or mod._norm_text(seen[k]["text"]) not in norm],
                       new_lines=len(new), new_missing=sum(x not in norm for x in new), keep_sections=len(keep), keep_lines_lost=len(lost),
                       unreg_indexed=v["unreg_indexed"], index=v["index"])
        except cv.Hold as e:
            row["hold"] = str(e)
        rows.append(row)
        prev = text
    ok = [r for r in rows if "hold" not in r]
    print(json.dumps({"revisions": len(rows), "held": len(rows) - len(ok), "open_missing": sum(len(r["open_missing"]) for r in ok),
                      "new_missing": sum(r["new_missing"] for r in ok), "keep_lines_lost": sum(r["keep_lines_lost"] for r in ok),
                      "claude_tokens": "UNKNOWN", "rows": rows}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 12)
