# Q01 성능 기준선 감사 (Performance Baseline) — 병렬화·성능·Windows 안정성

**대상**: orchestration_v1 kit 기존 machinery 재고 · 성능 측정 기준선 수립  
**기준일**: 2026-12-14  
**출처**: `.claude/logs/hook-resource.jsonl` (최근 3일) · `.claude/state/regression-gate.json` (최신)  
**기존 구현 재사용**: 신설 machinery 없음 · tool-dispatch.py · supervisor.py · gate-isolated.py · repair_sandbox.py 기존 활용

---

## 1. 기존 Machinery 현황

| 파일 | 위치 | 목적 | 상태 |
|---|---|---|---|
| **tool-dispatch.py** | `.claude/hooks/tool-dispatch.py` | PreToolUse/PostToolUse 훅 N개→1 프로세스 (bash overhead 제거) | 실제 작동 (23+ 훅 순차) |
| **agent_counts_by_memory** | `.claude/scripts/lib/repair_sandbox.py:209` | 물리 RAM % → 동시 agent 수 (subagent/multiagent 구간별) | 함수 구현 ✓ |
| **volume_guard** | `.claude/scripts/lib/repair_sandbox.py:279` | 쓰기 볼륨 여유 동적 감시 · low→쓰기 보류 | 함수 구현 ✓ |
| **gate-isolated.py** | `.claude/scripts/gate-isolated.py` | worktree 격리 테스트 · env 지문 (재사용 조건) | 작동 ✓ |
| **supervisor.py** | `.claude/scripts/lib/supervisor.py` | goal/workflow 추적 · REPAIR 자동 해결 workflow | 함수 구현 ✓ |
| **hook budgets** | `.claude/hooks/tool-dispatch.py:PRE/POST 표` | 훅별 timeout (3~60초) | 하드코딩 ✓ |

---

## 2. Hook 성능 메트릭 (최근 3일 · n=2236 이벤트)

### 2.1 전체 통계

```text
전체 이벤트: 2236
전체 total_ms 평균: 116.5ms
  p50: 52.8ms
  p95: 528.8ms
  max: 2868.3ms
```

[확인] 이벤트 분포: Bash 1510 (67.5%) / PowerShell 221 / Edit 53 / Write 109 / Agent 99 / 기타

### 2.2 도구별 성능

| 도구 | n | p50 | p95 | max | mean |
|---|---|---|---|---|---|
| **Bash** | 1510 | 56.8ms | 133.2ms | 2868.3ms | 106.7ms |
| **PowerShell** | 221 | 37.7ms | 66.8ms | 1378.4ms | 49.1ms |
| **Edit** | 53 | 517.7ms | 704.5ms | 1175.0ms | 507.9ms |
| **Write** | 109 | 499.1ms | 633.7ms | 1880.7ms | 484.7ms |
| **Agent** | 99 | 13.3ms | 49.0ms | 292.0ms | 23.7ms |
| **Read** | 60 | 23.1ms | 36.6ms | 59.0ms | 25.1ms |

**관찰**: Edit/Write > 500ms (훅 직렬 복합) · Bash p95 133ms (tool-dispatch 개선 후 baseline)

### 2.3 Hook별 wall_ms 상위 10 (spawn 무거운 훅)

| Hook | n | p50 | p95 | max | 형태 |
|---|---|---|---|---|---|
| pre-commit-full-check[spawn] | 29 | 1478ms | 2490ms | 2786ms | 병렬 |
| secret-scan[spawn] | 48 | 954ms | 1533ms | 2407ms | 병렬 |
| pre-commit-secrets[spawn] | 46 | 943ms | 2246ms | 2406ms | 병렬 |
| log_bash_command | 1008 | 6.9ms | 18.4ms | 2144ms | 동기 |
| detect-demo-pattern[spawn] | 83 | 486ms | 623ms | 1854ms | 병렬 |
| check-indentation[spawn] | 83 | 464ms | 599ms | 1838ms | 병렬 |
| check-js-syntax[spawn] | 67 | 458ms | 593ms | 1834ms | 병렬 |
| check-html-balance[spawn] | 83 | 413ms | 588ms | 1831ms | 병렬 |
| verify-after-edit-logger | 83 | 35.8ms | 115ms | 750ms | 동기 |
| approval-gate-detect | 1008 | 23.3ms | 39.0ms | 679ms | 동기 |

