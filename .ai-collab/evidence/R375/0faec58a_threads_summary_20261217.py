"""0faec58a: 스레드 포함 시계열 원본 → 소유별 요약·고아·중복 후보 (읽기 전용)."""
import json, sys
from collections import defaultdict
d = json.load(open(sys.argv[1], encoding="utf-8"))
S = d["samples"]
print("최상위 키", [k for k in d if k != "samples"], "표본", len(S))
print("표본 키", [k for k in S[0] if k != "procs"], "프로세스 키", list(S[0]["procs"][0]))
tot = [sum(p.get("threads") or 0 for p in s["procs"]) for s in S]
hnd = [sum(p.get("handles") or 0 for p in s["procs"]) for s in S]
miss = sum(1 for s in S for p in s["procs"] if p.get("threads") is None)
print("스레드 합 처음/최소/최대/끝", tot[0], min(tot), max(tot), tot[-1], "핸들 합", hnd[0], min(hnd), max(hnd), hnd[-1], "스레드 결측", miss)
g = defaultdict(lambda: [set(), 0, 0, 0])
first, last, n = {}, {}, defaultdict(int)
for s in S:
    for p in s["procs"]:
        k = (p["pid"], p["created"]); a = g[(p["owner"], p["name"])]
        a[0].add(k); a[1] = max(a[1], p.get("threads") or 0); a[2] = max(a[2], p.get("handles") or 0); a[3] = max(a[3], p.get("cpu") or 0)
        first.setdefault(k, p); last[k] = p; n[k] += 1
print("| 소유 | 프로세스 | PID 수 | 스레드 최대 | 핸들 최대 | CPU 최대% |\n|---|---|---|---|---|---|")
for (o, nm), a in sorted(g.items()):
    print(f"| {o} | {nm} | {len(a[0])} | {a[1]} | {a[2]} | {a[3]} |")
long = [k for k in n if n[k] >= len(S) * 0.9]
print("전체 PID+생성시각", len(n), "90% 이상 표본에 존재", len(long))
grow = [(last[k]["name"], first[k]["threads"], last[k]["threads"], first[k].get("handles"), last[k].get("handles")) for k in long]
print("장수 프로세스 이름·스레드 처음→끝·핸들 처음→끝", grow)
