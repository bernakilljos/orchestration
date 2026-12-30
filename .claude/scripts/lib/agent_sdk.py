"""
Q04 Agent Common SDK — Minimal Wrapper for agent_registry.

Provides structured TaskInput/TaskOutput contracts over existing agent_registry.
"""

from __future__ import annotations
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
import sys
import json
from pathlib import Path

try:
    import yaml
    YAML_AVAILABLE = True
except ImportError:
    YAML_AVAILABLE = False

# Import existing agent_registry
try:
    import agent_registry
except ImportError:
    # Fallback: add lib to path
    LIB = Path(__file__).resolve().parent
    if str(LIB) not in sys.path:
        sys.path.insert(0, str(LIB))
    import agent_registry

try:
    import role_contract                      # Q03 W1: 역할 선언·출력 계약 (표준 라이브러리만 · 순환 없음)
except ImportError:
    _LIB = Path(__file__).resolve().parent
    if str(_LIB) not in sys.path:
        sys.path.insert(0, str(_LIB))
    import role_contract


class TaskStatus(str, Enum):
    """Task execution status enum."""
    OK = "ok"
    PARTIAL = "partial"
    BLOCKED = "blocked"
    FAILED = "failed"


@dataclass
class TaskInput:
    """Agent task input contract.
    
    Wraps agent_registry task dict with structured fields and validation.
    """
    id: str                                     # unique task ID
    needs: List[str]                            # ["read", "edit", "execute", "web"]
    skills: List[str] = field(default_factory=list)  # task classification
    prompt: str = ""                            # task instruction
    depends_on: List[str] = field(default_factory=list)  # task dependencies
    allow_paths: List[str] = field(default_factory=list)  # writable paths
    read_paths: List[str] = field(default_factory=list)   # R375 873b4541: read resources (write-read conflict = next wave)
    resources: Dict[str, str] = field(default_factory=dict)  # R375 a4ca50f0: non-file resources {"port:8080": "w", "db:orca": "r"}
    
    # SDK new
    timeout_sec: int = 3600                     # task timeout (default 1h)
    estimated_tokens: int = 0                   # predicted token usage
    estimated_memory_gb: Optional[float] = None  # predicted memory (for admission)
    retry_policy: Dict[str, Any] = field(default_factory=lambda: {"max_retries": 3, "backoff_base": 2})
    verification_hook: Optional[str] = None     # e.g., "pytest_check", "diff_scope_lock"
    
    # DAG spawn
    may_spawn: bool = False
    spawn_allow_paths: List[str] = field(default_factory=list)
    spawn_needs: List[str] = field(default_factory=list)  # R795: followups 에 미리 허락한 능력 (부모 needs 초과분)

    # Q03 W2: 역할·전문 capability 지정 (둘 다 없으면 종전 선택 · § 3.3)
    role: Optional[str] = None
    specialties: List[str] = field(default_factory=list)
    
    def validate(self) -> List[str]:
        """Return list of validation errors (empty if valid)."""
        errors = []
        
        # Required: id
        if not self.id or not isinstance(self.id, str):
            errors.append("id required (string)")
        
        # Required: needs with valid values
        if not self.needs:
            errors.append("needs required (non-empty list)")
        else:
            valid_needs = {"read", "edit", "execute", "web"}
            invalid = [n for n in self.needs if n not in valid_needs]
            if invalid:
                errors.append(f"invalid needs: {invalid} (must be in {valid_needs})")
        bad_spawn = [n for n in self.spawn_needs if n not in {"read", "edit", "execute", "web"}]
        if bad_spawn:
            errors.append(f"invalid spawn_needs: {bad_spawn}")
        if self.role is not None and (not isinstance(self.role, str) or not self.role.strip()):
            errors.append("role must be non-empty string or None")
        if not isinstance(self.specialties, list) or any(not isinstance(s, str) or not s.strip() for s in self.specialties):
            errors.append("specialties must be list of non-empty strings")
        
        # Validate timeout_sec range (1 ~ 86400 = 24h)
        if not isinstance(self.timeout_sec, int) or self.timeout_sec < 1 or self.timeout_sec > 86400:
            errors.append(f"timeout_sec must be 1~86400 (got {self.timeout_sec})")
        
        return errors
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dict for use with legacy agent_registry."""
        return {
            "id": self.id,
            "needs": self.needs,
            "skills": self.skills,
            "prompt": self.prompt,
            "depends_on": self.depends_on,
            "allow_paths": self.allow_paths,
            "read_paths": self.read_paths,
            "resources": self.resources,
            "may_spawn": self.may_spawn,
            "spawn_allow_paths": self.spawn_allow_paths,
            "spawn_needs": self.spawn_needs,
            "role": self.role,
            "specialties": self.specialties,
            # Store SDK fields as underscore-prefixed for backward compat
            "_timeout_sec": self.timeout_sec,
            "_estimated_tokens": self.estimated_tokens,
            "_estimated_memory_gb": self.estimated_memory_gb,
            "_verification_hook": self.verification_hook,
            "_retry_policy": self.retry_policy,
        }


@dataclass
class TaskOutput:
    """Agent task output contract.
    
    Wraps agent_registry result dict with structured fields.
    """
    task_id: str
    status: TaskStatus
    reason: Optional[str] = None                # skip/fail reason
    agent_name: str = ""                        # selected agent name
    agent_model: str = ""                       # AI model used
    tools: List[str] = field(default_factory=list)  # granted tools
    
    # SDK new
    selection_rationale: Dict[str, Any] = field(default_factory=dict)  # {extra_caps, skill_overlap, candidates}
    cost_usd: float = 0.0
    cost_unknown: bool = False                  # cost not measured
    
    # Verification
    verification_status: Optional[str] = None   # "VERIFIED"|"UNVERIFIED"|"REPAIRING"|"OUT_OF_SCOPE"
    verification_errors: List[str] = field(default_factory=list)
    
    # Result
    result_text: str = ""                       # result (max 1500 chars)
    agent_session_id: Optional[str] = None
    files_changed: List[str] = field(default_factory=list)
    spawned_tasks: List[str] = field(default_factory=list)
    
    # Memory
    memory_peak_gb: Optional[float] = None
    memory_observed: bool = False
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dict (with status as enum value)."""
        d = asdict(self)
        d["status"] = self.status.value  # Enum → string for JSON
        return d


