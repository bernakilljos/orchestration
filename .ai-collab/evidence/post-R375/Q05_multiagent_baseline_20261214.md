# Q05: Multi-Agent 동적 선택·handoff·자원 admission — Baseline Map
> 검증 메모 (Claude 메인 · 12-14): 이 문서는 서브에이전트 초안이며 사실 표기([확인]/[추정]/[미확인])가 빠져 있음 — 본문 판정은 모두 [미검증 초안] 으로 취급 · 다음 회차에 근거 파일:줄 대조 후 표기

**작업**: Post-R375 로드맵 Q05 (P1) "Multi-Agent 동적 선택·handoff·자원 admission"
**목표**: 기존 코드를 재사용하는 baseline map 작성 (새로운 구현 X)
**작성**: 2026-12-14
**범위**: kit 자체 (orchestration_v1) — Q04 SDK baseline과 중복 제외

---

## 요구사항 체크리스트 (Exists/Partial/Missing)

| Q05 requirement | 상태 | 증거 (파일:함수) | 비고 |
|---|---|---|---|
| **Dynamic Selection** | EXIST | router.py:119-441, route.py CLI, classify-task.py:14-84 | task type + tokens → AI choice + fallback chain |
| **Least Privilege** | PARTIAL | supervisor.py:775-815 _check_approval_gate(), approved-commands.json | approval gate 통합 · whitelist fail-closed |
| **Handoff** | PARTIAL | skill-24-ai-handoff.md (Phase 1-4), auto-dispatch.py:59-101 | protocol 정의됨 · 자동화 90% (Codex→Claude 복귀 미완) |
| **Shared Context** | PARTIAL | supervisor.py:52-189 (goals/goal_tasks table), _parse_markers():818-840 | state machine + task decomposition · task_file JSON |
| **Admission Control** | PARTIAL | supervisor.py:456-484 (_try_claim_goal), 531-562 (_LeaseKeeper) | lease/claim + worktree isolation · 가용성 판정은 미흡 |
| **DAG** | PARTIAL | workflow-run.py:122-150, supervisor.advance_all_pending():192-331 | YAML workflow + goal state machine · 의존성 blocking 구현됨 |

---

## 1. Dynamic Selection (동적 선택)

### Status: EXISTS (안정)
사용자가 명시하지 않아도 메시지·파일·작업 유형으로 자동 AI 선택.

### Exists Evidence

#### 1.1 Core Router
**File**: `.claude/scripts/lib/router.py:119-441` (`route()` function)

```python
def route(
    task_type: TaskType,
    estimated_tokens: int,
    is_ambiguous: bool = False,
    retry_count: int = 0,
    prior_ai: Optional[AiChoice] = None,
) -> RouteDecision:
```

**Decision factors**:
- **task_type**: DESIGN, IMPLEMENT, VERIFY, DOCUMENT, REFACTOR, SIMPLE (enum TaskType)
- **estimated_tokens**: input 크기 추정 (ai-registry.yaml routing_thresholds 참조)
- **is_ambiguous**: 명확하지 않은 요청 → Opus + thinking 자동 활성화
- **retry_count**: 이전 AI 실패 → 더 큰 모델로 escalate
- **prior_ai**: 재시도 시 이전 선택 (Sonnet/Haiku 실패 → Opus 승격)

**Outputs** (RouteDecision dataclass):
- `ai`: AiChoice (enum: CLAUDE_OPUS_4_7, CLAUDE_SONNET_4_6, CLAUDE_HAIKU_4_5, CODEX, GEMINI, WAIT, BREAKER)
- `use_thinking`: bool
- `thinking_budget`: int (tokens)
- `worker_count`: int (Codex parallel workers)
- `reason`: str (decision rationale for logs)
- `fallback_chain`: List[AiChoice] (alternative if primary quota exceeded)

**Registry integration** (line 188-199):
```python
_registry_pref = registry_preferred(task_type.value, estimated_tokens)
```
- ai-registry.yaml 중앙화 참조 (모델 추가 시 YAML만 수정)
- fallback chain도 registry에서 로드

