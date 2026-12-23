# -*- coding: utf-8 -*-
"""R375@24c25790 잔여 «정적 무늬 비율을 실제 자식 CPU 비용으로 해석 금지» 대응 — 실기록 시간 분리 (읽기 전용).

80aa3341(정적 무늬 26.8%) 과 다른 근거: 게이트가 실제로 잰 실행별 시간 칸만 사용한다.
입력: .claude/state/regression-gate.*.json 전부 · .claude/config/sandbox-policy.json (gate_cpu_samples).
실행(run_event)마다:
  duration_sec        = 게이트가 잰 pytest 하위 실행 전체 벽시계
  reservation_wait_sec= 입장·예약 대기 (일꾼 수 판정용 CPU 0.5초 표본 k회 포함 · independent_verifier.py:4383-4391)
  session_sec         = pytest 세션 안 시간 (plugin pytest_sessionstart→sessionfinish · 1476-1603)
  collection_sec      = 세션 시작→수집 완료
  outside             = duration - session = 인터프리터 기동·plugin import·세션 끝 뒤 처리 [계산]
  (duration 은 입장·예약이 끝난 뒤부터 잰다 · independent_verifier.py:4441 run_started 가 4391 reservation 뒤 → 예약 대기는 duration 밖)
  worker_busy         = test_execution_sec / (session_sec × workers) (시험 보고 duration 합 / 일꾼 벽시계 · CPU 아님)
pytest 요약 «in Xs» 와 session_sec 독립 대조.
사용: python -X utf8 -B 24c25790_wait_split_all_gates_20261223.py <kit_root>
"""
import glob
import json
import os
import re
import statistics
import sys

ROOT = sys.argv[1] if len(sys.argv) > 1 else "."
PHASES = ("symbol_first", "targeted_first", "rest_phase")
RX_IN = re.compile(r"\bin\s+([\d.]+)s\b")


def q(vals):
    vals = [v for v in vals if isinstance(v, (int, float))]
    if not vals:
        return None
    s = sorted(vals)
    return {"n": len(s), "min": round(s[0], 3), "p50": round(statistics.median(s), 3),
            "p90": round(s[min(len(s) - 1, int(len(s) * 0.9))], 3), "max": round(s[-1], 3), "sum": round(sum(s), 3)}


pol = {}
try:
    with open(os.path.join(ROOT, ".claude", "config", "sandbox-policy.json"), encoding="utf-8") as fh:
        pol = json.load(fh)
except (OSError, ValueError):
    pass
k = pol.get("gate_cpu_samples")
expected_cpu_sample_wait = 0.5 * k if isinstance(k, int) else None