def select_agent_v2(task: TaskInput) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """Select agent for task.

    Args:
        task: TaskInput with structured requirements

    Returns:
        (agent_dict, errors) where agent_dict is from agent_registry or None if error/no match
    """
    # Validate input
    errors = task.validate()
    if errors:
        return None, errors

    # Load agents
    try:
        agents = agent_registry.load_agents()
    except Exception as e:
        return None, [f"failed to load agents: {e}"]

    if not agents:
        return None, ["no agents loaded (no .claude/agents/*.md files?)"]

    # Use existing select_agent (Q03 W2: 역할·전문 capability 를 줄 때만 새 인자 전달 — 없으면 종전 호출 그대로)
    if task.role or task.specialties:
        agent = agent_registry.select_agent(task.needs, task.skills, agents, role=task.role,
                                            specialties=list(task.specialties))
    else:
        agent = agent_registry.select_agent(task.needs, task.skills, agents)
    if not agent:
        why = getattr(agent_registry, "LAST_SELECT_REASON", "") if (task.role or task.specialties or task.skills) else ""
        return None, [why or f"no agent with capabilities {task.needs}"]

    # Return agent + empty error list (no errors = success)
    return agent, []


def _read_doc(path: Path) -> Tuple[Any, Optional[str]]:
    """YAML/JSON 선언 문서 읽기 → (data, 오류 문자열|None)."""
    try:
        content = path.read_text(encoding="utf-8")
        if path.suffix in [".yaml", ".yml"]:
            if not YAML_AVAILABLE:
                return None, "yaml not available; install PyYAML or use .json"
            return yaml.safe_load(content), None
        if path.suffix in [".json"]:
            return json.loads(content), None
        return None, f"unsupported file type: {path.suffix} (use .yaml or .json)"
    except Exception as e:
        return None, f"failed to parse {path}: {e}"


