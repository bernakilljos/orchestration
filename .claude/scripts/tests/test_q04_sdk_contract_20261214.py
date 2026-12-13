"""
Contract tests for Q04 Agent Common SDK.

Tests TaskInput/TaskOutput dataclasses and select_agent_v2 wrapper.
Based on design doc: .ai-collab/evidence/post-R375/Q04_sdk_baseline_design_20261214.md

Test categories:
  - TaskInput validation (required fields, ranges, enums)
  - TaskOutput enum status and structure
  - select_agent_v2 wrapping agent_registry
  - JSON round-trip serialization
  - Failure cases (negative budget, unknown capability, no agent)
"""

import json
import sys
from pathlib import Path
from dataclasses import asdict

# Add lib to path before any imports (correct path: tests/../lib = scripts/lib)
_LIB = Path(__file__).resolve().parents[1] / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))

import pytest

try:
    from agent_sdk import TaskInput, TaskOutput, TaskStatus, select_agent_v2
except ImportError as e:
    raise ImportError(f"Cannot import agent_sdk from {_LIB}: {e}")


class TestTaskInputValidation:
    """TaskInput validation — invalid cases reject."""

    def test_valid_task_input(self):
        """Valid TaskInput with minimal fields."""
        task = TaskInput(id="t1", needs=["read"])
        errors = task.validate()
        assert len(errors) == 0, f"Valid input should have no errors: {errors}"

    def test_valid_task_input_all_fields(self):
        """Valid TaskInput with all fields."""
        task = TaskInput(
            id="audit-001",
            needs=["read", "edit"],
            skills=["audit", "review"],
            prompt="find bugs and report",
            depends_on=["t0"],
            allow_paths=["src/", "tests/"],
            timeout_sec=7200,
            estimated_tokens=50000,
            estimated_memory_gb=1.5,
            retry_policy={"max_retries": 2, "backoff_base": 1.5},
            verification_hook="pytest_check",
            may_spawn=True,
            spawn_allow_paths=["src/subdir/"],
        )
        errors = task.validate()
        assert len(errors) == 0, f"Valid input with all fields should pass: {errors}"

    def test_invalid_empty_id(self):
        """TaskInput with empty id should fail."""
        task = TaskInput(id="", needs=["read"])
        errors = task.validate()
        assert any("id" in e.lower() for e in errors), f"Should reject empty id: {errors}"

    def test_invalid_missing_needs(self):
        """TaskInput with missing needs should fail."""
        task = TaskInput(id="t1", needs=[])
        errors = task.validate()
        assert any("needs" in e.lower() for e in errors), f"Should reject empty needs: {errors}"

    def test_invalid_unknown_need(self):
        """TaskInput with unknown capability should fail."""
        task = TaskInput(id="t1", needs=["xyz", "unknown"])
        errors = task.validate()
        assert any("needs" in e.lower() for e in errors), f"Should reject unknown needs: {errors}"

    def test_invalid_timeout_zero(self):
        """TaskInput with timeout_sec=0 should fail."""
        task = TaskInput(id="t1", needs=["read"], timeout_sec=0)
        errors = task.validate()
        assert any("timeout_sec" in e.lower() for e in errors), f"Should reject timeout=0: {errors}"

    def test_invalid_timeout_negative(self):
        """TaskInput with negative timeout_sec should fail."""
        task = TaskInput(id="t1", needs=["read"], timeout_sec=-100)
        errors = task.validate()
        assert any("timeout_sec" in e.lower() for e in errors), f"Should reject negative timeout: {errors}"

    def test_invalid_timeout_exceeds_max(self):
        """TaskInput with timeout_sec > 86400 should fail."""
        task = TaskInput(id="t1", needs=["read"], timeout_sec=86401)
        errors = task.validate()
        assert any("timeout_sec" in e.lower() for e in errors), f"Should reject timeout > 24h: {errors}"

    def test_valid_timeout_boundaries(self):
        """TaskInput with valid timeout boundaries (1 ~ 86400)."""
        for timeout in [1, 3600, 86400]:
            task = TaskInput(id="t1", needs=["read"], timeout_sec=timeout)
            errors = task.validate()
            assert len(errors) == 0, f"timeout={timeout} should be valid: {errors}"


