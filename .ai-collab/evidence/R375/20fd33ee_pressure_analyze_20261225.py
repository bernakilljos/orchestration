"""R375@20fd33ee 게이트 중 메모리 압박 주체 분석 (읽기 전용 · 수집 결과 jsonl 만 읽음).

입력: 20fd33ee_pressure_callers_20261225.jsonl (표본마다 상위 5 RSS 프로세스 · 커밋 메모리 · 물리 %)
출력: 표준 출력에 마크다운 표 (프로세스 이름별 상위 5 등장 횟수 · 평균/최대 RSS · 물리 %·커밋 % 범위)
"""
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path


def analyze(rows):
    phys = [r["phys_percent"] for r in rows]
    commit = [r["commit_memory"]["percent"] for r in rows]
    by_name = defaultdict(list)
    for r in rows:
        for p in r["top_rss"]:
            by_name[p["name"]].append(p["rss_mb"])
    table = sorted(
        ((n, len(v), statistics.mean(v), max(v)) for n, v in by_name.items()),
        key=lambda x: -x[2] * x[1],
    )
    return {
        "samples": len(rows),
        "phys": (min(phys), statistics.median(phys), max(phys)) if phys else None,
        "commit": (min(commit), statistics.median(commit), max(commit)) if commit else None,
        "over80_phys": sum(1 for x in phys if x >= 80),
        "table": table,
    }


def render(a):
    out = [f"표본 {a['samples']}개"]
    if a["phys"]:
        out.append("물리 메모리 %% 최소/중앙/최대 = %.1f / %.1f / %.1f · 80%% 이상 표본 %d" % (*a["phys"], a["over80_phys"]))
        out.append("커밋 메모리 %% 최소/중앙/최대 = %.1f / %.1f / %.1f" % a["commit"])
    out.append("")
    out.append("| 프로세스 | 상위5 등장 | 평균 RSS MB | 최대 RSS MB |")
    out.append("|---|---|---|---|")
    for n, c, m, mx in a["table"]:
        out.append(f"| {n} | {c} | {m:.0f} | {mx:.0f} |")
    return "\n".join(out)


def _selftest():
    rows = [
        {"phys_percent": 70, "commit_memory": {"percent": 75}, "top_rss": [{"name": "a", "rss_mb": 100}, {"name": "b", "rss_mb": 50}]},
        {"phys_percent": 82, "commit_memory": {"percent": 85}, "top_rss": [{"name": "a", "rss_mb": 300}]},
    ]
    a = analyze(rows)
    assert a["samples"] == 2 and a["over80_phys"] == 1
    assert a["table"][0][0] == "a" and a["table"][0][1] == 2 and a["table"][0][3] == 300
    assert analyze([])["phys"] is None
    assert "80% 이상 표본 1" in render(a)  # 12-25 render 의 % 미이스케이프 오류를 selftest 가 못 잡았던 빈틈
    print("selftest 4 passed")


if __name__ == "__main__":
    if sys.argv[1:] == ["--selftest"]:
        _selftest()
        sys.exit(0)
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("20fd33ee_pressure_callers_20261225.jsonl")
    rows = [json.loads(l) for l in src.read_text(encoding="utf-8").splitlines() if l.strip()]
    print(render(analyze(rows)))