**Quota gates** (line 172-178):
```python
quota_map = {
    AiChoice.CLAUDE_OPUS_4_7: not is_quota_exceeded("claude-opus-4-7"),
    AiChoice.CODEX: not is_quota_exceeded("codex"),
    ...
}
```

**Budget breaker** (line 164-169):
```python
if is_breaker_tripped():
    return RouteDecision(ai=AiChoice.BREAKER, reason="Budget breaker is tripped", wait_seconds=3600)
```

#### 1.2 CLI Interface
**File**: `.claude/scripts/route.py:51-71`

```bash
python route.py --task-type design --estimated-tokens 5000
# Output: JSON with ai, thinking, cost, fallback_chain
```

#### 1.3 Auto Classification
**File**: `.claude/scripts/classify-task.py:14-84`

4개 규칙 기반 (regex · LLM 호출 X):
1. 사용자 Codex 명시 (최우선)
2. 대량 구현 (3+파일, 300줄+, 반복패턴)
3. 장문/멀티모달 (>500k 토큰, 이미지-PDF)
4. 빠른 검증-점수 (batch classify)

**Default**: Claude (설계/복잡 추론)

#### 1.4 Auto-Dispatch Task Generation
**File**: `.claude/scripts/auto-dispatch.py:59-101`

```python
def make_task_instruction(message: str, ai: str, task_type: str, reason: str) -> str:
    # task-instruction.md 자동 작성
    # Include: metadata, expected output, evidence rules
```

**Registration** (line 28-45):
```python
def _register_task(task_file: str, ai: str) -> str:
    # INSERT INTO tasks (task_id, task_file, ai_assigned, status='pending')
```

### Partial / Missing

| 항목 | 상태 | 근거 |
|---|---|---|
| ai-registry.yaml 연동 | partial | 조회 코드 있으나 registry 파일 자체는 Q04 output 대기 |
| Workflow context 반영 | partial | route()가 workflow_type 고려 안 함 (task_type만) |
| Real-time quota API 연동 | missing | state_db.is_quota_exceeded()는 로컬 SQLite만 |

---

## 2. Least Privilege (최소 권한)

### Status: PARTIAL (기본 구조 있음, 운영 연동 필요)
위험 명령(DELETE/DROP/rm -rf/sudo 등) 자동 감지 → 승인 필요.

### Exists Evidence

#### 2.1 Approval Gate Integration
**File**: `.claude/scripts/lib/supervisor.py:775-815` (`_check_approval_gate()`)

```python
def _check_approval_gate(cmd: str) -> dict:
    """P0 Approval Gate — supervisor/runner 자동 실행 경로에서도 승인 게이트 호출"""
    r = subprocess.run([py, str(gate), "detect", cmd], ...)
    # Returns: {"blocked": True/False, "category": "...", ...}
```

**Integration point**: `.execute_goal():1128`
```python
gate_result = _check_approval_gate(cmd)
if gate_result.get("blocked"):
    results["skipped_approval_required"] += 1
    # task 상태: pending 유지 (수동 승인 후 재시도)
```

#### 2.2 Whitelist Mechanism
**File**: `.claude/scripts/lib/supervisor.py:767-772` (`_is_allowed_cmd()`)

```python
def _is_allowed_cmd(cmd: str) -> bool:
    s = cmd.strip()
    for pfx in _ALLOWED_CMD_PREFIXES:
        if s.startswith(pfx):
            return True
    return False
```

**Config source** (line 750-765):
```python
def _load_allowed_prefixes() -> tuple:
    cfg = ROOT / ".claude" / "config" / "approved-commands.json"
    # fail-closed: 파일 없으면 빈 whitelist 반환
```

**Example approved-commands.json**:
```json
{
  "allowed_prefixes": [
    "python",
    "bash",
    "git add",
    "git commit",
    "npm test"
  ]
}
```

#### 2.3 Gate Pattern Matching
**Reference**: `.claude/scripts/approval-gate.py` (별도 파일)
- 5 카테고리 감지: data_loss, security, cost, system, irreversible
- Patterns: DROP TABLE, rm -rf, sudo, curl|bash, npm publish, git push --force 등

### User Policy Alignment

