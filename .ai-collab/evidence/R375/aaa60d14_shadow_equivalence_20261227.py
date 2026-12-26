"""R375@aaa60d14 — impact_selection 색인 판정(기본 1) 대 레거시 판정 동등성: 실제 커밋 변경 목록으로 대조 (12-27).

읽기 전용 · 시험 실행 없음. 최근 N 개 커밋(병합 제외)마다 `git diff-tree --name-only` 로 바뀐 파일 목록을 얻고,
현재 작업 트리 기준으로 `_impact_selection(cwd, changed, False)`(레거시) 와 `(…, True)`(색인) 결과를 비교한다.
실행: python -X utf8 <이 파일> <저장소 루트> <커밋 수> <결과 json>
"""
import json
import subprocess
import sys
import time
from pathlib import Path

root = Path(sys.argv[1]).resolve()
n = int(sys.argv[2])
out = Path(sys.argv[3])
sys.path.insert(0, str(root / ".claude" / "scripts" / "lib"))
import independent_verifier as iv  # noqa: E402

shas = subprocess.run(["git", "rev-list", "--no-merges", "-n", str(n), "HEAD"], cwd=root,
                      capture_output=True, text=True, encoding="utf-8", check=True).stdout.split()
rows = []
for sha in shas:
    changed = subprocess.run(["git", "diff-tree", "--no-commit-id", "--name-only", "-r", sha], cwd=root,
                             capture_output=True, text=True, encoding="utf-8", check=True).stdout.split("\n")
    changed = [c for c in changed if c]
    t0 = time.perf_counter()
    try:
        old = iv._impact_selection(root, changed, False)
        t1 = time.perf_counter()
        new = iv._impact_selection(root, changed, True)
        t2 = time.perf_counter()
    except Exception as e:  # noqa: BLE001
        rows.append({"sha": sha[:12], "changed": len(changed), "error": "%s: %s" % (type(e).__name__, e)})
        continue
    rows.append({"sha": sha[:12], "changed": len(changed),
                 "same": old == new,
                 "tests_legacy": len(old["tests"]), "tests_index": len(new["tests"]),
                 "only_legacy": sorted(set(old["tests"]) - set(new["tests"]))[:20],
                 "only_index": sorted(set(new["tests"]) - set(old["tests"]))[:20],
                 "full_legacy": old.get("full"), "full_index": new.get("full"),
                 "why_same": old.get("why") == new.get("why"),
                 "sec_legacy": round(t1 - t0, 3), "sec_index": round(t2 - t1, 3)})
summary = {"commits": len(rows), "same": sum(1 for r in rows if r.get("same")),
           "differ": sum(1 for r in rows if r.get("same") is False),
           "error": sum(1 for r in rows if "error" in r)}
tmp = out.with_suffix(out.suffix + ".tmp")
tmp.write_text(json.dumps({"summary": summary, "rows": rows}, ensure_ascii=False, indent=1), encoding="utf-8")
tmp.replace(out)
print(json.dumps(summary, ensure_ascii=False))
for r in rows:
    if r.get("same") is not True:
        print(json.dumps(r, ensure_ascii=False)[:600])
