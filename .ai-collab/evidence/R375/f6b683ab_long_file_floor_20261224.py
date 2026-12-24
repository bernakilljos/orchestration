"""R375@f6b683ab (검토 N12) P1 병렬 부하 균형 — 1단계 «장시간 파일 하한» (읽기 전용 · 시험 재실행 없음).

지시 원문: «장시간 파일 하한, loadfile/loadscope/loadgroup/worksteal 비교는 독립성 입증 후. 기존 순서 최적화 0.3~4% 반복 금지.»
→ 이번 범위 = 하한만. 배정 방식 비교·순서 최적화는 하지 않는다.

입력(재사용): 최근 게이트 결과 .claude/state/regression-gate.*.json 의 phase_evidence.run_events[] —
  duration_sec(실제 벽시계) · workers · file_sec(파일별 시험 시간 합 · R824 계측)
계산 (일꾼 W > 1 인 실행만):
  sum   = Σ file_sec · longest = max file_sec
  LB    = max(longest, sum / W)          ← 어떤 배정 방식도 이보다 빨리 끝날 수 없다 (파일 단위 배정 · loadfile 기준)
  LPT   = 오래 걸린 파일부터 가장 한가한 일꾼에게 (모의 · 실측 아님)
  wall  = duration_sec · 오버헤드 = wall - LB (기동·수집·워커 재시작·대기 · 배정 방식으로 줄일 수 없는 부분 포함)
  floor_files = 혼자서 sum/W 를 넘는 파일 (이 파일들이 있으면 일꾼을 늘려도 LB 가 안 줄어든다)
출력: 같은 폴더 f6b683ab_long_file_floor_20261224.json + 표
"""
from __future__ import annotations

import glob
import heapq
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[2]


def lpt(secs, w):
    loads = [0.0] * w
    heapq.heapify(loads)
    for s in sorted(secs, reverse=True):
        heapq.heappush(loads, heapq.heappop(loads) + s)
    return max(loads)


def main() -> int:
    rows = []
    files = sorted(glob.glob(str(KIT / ".claude" / "state" / "regression-gate.*.json")), key=os.path.getmtime)
    for f in files:
        try:
            g = json.loads(Path(f).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for ph in ("rest_phase", "targeted_first", "symbol_first"):
            for e in (((g.get(ph) or {}).get("phase_evidence") or {}).get("run_events") or []):
                w = int(e.get("workers") or 0)
                fs = {k: float(v) for k, v in (e.get("file_sec") or {}).items() if isinstance(v, (int, float))}
                if w < 2 or not fs or not e.get("duration_sec"):
                    continue
                tot, longest = sum(fs.values()), max(fs.values())
                lb = max(longest, tot / w)
                wall = float(e["duration_sec"])
                top = sorted(fs.items(), key=lambda kv: kv[1], reverse=True)
                floor = [(k, round(v, 1)) for k, v in top if v > tot / w]
                rows.append({"gate": os.path.basename(f), "phase": ph, "started_at": e.get("started_at"), "workers": w,
                             "file_order": e.get("file_order"), "files": len(fs), "sum_sec": round(tot, 1),
                             "longest_sec": round(longest, 1), "longest_file": top[0][0], "lb_sec": round(lb, 1),
                             "lpt_sec": round(lpt(list(fs.values()), w), 1), "wall_sec": round(wall, 1),
                             "lb_over_wall": round(lb / wall, 3), "overhead_sec": round(wall - lb, 1),
                             "floor_files": floor, "top5": [(k, round(v, 1)) for k, v in top[:5]]})
    out = {"key": "R375@f6b683ab2bace603", "scope": "장시간 파일 하한만 (배정 방식 비교·순서 최적화 제외)",
           "runs": rows, "n_runs": len(rows)}
    dst = HERE / "f6b683ab_long_file_floor_20261224.json"
    tmp = dst.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, dst)
    print("%-34s %-14s W  파일  합(초)  최장(초)  하한  LPT모의  실측  하한/실측  하한 넘는 파일" % ("게이트", "단계"))
    for r in rows:
        print("%-34s %-14s %d %5d %7.0f %8.1f %6.0f %7.0f %6.0f %8.2f  %d" % (
            r["gate"], r["phase"], r["workers"], r["files"], r["sum_sec"], r["longest_sec"], r["lb_sec"], r["lpt_sec"],
            r["wall_sec"], r["lb_over_wall"], len(r["floor_files"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