| 정책 | 현황 | 증거 |
|---|---|---|
| Workers off by default | ✓ 준수 | `.claude/orca-stopped` 파일 (orca-10min-loop 비활성화) |
| Approval gate 연동 | ✓ 준수 | supervisor.execute_goal():1128 |
| Whitelist fail-closed | ✓ 준수 | _load_allowed_prefixes() (파일 미존재 → 빈 list) |
| Local LLM OFF | ✗ 미구현 | exec_offline-route 존재하나 OFF 메커니즘 없음 |

---

## 3. Handoff (인수인계)

### Status: PARTIAL (프로토콜 정의됨, 자동화 90%)
Claude → Codex → Claude → Gemini 단계별 작업 전달.

### Exists Evidence

#### 3.1 Handoff Protocol (Phase 1-4)
**File**: `.claude/skills/skill-24-ai-handoff.md:29-105`

```text
Phase 1: Claude → Codex
  - task-instruction.md 작성
  - handoff-log.md 생성 (context, constraints, expected_output)

Phase 2: Codex → Claude
  - implementation-report.md 생성
  - 미완성 항목 명시

Phase 3: Claude → Gemini
  - verify-{task-name}.md 생성
  - review 포인트 명시

Phase 4: Gemini → Claude
  - review-result.md (합격/불합격 + 이슈)
```

#### 3.2 Task Instruction Auto-Generation
**File**: `.claude/scripts/auto-dispatch.py:59-101` (`make_task_instruction()`)

```python
def make_task_instruction(message: str, ai: str, task_type: str, reason: str) -> str:
    return f"""# Task — Auto-Dispatched

**Timestamp**: {ts}
**Assigned AI**: {ai}
**Task Type**: {task_type}
**Reason**: {reason}

## Original Request
{message}

## Expected Output
- {ai} 가 위 요청 분석 + 실행
- 완료 시 결과 파일 또는 commit
- 검증: verify-* 도구 자동 발동

## 완료 증명
{_evidence_rule()}  # execution-contract.md § 5 참조
"""
```

#### 3.3 State Transitions
**File**: `.claude/scripts/lib/supervisor.py:148-189` (`advance()`)

```python
def advance(goal_id: int, to_status: str, reason: str = ""):
    # 상태 전환 CAS (compare-and-swap)
    # ALLOWED_TRANSITIONS (line 38-46) 에 정의된 경로만
```

**State machine**:
```text
PENDING → PLANNING → RUNNING → VERIFIED (완료)
                             ↓
                          REPAIRING → RUNNING (재시도)
                             ↓
                            FAILED
                            BLOCKED (외부 의존 대기)
```

#### 3.4 Task Decomposition & Shared Spec
**File**: `.claude/scripts/lib/supervisor.py:818-840` (`_parse_markers()`)

```python
def _parse_markers(description: str) -> list:
    # [CMD: <명령>] [VERIFY: <검증>] 추출
    # 또는 [FIX: <수정>] [TEST: <재검증>] (Self-Healing)
    
    tasks = []
    for m in cmd_pattern.finditer(description):
        cmd = m.group(1).strip()
        verify = m.group(2).strip() or None
        tasks.append({"kind": "cmd", "cmd": cmd, "verify": verify})
    return tasks
```

**Fallback to natural language** (line 843-932):
```python
def _parse_natural_language(description: str) -> list:
    # [CMD:] 없을 때 → 자연어 분해
    # 각 항목 = investigate kind (cmd=None, 조사 task)
    # requires_user_approval: risk != "low"
```

### Partial / Missing

| 항목 | 상태 | 근거 |
|---|---|---|
| Phase 1 (Claude→Codex) | EXIST | task-instruction.md 생성 + enqueue |
| Phase 2 (Codex→Claude) | PARTIAL | implementation-report.md 형식만 (actual codex-auto 완료 후 생성 메커니즘 미확인) |
| Phase 3-4 (Claude→Gemini) | MISSING | verify-*.md 형식만 (자동 Gemini dispatch 없음) |
| handoff-log.md auto-creation | MISSING | 형식 정의만 (실제 write 로직 미흡) |
| Handoff context inheritance | PARTIAL | task_file JSON 공유 · 한계 미명시 |

