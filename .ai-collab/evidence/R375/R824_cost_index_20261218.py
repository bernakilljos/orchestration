#!/usr/bin/env python
"""R824 3순위(d3e67c3f · 실행 비용) 읽기 전용 분석 — 이미 남은 게이트 기록(run_events.file_sec)만 쓴다. 시험 실행·정책 변경 없음.

현순서 = xdist 3.8 loadfile 이 실제로 쓰는 순서(시험 수 많은 파일부터 · 각 일꾼에 남은 시험 2개 이하일 때 다음 파일 1개)를 흉내.
긴것먼저 = 그 실행의 실측 시간을 미리 안다고 가정한 낙관값 · 이력예측 = 앞선 실행의 시간만으로 정한 순서(실제로 가능한 값).
하한 = max(합/일꾼, 가장 긴 파일). 파일 시간은 setup+call+teardown 합 · 일꾼 안의 수집·대기는 들어 있지 않다.
사용: python <이 파일> [최근 게이트 수=40]
"""
import base64
import glob
import json
import os
import statistics as st
import sys
import zlib
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def ids(e, key):
    if isinstance(e.get(key), list):
        return e[key]
    z = (e.get(key + "_packed") or {}).get("z")
    return zlib.decompress(base64.b64decode(z)).decode("utf-8").splitlines() if z else []


def sim(order, sec, cnt, w):
    """파일마다 시험 cnt 개가 같은 길이라고 보고 «남은 시험 2개 이하면 다음 파일» 규칙으로 배정. 반환 = 마지막 일꾼 종료 시각."""
    q = list(order)
    free = [0.0] * w                                   # 배정된 일이 끝나는 시각
    ask = [0.0] * w                                    # 다음 파일을 요청하는 시각
    while q:
        i = min(range(w), key=lambda j: ask[j])
        f = q.pop(0)
        per = sec[f] / max(1, cnt[f])
        free[i] = max(free[i], ask[i]) + sec[f]
        ask[i] = max(ask[i], free[i] - 2 * per)
    return max(free)


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    files = sorted(glob.glob(str(ROOT / ".claude/state/regression-gate.*.json")), key=os.path.getmtime)[-n:]
    seen, hist, rows = {}, {}, []
    for f in files:
        try:
            d = json.load(open(f, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for ph in ("targeted_first", "symbol_first", "rest_phase"):
            for e in (((d.get(ph) or {}).get("phase_evidence") or {}).get("run_events") or []):
                w = int(e.get("workers") or 1)
                sec = {k: float(v) for k, v in (e.get("file_sec") or {}).items()}
                if w < 2 or not sec or e.get("run_id") in seen:
                    continue
                seen[e["run_id"]] = 1
                cnt = Counter(x.split("\t")[0].split("::")[0].rsplit("/", 1)[-1] for x in ids(e, "planned_ids"))
                known = [k for k in sec if k in hist]
                med = st.median([hist[k][-1] / max(1, cnt[k]) for k in known]) if known else None
                pred = {k: (hist[k][-1] if k in hist else (med or 1) * cnt[k]) for k in sec}
                by_cnt = [k for k in dict.fromkeys(x.split("\t")[0].split("::")[0].rsplit("/", 1)[-1] for x in ids(e, "planned_ids")) if k in sec]
                by_cnt.sort(key=lambda k: -cnt[k])
                tot = sum(sec.values())
                err = [abs(pred[k] - sec[k]) / sec[k] for k in known if sec[k] >= 10]
                rows.append({"tree": d.get("tree", "")[:12], "status": d.get("status"), "phase": ph, "workers": w, "files": len(sec), "sum": round(tot),
                             "session": round(e.get("session_sec") or 0), "lower_bound": round(max(tot / w, max(sec.values()))),
                             "now": round(sim(by_cnt, sec, cnt, w)), "longest_first": round(sim(sorted(sec, key=lambda k: -sec[k]), sec, cnt, w)),
                             "by_history": round(sim(sorted(sec, key=lambda k: -pred[k]), sec, cnt, w)) if known else None,
                             "history_known": len(known), "pred_err_median_10s+": round(st.median(err), 2) if err else None,
                             "longest": [[k, round(v)] for k, v in sorted(sec.items(), key=lambda x: -x[1])[:3]]})
                for k, v in sec.items():
                    hist.setdefault(k, []).append(v)
    for r in rows:
        print(json.dumps(r, ensure_ascii=False))
    var = sorted(((k, len(v), min(v), st.median(v), max(v)) for k, v in hist.items() if len(v) >= 3), key=lambda t: -t[3])
    print("이력 3회 이상 %d개 · 최대/최소 비 중앙값(중앙 10초 이상) %.2f" % (len(var), st.median([t[4] / t[2] for t in var if t[3] >= 10 and t[2] > 0] or [0])))
    for t in var[:15]:
        print("  %-55s n=%d %.0f / %.0f / %.0f" % t)


if __name__ == "__main__":
    main()