class TestTaskOutputStatus:
    """TaskStatus enum — task result status conversion."""

    def test_task_output_enum_status(self):
        """TaskOutput.status should be TaskStatus enum."""
        output = TaskOutput(task_id="t1", status=TaskStatus.OK)
        assert isinstance(output.status, TaskStatus)
        assert output.status == TaskStatus.OK
        assert output.status.value == "ok"

    def test_all_status_values(self):
        """All TaskStatus enum values."""
        expected = {"ok", "partial", "blocked", "failed"}
        actual = {s.value for s in TaskStatus}
        assert actual == expected, f"Expected {expected}, got {actual}"

    def test_task_output_creation(self):
        """TaskOutput creation with all fields."""
        output = TaskOutput(
            task_id="t1",
            status=TaskStatus.OK,
            reason="completed successfully",
            agent_name="code-auditor",
            agent_model="claude-opus-5-5",
            tools=["Read", "Grep"],
            selection_rationale={"extra_caps": 0, "skill_overlap": 2, "candidates": 1},
            cost_usd=0.123,
            verification_status="VERIFIED",
            verification_errors=[],
            result_text="Audit passed",
            agent_session_id="sess-001",
            files_changed=["src/main.py"],
            spawned_tasks=[],
            memory_peak_gb=0.5,
            memory_observed=True,
        )
        assert output.task_id == "t1"
        assert output.status == TaskStatus.OK
        assert output.agent_name == "code-auditor"
        assert output.cost_usd == 0.123
        assert output.verification_status == "VERIFIED"


class TestTaskInputJSONRoundTrip:
    """TaskInput JSON serialization and deserialization."""

    def test_json_round_trip_minimal(self):
        """TaskInput → JSON → dict → TaskInput (minimal)."""
        original = TaskInput(id="t1", needs=["read"])
        
        # Serialize
        data = asdict(original)
        json_str = json.dumps(data)
        loaded_data = json.loads(json_str)
        
        # Deserialize
        restored = TaskInput(**loaded_data)
        
        assert restored.id == original.id
        assert restored.needs == original.needs
        assert restored.timeout_sec == original.timeout_sec

    def test_json_round_trip_full(self):
        """TaskInput → JSON → TaskInput (all fields)."""
        original = TaskInput(
            id="complex-001",
            needs=["read", "edit", "execute"],
            skills=["repair", "refactor"],
            prompt="complex task",
            depends_on=["dep1", "dep2"],
            allow_paths=["src/", "tests/"],
            timeout_sec=5000,
            estimated_tokens=100000,
            estimated_memory_gb=2.0,
            retry_policy={"max_retries": 3, "backoff_base": 2.0},
            verification_hook="pytest",
            may_spawn=True,
            spawn_allow_paths=["src/new/"],
        )
        
        data = asdict(original)
        json_str = json.dumps(data)
        loaded_data = json.loads(json_str)
        restored = TaskInput(**loaded_data)
        
        assert restored.id == original.id
        assert restored.needs == original.needs
        assert restored.skills == original.skills
        assert restored.timeout_sec == original.timeout_sec
        assert restored.estimated_tokens == original.estimated_tokens
        assert restored.retry_policy == original.retry_policy


