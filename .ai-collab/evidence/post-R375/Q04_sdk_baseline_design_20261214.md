# Q04: Agent Common SDK 및 전문 Agent 품질 개선 — 기선 설계
## post-R375 위치 현황·갭·최소 SDK 제안

**작성일**: 2026-12-14  
**상태**: [확인] = 직접 검사 · [추정] = 근거 추론 · [미확인] = 조사 불가 또는 보류  
**완료 조건**: 기존 호출자 호환 유지 · 중복 제거 · 선언적 YAML 가능  

---

## 1. 기존 Capability 맵: 구현 위치 · 호출자 · 갭

### 1.1 에이전트 선택 · 로드

| Capability | 구현 | 호출자 | 파일:줄 | 갭 |
|-----------|------|-------|--------|-----|
| **Agent 로드 (frontmatter)** | `agent_registry.py:load_agents()` | `auto_goal_from_prompt`, `platform_api` | 63-76 | [확인] frontmatter 파싱 반완성 — `\|>` multiline 과 list 항목 처리 는 2026-10-30 추가 (45~59줄) · 하지만 목록형 도구 선언 (여러 줄) 의 edge case 여전 |
| **Tool → Capability 맵** | `agent_registry.py:TOOL_CAPS` | `select_agent` | 29-34 | [확인] read/edit/execute/web 4가지만 · 새 도구(e.g. 아티팩트·MCP·UI) 추가 시 TOOL_CAPS·AGENTS 의존성 중복 가능 |
| **Agent 선택 (needs+skills)** | `agent_registry.py:select_agent()` | `run_dag:run_one` | 83-95 | [확인] capability 기반 · skill 중복도 점수 · 호출자별 커스텀 임계값 미지원 |
| **AI 모델 선택** | `router.py:route()` | `real_repair_chain`, `route.py` CLI | 119-240+ (truncated) | [추정] agent_registry 와 별개 · `ai_registry.preferred_for()` 참조 · 공통 input schema 없음 — TaskType/estimated_tokens 를 agent 의 needs/skills 와 맵 필요 |

### 1.2 DAG 실행 · 메모리 · 병렬

| Capability | 구현 | 호출자 | 파일:줄 | 갭 |
|-----------|------|-------|--------|-----|
| **DAG 스케줄링** | `run_dag()` | tests | 105-275 | [확인] wave 기반 · conflict-free 선택 · 메모리 admission R375 동적 · 그러나 approval gate·timeout·retry 미통합 |
| **메모리 admission** | `repair_sandbox._reserve_memory()` + `run_dag:admit_wave()` | `run_dag` | 122-134 | [확인] R375 에서 ORCA_DAG_MEM_WAIT_SEC 도입 · 그러나 호출자가 max_parallel 명시 시 상한으로 쓰임 (정책 재판정 무시 가능) · task 별 estimated_memory 미지원 |
| **메모리 모니터링** | `_TreeWatch` class | `run_dag` | 284-340 | [확인] 자식 프로세스 RSS·private bytes 측정 · peak 기록 · 하지만 task 귀속 불명 (병렬 wave 에서) |
| **병렬 실행** | `ThreadPoolExecutor` + `_conflict_free()` | `run_dag:lines 223-239` | 223-239 | [확인] 쓰기 범위 겹침 감지 · 그러나 읽기 범위·tool 권한 별 isolation 미분석 · task 간 의존성은 depends_on 만 (implicit ordering rule 없음) |

### 1.3 검증 · 증거 · DB 기록