def _validate_capability_fields(name: str, d: Dict[str, Any], top: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """Q04(R794 잔여 ②) platform/toolchain 능력 필드 — 단계별 지원·권한·환경 증거를 분리해 선언.
    platform: {<플랫폼>: {version?: str, stages: {<단계>: {support, permission, evidence?, env?}}}}
    toolchain: [{name, detect: dynamic|declared, version?(declared 면 필수), evidence?}]
    단계·지원 수준·권한 이름은 선언 파일 최상위 platform_stages · support_levels({수준: {evidence: bool}}) · stage_permissions 가 정본
    (코드에 목록을 두지 않음). 필드 없음 = ({}, []) — 종전 레코드에 키를 더하지 않는다."""
    out: Dict[str, Any] = {}
    errs: List[str] = []
    p = f"agent '{name}'"
    if "platform" in d:
        stages, levels, perms = top.get("platform_stages"), top.get("support_levels"), top.get("stage_permissions")
        if not (isinstance(stages, list) and stages and isinstance(levels, dict) and levels
                and isinstance(perms, list) and perms):
            errs.append(f"{p}: platform 선언에는 최상위 platform_stages(목록)·support_levels(사전)·stage_permissions(목록) 필요")
        elif not isinstance(d["platform"], dict) or not d["platform"]:
            errs.append(f"{p}: platform 은 {{플랫폼: {{stages: ...}}}} 사전")
        else:
            for plat, pd in d["platform"].items():
                if not isinstance(pd, dict) or not isinstance(pd.get("stages"), dict) or not pd["stages"]:
                    errs.append(f"{p}: platform '{plat}' 에 stages 사전 필요")
                    continue
                if "version" in pd and (not isinstance(pd["version"], str) or not pd["version"].strip()):
                    errs.append(f"{p}: platform '{plat}' version 은 비어 있지 않은 문자열")
                for st, sd in pd["stages"].items():
                    q = f"{p}: platform '{plat}' 단계 '{st}'"
                    if st not in stages:
                        errs.append(f"{q}: 알 수 없는 단계 (허용 {stages})")
                        continue
                    if not isinstance(sd, dict):
                        errs.append(f"{q}: {{support, permission, evidence}} 사전 필요")
                        continue
                    if sd.get("support") not in levels:
                        errs.append(f"{q}: 알 수 없는 support {sd.get('support')!r} (허용 {list(levels)})")
                        continue
                    if sd.get("permission") not in perms:
                        errs.append(f"{q}: 알 수 없는 permission {sd.get('permission')!r} (허용 {perms})")
                        continue
                    need_ev = bool((levels.get(sd["support"]) or {}).get("evidence"))
                    if need_ev and not str(sd.get("evidence") or "").strip():
                        errs.append(f"{q}: support={sd['support']} 는 evidence(근거) 필요 — 증거 없는 지원 주장 거부")
            if not errs:
                out["platform"] = d["platform"]
    if "toolchain" in d:
        tc = d["toolchain"]
        if not isinstance(tc, list):
            errs.append(f"{p}: toolchain 은 목록")
        else:
            for i, t in enumerate(tc):
                if not isinstance(t, dict) or not isinstance(t.get("name"), str) or not t["name"].strip():
                    errs.append(f"{p}: toolchain[{i}] 에 name 필요")
                elif t.get("detect", "dynamic") not in ("dynamic", "declared"):
                    errs.append(f"{p}: toolchain[{i}] detect 는 dynamic|declared")
                elif t.get("detect") == "declared" and not str(t.get("version") or "").strip():
                    errs.append(f"{p}: toolchain[{i}] detect=declared 는 version 필요 (모르면 dynamic)")
            if not errs:
                out["toolchain"] = tc
    return (out if not errs else {}), errs


def detect_toolchain(record: Dict[str, Any], which: Any = None) -> List[Dict[str, Any]]:
    """Q04 A3 배선: 선언 toolchain 의 detect=dynamic 을 실제로 탐지 (종전엔 모양 검사만 · 탐지 코드 0건).
    dynamic(생략 포함) = which(name) → state found|missing + path · declared = 탐지하지 않고 선언값 그대로 (사실로 승격 X)
    which 예외 = state unknown + reason (조용히 found 로 두지 않음). 레코드는 바꾸지 않는다. which 기본 = shutil.which.
    미배선 (헌장 A3 명시 · 12-24): 소비 경로 0곳 — 선택기 연결(agent_registry.select_agent)은 제안만 · Q04_lifecycle_20261224.md."""
    if which is None:
        import shutil
        which = shutil.which
    out: List[Dict[str, Any]] = []
    for t in (record or {}).get("toolchain") or []:
        name = t.get("name")
        if t.get("detect", "dynamic") == "declared":
            out.append({"name": name, "detect": "declared", "state": "declared", "version": t.get("version")})
            continue
        try:
            path = which(name)
        except Exception as e:
            out.append({"name": name, "detect": "dynamic", "state": "unknown", "path": None,
                        "reason": f"{type(e).__name__}: {e}"})
            continue
        out.append({"name": name, "detect": "dynamic", "state": "found" if path else "missing",
                    "path": path or None})
    return out


def load_agent_manifest(manifest_path: str, local_path: Optional[str] = None) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Load agent manifest from YAML or JSON.

    Args:
        manifest_path: Path to agent_manifest.yaml or .json

    Returns:
        (agents_list, errors) where agents_list is List[Dict] with agent definitions,
        or empty list if errors occur.

    Error handling: returns error list instead of raising exception.
    Validates required keys and types using existing TaskInput.validate() pattern.
    """
    errors = []
    agents = []

    path = Path(manifest_path)
    if not path.exists():
        return [], [f"manifest file not found: {manifest_path}"]

    # Load YAML or JSON
    data, perr = _read_doc(path)
    if perr:
        return [], [perr.replace(str(path), manifest_path)]

    if not isinstance(data, dict) or "agents" not in data:
        return [], ["manifest must have top-level 'agents' key (dict)"]

    # Validate each agent
    agents_dict = data["agents"]
    if not isinstance(agents_dict, dict):
        return [], ["'agents' key must be a dict"]

    # Q03 W3: 프로젝트 로컬 선언(agent-manifest.local.*) 병합 — activation·binding·write_scope 좁히기·새 역할만 (넓히기 거부)
    if local_path and Path(local_path).exists():
        ldata, lerr = _read_doc(Path(local_path))
        if lerr:
            errors.append(f"local: {lerr}")
        elif not isinstance(ldata, dict) or not isinstance(ldata.get("agents"), dict):
            errors.append("local: top-level 'agents' key (dict) 필요")
        else:
            agents_dict, merrs = role_contract.merge_local(agents_dict, ldata["agents"])
            errors.extend(merrs)

    # Q03 W2: 역할 선언 검사 입력 (근거 종류·비교 정책은 선언 파일이 정본)
    eval_types = data.get("eval_types") or []
    perf_compare = data.get("perf_compare")
    known_names = {(v.get("name") or k) if isinstance(v, dict) else k for k, v in agents_dict.items()}

    enabled_ids: Dict[str, List[str]] = {}                   # Q04 ③: name → 통과한 agent_id 목록
    for agent_id, agent_def in agents_dict.items():
        if not isinstance(agent_def, dict):
            errors.append(f"agent '{agent_id}': definition must be dict")
            continue

        # Required: name (use agent_id as fallback or default)
        name = agent_def.get("name", agent_id)
        if not name:
            errors.append(f"agent '{agent_id}': missing 'name'")
            continue

        # Q04 ③: enabled 는 bool 만 · false = 목록에서 빠짐 (오류 아님 · 선언 안 하면 종전 그대로)
        if "enabled" in agent_def:
            if not isinstance(agent_def["enabled"], bool):
                errors.append(f"agent '{name}': 'enabled' must be bool")
                continue
            if not agent_def["enabled"]:
                continue

        # Required: capabilities
        caps = agent_def.get("capabilities", [])
        if not caps:
            errors.append(f"agent '{name}': missing or empty 'capabilities'")
            continue

        if not isinstance(caps, list):
            errors.append(f"agent '{name}': 'capabilities' must be list")
            continue

        valid_caps = set(agent_registry.TOOL_CAPS)          # 정본 1곳 (메인 보정 · 서브에이전트 하드코딩 제거)
        invalid_caps = [c for c in caps if c not in valid_caps]
        if invalid_caps:
            errors.append(f"agent '{name}': invalid capabilities {invalid_caps} (must be in {valid_caps})")
            continue

        # Optional: description, model, tools, timeout_sec, estimated_memory_gb
        description = agent_def.get("description", "")
        model = agent_def.get("model")                       # 없으면 None — 모델명 기본값 하드코딩 X (선택은 소비자 라우터)
        if model is not None and (not isinstance(model, str) or not model.strip()):
            errors.append(f"agent '{name}': 'model' must be non-empty string")
            continue
        tools = agent_def.get("tools", [])

        if not isinstance(tools, list):
            errors.append(f"agent '{name}': 'tools' must be list")
            continue

        timeout_sec = agent_def.get("timeout_sec", 3600)
        if isinstance(timeout_sec, bool) or not isinstance(timeout_sec, int) or timeout_sec < 1 or timeout_sec > 86400:
            errors.append(f"agent '{name}': timeout_sec must be 1~86400 (got {timeout_sec})")
            continue

        estimated_memory_gb = agent_def.get("estimated_memory_gb", None)
        if estimated_memory_gb is not None:
            if isinstance(estimated_memory_gb, bool) or not isinstance(estimated_memory_gb, (int, float)) \
                    or estimated_memory_gb != estimated_memory_gb or estimated_memory_gb <= 0 or estimated_memory_gb == float("inf"):
                errors.append(f"agent '{name}': estimated_memory_gb must be positive number")
                continue

        # Q03 W2: 역할 선언(kind 있음)만 계약 검사 — kind 없는 항목은 종전 레코드 그대로 (키 추가 없음)
        contract, cerrs = role_contract.validate_role(name, agent_def, agent_registry.TOOL_CAPS,
                                                      agent_registry.ALL_TOOLS, eval_types, known_names)
        if cerrs:
            errors.extend(cerrs)
            continue
        # Q04: platform/toolchain 능력 필드 (선언했을 때만 검사·기록)
        capf, ferrs = _validate_capability_fields(name, agent_def, data)
        if ferrs:
            errors.extend(ferrs)
            continue
        # Q04 ③: version 은 비어 있지 않은 문자열 (선언했을 때만 검사·기록)
        if "version" in agent_def and (not isinstance(agent_def["version"], str) or not agent_def["version"].strip()):
            errors.append(f"agent '{name}': 'version' must be non-empty string")
            continue

        # Build agent dict (compatible with agent_registry format)
        agent_record = {
            "name": name,
            "file": f"{agent_id}.yaml",
            "description": description,
            "model": model,
            "tools": sorted(tools),
            "capabilities": sorted(caps),
            "_timeout_sec": timeout_sec,
            "_estimated_memory_gb": estimated_memory_gb,
            "source": "yaml_manifest",
        }

        if contract:
            contract["perf_compare"] = perf_compare
            contract["eval_types"] = list(eval_types)
            agent_record["contract"] = contract
        agent_record.update(capf)
        if "version" in agent_def:
            agent_record["version"] = agent_def["version"]

        agents.append(agent_record)
        enabled_ids.setdefault(name, []).append(agent_id)

    # Q04 ③: 버전 전환 — 같은 name 이 둘 이상 켜져 있으면 그 이름 전부 제외 + 오류 1개 (조용히 하나 고르지 않음)
    for dup, ids in enabled_ids.items():
        if len(ids) > 1:
            errors.append(f"agent '{dup}': enabled 항목이 둘 이상 {ids} (하나만 enabled)")
    agents = [a for a in agents if len(enabled_ids[a["name"]]) < 2]

    return agents, errors


CHAIN_ROLES = {"impl": "implementer", "test": "qa", "judge": "reviewer"}   # 원문 «규칙=도메인 · 구현=개발 · 시험=QA · 판정=Reviewer»


def build_role_chain(task_prefix: str, prompt: str, domain_role: Optional[str] = None,
                     write_paths=(), simple: bool = False) -> Tuple[List[TaskInput], List[str]]:
    """Q03 § 3.6 역할 사슬: rules(domain_role · 읽기 전용) → impl(implementer · allow_paths=write_paths · Writer=1)
    → test(qa) → judge(reviewer) · 각 depends_on 은 앞 단계 · domain_role 없으면 rules 생략.
    simple=True = 역할 1개 작업만 («단순 작업은 단일 역할 우선»). domain_role 이 비활성·없음 = ([], [사유]) — 조용히 대체하지 않음."""
    try:
        catalog = {r["name"]: r for r in agent_registry.load_role_catalog()}
    except Exception as e:  # noqa: BLE001 — 카탈로그를 못 읽으면 사슬을 만들지 않음 (사유 반환)
        return [], [f"역할 카탈로그 읽기 실패: {type(e).__name__}: {e}"]
    errs: List[str] = []
    need = ([domain_role] if domain_role else []) + ([] if simple else list(CHAIN_ROLES.values()))
    if simple and not domain_role:
        need = [CHAIN_ROLES["impl"]]
    for r in need:
        c = catalog.get(r)
        if c is None:
            errs.append(f"역할 없음: {r}")
        elif not c.get("selectable"):
            errs.append(f"{r}: {c.get('reason') or '비활성: 연결 필요 (activation=' + str(c.get('activation')) + ')'}")
    if errs:
        return [], errs
    wp = list(write_paths or [])
    impl_needs = ["read", "edit", "execute"] if wp else ["read", "execute"]
    if simple:
        r = domain_role or CHAIN_ROLES["impl"]
        needs = ["read"] if domain_role else impl_needs
        return [TaskInput(id=f"{task_prefix}.{'rules' if domain_role else 'impl'}", needs=needs, prompt=prompt, role=r,
                          allow_paths=wp if not domain_role else [])], []
    out: List[TaskInput] = []
    if domain_role:
        out.append(TaskInput(id=f"{task_prefix}.rules", needs=["read"], role=domain_role,
                             prompt=f"[업무 규칙 정리 · 수정 금지]\n{prompt}"))
    out.append(TaskInput(id=f"{task_prefix}.impl", needs=impl_needs, role=CHAIN_ROLES["impl"], allow_paths=wp,
                         prompt=f"[구현]\n{prompt}", depends_on=[out[-1].id] if out else []))
    out.append(TaskInput(id=f"{task_prefix}.test", needs=["read", "execute"], role=CHAIN_ROLES["test"],
                         prompt=f"[시험 · 기대값을 통과용으로 바꾸지 않음]\n{prompt}", depends_on=[out[-1].id]))
    out.append(TaskInput(id=f"{task_prefix}.judge", needs=["read", "execute"], role=CHAIN_ROLES["judge"],
                         prompt=f"[독립 판정 · 구현 옹호 금지]\n{prompt}", depends_on=[out[-1].id]))
    return out, []


if __name__ == "__main__":
    # Quick test
    task = TaskInput(id="t1", needs=["read"], prompt="test")
    print(f"Valid: {task.validate()}")
    agent, errors = select_agent_v2(task)
    print(f"Agent: {agent['name'] if agent else 'None'}, Errors: {errors}")
