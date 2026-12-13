"""
Q04 Agent Common SDK — Minimal Wrapper for agent_registry.

Provides structured TaskInput/TaskOutput contracts over existing agent_registry.
"""

from __future__ import annotations
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple
import sys
from pathlib import Path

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
    
    # SDK new
    timeout_sec: int = 3600                     # task timeout (default 1h)
    estimated_tokens: int = 0                   # predicted token usage
    estimated_memory_gb: Optional[float] = None  # predicted memory (for admission)
    retry_policy: Dict[str, Any] = field(default_factory=lambda: {"max_retries": 3, "backoff_base": 2})
    verification_hook: Optional[str] = None     # e.g., "pytest_check", "diff_scope_lock"
    
    # DAG spawn
    may_spawn: bool = False
    spawn_allow_paths: List[str] = field(default_factory=list)
    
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
            "may_spawn": self.may_spawn,
            "spawn_allow_paths": self.spawn_allow_paths,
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


if __name__ == "__main__":
    # Quick test
    task = TaskInput(id="t1", needs=["read"], prompt="test")
    print(f"Valid: {task.validate()}")
    agent, errors = select_agent_v2(task)
    print(f"Agent: {agent['name'] if agent else 'None'}, Errors: {errors}")
