---
description: "학습 데이터 조회 — 관련 실패 패턴·최적화 규칙 검색"
allowed-tools: Bash(python:*), Read
---

## Context
- 실패 패턴: !`python -X utf8 -c "import json; d=json.load(open('.claude/learning/failure-patterns.json',encoding='utf-8')); ps=d if isinstance(d,list) else d.get('patterns',[]); [print(p.get('id') or p.get('name'),'-',p.get('trigger') or p.get('symptoms'),'x',p.get('count',1)) for p in ps[-5:]]" 2>/dev/null || echo 없음`
- 최적화 규칙: !`python -X utf8 -c "import json; d=json.load(open('.claude/learning/optimization-rules.json',encoding='utf-8')); [print(r['id'],'-',r['rule'][:50]) for r in d.get('rules',[])[-5:]]" 2>/dev/null || echo 없음`

## Your task

### 검색
`$ARGUMENTS` 키워드로 관련 패턴·규칙 검색.

```python
import json

keyword = "$ARGUMENTS".lower()

# failure-patterns.json 검색
with open(".claude/learning/failure-patterns.json", encoding="utf-8") as f:
    fp = json.load(f)

# patterns[] = /learn 이 쓴 패턴 + 워커 실패 훅이 올린 자동 후보(FP-AUTO-* · failures[] 원문을 정규화한 것)
# 옛 목록 형식(파일 전체가 배열 · name/symptoms/prevention_rules)도 같은 방식으로 검색
patterns = fp if isinstance(fp, list) else fp.get("patterns", [])
matches_fp = [p for p in patterns
              if isinstance(p, dict) and keyword in str(p).lower()]

# optimization-rules.json 검색
with open(".claude/learning/optimization-rules.json", encoding="utf-8") as f:
    op = json.load(f)

matches_op = [r for r in op.get("rules", [])
              if keyword in str(r).lower()]

print(f"실패 패턴: {len(matches_fp)}개")
for p in matches_fp:
    print(f"  {p.get('id') or p.get('name')} - {p.get('trigger') or p.get('symptoms')} (발생 {p.get('count', 1)}회)")
    print(f"  → 해결: {p.get('fix') or p.get('prevention_rules') or '미확정'}")

print(f"최적화 규칙: {len(matches_op)}개")
for r in matches_op:
    print(f"  {r['id']} - {r['rule']}")
```

### 결과
관련 패턴·규칙 목록 + 이번 작업에 적용 방법 제안