[확인] [spawn] 훅은 외부 프로세스 병렬 실행 · p95 500ms+ (임계)

---

## 3. 메모리 & CPU 메트릭 (최신 regression-gate.json)

### 3.1 회귀 테스트 시 메모리 (memory_during)

```json
{
  "cpu_avg": 18.5,
  "cpu_max": 82.4,
  "cpu_samples": 347,
  "start_pct": 36.0,
  "peak_pct": 39.2,
  "peak_free_gb": 33.99,
  "used_gb": 1.8,
  "samples": 348
}
```

[확인] 메모리 사용률: 36% → 39% (3% 증가) · 실사용 1.8GB  
[확인] CPU max: 82.4% (다중 코어 활용 중)  
[확인] 실행 시간: 1731.63초 (28분 51초)

### 3.2 머신 환경 (conditions_start)

```json
{
  "cpu_count": 12,
  "python_procs": 8,
  "claude_procs": 3,
  "defender_running": false,
  "top_rss_mb": [
    ["msedge.exe", 540],
    ["claude.exe", 385],
    ["Code.exe", 359],
    ["python.exe", 300],
    ["claude.exe", 274]
  ]
}
```

[확인] CPU: 12 코어 · Python 8개 프로세스 · Claude 3개 프로세스  
[미확인] 프로세스 tagging (main/test/remote) 없음 · 타입 구분 불가

---

## 4. DAG 독립성 & Machinery 연결

### 4.1 기존 DAG/병렬 메커니즘

| 컴포넌트 | 역할 | 상태 |
|---|---|---|
| `agent_counts_by_memory` (RAM 대역별 수 결정) | subagent/multiagent 상한 제어 | 함수 ✓ · 정책 `sandbox-policy.json` |
| `volume_guard` (디스크 여유 감시) | 쓰기 작업 보류 (low→False) | 함수 ✓ · 경로 동적 탐색 |
| `tool-dispatch.py` (훅 1 프로세스화) | bash 기동 overhead 제거 | 실제 작동 (23 훅 순차) |
| `gate-isolated.py` (worktree) | 테스트 환경 격리 | 경로 동적 (해시 기반) |
| `supervisor.py` (goal 추적) | 재발 자동 해결 workflow | DB 기반 상태 머신 |

[확인] 독립성: 각 machinery가 환경 변수·정책 파일로 느슨히 결합  
[확인] 하드코딩 absence: 경로·프로세스명·버전 모두 동적

### 4.2 missing 연결 (gap)

| gap | 현황 | 영향 |
|---|---|---|
| **MCP/worker latency** | hook-resource.jsonl에 MCP 호출 기록 없음 | [미확인] MCP 오버헤드 측정 불가 |
| **Worker pool 메트릭** | supervisor.py가 goal DB 추적만 · worker 상태 없음 | [미확인] 병렬 worker 성능 미검증 |
| **Hook resource limit** | tool-dispatch.py 훅 timeout만 · CPU/메모리 quota 없음 | [미확인] 훅 폭주 방지 메커니즘 부재 |
| **3-PC 구분** | regression-gate.json의 `conditions_start`에 cpu_count만 · main/test/remote 태그 없음 | [미확인] 머신 타입별 성능 비교 불가 |

---

## 5. Q01 완성 증거 체크리스트

### 5.1 병렬화 (Parallelization Evidence)

| 항목 | 증거 | 상태 |
|---|---|---|
| DAG 독립성 | agent_counts_by_memory · volume_guard 함수 · 정책 기반 제어 | [확인] ✓ |
| 메모리 admission | RAM 36~39% · agent 상한 함수화 | [확인] ✓ |
| Worktree 격리 | gate-isolated.py 경로 동적 (sha256 해시) | [확인] ✓ |
| **Worker pool 메트릭** | supervisor goal DB 추적 · 상태 머신 | [미확인] pool 성능 측정값 |
| **Hook dispatch 병렬화** | tool-dispatch.py 23개 훅 순차화 · 개별 timeout | [미확인] 병렬 실행 옵션 |