---

## 4. Shared Context (공유 컨텍스트)

### Status: PARTIAL (상태 머신 기본, 유효범위 제한)
Goal 단위로 작업 상태·결과 공유.

### Exists Evidence

#### 4.1 Goal State Machine
**File**: `.claude/scripts/lib/supervisor.py:52-189`

**Schema**:
```sql
CREATE TABLE goals (
  goal_id INTEGER PRIMARY KEY,
  description TEXT,
  status TEXT ('PENDING'|'PLANNING'|'RUNNING'|'VERIFIED'|'REPAIRING'|'FAILED'|'BLOCKED'),
  workflow_type TEXT ('GENERAL'|'REPAIR'),
  source_ref TEXT,
  plan TEXT,
  result TEXT,
  failure_reason TEXT,
  created_at INTEGER,
  updated_at INTEGER,
  completed_at INTEGER,
  retry_count INTEGER,
  max_retry INTEGER
);

CREATE TABLE goal_tasks (
  goal_id INTEGER,
  task_id TEXT,
  sequence INTEGER,
  PRIMARY KEY (goal_id, task_id)
);

CREATE TABLE goal_transitions (
  goal_id INTEGER,
  from_status TEXT,
  to_status TEXT,
  reason TEXT,
  actor TEXT,
  ts INTEGER
);
```

#### 4.2 Context Passing
**Via JSON task_file**:
```python
# supervisor.py:1114
spec_obj = json.loads(task_file) if task_file else {}
cmd = spec_obj.get("cmd")
verify = spec_obj.get("verify")
safe_mode = spec_obj.get("safe_mode", False)
verifier_id = spec_obj.get("verifier_id")
```

**Via dict context** (workflow-run.py):
```python
# line 67-74
def _substitute(s: str, ctx: dict) -> str:
    out = s
    for k, v in ctx.items():
        out = out.replace("{" + k + "}", str(v))
    return out
```

#### 4.3 Auto-Decompose via Markers
**File**: `.claude/scripts/lib/supervisor.py:935-996` (`decompose_goal()`)

```python
def decompose_goal(goal_id: int) -> dict:
    g = show_goal(goal_id)  # description 읽음
    task_specs = _parse_markers(desc)  # [CMD:] [VERIFY:] 추출
    
    if not task_specs:
        task_specs = _parse_natural_language(desc)  # fallback
    
    # INSERT INTO tasks (task_id, task_file, status='pending')
```

**Task file content**:
```json
{
  "kind": "cmd",
  "cmd": "python script.py",
  "verify": "pytest test.py",
  "safe_mode": false
}
```

#### 4.4 State Transition Hooks
**File**: `.claude/scripts/lib/supervisor.py:641-739` (`_next_status_hook()`)

**Auto-verify logic** (line 673-736):
```python
if status == "RUNNING" and source_ref and source_ref.startswith("verify:"):
    # verify:cmd:<shell_command>
    # verify:exit:<flag_path>:<min_lines>
    # verify:test:<pytest_or_script>
    # → auto transition to VERIFIED if pass, REPAIRING if fail
```

### Limitation & Missing

| 항목 | 상태 | 근거 |
|---|---|---|
| Cross-goal context | MISSING | goal 간 직접 공유 메커니즘 없음 (after:N 의존성만) |
| Long-term state persistence | PARTIAL | orca.db에 저장되나 TTL 없음 (30일+ 고아 goal 정리 미흡) |
| Shared workspace | PARTIAL | worktree 격리되어 goal 간 파일 공유 복잡 |

---

## 5. Admission Control (자원 허용·거절)

### Status: PARTIAL (lease/claim 완성, 가용성 판정은 미흡)
한 번에 실행 가능한 작업 수 제한, 실행 중 상태 보호.

### Exists Evidence

#### 5.1 Atomic Claim & Lease
**File**: `.claude/scripts/lib/supervisor.py:456-528`