| Capability | 구현 | 호출자 | 파일:줄 | 갭 |
|-----------|------|-------|--------|-----|
| **Task 결과 기록** | `_record_tasks()` · `_record_run()` | `run_dag:lines 270-271` | 381-406 | [확인] orca.db tasks·goal_tasks·goal_transitions 에 기록 · 그러나 agent session ID·cost·model 선택 근거 부분 기록 (selection field) |
| **독립 검증** | `independent_verifier.py` | (별도 호출) | 미확인 | [추정] diff·scope·test 결과 비교 · 그러나 agent_registry/run_dag 와 연계 미흡 · verification hook 선언적 YAML 없음 |
| **Follow-up 생성** | `_followups()` · spawn | `run_dag:lines 243-260` | 356-363 | [확인] JSON 패싱 · max_dynamic 상한 · 하지만 spawn 된 task 의 allow_paths 는 부모 spawn_allow_paths 교집합 (편집 권한 제약 근거 미명시) |

---

## 2. 호출자 비교 · 중복 패턴

### 2.1 중복 (파일:줄)

| 패턴 | 위치 1 | 위치 2 | 위험 | 근거 |
|------|--------|--------|------|------|
| **ROOT 경로 초기화** | `agent_registry.py:25` | `repair_sandbox.py:31` | 중 | 각 모듈이 독립적으로 `os.environ.get("CLAUDE_PROJECT_DIR")` 처리 · 환경 미설정 시 각각 다른 fallback (부모 경로 개수) → 상이 경로 위험 |
| **Git 명령 실행** | `repair_sandbox.py:69-94 (_git)` | `independent_verifier.py:51-64 (_run_git_in)` | 중 | 거의 동일 · timeout·env·encoding 처리 · 차이: encoding="utf-8" 명시 위치·error handling |
| **Process 메모리 측정** | `repair_sandbox.py:_TreeWatch._sample()` | `ops_metrics.py` (not read) | 중 | psutil 사용 · RSS vs private bytes · 귀속 방식 차이 예상 |
| **상태 DB 초기화** | `supervisor.py:ensure_schema()` | `state_db` module (not read) | 중 | CREATE TABLE IF NOT EXISTS 반복 · 컬럼 추가 try-except fallback · 같은 패턴 여러 곳에서 |
| **AI 모델 선택** | `agent_registry.py:select_agent()` (agent tier) | `router.py:route()` (AI tier) | 상 | 에이전트와 AI 모델 선택 로직이 독립적 · input/output schema 불일치 · 조합 선택 불가 (에이전트만 선택 후 AI 별도) |

### 2.2 불완전한 계약

| 계약 | 현황 | 갭 |
|------|------|-----|
| **input schema** | task dict: {id, needs, skills, depends_on, prompt, allow_paths, may_spawn, spawn_allow_paths} | [미확인] estimated_budget·timeout·retry_policy 미지원 · needs 는 ['read','edit','execute','web'] 고정 (새 카테고리 확장 불가) |
| **output schema** | result dict: {status, reason, agent, model, cost_usd, ...} | [확인] status ∈ {ok, failed, skipped, deferred} · 하지만 agent selection rationale (왜 그 에이전트인지) 부분만 기록 (selection.extra_caps/skill_overlap) · model 선택 근거 없음 |
| **timeout·retry** | admit_wave 에서 메모리 대기 60~3600s · 작업별 timeout 없음 | [확인] run_dag 호출자는 작업별 timeout 제어 불가 · 고정값도 없음 · 재시도는 메모리 블로크 외 없음 |
| **Tool 권한 제약** | task.needs 의 도구만 grant (line 156) | [확인] tools = agent.tools ∩ (TOOL_CAPS[need] for need in needs) · 하지만 Bash/PowerShell 권한 차이 무시 · 그 외 MCP tool 미지원 |
| **Verification hook** | _record_tasks 에서 task.spec 에 agent·selection 기록 · independent_verifier 별도 | [추정] run_dag 와 verifier 연계 명시적 선언 없음 · verifier 호출 trigger 미정의 |

---

## 3. 갭 vs SDK 목표

