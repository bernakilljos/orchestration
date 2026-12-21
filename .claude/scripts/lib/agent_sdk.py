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

    # Use existing select_agent
    agent = agent_registry.select_agent(task.needs, task.skills, agents)
    if not agent:
        return None, [f"no agent with capabilities {task.needs}"]

    # Return agent + empty error list (no errors = success)
    return agent, []


def load_agent_manifest(manifest_path: str) -> Tuple[List[Dict[str, Any]], List[str]]:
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
    try:
        content = path.read_text(encoding="utf-8")

        if path.suffix in [".yaml", ".yml"]:
            if not YAML_AVAILABLE:
                return [], ["yaml not available; install PyYAML or use .json"]
            data = yaml.safe_load(content)
        elif path.suffix in [".json"]:
            data = json.loads(content)
        else:
            return [], [f"unsupported file type: {path.suffix} (use .yaml or .json)"]

    except Exception as e:
        return [], [f"failed to parse {manifest_path}: {e}"]

    if not isinstance(data, dict) or "agents" not in data:
        return [], ["manifest must have top-level 'agents' key (dict)"]

    # Validate each agent
    agents_dict = data["agents"]
    if not isinstance(agents_dict, dict):
        return [], ["'agents' key must be a dict"]

    for agent_id, agent_def in agents_dict.items():
        if not isinstance(agent_def, dict):
            errors.append(f"agent '{agent_id}': definition must be dict")
            continue

        # Required: name (use agent_id as fallback or default)
        name = agent_def.get("name", agent_id)
        if not name:
            errors.append(f"agent '{agent_id}': missing 'name'")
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

        agents.append(agent_record)

    return agents, errors


if __name__ == "__main__":
    # Quick test
    task = TaskInput(id="t1", needs=["read"], prompt="test")
    print(f"Valid: {task.validate()}")
    agent, errors = select_agent_v2(task)
    print(f"Agent: {agent['name'] if agent else 'None'}, Errors: {errors}")