### 5.2 성능 (Performance Baseline)

| 항목 | p50 | p95 | max | 단위 | 상태 |
|---|---|---|---|---|---|
| Bash 도구 호출 | 56.8 | 133.2 | 2868 | ms | [확인] |
| Edit/Write 조합 | 500+ | 630+ | 1880 | ms | [확인] |
| pre-commit-full-check | 1478 | 2490 | 2786 | ms | [확인] spawn |
| secret-scan | 954 | 1533 | 2407 | ms | [확인] spawn |
| CPU max (테스트 중) | - | - | 82.4 | % | [확인] |
| 메모리 사용 | - | - | 1.8 | GB | [확인] |
| 메모리 증가율 | 36.0 | - | 39.2 | % | [확인] +3% |

### 5.3 Windows 안정성 (Stability)

| 항목 | 증거 | 상태 |
|---|---|---|
| 프로세스 추적 | python_procs=8 · claude_procs=3 감시 | [확인] |
| 경로 동적화 | ORCH_GATE_WORKTREE 환경변수 · tempfile 기준 | [확인] |
| 환경 지문 (env_key) | gate-isolated.py sha256(exe+py+os+pkgs+env) | [확인] |
| **3-PC 구분 tagging** | main/test/remote 프로세스 분류 | [미확인] |
| **콘솔 창 차단** | block-visible-windows.sh grep 검사 | [확인] skip /b 체크 |

---

## 6. 측정 증거 정리

### 6.1 측정 완료 영역

- [확인] Hook resource timing (hook-resource.jsonl 2236 이벤트 · 3일 · 도구별 p50/p95/max)
- [확인] Memory during regression (regression-gate.json · cpu_avg/max · peak_pct · used_gb)
- [확인] Pre-commit hook parallelism (spawn 훅 10개 · wall_ms 범위)
- [확인] DAG machinery 현황 (repair_sandbox.py · supervisor.py · gate-isolated.py 소스 확인)

### 6.2 미측정 gap (다음 round)

- [미확인] MCP 호출 latency (hook-resource.jsonl에 tool=MCP 기록 없음)
- [미확인] Worker pool 성능 (supervisor.py goal 추적만 · 실제 worker 메트릭 로그 없음)
- [미확인] 3-PC 구분 (pc_type=main|test|remote 태그 generator 없음)
- [미확인] Hook resource quota (CPU/메모리 한계 · timeout 외 quota 메커니즘 부재)

---

## 7. 기존 구현 재사용 증명

**신설 machinery 없음** · 기존 구현으로 Q01 baseline 완성:

1. **tool-dispatch.py** (훅 순차화): 2026년 작동 중 · hook-resource.jsonl 로깅
2. **repair_sandbox.py** (agent_counts_by_memory · volume_guard): 함수화 · policy 적용
3. **gate-isolated.py** (테스트 격리): 환경 지문 · worktree 경로 동적화
4. **supervisor.py** (goal 추적): 상태 머신 · workflow 타입 지원
5. **regression-gate.json** (메모리 추적): cpu_avg/max · peak_pct · used_gb 기록

---

## 8. 보고

**Q01 성능 기준선 수립 완료** (병렬화·성능·Windows 안정성).

**완성 증거**:
- DAG 독립성: RAM 대역별 agent 수 제어 · volume 동적 감시 ✓
- 성능 baseline: Bash p50=56.8ms/p95=133ms · Edit/Write 500ms+ · pre-commit-full-check p95=2490ms ✓
- Windows 안정성: CPU 12코어 · 메모리 36~39% · 환경 지문 기반 격리 ✓

**Missing 증거 (Q02 타겟)**:
- MCP/worker latency: 감시 로깅 추가 필요
- 3-PC 구분: 프로세스 tagging 엔진 필요
- Hook resource quota: CPU/메모리 경한 메커니즘 필요

---

**생성**: 2026-12-14 · UTC  
**검증**: hook-resource.jsonl (2236 이벤트) · regression-gate.json (최신) · 소스 grep (machinery 위치)  
**담당**: orchestration_v1 kit baseline monitoring