rows, phases = [], []
for f in sorted(glob.glob(os.path.join(ROOT, ".claude", "state", "regression-gate.*.json"))):
    try:
        with open(f, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        continue
    if not isinstance(d, dict):
        continue
    g = os.path.basename(f)
    for ph in PHASES:
        p = d.get(ph)
        if not isinstance(p, dict):
            continue
        pe = p.get("phase_evidence") or {}
        evs = [e for e in (pe.get("run_events") or []) if isinstance(e, dict)]
        parts = [s.strip() for s in (p.get("summary") or "").split("시간 민감 직렬 격리:")]
        for i, e in enumerate(evs):
            # 단계 요약에 «시간 민감 직렬 격리» 부분이 있으면 마지막 실행이 직렬 격리 실행 (옛 형식은 main 도 packed 가 아님 → 위치로 판정)
            kind = "serial" if len(parts) == 2 and len(evs) >= 2 and i == len(evs) - 1 else "main"
            dur, ses, res = e.get("duration_sec"), e.get("session_sec"), e.get("reservation_wait_sec")
            col, tex, w = e.get("collection_sec"), e.get("test_execution_sec"), e.get("workers")
            nums = all(isinstance(x, (int, float)) for x in (dur, ses, res))
            r = {"gate": g, "at": d.get("at"), "phase": ph, "i": i, "kind": kind, "workers": w,
                 "duration": dur, "reservation_wait": res, "session": ses, "collection": col,
                 "test_execution": tex,
                 "outside": round(dur - ses, 3) if nums else None,
                 "worker_busy": round(tex / (ses * w), 3) if isinstance(tex, (int, float)) and isinstance(ses, (int, float))
                 and ses > 0 and isinstance(w, int) and w > 0 else None}
            # pytest 요약 «in Xs» 대조: 단계 요약이 main·serial 두 부분이고 실행이 정확히 2개일 때만 짝짓기
            if len(evs) == 2 and len(parts) == 2:
                m = RX_IN.search(parts[0 if kind == "main" else 1])
                if m and isinstance(ses, (int, float)):
                    r["summary_in_sec"] = float(m.group(1))
                    r["summary_minus_session"] = round(float(m.group(1)) - ses, 3)
            rows.append(r)
        if isinstance(pe.get("duration_sec"), (int, float)):
            phases.append({"gate": g, "phase": ph, "duration": pe.get("duration_sec"),
                           "reservation_wait": pe.get("reservation_wait_sec"),
                           "subprocess_wall": pe.get("subprocess_wall_sec"),
                           "collection": pe.get("collection_sec"), "coordination": pe.get("coordination_sec")})


def agg(sel):
    return {"runs": len(sel),
            "duration": q([r["duration"] for r in sel]), "reservation_wait": q([r["reservation_wait"] for r in sel]),
            "session": q([r["session"] for r in sel]), "collection": q([r["collection"] for r in sel]),
            "outside": q([r["outside"] for r in sel]), "worker_busy": q([r["worker_busy"] for r in sel]),
            "summary_minus_session": q([r.get("summary_minus_session") for r in sel])}


full = [r for r in rows if r["outside"] is not None]
tot_d = sum(r["duration"] + r["reservation_wait"] for r in full) or 1e-9   # 실행 1건의 전체 = 예약 대기 + 실행 벽시계
share = {key: round(sum((r[key] or 0) for r in full) / tot_d, 4) for key in ("reservation_wait", "session", "outside")}
share["collection_in_session"] = round(sum((r["collection"] or 0) for r in full if isinstance(r["collection"], (int, float))) / tot_d, 4)
near = [r for r in full if expected_cpu_sample_wait is not None and abs(r["reservation_wait"] - expected_cpu_sample_wait) <= 0.1]
mism = sorted([r for r in full if isinstance(r.get("summary_minus_session"), (int, float))
               and abs(r["summary_minus_session"]) > 5], key=lambda r: -abs(r["summary_minus_session"]))
out = {
    "policy_gate_cpu_samples": k, "expected_cpu_sample_wait_sec_per_admission": expected_cpu_sample_wait,
    "run_events": len(rows), "run_events_with_full_timing": len(full),
    "time_share_of_reservation_plus_duration": share,
    "main": agg([r for r in full if r["kind"] == "main"]),
    "serial": agg([r for r in full if r["kind"] == "serial"]),
    "reservation_wait_within_0.1s_of_cpu_samples": {"n": len(near), "of": len(full)},
    "reservation_wait_over_10s": sorted([[r["gate"], r["phase"], r["kind"], r["reservation_wait"]] for r in full
                                         if r["reservation_wait"] > 10], key=lambda x: -x[3])[:20],
    "summary_vs_session_mismatch_over_5s": {"n": len(mism), "examples": [
        {k2: r[k2] for k2 in ("gate", "phase", "kind", "duration", "session", "summary_in_sec", "summary_minus_session")}
        for r in mism[:15]]},
    "outside_over_20s": sorted([[r["gate"], r["phase"], r["kind"], r["duration"], r["session"], r["outside"]]
                                for r in full if r["outside"] > 20], key=lambda x: -x[5])[:20],
    "phase_coordination": q([p["coordination"] for p in phases]),
    "phase_count": len(phases),
}
json.dump(out, sys.stdout, ensure_ascii=False, indent=1)