**목표** (CLAUDE.md post-R375 roadmap):
1. Common contract — input/output schema · budget/timeout · admission · retry · evidence/verification hook
2. Declarative YAML — Agent 정의 완전 구조화 (frontmatter 부완성 해제)
3. Model/tool/DB adapters — 새 AI/도구/저장소 확장 시 기존 호출자 unaffected
4. Existing consumer compatibility — 기존 호출자 (run_dag, real_repair_chain, supervisor) 는 호환 유지

**갭 분석**:

| 갭 | 현황 | SDK 필요 |
|-----|------|---------|
| Input schema | task dict 느슨한 구조 | structured dataclass · default values · validator |
| Output schema | dict 느슨한 구조 | structured dataclass · enum status |
| Timeout·budget | DAG 호출자만 제어 · 작업별 미지원 | task.timeout_sec·budget_tokens·retry_policy |
| Admission·메모리 | repair_sandbox·run_dag 중복 | unified API (reserve/release) · task 별 estimated_memory |
| Tool 권한 | binary need-based · MCP 미지원 | tool adapter pattern · permission map |
| Verifier | 별도 호출 | hook 선언적 정의 · 자동 trigger |
| 에이전트 정의 | frontmatter semi-structured | complete YAML schema · validator |
| AI 모델 선택 | router 별개 | agent ↔ ai mapping (declarative) |

---

## 4. 최소 SDK 설계 · Wrapping 패턴

### 4.1 모듈 레이아웃 (기존 코드 보존)

```text
.claude/scripts/lib/
├── agent_registry.py          [기존 · 변경 X]
├── router.py                  [기존 · 변경 X]
├── repair_sandbox.py          [기존 · 변경 X]
├── independent_verifier.py    [기존 · 변경 X]
│
├── sdk_contracts.py           [NEW — SDK 계약]
│   ├── TaskInput (dataclass)
│   ├── TaskOutput (dataclass)
│   ├── AdmissionPolicy
│   ├── ToolAdapter
│   └── VerificationHook
│
├── sdk_wrappers.py            [NEW — 호환 wrapper]
│   ├── select_agent_v2(TaskInput) → (Agent, ToolSet)
│   ├── run_dag_v2(List[TaskInput]) → List[TaskOutput]
│   ├── reserve_memory_v2(TaskInput) → Reservation
│   └── verify_task_v2(TaskOutput, hook) → Verdict
│
├── agent_manifest.yaml        [NEW — Agent 중앙 정의]
└── config/ai-agent-mapping.yaml [NEW — Agent ↔ AI]
```

### 4.2 TaskInput / TaskOutput (Dataclass)

