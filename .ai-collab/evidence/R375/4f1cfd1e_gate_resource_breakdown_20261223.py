#!/usr/bin/env python3
"""R375 4f1cfd1e «CPU_RAM_시간분해» — 회귀 게이트 결과 파일(.claude/state/regression-gate.*.json)에 이미 남은 자원 기록 집계.

새 측정이 아니라 실기록 재집계 (관측만). 게이트 1회마다: 전체 시간 · 메모리 대기 시간 · 단계별 시간 · 실행 중 CPU 평균/최대/90%↑ 표본 비율
· 시작 commit 메모리 % · 포화 때 상위 프로세스. 값이 없는 칸은 None (0 으로 채우지 않음).
사용: python -X utf8 4f1cfd1e_gate_resource_breakdown_20261223.py <kit_root> <out_json>
"""
import collections
import glob
import json
import os
import sys


def _get(d, *path):
    for p in path:
        if not isinstance(d, dict):
            return None
        d = d.get(p)
    return d


def main():
    root, out = sys.argv[1], sys.argv[2]
    rows = []
    sat_top = collections.Counter()
    for f in sorted(glob.glob(os.path.join(root, ".claude", "state", "regression-gate.*.json"))):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception as e:  # 깨진 파일은 기록만
            rows.append({"file": os.path.basename(f), "error": str(e)[:120]})
            continue
        md = d.get("memory_during") if isinstance(d.get("memory_during"), dict) else {}
        stages = []
        for s in d.get("stages") or []:
            if isinstance(s, dict):
                stages.append({"name": s.get("name") or s.get("stage"), "state": _get(s, "execution", "state"),
                               "sec": _get(s, "execution", "duration_sec")})
        samples = md.get("cpu_samples")
        ge90 = md.get("cpu_ge90")
        for t in md.get("cpu_top_when_saturated") or []:
            for pct, name in (t.get("top") or [])[:3]:
                if name != "System Idle Process":
                    sat_top[name] += 1
        rows.append({
            "file": os.path.basename(f),
            "mtime": os.path.getmtime(f),
            "rc": d.get("rc", d.get("returncode")),
            "total_sec": _get(d, "gate_timing", "duration_sec"),
            "memory_wait_sec": _get(d, "memory_wait", "waited_sec"),
            "commit_memory_pct": d.get("commit_memory_pct"),
            "cpu_avg": md.get("cpu_avg"), "cpu_max": md.get("cpu_max"),
            "cpu_ge90_ratio": round(ge90 / samples, 3) if samples and ge90 is not None else None,
            "cpu_samples": samples,
            "stages": stages,
        })
    ok = [r for r in rows if r.get("total_sec")]
    tot = sum(r["total_sec"] for r in ok)
    wait = sum(r.get("memory_wait_sec") or 0 for r in ok)
    cpu = [r["cpu_avg"] for r in ok if r.get("cpu_avg") is not None]
    stage_sec = collections.defaultdict(float)
    for r in ok:
        for s in r["stages"]:
            if s["sec"]:
                stage_sec[str(s["name"])] += s["sec"]
    summary = {
        "gates": len(rows), "gates_with_timing": len(ok),
        "total_sec": round(tot, 1), "memory_wait_sec": wait,
        "memory_wait_share": round(wait / tot, 3) if tot else None,
        "cpu_avg_median": sorted(cpu)[len(cpu) // 2] if cpu else None,
        "gates_with_cpu": len(cpu),
        "stage_sec": {k: round(v, 1) for k, v in sorted(stage_sec.items(), key=lambda x: -x[1])},
        "saturation_top_processes": sat_top.most_common(8),
        "unmeasured": "게이트 밖 작업(개발·대기·훅) CPU/RAM 은 이 파일들에 없음 · 작업별 RSS 없음",
    }
    json.dump({"summary": summary, "rows": rows}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