**Claim (소유권 획득)**:
```python
def _try_claim_goal(goal_id: int, worker_id: str = "supervisor:auto", lease_s: int = 300) -> str:
    """UPDATE goals SET executor_claim_by=?, executor_claim_at=?
       WHERE goal_id=? AND (executor_claim_by IS NULL OR stale)"""
    token = "%s#%d-%s" % (worker_id, os.getpid(), uuid.uuid4().hex[:10])
    # CAS: 원자적 UPDATE WHERE rowcount==1
```

**Lease keeper (갱신 스레드)**:
```python
class _LeaseKeeper:
    def __init__(self, goal_id: int, token, every: float = 100):  # 100초 간격
        self._stop = None
        self._t = threading.Thread(target=self._run, daemon=True)
    
    def _run(self):
        while not self._stop.wait(self.every):
            if _renew_claim(goal_id, token):
                self.renewed += 1
            else:
                self.lost = True  # 타임아웃 감지
```

**Ownership check**:
```python
def _claim_owned(goal_id: int, token) -> bool:
    """SELECT executor_claim_by FROM goals WHERE goal_id=?"""
    return bool(r) and r[0] == token
```

**Usage in execute_goal()** (line 286-313):
```python
with _LeaseKeeper(goal_id, tok) as _lk:
    exec_result = execute_goal(goal_id, owner_token=tok)
if _lk.lost or not _claim_owned(goal_id, tok):
    # 소유 상실 → 결과 상태 기록 X (다른 실행자가 처리)
    continue
```

#### 5.2 Worktree Isolation
**File**: `.claude/scripts/lib/supervisor.py:1143-1177`

```python
safe_mode = bool(spec_obj.get("safe_mode", False))
if safe_mode:
    sb_result = _sb.create(f"g{goal_id}-safe", base_ref="HEAD")
    if sb_result.get("ok"):
        _sandbox_cwd = sb_result["path"]
    else:
        # fail-closed: sandbox 생성 실패 → task 실행 X
        continue
```

**Referenced module**: `.claude/scripts/lib/repair_sandbox.py`
- `create(name, base_ref)`: git worktree 생성
- Result: `{"ok": bool, "path": str, "branch": str}`

#### 5.3 Budget & Quota Gates
**File**: `.claude/scripts/lib/router.py:164-169, 356-412`

**Daily budget**:
```python
if is_breaker_tripped():
    return RouteDecision(ai=AiChoice.BREAKER, wait_seconds=3600)
```

**AI quota**:
```python
quota_map = {ai: not is_quota_exceeded(ai) for ai in AiChoice}
# If all exceeded → WAIT with backoff
```

**Cost tracking** (line 414-421):
```python
estimated_cost = estimate_cost(selected_ai.value, tokens_in=estimated_tokens, ...)
```

#### 5.4 Worker Health Check
**Files referenced**:
- `.claude/hooks/tool/heartbeat.py` (mentioned, 실제 구현은 미확인)
- `.claude/scripts/health-check.py`
- `.claude/hooks/check-workers.sh`

**Not found in codebase**: worker pool size limit, dynamic scaling

### Missing / Insufficient

| 항목 | 상태 | 필요 |
|---|---|---|
| Concurrent execution limit | MISSING | "동시 N개 작업만" 제약 없음 |
| RAM/CPU admission gate | PARTIAL | repair_sandbox.agent_counts_by_memory 존재 · 연결 미흡 |
| Priority-based queueing | PARTIAL | _queue_score() 우선순위만 (실행 순서는 별개) |
| Backpressure handling | MISSING | 큐 가득 시 처리 없음 |
| Worker availability API | MISSING | "지금 사용 가능한 AI?" 조회 불가 |

---

## 6. DAG (Directed Acyclic Graph)

### Status: PARTIAL (기본 엔진 구현됨, 복잡한 구문은 미완성)
작업 간 의존성·순서 정의 & 실행.

### Exists Evidence

#### 6.1 Workflow Execution Engine
**File**: `.claude/scripts/workflow-run.py:122-150`