```python
# sdk_contracts.py
from dataclasses import dataclass, field
from typing import List, Dict, Optional
from enum import Enum

class TaskStatus(str, Enum):
    OK = "ok"
    FAILED = "failed"
    SKIPPED = "skipped"
    DEFERRED = "deferred"

@dataclass
class TaskInput:
    """Agent 선택·실행 입력."""
    id: str                          # unique task ID
    needs: List[str]                 # ["read", "edit", "execute", "web"]
    skills: List[str] = field(default_factory=list)  # 작업 분류 (기존)
    prompt: str = ""                 # 작업 지시
    depends_on: List[str] = field(default_factory=list)
    allow_paths: List[str] = field(default_factory=list)
    
    # SDK new
    timeout_sec: int = 3600          # 작업 타임아웃 (기본 1시간)
    estimated_tokens: int = 0        # 예상 토큰 (AI 선택용)
    estimated_memory_gb: Optional[float] = None  # 예상 메모리 (admission)
    retry_policy: Dict[str, any] = field(default_factory=lambda: {"max_retries": 3, "backoff_base": 2})
    verification_hook: Optional[str] = None  # e.g., "pytest_check", "diff_scope_lock"
    
    # DAG spawn
    may_spawn: bool = False
    spawn_allow_paths: List[str] = field(default_factory=list)
    
    def validate(self) -> List[str]:
        """검증 에러 리스트 반환 (validation 미통과면 task 실행 X)."""
        errors = []
        if not self.id:
            errors.append("id required")
        if not self.needs or not all(n in ["read", "edit", "execute", "web"] for n in self.needs):
            errors.append("invalid needs")
        if self.timeout_sec < 1 or self.timeout_sec > 86400:
            errors.append("timeout_sec must be 1~86400")
        return errors

@dataclass
class TaskOutput:
    """Agent 선택·실행 결과."""
    task_id: str
    status: TaskStatus
    reason: Optional[str] = None      # skip/fail 사유
    agent_name: str = ""              # 선택된 에이전트
    agent_model: str = ""             # Agent 가 쓸 AI 모델
    tools: List[str] = field(default_factory=list)  # 부여된 도구
    
    # SDK new
    selection_rationale: Dict[str, any] = field(default_factory=dict)  # {extra_caps, skill_overlap, candidates, ...}
    cost_usd: float = 0.0
    cost_unknown: bool = False        # cost 미측정
    
    # 검증
    verification_status: Optional[str] = None  # "VERIFIED"|"UNVERIFIED"|"REPAIRING"|"OUT_OF_SCOPE"
    verification_errors: List[str] = field(default_factory=list)
    
    # 결과
    result_text: str = ""             # 결과 (최대 1500자)
    agent_session_id: Optional[str] = None
    files_changed: List[str] = field(default_factory=list)
    spawned_tasks: List[str] = field(default_factory=list)
    
    # 메모리
    memory_peak_gb: Optional[float] = None
    memory_observed: bool = False
```

### 4.3 Wrapper API (기존 호출자 호환)

```python
# sdk_wrappers.py

def select_agent_v2(task: TaskInput) -> tuple[Optional[Dict], List[str]]:
    """TaskInput → Agent + ToolSet."""
    errors = task.validate()
    if errors:
        return None, errors
    
    # 기존 agent_registry 호출
    agents = agent_registry.load_agents()
    agent = agent_registry.select_agent(task.needs, task.skills, agents)
    
    if not agent:
        return None, [f"no agent with capabilities {task.needs}"]
    
    # 도구 세트 계산
    tools = sorted(set(agent["tools"]) & set().union(
        *(agent_registry.TOOL_CAPS[n] for n in task.needs)
    ))
    
    return agent, tools

def run_dag_v2(tasks: List[TaskInput], cwd: str, 
               dispatch=None, goal_id: int = None) -> Dict[str, any]:
    """List[TaskInput] → DAG 실행 · TaskOutput 반환."""
    # 1. validate all
    invalid = {}
    for t in tasks:
        errs = t.validate()
        if errs:
            invalid[t.id] = errs
    
    if invalid:
        return {"ok": False, "validation_errors": invalid, "results": {}}
    
    # 2. convert to old format for run_dag
    old_tasks = []
    for t in tasks:
        old_tasks.append({
            "id": t.id,
            "needs": t.needs,
            "skills": t.skills,
            "prompt": t.prompt,
            "depends_on": t.depends_on,
            "allow_paths": t.allow_paths,
            "may_spawn": t.may_spawn,
            "spawn_allow_paths": t.spawn_allow_paths,
            # SDK new: embed in prompt (backward compat)
            "_timeout_sec": t.timeout_sec,
            "_estimated_tokens": t.estimated_tokens,
            "_verification_hook": t.verification_hook,
        })
    
    # 3. call existing run_dag
    result = agent_registry.run_dag(old_tasks, cwd, dispatch=dispatch, goal_id=goal_id)
    
    # 4. convert results to TaskOutput
    outputs = {}
    for task_id, res in result["results"].items():
        output = TaskOutput(
            task_id=task_id,
            status=TaskStatus(res.get("status", "failed")),
            reason=res.get("reason"),
            agent_name=res.get("agent", ""),
            agent_model=res.get("model", ""),
            tools=res.get("tools", []),
            selection_rationale=res.get("selection", {}),
            cost_usd=res.get("cost_usd", 0.0),
            result_text=res.get("result", ""),
            agent_session_id=res.get("agent_session_id"),
            files_changed=res.get("files_changed", []),
            spawned_tasks=res.get("spawned", []),
            memory_peak_gb=None,  # TODO: extract from memory_admission
        )
        outputs[task_id] = output
    
    return {
        "ok": result.get("success", len(result["results"]) > 0),
        "results": outputs,
        "metrics": result.get("metrics", {}),
    }

def reserve_memory_v2(task: TaskInput, owner: str = "task") -> Dict[str, any]:
    """TaskInput 에서 estimated_memory_gb 추출 · repair_sandbox.reserve_memory 호출."""
    # TODO: integrate repair_sandbox
    pass
```

