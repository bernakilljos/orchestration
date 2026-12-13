"""R375 544b050ee594a853 — 수정(8a72d9ff) 뒤 새 세션의 실제 프롬프트 주입 실측 (읽기 전용).

대상 = 세션 기록 jsonl 의 attachment 중 UserPromptSubmit 훅 주입분만 (대화 인용·도구 출력 제외).
지표: 주입 횟수 · 평균/최대 글자 · «[4중 재사용» 으로 시작하는 주입 줄 · 같은 주입 안 20자+ 같은 줄 반복 회차.
실행: python -X utf8 544b_injection_measure.py <세션 jsonl 경로>
"""
import collections
import json
import sys

n, sizes, real4, dup = 0, [], 0, 0
for line in open(sys.argv[1], encoding="utf-8", errors="replace"):
    try:
        a = json.loads(line).get("attachment")
    except ValueError:
        continue
    if not isinstance(a, dict):
        continue
    if a.get("hookEvent") != "UserPromptSubmit" and "UserPromptSubmit" not in json.dumps(a, ensure_ascii=False)[:400]:
        continue
    c = a.get("content") or a.get("stdout") or ""
    c = c if isinstance(c, str) else json.dumps(c, ensure_ascii=False)
    n += 1
    sizes.append(len(c))
    real4 += sum(1 for ln in c.splitlines() if ln.lstrip().startswith("[4중 재사용"))
    ls = [ln.strip() for ln in c.splitlines() if len(ln.strip()) > 20]
    dup += any(v > 1 for v in collections.Counter(ls).values())
print(json.dumps({"injections": n, "avg_chars": sum(sizes) // max(n, 1), "max_chars": max(sizes or [0]),
                  "total_chars": sum(sizes), "line_4x_reuse": real4, "injections_with_repeated_line": dup}, ensure_ascii=False))
