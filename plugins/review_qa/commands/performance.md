---
description: "성능 검사 — 응답시간·메모리·번들크기·Lighthouse 점수"
allowed-tools: Bash(npm:*), Bash(powershell:*), Bash(where:*), Bash(curl:*)
---

## Context
- 로컬 서버: !`powershell -NoProfile -Command "netstat -ano | Select-String ':300[0-9]' | Select-Object -First 1"`
- Lighthouse: !`where lighthouse 2>/dev/null && echo OK || echo 없음`
- 프로젝트 타입: !`if exist package.json (echo nodejs) else (echo unknown)`

## Your task

### Step 1 — 응답시간 측정 (직접 실행)

```powershell
# 로컬 서버 응답시간 10회 측정
$times = 1..10 | ForEach-Object {
  $sw = [Diagnostics.Stopwatch]::StartNew()
  try { Invoke-WebRequest http://localhost:3000 -UseBasicParsing -TimeoutSec 5 | Out-Null } catch {}
  $sw.ElapsedMilliseconds
}
$avg = ($times | Measure-Object -Average).Average
Write-Host "평균 응답시간: ${avg}ms"
Write-Host "최대: $(($times | Measure-Object -Maximum).Maximum)ms"
Write-Host "최소: $(($times | Measure-Object -Minimum).Minimum)ms"
```

### Step 2 — 번들 크기 분석 (Node.js)

```
# 빌드
npm run build 2>&1

# 번들 크기 확인
powershell: Get-ChildItem dist -Recurse | Measure-Object -Property Length -Sum
```

### Step 3 — Lighthouse 점수 (있으면)

```
lighthouse http://localhost:3000 --output json --output-path docs/YYYY-MM-DD/validation/lighthouse.json --chrome-flags="--headless"
```

주요 지표 추출:
- Performance: N/100
- Accessibility: N/100
- Best Practices: N/100
- SEO: N/100

### Step 4 — 메모리 사용량

```powershell
Get-Process node -ErrorAction SilentlyContinue |
  Select-Object Name, CPU, WorkingSet64 |
  ForEach-Object { Write-Host "$($_.Name): $([math]::Round($_.WorkingSet64/1MB, 1))MB" }
```

### Step 5 — 보고서

`docs/YYYY-MM-DD/validation/performance-report.md` 저장:

```markdown
# 성능 검사 보고서 — YYYY-MM-DD

## 응답시간
- 평균: Nms | 최대: Nms | 최소: Nms
- 기준: 200ms 이하 PASS

## 번들 크기
- 총: NMB
- 기준: 5MB 이하 PASS

## Lighthouse
| 항목 | 점수 | 기준 |
|------|------|------|
| Performance | N | 90+ |
| Accessibility | N | 90+ |

## 메모리
- Node.js: NMB
- 기준: 500MB 이하 PASS

## 결론
PASS / FAIL
```

### Step 6 — 성능 Agent 전후 비교 절차 (Q03 W7 · 성능 개선을 «주장» 할 때만)

측정 엔진을 새로 만들지 않는다. 항목 형식은 회귀 게이트 `perf_gate` 가 읽는 `.claude/config/perf-budget.json`(kit) · `perf-budget.local.json`(대상 프로젝트) 의 `items` 와 같다 (`name`·`cmd`·`stdin`·`env`·`runs`·`budget_ms`·`max_regress_pct`). `perf_gate` 내부 측정 함수(`_perf_measure` 등)는 내부 전용이라 직접 부르지 않는다.

1. **측정 항목 정하기** — 위 `items` 형식으로 1개 이상 (지표 이름은 자유 · 같은 `cmd`·기계·부하 조건)
2. **before 측정 저장** — `{"metric": "<지표>", "lower_is_better": true, "values": [..], "correctness": {"passed": N, "failed": M}, "conditions": {"sha": "<커밋>", "cmd": "...", "machine": "...", "load": "..."}}` 를 `before.json` 으로 (횟수 ≥ 선언 파일 `perf_compare.min_runs`)
3. **performance 역할 호출 (제안만)** — `agent_registry` 에서 `role: performance` 또는 `specialties: [perf.*]` 로 선택 · 병목 식별·최소 수정 **제안** (직접 수정 X)
4. **implementer 적용 뒤 after 측정** — 같은 조건으로 `after.json` (`sha` 만 다름)
5. **비교** — `python -X utf8 .claude/scripts/lib/role_contract.py compare before.json after.json --policy .claude/config/agent-manifest.yaml`
   종료 코드 0 = `improved` · 1 = `no_gain`(보류·롤백 권고)·`regressed`(정확성 악화)·`insufficient`(횟수 부족)·`incomparable`(조건 다름) · 2 = 사용법
6. **reviewer 독립 판정** — `role: reviewer` 로 위 비교 출력과 시험 결과를 판정 (구현자·performance 가 스스로 판정 X)

작은 변경에 자동으로 끼우지 않는다 (호출 조건 = 작업이 성능 역할을 지정할 때만).