### 4.4 Agent Manifest YAML (선언적)

```yaml
# .claude/agents/agent_manifest.yaml (대체 frontmatter)
agents:
  code-auditor:
    model: "claude-opus-5-5"
    capabilities:
      - read
      - web
    description: "감사 및 코드 검토"
    max_parallel_tasks: 2
    timeout_sec: 3600
    estimated_memory_gb: 1.0
    tools:
      - Read
      - Grep
      - WebFetch
    verification_hooks:
      - hook_type: "scope_lock"
        required: true
      - hook_type: "diff_check"
        required: true
    fallback_agents:
      - "general-auditor"
      - "claude-opus"

  repair-specialist:
    model: "claude-opus-5-5"
    capabilities:
      - read
      - edit
      - execute
    description: "코드 수정 및 검증"
    max_parallel_tasks: 1
    timeout_sec: 7200
    estimated_memory_gb: 2.5
    tools:
      - Read
      - Edit
      - Write
      - Bash
      - Grep
    verification_hooks:
      - hook_type: "pytest_check"
        required: true
      - hook_type: "diff_scope_lock"
        required: false
    fallback_agents:
      - "general-coder"

ai_agent_mapping:
  code-auditor:
    task_types: ["VERIFY", "DOCUMENT"]
    preferred_model: "claude-opus-5-5"
    min_tokens: 0
    max_tokens: 100000
    fallback_chain:
      - "claude-sonnet-5-5"
      - "claude-haiku-5-5"

  repair-specialist:
    task_types: ["IMPLEMENT", "REFACTOR"]
    preferred_model: "claude-opus-5-5"
    min_tokens: 1000
    max_tokens: 1000000
    fallback_chain:
      - "codex"
      - "claude-opus-4-7"
```

### 4.5 마이그레이션 순서 (호환성 유지)