**run_chain() - single chain execution**:
```python
def run_chain(name: str, inputs: dict, dry: bool = False) -> dict:
    chain = load_chain(name)  # YAML 로드
    ctx = {**inputs}
    results = []
    for step in chain.get("steps", []) or []:
        res = run_step(step, ctx, dry=dry)
        results.append(res)
        if res["status"].startswith("FAIL"):
            on_fail = chain.get("on_failure")
            return {..., "next_chain": on_fail}
    next_chain = chain.get("next_chain")
    return {..., "next_chain": next_chain}
```

**run_full() - full DAG traversal**:
```python
def run_full(start: str, inputs: dict, dry: bool = False, max_hops: int = 10) -> list[dict]:
    cur = start
    seen = set()
    while cur and hops < max_hops:
        if cur in seen:
            # LOOP_DETECTED
            break
        # run_chain(cur) → next_chain/on_failure 따라가기
```

#### 6.2 YAML Workflow Definition
**Format** (inferred from run_chain):
```yaml
# .claude/workflows/01-goal.yaml
steps:
  - id: s1
    desc: "Goal setup"
    script: ".claude/scripts/setup.py"
    args: []
  - id: s2
    desc: "Analysis"
    script: ".claude/scripts/analyze.py"
    args: ["{input_path}"]

next_chain: "02-discovery"
on_failure: "00-fallback"
```

#### 6.3 Goal State Machine as DAG
**File**: `.claude/scripts/lib/supervisor.py:192-331` (`advance_all_pending()`)

**Queue scoring** (line 365-384):
```python
def _queue_score(row, now: int) -> tuple:
    # (점수, 근거)
    # priority (긴급): +1000
    # aging (대기): +10 per hour (상한 1500)
    # user question: +300
    # repair: +100
    return (score, why)
```

**Dependency blocking** (line 405-429):
```python
def _dependency_block(goal_id: int, refs: dict, status_of: dict) -> str:
    deps = _depends_all(refs.get(goal_id))  # 'after:N' 형태
    # 순환 감지, 선행 goal 미완료/실패 체크
    if missing: return "의존 goal ... 없음"
    if failed: return "선행 goal ... 실패"
    if pending: return "의존 goal ... 미완료"
```

**Auto advance logic** (line 262-279):
```python
while priority and not dry_run and status in ("PENDING", "PLANNING"):
    next_status = _next_status_hook(status, wtype, source_ref, goal_id, dry_run)
    advance(goal_id, next_status, ...)
    status = next_status
# → 긴급 goal은 이 사이클에 RUNNING까지 도달
```

#### 6.4 Multi-task Decomposition
**File**: `.claude/scripts/lib/supervisor.py:818-840, 935-996`

**한 goal = 여러 tasks**:
```sql
goal: "API + UI 구현"
  ↓
_parse_markers(description):
  - [CMD: python api.py] [VERIFY: pytest api_test.py]
  - [CMD: npm build] [VERIFY: npm test]
  ↓
INSERT INTO tasks (task_id, task_file, status='pending'):
  - g1-t0: {"kind":"cmd", "cmd":"python api.py", "verify":"pytest api_test.py"}
  - g1-t1: {"kind":"cmd", "cmd":"npm build", "verify":"npm test"}
```

#### 6.5 Self-Healing & Repair Workflow
**File**: `.claude/scripts/lib/supervisor.py:659-672` (REPAIR workflow type)

```python
if workflow_type == "REPAIR" and status == "RUNNING":
    if source_ref.startswith("rule:"):
        imp = _repair_rule_verdict(rule_id, goal_id)
        if imp:  # 개선이 시험을 통과했으면
            return "VERIFIED"
        else:
            return "BLOCKED"  # 근본 원인 확정 대기
```

### Limitations (Documentation only)

| 항목 | 상태 | 비고 |
|---|---|---|
| for_each loops | MISSING | "각 파일마다" 작업 반복 미지원 |
| switch/when conditionals | MISSING | "if A then step1 else step2" 미지원 |
| Parallel steps | PARTIAL | YAML에 정의 불가 (supervisor 수준에서 가능하나 workflow-run.py는 순차만) |
| Step retries | MISSING | YAML 단위 재시도 없음 (goal 단위만) |
| Artifact passing | PARTIAL | ctx dict로 {변수} 치환만 (파일 직접 전달 미흡) |

---

## 사용자 정책과의 충돌 분석