class TestTaskOutputJSONRoundTrip:
    """TaskOutput JSON serialization."""

    def test_json_serializable_status_enum(self):
        """TaskStatus enum should be JSON-serializable via .value."""
        output = TaskOutput(task_id="t1", status=TaskStatus.PARTIAL)
        
        # Dataclass doesn't directly serialize enums; must use custom encoder
        # For now, test that we can serialize the .value
        data = {
            "task_id": output.task_id,
            "status": output.status.value,  # Use enum.value for JSON
            "reason": output.reason,
        }
        json_str = json.dumps(data)
        loaded = json.loads(json_str)
        
        assert loaded["status"] == "partial"
        # Can restore via TaskStatus(loaded["status"])
        restored_status = TaskStatus(loaded["status"])
        assert restored_status == TaskStatus.PARTIAL


class TestSelectAgentV2Wrapping:
    """select_agent_v2 wraps agent_registry.select_agent."""

    def test_select_agent_v2_valid_input(self):
        """select_agent_v2 with valid TaskInput returns agent + tools."""
        task = TaskInput(id="audit", needs=["read"], skills=["audit"])
        agent, errors = select_agent_v2(task)
        
        # Either agent is not None, or we get validation errors
        if agent is None:
            # Should have errors explaining why
            assert len(errors) > 0, "If agent is None, should have errors"
            assert any("agent" in e.lower() or "capability" in e.lower() for e in errors)
        else:
            assert isinstance(agent, dict)
            assert "name" in agent
            assert "tools" in agent

    def test_select_agent_v2_invalid_needs(self):
        """select_agent_v2 with invalid needs should return errors."""
        task = TaskInput(id="bad", needs=["unknown_need"])
        agent, errors = select_agent_v2(task)
        
        assert agent is None, "Should not return agent for invalid needs"
        assert len(errors) > 0, "Should have validation errors"

    def test_select_agent_v2_valid_all_needs(self):
        """select_agent_v2 with all valid needs."""
        for need in ["read", "edit", "execute", "web"]:
            task = TaskInput(id="t1", needs=[need])
            agent, errors = select_agent_v2(task)
            # May or may not have agent (depends on .claude/agents/*.md)
            # But should not have validation errors
            if agent is None:
                assert any("no agent" in e.lower() for e in errors)
            else:
                assert len(errors) == 0


class TestSelectAgentV2Failure:
    """select_agent_v2 failure cases."""

    def test_select_agent_v2_handles_error(self):
        """select_agent_v2 gracefully handles errors."""
        task = TaskInput(id="t1", needs=["read"])
        agent, errors = select_agent_v2(task)
        
        # Should not crash; either return agent or error list
        assert isinstance(errors, list)


class TestTaskInputToDict:
    """TaskInput.to_dict() for legacy agent_registry compatibility."""

    def test_to_dict_minimal(self):
        """TaskInput.to_dict() minimal conversion."""
        task = TaskInput(id="t1", needs=["read"])
        d = task.to_dict()
        
        assert d["id"] == "t1"
        assert d["needs"] == ["read"]
        assert d["_timeout_sec"] == 3600
        assert d["_estimated_tokens"] == 0

    def test_to_dict_full(self):
        """TaskInput.to_dict() full conversion."""
        task = TaskInput(
            id="complex",
            needs=["read", "edit"],
            skills=["audit"],
            prompt="test",
            depends_on=["dep1"],
            allow_paths=["src/"],
            timeout_sec=5000,
            estimated_tokens=10000,
            estimated_memory_gb=1.0,
            verification_hook="pytest",
            may_spawn=True,
            spawn_allow_paths=["src/new/"],
        )
        d = task.to_dict()
        
        assert d["id"] == "complex"
        assert d["skills"] == ["audit"]
        assert d["_timeout_sec"] == 5000
        assert d["_estimated_memory_gb"] == 1.0
        assert d["_verification_hook"] == "pytest"


class TestTaskOutputToDict:
    """TaskOutput.to_dict() JSON serialization."""

    def test_to_dict_enum_conversion(self):
        """TaskOutput.to_dict() converts enum to string."""
        output = TaskOutput(task_id="t1", status=TaskStatus.OK)
        d = output.to_dict()

        assert d["status"] == "ok"  # Enum.value, not Enum
        assert d["task_id"] == "t1"