| 단계 | 작업 | 호출자 | 위험 |
|------|------|-------|------|
| **1. sdk_contracts.py 추가** | TaskInput/TaskOutput + dataclass 정의 | (신규만) | 없음 — 기존 호출자 unaffected |
| **2. sdk_wrappers.py 추가** | select_agent_v2, run_dag_v2 (기존 모듈 호출) | (신규만 or opt-in) | 없음 — 기존은 그대로 쓸 수 있음 |
| **3. agent_manifest.yaml 신설** | 선택사항 · agent/*.md 는 유지 | (opt-in) | 없음 — backward compat |
| **4. run_dag 호출자 마이그레이션** | real_repair_chain, supervisor, auto_goal_from_prompt 를 sdk_wrappers 사용으로 | 단계별 | 중간: 테스트 추가 (contract test 먼저 실행) |
| **5. agent_registry 최적화** (optional) | 기존 select_agent/run_dag 는 sdk_wrappers 로 위임 · 간소화 | (기존) | 낮음 — 테스트 커버 |

---

## 5. 대상별 필요 테스트 (위임 전 작성)

### 5.1 Contract Tests (새로 작성)

```python
# .claude/scripts/tests/test_sdk_contracts_q04.py

def test_task_input_validation():
    """TaskInput validation — invalid cases reject."""
    # 케이스 1: id 없음
    t = TaskInput(id="", needs=["read"])
    assert len(t.validate()) > 0
    
    # 케이스 2: invalid needs
    t = TaskInput(id="t1", needs=["xyz"])
    assert "invalid needs" in t.validate()
    
    # 케이스 3: timeout out-of-range
    t = TaskInput(id="t1", needs=["read"], timeout_sec=0)
    assert "timeout_sec" in t.validate()
    
    # 케이스 4: valid
    t = TaskInput(id="t1", needs=["read", "edit"], timeout_sec=3600)
    assert len(t.validate()) == 0

def test_select_agent_v2_wraps_existing():
    """select_agent_v2 → agent_registry.select_agent 호출 검증."""
    task = TaskInput(id="audit", needs=["read"], skills=["감사"])
    agent, tools = select_agent_v2(task)
    assert agent is not None
    assert agent["name"] in ["code-auditor", "general-auditor", ...]  # 기존 agent
    assert "Read" in tools or "Grep" in tools

def test_run_dag_v2_backward_compatible():
    """run_dag_v2 → run_dag 호출 · 기존 호출자와 같은 결과."""
    # 기존 task dict
    old_task = {
        "id": "t1",
        "needs": ["read"],
        "skills": [],
        "prompt": "test",
        "depends_on": [],
        "allow_paths": [],
    }
    
    # SDK TaskInput
    sdk_task = TaskInput(
        id="t1",
        needs=["read"],
        prompt="test",
    )
    
    # 같은 cwd 에서 run_dag vs run_dag_v2
    result_old = agent_registry.run_dag([old_task], cwd=TMP)
    result_sdk = run_dag_v2([sdk_task], cwd=TMP)
    
    # 결과 비교
    assert result_old["results"]["t1"]["status"] == result_sdk["results"]["t1"].status.value

def test_task_output_enum_status():
    """TaskStatus enum — task result status 올바른 변환."""
    output = TaskOutput(
        task_id="t1",
        status=TaskStatus.OK,
    )
    assert output.status in [TaskStatus.OK, TaskStatus.FAILED, TaskStatus.SKIPPED, TaskStatus.DEFERRED]
    assert output.status.value == "ok"
```

### 5.2 Existing Consumer Tests (기존 테스트 통과 확인)

```bash
# 기존 19개 테스트 모두 통과 필수
pytest .claude/scripts/tests/test_phase12_self_heal_ops.py -v

# DAG 관련 3개 추가 확인
-  test_dag_conflicts_cap_spawn_and_isolation
-  test_dag_records_tasks_and_metrics
-  test_dag_duplicate_id_fails_without_stopping_independent_work
```

---

## 6. 중복 제거 계획

### 6.1 즉시 제거 (SDK 도입 전)

| 중복 | 조치 | 근거 |
|------|------|------|
| ROOT 초기화 (agent_registry vs repair_sandbox) | 공통 helper 작성: `get_project_root()` → 모든 모듈 사용 | 환경 미설정 시 diverge 위험 |
| Git 명령 실행 (_git vs _run_git_in) | `lib/git_helpers.py:run_git_command()` 통일 | 무조건적 중복 · 테스트 2배 가능 |

### 6.2 SDK 도입 후 (optional)

| 중복 | 조치 | 위험 |
|------|------|------|
| 상태 DB 초기화 (supervisor vs state_db) | `ensure_state_schema()` 중앙화 | 중간 — schema 버전 관리 필요 |
| Process 메모리 측정 (_TreeWatch vs ops_metrics) | Unified memory observer (R375 후 평가) | 낮음 — 기존은 그대로 |
| AI 모델 선택 (agent_registry vs router) | ai_agent_mapping.yaml 로 통일 (declarative) | 중간 — router.py 리팩터 필요 |

---

## 7. 기존 호출자 호환성 검증

### 7.1 호출자별 영향도

| 호출자 | 사용 함수 | 마이그레이션 | 위험 |
|--------|----------|-------------|------|
| `real_repair_chain.py` | — (agent_registry import X) | opt-in (TaskInput 직렬화) | 낮음 |
| `auto_goal_from_prompt.py` | `run_dag` (간접) | opt-in wrapper | 낮음 |
| `supervisor.py` | (DAG 호출 예정) | TaskInput 사용 | 중간 |
| `platform_api.py` | `load_agents()` | TaskInput 외 unaffected | 낮음 |
| Test suite (19 tests) | `load_agents`, `select_agent`, `run_dag` 직접 | Backward compat wrapper (기존 호출 그대로 작동) | 낮음 |

### 7.2 마이그레이션 위임 단계

```bash
Step 1: sdk_contracts.py + sdk_wrappers.py 추가 (신규 파일)
  - 기존 모듈 수정 X
  - 테스트만 먼저 (contract test 19개)

Step 2: auto_goal_from_prompt.py → run_dag_v2 opt-in
  - 기존 task dict 형식도 유지 (backward compat)
  - 신규 timeout_sec 등은 _timeout_sec 로 옮김

Step 3: supervisor.py → TaskInput 사용 (신규 feature)
  - 기존 goal state machine 그대로
  - task 생성 시만 TaskInput 사용

Step 4: (Optional) agent_registry.py 간소화
  - select_agent → sdk_wrappers.select_agent_v2 로 위임
  - run_dag → sdk_wrappers.run_dag_v2 로 위임
  - 오래된 _cli 는 유지 (사람 사용)
```

---

## 8. 증거·테스트 상태

| 항목 | 상태 | 근거 |
|------|------|------|
| **기존 19개 테스트 통과** | [확인] | pytest 실행 결과 100% (21.23s) |
| **중복 패턴 식별** | [확인] | ROOT 초기화·Git 명령·메모리 측정 · 파일:줄 명시 |
| **갭 맵** | [확인] | input schema·output schema·timeout·tool adapter·verification hook 미지원 |
| **SDK 설계 정합** | [추정] | TaskInput/TaskOutput dataclass · wrapper API · agent_manifest.yaml · backward compat |
| **호출자 호환성** | [추정] | 단계별 마이그레이션 · opt-in wrapper · 기존 함수 그대로 호출 가능 |
| **선택적 AI 선택** | [미확인] | ai_agent_mapping.yaml 구현 전 · router.py 연계 미검증 |
| **자동 Verification** | [미확인] | hook trigger 메커니즘 · independent_verifier 연계 미구성 |

---

## 9. 마이그레이션 로드맵 (Q05 예정)

| 주차 | 작업 | 소요 | 위험 |
|------|------|------|------|
| **Q05-W1** | sdk_contracts.py + sdk_wrappers.py 작성 · contract test 19개 | 2d | 낮음 |
| **Q05-W2** | agent_manifest.yaml 작성 · 기존 agents/*.md 와 호환 검증 | 3d | 중간 |
| **Q05-W3** | auto_goal_from_prompt.py → TaskInput 옮김 (opt-in) · 테스트 | 2d | 중간 |
| **Q05-W4** | supervisor.py 연계 · DAG spawn · verification hook | 3d | 상 |
| **Q05-W5** | ai_agent_mapping.yaml + router.py 연계 (optional) | 2d | 중간 |

---

## 참고

- **기존 테스트**: `.claude/scripts/tests/test_phase12_self_heal_ops.py` (19 tests, 100% pass)
- **관련 파일**: agent_registry.py:1-427 · router.py:1-240+ · repair_sandbox.py:1-100 · independent_verifier.py:1-80
- **중복 검출**: grep agent_registry vs repair_sandbox (ROOT 초기화), _git vs _run_git_in (Git command)
- **갭 증명**: SDK 목표 (common contract·YAML·adapters) vs 기존 구현 (느슨한 dict·semi-structured)
