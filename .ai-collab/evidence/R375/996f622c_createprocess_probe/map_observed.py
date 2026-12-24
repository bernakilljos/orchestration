"""996f622c 관측 기록(jsonl) ↔ 정적 spawn 지도(996f622c_spawn_ast_map_20261217.json) 대조.
사용: python map_observed.py <관측.jsonl> [<출력.json>]
- 관측 줄의 file:line 이 지도의 spawn 지점과 같으면 «관측됨» — 실제 flags 숫자 집합 · env 구분(inherit/custom/empty) 집합을 붙인다.
- 지도 밖 위치(라이브러리 내부·간접 래퍼)는 «지도 밖» 으로 따로 센다 (추정해서 지도 지점에 붙이지 않음).
"""
import ast
import json
import os
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[3]
MAP = Path(sys.argv[3]) if len(sys.argv) > 3 else HERE.parent / "996f622c_spawn_ast_map_20261217.json"


def rel(p: str) -> str:
    try:
        return Path(p).resolve().relative_to(KIT).as_posix()
    except Exception:
        return p.replace("\\", "/")


_AST = {}


def call_start(path: str, line: int) -> int:
    """실행 프레임 줄 → 그 줄을 감싸는 가장 안쪽 호출식의 시작 줄 (여러 줄 호출은 인자 줄이 찍힘)."""
    try:
        if path not in _AST:
            _AST[path] = ast.parse(Path(path).read_text(encoding="utf-8"))
        best = None
        for n in ast.walk(_AST[path]):
            if isinstance(n, ast.Call) and n.lineno <= line <= (n.end_lineno or n.lineno):
                if best is None or (n.end_lineno - n.lineno) < (best.end_lineno - best.lineno):
                    best = n
        return best.lineno if best is not None else line
    except Exception:
        return line


def main():
    obs = [json.loads(x) for x in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines() if x.strip()]
    sites = json.loads(MAP.read_text(encoding="utf-8"))["spawns"]
    key = {(s["file"], s["line"]): s for s in sites}
    hit = defaultdict(lambda: {"n": 0, "flags": set(), "env": set()})
    outside = defaultdict(lambda: {"n": 0, "flags": set(), "env": set()})
    for o in obs:
        k = (rel(o["file"]), call_start(o["file"], int(o["line"])))
        if k in key:
            h = hit[k]
            h["n"] += 1
            h["flags"].add(o["flags"])
            h["env"].add(o["env"])
        else:  # 정적 지도가 못 본 실제 spawn (간접 이름·래퍼 등) — 지도 지점에 붙이지 않고 따로
            h = outside[f"{k[0]}:{k[1]}"]
            h["n"] += 1
            h["flags"].add(o["flags"])
            h["env"].add(o["env"])
    rows = []
    for k, h in sorted(hit.items()):
        s = key[k]
        rows.append({"file": k[0], "line": k[1], "api": s["api"], "static_flag_kind": s["flag_kind"],
                     "observed_n": h["n"], "observed_flags": sorted(h["flags"]), "observed_env": sorted(h["env"])})
    res = {"observations": len(obs), "map_sites": len(sites), "observed_sites": len(rows),
           "outside_map": [{"site": k, "observed_n": v["n"], "observed_flags": sorted(v["flags"]), "observed_env": sorted(v["env"])} for k, v in sorted(outside.items(), key=lambda x: -x[1]["n"])],
           "outside_map_total": sum(v["n"] for v in outside.values()),
           "rows": rows}
    text = json.dumps(res, ensure_ascii=False, indent=1)
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(text, encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("observations", "map_sites", "observed_sites", "outside_map_total")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
