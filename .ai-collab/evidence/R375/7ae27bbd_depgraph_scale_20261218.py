#!/usr/bin/env python
"""M02-16 (구조·의존 그래프) 원문 «알고리즘은 대표 입력 규모별 시간/CPU/RAM 측정 및 병목 근거» 측정.

입력 = 이 저장소의 실제 소스(시험 제외)를 배수만큼 복제 · 복제본마다 파일 이름과 본문 속 이름을 함께 바꿔 이름이 겹치지 않게 함.
같은 이름 모양(same)은 이름을 바꾸지 않은 복제(동적 경로 문자열이 같은 이름 전부에 이어지는 최악 모양).
측정 = 별도 프로세스에서 quality-baseline.depgraph 1회 · 벽시계·CPU·최대 작업 집합 · 구간은 cProfile 누적(별도 실행).
운영 파일을 바꾸지 않는다 (모두 임시 폴더). 사용: python <이 파일> [반복=3]
"""
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CHILD = r'''
import sys, time, json, importlib.util, cProfile, pstats
t0 = time.perf_counter()
sp = importlib.util.spec_from_file_location("qb", sys.argv[1]); qb = importlib.util.module_from_spec(sp); sp.loader.exec_module(qb)
prof = cProfile.Profile() if sys.argv[2] == "1" else None
w, c = time.perf_counter(), time.process_time()
if prof: prof.enable()
d = qb.depgraph("scale")
if prof: prof.disable()
out = {"wall": time.perf_counter() - w, "cpu": time.process_time() - c, "files": d["files_scanned"], "nodes": d["nodes"], "edges": d["edges"],
       "cycles": d["cycles_found"], "svg_error": d.get("svg_error")}
import psutil
out["peak_mb"] = psutil.Process().memory_info().peak_wset / 1048576
if prof:
    s = pstats.Stats(prof).stats
    want = {"parse": "compile", "walk": "walk", "import_targets": "_import_targets", "cycles": "simple_cycles", "layout": "spring_layout",
            "savefig": "savefig", "manifest": "write_manifest", "findall": "findall", "read_text": "read_text", "json_dumps": "dumps"}
    out["cum"] = {k: round(sum(v[3] for f, v in s.items() if f[2] == n or (k == "parse" and "built-in method builtins.compile" in f[2])), 3)
                  for k, n in want.items()}
print("@@" + json.dumps(out))
'''


def build(dst: Path, scale: float, same: bool) -> None:
    src = [p for b in ("scripts", "hooks") for p in (ROOT / ".claude" / b).rglob("*.py")
           if "tests" not in p.parts and "__pycache__" not in p.parts]
    src.sort()
    if scale < 1:
        src = src[::round(1 / scale)]
    stems = sorted({p.stem for p in src if p.stem != "__init__"}, key=len, reverse=True)
    rx = re.compile(r"(?<![\w-])(" + "|".join(map(re.escape, stems)) + r")(?![\w-])")
    for k in range(max(1, int(scale))):
        for p in src:
            rel = p.relative_to(ROOT)
            txt = p.read_text(encoding="utf-8", errors="replace")
            if k:
                parts = list(rel.parts)
                if same:
                    parts.insert(2, "copy%d" % k)
                else:
                    txt = rx.sub(lambda m: m.group(1) + "_%d" % k, txt)
                    if p.stem != "__init__":
                        parts[-1] = "%s_%d.py" % (p.stem, k)
                rel = Path(*parts)
            q = dst / rel
            q.parent.mkdir(parents=True, exist_ok=True)
            q.write_text(txt, encoding="utf-8")


def run(tree: Path, prof: bool) -> dict:
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", CHILD, str(ROOT / ".claude/scripts/quality-baseline.py"), "1" if prof else "0"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900, cwd=str(tree),
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(tree), "GIT_CEILING_DIRECTORIES": str(tree.parent)},
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    line = next((x for x in r.stdout.splitlines() if x.startswith("@@")), None)
    return json.loads(line[2:]) if line else {"error": (r.stderr or r.stdout)[-600:]}


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    res = []
    for shape, scale in (("distinct", 0.25), ("distinct", 1), ("distinct", 4), ("distinct", 10), ("same", 4), ("same", 10)):
        with tempfile.TemporaryDirectory(prefix="depgraph-scale-") as td:
            tree = Path(td)
            build(tree, scale, shape == "same")
            rs = [run(tree, False) for _ in range(n)]
            bad = [x for x in rs if "error" in x]
            row = {"shape": shape, "scale": scale, "runs": n, "errors": bad}
            if not bad:
                row.update({k: rs[0][k] for k in ("files", "nodes", "edges", "cycles", "svg_error")})
                for k in ("wall", "cpu", "peak_mb"):
                    v = [x[k] for x in rs]
                    row[k] = {"median": round(statistics.median(v), 2), "min": round(min(v), 2), "max": round(max(v), 2)}
                row["profile_cum_sec"] = run(tree, True).get("cum")
            res.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    out = Path(__file__).with_suffix(".json")
    out.write_text(json.dumps({"python": sys.version.split()[0], "rows": res}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