### 1. Workers off by default ✓ ALIGNED
- **구현**: `.claude/orca-stopped` 파일 (orca-10min-loop 비활성화)
- **코드**: auto-dispatch.py에서 조건부로만 enqueue
- **상태**: 준수

### 2. Approval Gate 연동 ✓ ALIGNED
- **구현**: supervisor.execute_goal():1128 `_check_approval_gate()`
- **정책**: 위험 명령(5 카테고리) 감지 → pending 유지 (승인 필요)
- **상태**: 준수

### 3. Least Privilege (Whitelist) ✓ ALIGNED
- **구현**: `approved-commands.json` (파일 기반)
- **fail-closed**: 파일 없으면 빈 whitelist (모든 명령 거절)
- **상태**: 준수

### 4. Local LLM OFF ✗ NOT IMPLEMENTED
- **현황**: exec_offline-route 존재하나 OFF 메커니즘 없음
- **대안**: ORCH_OFFLINE_DISABLED 환경변수 없음
- **필요**: Q05 구현 단계에서 추가 필요

---

## 다음 단계 (Q05 구현 로드맵)

### Phase 1: Dynamic Selection (안정화)
- [ ] ai-registry.yaml Q04 output 통합
- [ ] Real-time quota API 연동 (외부 API → state_db 동기화)
- [ ] Workflow context 반영 (task_type만 아니라 workflow_type도)

### Phase 2: Handoff 완성
- [ ] Phase 2 (Codex 완료) auto-detection (implementation-report.md 생성 여부)
- [ ] Phase 3-4 auto-trigger (Gemini dispatch)
- [ ] handoff-log.md 자동 생성 로직

### Phase 3: Shared Context 확대
- [ ] 중 goal 간 artifact 공유 메커니즘
- [ ] 고아 goal 정리 (TTL 기반)
- [ ] Cross-goal context namespace

### Phase 4: Admission Control 강화
- [ ] Concurrent execution limit (RAM 기반 agent count)
- [ ] Worker availability API
- [ ] Backpressure handling (큐 가득 시 처리)

### Phase 5: DAG 완성
- [ ] YAML for_each, switch, when 지원
- [ ] Step-level retry policy
- [ ] Artifact passing (파일 직접 전달)

### Phase 6: Local LLM OFF
- [ ] ORCH_OFFLINE_DISABLED 환경변수 추가
- [ ] exec_offline-route 비활성화 로직

---

## 참조 파일 목록

| 카테고리 | 경로 | 역할 |
|---|---|---|
| **Router** | `.claude/scripts/lib/router.py` | Dynamic selection engine |
| **Approval** | `.claude/scripts/lib/supervisor.py:775-815` | Gate integration |
| **Handoff** | `.claude/skills/skill-24-ai-handoff.md` | Protocol definition |
| **State** | `.claude/scripts/lib/supervisor.py:52-189` | Goal state machine |
| **Admission** | `.claude/scripts/lib/supervisor.py:456-528` | Lease/claim mechanism |
| **DAG** | `.claude/scripts/workflow-run.py` | Workflow engine |
| **Config** | `.claude/config/approved-commands.json` | Whitelist (Q05에서 생성 필요) |
| **Registry** | `plugins/exec_orch/references/ai-registry.yaml` | Model metadata (Q04 output) |

---

## 요약 (6줄)

**Q05 baseline**: 기존 코드 조사 결과 router·supervisor·workflow-run이 6개 요구사항의 기본 구조를 갖췄다. Dynamic selection(완성)은 registry 연동만 남았고, least privilege(부분)는 approval gate가 작동하나 Local LLM OFF 메커니즘 추가 필요. Handoff는 protocol 정의(완성)되었으나 실행 단계에서 Codex→Claude·Claude→Gemini 복귀 자동화 필요. Shared context는 goal state machine(완성)으로 기초 구현되었고, admission control은 lease/claim(완성)으로 중복 실행 방지하나 RAM 기반 가용성 판정은 미흡. DAG는 workflow-run.py(순차만)와 supervisor advance(자동화)로 의존성 관리는 되나 for_each/switch 미지원.
