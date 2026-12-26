"""ba92800a 임계 경로 분해 — 기존 게이트 결과 파일 계측만 재사용 (새 측정 없음 · 부모·자식 이중 합산 금지)"""
import json, sys
from datetime import datetime
p = sys.argv[1]
d = json.load(open(p, encoding="utf-8"))
def ts(x):
    return datetime.fromisoformat(x).timestamp()
gt = d["gate_timing"]
g0, g1 = ts(gt["started_at"]), ts(gt["finished_at"])
print(f"게이트 wall {gt['duration_sec']:.1f}s · pytest 프로세스 {gt['pytest_processes']} · 준비(worktree) {d['isolated']['prep_sec']}s")
rows = []
for st in d["stages"]:
    ex = st.get("execution") or {}
    if ex.get("started_at") and ex.get("finished_at"):
        rows.append((ts(ex["started_at"]) - g0, ts(ex["finished_at"]) - g0, ex.get("duration_sec"), st["name"], st.get("status"),
                     len(ex.get("executed_ids") or []), len(ex.get("planned_ids") or [])))
print("| 단계 | 시작(+s) | 끝(+s) | wall s | 판정 | 실행/계획 nodeid |")
print("|---|---|---|---|---|---|")
cover = 0.0
last = 0.0
for a, b, dur, name, stt, ne, npn in sorted(rows):
    print(f"| {name} | {a:.0f} | {b:.0f} | {dur} | {stt} | {ne}/{npn} |")
    # 겹치는 구간은 한 번만 (이중 합산 금지)
    if b > last:
        cover += b - max(a, last)
        last = b
print(f"단계가 덮은 wall 합(겹침 제거) {cover:.0f}s / 게이트 wall {g1-g0:.0f}s · 단계 밖(사이 공백·결과 저장) {g1-g0-cover:.0f}s")
par = d.get("parallel") or {}
print("가장 느린 시험 단계(phase) — parallel.slowest (마지막 병렬/직렬 단계 기준):")
for s in (par.get("slowest") or [])[:10]:
    print(f"  {s['sec']:>7.2f}s {s['phase']:<8} {s['test']}")
print("perf:", json.dumps(d.get("performance_timing"), ensure_ascii=False))
print("memory_wait:", json.dumps(d.get("memory_wait"), ensure_ascii=False))
print("summary:", d.get("summary"))
