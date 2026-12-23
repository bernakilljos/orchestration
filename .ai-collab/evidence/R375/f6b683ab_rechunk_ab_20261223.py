"""f6b683ab RECHUNK A/B 비교 — 회귀 게이트 결과 JSON 2개(A = 기본 1회 판정 · B = ORCH_GATE_RECHUNK=1)를 나란히 놓는다.

읽기 전용 · 새 측정 없음 (게이트가 남긴 regression-gate.<tree>.json 만 사용).
사용: python -X utf8 f6b683ab_rechunk_ab_20261223.py <A.json> <B.json> [out.json]
같은 전체 트리(tree)가 아니면 비교 무효로 표시한다 (조건이 다른 비교 = 결론 금지).
"""
import json
import sys
from pathlib import Path


def _load(p: str) -> dict:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def row(d: dict) -> dict:
    par = d.get("parallel") or {}
    md = d.get("memory_during") or {}
    gt = d.get("gate_timing") or {}
    stages = []
    for s in d.get("stages") or []:
        ex = s.get("execution") or {}
        stages.append({"stage": s.get("stage"), "name": s.get("name"), "status": s.get("status"),
                       "sec": ex.get("duration_sec")})
    return {
        "tree": d.get("tree"),
        "code_tree": d.get("code_tree"),
        "status": d.get("status"),
        "duration_sec": gt.get("duration_sec"),
        "pytest_processes": gt.get("pytest_processes"),
        "workers": par.get("workers"),
        "workers_why": par.get("why"),
        "rechunk": {k: v for k, v in par.items() if "chunk" in k.lower() or "batch" in k.lower()},
        "cpu_avg": md.get("cpu_avg"), "cpu_max": md.get("cpu_max"), "cpu_ge90": md.get("cpu_ge90"),
        "cpu_samples": md.get("cpu_samples"),
        "commit_start_pct": md.get("start_pct"), "commit_peak_pct": md.get("peak_pct"),
        "failures": len(d.get("failures") or []), "new_failures": len(d.get("new_failures") or []),
        "stages": stages,
    }


def compare(a: dict, b: dict) -> dict:
    ra, rb = row(a), row(b)
    same = bool(ra["tree"]) and ra["tree"] == rb["tree"]          # 전체 트리(문서 포함) — 시험 입력이 문서도 읽음
    out = {"A": ra, "B": rb, "same_tree": same,
           "same_code_tree": bool(ra["code_tree"]) and ra["code_tree"] == rb["code_tree"]}
    if not same:
        out["verdict"] = "INVALID — 트리가 달라 같은 조건 비교 아님"
    elif ra["duration_sec"] and rb["duration_sec"]:
        out["duration_ratio_B_over_A"] = round(rb["duration_sec"] / ra["duration_sec"], 3)
        out["verdict"] = "MEASURED — 수치만 (결론은 부하 조건 함께 보고)"
    else:
        out["verdict"] = "UNKNOWN — 시간 기록 없음"
    return out


def main(argv: list) -> int:
    if len(argv) < 3:
        print(__doc__)
        return 2
    res = compare(_load(argv[1]), _load(argv[2]))
    txt = json.dumps(res, ensure_ascii=False, indent=2)
    if len(argv) > 3:
        Path(argv[3]).write_text(txt, encoding="utf-8")
    print(txt)
    return 0 if res["same_tree"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