# 서브에이전트가 만든 TestModelAdapterContract 2건은 `if agent:`/`else:` 양쪽 분기 단정이라 결과와 무관하게 통과 → 폐기 (결함 #28)


class TestToolAdapterContract:
    """Tool adapter contract: TOOL_CAPS mapping for needs → tools."""

    def test_tool_adapter_read_need_includes_read_tools(self):
        """Need 'read' maps to Read/Grep/Glob tools."""
        from agent_sdk import agent_registry

        # TOOL_CAPS["read"] must include Read, Grep, Glob
        read_tools = agent_registry.TOOL_CAPS.get("read", set())
        assert "Read" in read_tools, f"TOOL_CAPS['read'] missing Read: {read_tools}"
        assert "Grep" in read_tools, f"TOOL_CAPS['read'] missing Grep: {read_tools}"
        assert "Glob" in read_tools, f"TOOL_CAPS['read'] missing Glob: {read_tools}"

    def test_tool_adapter_edit_need_includes_edit_tools(self):
        """Need 'edit' maps to Edit/Write/MultiEdit tools."""
        from agent_sdk import agent_registry

        edit_tools = agent_registry.TOOL_CAPS.get("edit", set())
        assert "Edit" in edit_tools, f"TOOL_CAPS['edit'] missing Edit: {edit_tools}"
        assert "Write" in edit_tools, f"TOOL_CAPS['edit'] missing Write: {edit_tools}"

    def test_tool_adapter_execute_need_includes_shell_tools(self):
        """Need 'execute' maps to Bash/PowerShell tools."""
        from agent_sdk import agent_registry

        exec_tools = agent_registry.TOOL_CAPS.get("execute", set())
        assert "Bash" in exec_tools, f"TOOL_CAPS['execute'] missing Bash: {exec_tools}"
        assert "PowerShell" in exec_tools, f"TOOL_CAPS['execute'] missing PowerShell: {exec_tools}"

    def test_tool_adapter_web_need_includes_web_tools(self):
        """Need 'web' maps to WebSearch/WebFetch tools."""
        from agent_sdk import agent_registry

        web_tools = agent_registry.TOOL_CAPS.get("web", set())
        assert "WebSearch" in web_tools, f"TOOL_CAPS['web'] missing WebSearch: {web_tools}"
        assert "WebFetch" in web_tools, f"TOOL_CAPS['web'] missing WebFetch: {web_tools}"

    def test_tool_adapter_contract_violation_unknown_need(self):
        """Violation: unknown need not in TOOL_CAPS."""
        from agent_sdk import agent_registry

        task = TaskInput(id="bad", needs=["unknown_xyz"])
        # Should fail validation before reaching TOOL_CAPS
        errors = task.validate()
        assert len(errors) > 0, "Should reject unknown needs"


class TestYAMLManifestLoaderContract:
    """YAML manifest loader contract: load_agent_manifest."""

    def test_yaml_loader_valid_manifest(self):
        """Valid YAML manifest loads without errors."""
        import tempfile

        yaml_content = """
agents:
  test-auditor:
    name: "Test Auditor"
    description: "Test agent"
    capabilities: ["read"]
    model: "claude-opus-5-5"
    tools:
      - Read
      - Grep
    timeout_sec: 3600
    estimated_memory_gb: 0.5
"""

        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
            f.write(yaml_content)
            f.flush()
            path = f.name

        try:
            from agent_sdk import load_agent_manifest
            agents, errors = load_agent_manifest(path)

            # Should load without errors
            assert len(errors) == 0, f"Unexpected errors: {errors}"
            assert len(agents) >= 1, "Should load at least 1 agent"
            assert agents[0]["name"] == "Test Auditor", f"Wrong name: {agents[0].get('name')}"
            assert "read" in agents[0]["capabilities"], "read capability missing"
        finally:
            import os
            os.unlink(path)

    def test_yaml_loader_missing_required_field(self):
        """Violation: missing required 'capabilities' field."""
        import tempfile

        yaml_content = """
agents:
  bad-agent:
    name: "Bad Agent"
    description: "Missing capabilities"
"""

        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
            f.write(yaml_content)
            f.flush()
            path = f.name

        try:
            from agent_sdk import load_agent_manifest
            agents, errors = load_agent_manifest(path)

            # Should report error
            assert len(errors) > 0, "Should have errors for missing capabilities"
            assert any("capabilities" in e.lower() for e in errors), \
                f"Should mention 'capabilities' in error: {errors}"
            assert len(agents) == 0, "Should not load agents with errors"
        finally:
            import os
            os.unlink(path)

    def test_yaml_loader_invalid_timeout_range(self):
        """Violation: timeout_sec out of valid range."""
        import tempfile

        yaml_content = """
agents:
  bad-timeout:
    name: "Bad Timeout"
    capabilities: ["read"]
    timeout_sec: 0
"""

        with tempfile.NamedTemporaryFile(mode='w', suffix='.yaml', delete=False) as f:
            f.write(yaml_content)
            f.flush()
            path = f.name

        try:
            from agent_sdk import load_agent_manifest
            agents, errors = load_agent_manifest(path)

            # Should report timeout error
            assert len(errors) > 0, "Should have errors for invalid timeout"
            assert any("timeout" in e.lower() for e in errors), \
                f"Should mention 'timeout' in error: {errors}"
        finally:
            import os
            os.unlink(path)

    def test_yaml_loader_missing_file(self):
        """Error: manifest file not found."""
        from agent_sdk import load_agent_manifest

        agents, errors = load_agent_manifest("/nonexistent/path/manifest.yaml")

        assert len(agents) == 0, "Should return empty agents for missing file"
        assert len(errors) > 0, "Should have errors"
        assert any("not found" in e.lower() for e in errors), \
            f"Should mention 'not found': {errors}"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


class TestYAMLManifestLoaderMainFix:  # noqa: D101
    """메인 보정 (결함 #28): 능력 정본 = agent_registry.TOOL_CAPS · 모델명 기본값 없음 · bool·NaN 거부."""

    def _load(self, tmp_path, body: str):
        import json as _j
        from agent_sdk import load_agent_manifest
        f = tmp_path / "m.json"
        f.write_text(_j.dumps(body), encoding="utf-8")
        return load_agent_manifest(str(f))

    def test_capabilities_follow_registry_source(self, tmp_path):
        import agent_registry as ar
        cap = sorted(ar.TOOL_CAPS)[0]
        agents, errors = self._load(tmp_path, {"agents": {"a": {"capabilities": [cap]}}})
        assert errors == [] and agents[0]["capabilities"] == [cap]
        agents, errors = self._load(tmp_path, {"agents": {"a": {"capabilities": ["no_such_cap"]}}})
        assert agents == [] and any("invalid capabilities" in e for e in errors)

    def test_model_not_defaulted_and_validated(self, tmp_path):
        agents, errors = self._load(tmp_path, {"agents": {"a": {"capabilities": ["read"]}}})
        assert errors == [] and agents[0]["model"] is None
        agents, errors = self._load(tmp_path, {"agents": {"a": {"capabilities": ["read"], "model": ""}}})
        assert agents == [] and any("model" in e for e in errors)

    @pytest.mark.parametrize("field,val", [("timeout_sec", True), ("estimated_memory_gb", True),
                                           ("estimated_memory_gb", float("nan"))])
    def test_bool_nan_rejected(self, tmp_path, field, val):
        import json as _j
        f = tmp_path / "m.json"
        f.write_text(_j.dumps({"agents": {"a": {"capabilities": ["read"], field: val}}}, allow_nan=True), encoding="utf-8")
        from agent_sdk import load_agent_manifest
        agents, errors = load_agent_manifest(str(f))
        assert agents == [] and any(field in e for e in errors), (field, val, errors)
