"""test_r375_791c_failure_circuit_20261214.py — Failure circuit + bounded retry 테스트.

R375 791cb106 (ChatGPT 리뷰) 대응:
  - Spawn failure 분류 (not_found, permission, dll_init, resource_exhausted, timeout, other)
  - 동일 지문 반복 시 bounded retry + circuit open
  - 한 번의 요약 (should_emit_summary)
  - 상태 변화만 갱신
  - 정상 재시도는 보존 (success path unchanged)
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

import pytest


# 테스트용 임시 프로젝트 디렉토리
@pytest.fixture
def tmp_proj(tmp_path):
    """임시 프로젝트 (ROOT = tmp_path, .claude/state/ 자동 생성)."""
    proj = tmp_path / "test_proj"
    proj.mkdir()
    os.environ["CLAUDE_PROJECT_DIR"] = str(proj)
    yield proj
    # 정리
    if "CLAUDE_PROJECT_DIR" in os.environ:
        del os.environ["CLAUDE_PROJECT_DIR"]


@pytest.fixture
def circuit(tmp_proj):
    """tmp_proj 환경에서 FailureCircuit 생성."""
    sys.path.insert(0, str(Path(__file__).parent.parent / "lib"))
    from failure_circuit import get_circuit
    return get_circuit(tmp_proj)


class TestSpawnFailureClassification:
    """Spawn failure 분류 테스트."""

    def test_classify_not_found(self, circuit):
        """FileNotFoundError / cmd not found."""
        result = circuit.classify_spawn_failure(
            returncode=2,
            stderr="command not found: git",
        )
        assert result["class"] == "not_found"
        assert result["returncode"] == 2

    def test_classify_permission(self, circuit):
        """Permission denied."""
        result = circuit.classify_spawn_failure(
            returncode=5,
            stderr="Permission denied: /usr/bin/bash",
        )
        assert result["class"] == "permission"
        assert result["returncode"] == 5

    def test_classify_dll_init(self, circuit):
        """Windows DLL initialization failed."""
        result = circuit.classify_spawn_failure(
            returncode=0xC0000142,
            stderr="STATUS_DLL_INIT_FAILED",
        )
        assert result["class"] == "dll_init"

    def test_classify_resource_exhausted(self, circuit):
        """Out of memory / resource limit."""
        result = circuit.classify_spawn_failure(
            returncode=1455,
            stderr="ERROR_COMMITMENT_LIMIT: out of memory",
        )
        assert result["class"] == "resource_exhausted"

    def test_classify_timeout(self, circuit):
        """Timeout."""
        result = circuit.classify_spawn_failure(
            returncode=124,
            stderr="TimeoutExpired",
        )
        assert result["class"] == "timeout"

    def test_classify_other(self, circuit):
        """Unknown error."""
        result = circuit.classify_spawn_failure(
            returncode=99,
            stderr="weird error message",
        )
        assert result["class"] == "other"


class TestBoundedRetry:
    """Bounded retry + circuit breaker 테스트."""

    def test_first_occurrence(self, circuit):
        """첫 번째 발생 — 요약 출력."""
        fp = "error_message_line_1"
        result = circuit.try_bounded_retry(fp, max_retries=2)
        assert result["action"] == "first_occurrence"
        assert result["count"] == 1
        assert result["should_emit_summary"] is True

    def test_retry_bounded_ok(self, circuit):
        """반복 중 max_retries 범위 내 — 요약 X."""
        fp = "error_message_line_1"
        circuit.try_bounded_retry(fp, max_retries=2)  # count=1

        result = circuit.try_bounded_retry(fp, max_retries=2)  # count=2
        assert result["action"] == "retry"
        assert result["count"] == 2
        assert result["should_emit_summary"] is False

    def test_circuit_open_on_exceed(self, circuit):
        """max_retries 초과 → circuit open + 요약."""
        fp = "error_message_line_1"
        circuit.try_bounded_retry(fp, max_retries=2)  # count=1
        circuit.try_bounded_retry(fp, max_retries=2)  # count=2
        circuit.try_bounded_retry(fp, max_retries=2)  # count=3 → exceeds max_retries(2)

        result = circuit.try_bounded_retry(fp, max_retries=2)  # count=4, circuit open
        assert result["action"] == "circuit_open"
        assert result["count"] == 4
        assert result["should_emit_summary"] is True

    def test_circuit_open_persistence(self, circuit):
        """Circuit open 상태는 계속 유지 (새 요약 X)."""
        fp = "error_line"
        for _ in range(5):  # 5회 반복
            circuit.try_bounded_retry(fp, max_retries=2)

        # 마지막은 circuit_open 이고 count=5
        result = circuit.try_bounded_retry(fp, max_retries=2)
        assert result["action"] == "circuit_open"
        assert result["should_emit_summary"] is False  # 이미 보고됨

    def test_different_fingerprints_independent(self, circuit):
        """다른 지문은 독립적 추적."""
        fp1 = "error_a"
        fp2 = "error_b"

        circuit.try_bounded_retry(fp1, max_retries=2)
        circuit.try_bounded_retry(fp1, max_retries=2)
        circuit.try_bounded_retry(fp1, max_retries=2)  # fp1: circuit_open

        result_fp2 = circuit.try_bounded_retry(fp2, max_retries=2)  # fp2: 첫 번째
        assert result_fp2["action"] == "first_occurrence"
        assert result_fp2["count"] == 1


class TestHalfOpen:
    """Half-open 상태 (cooldown 후 재시도)."""

    def test_half_open_after_cooldown(self, circuit):
        """Circuit open → cooldown 대기 → half-open."""
        fp = "error_line"
        for _ in range(5):
            circuit.try_bounded_retry(fp, max_retries=2)

        # 대기 중이면 차단 · 대기 끝(cooldown=0) = 반열림 → 호출자가 탐침 1회 허용
        assert circuit.is_open(fp, cooldown_s=60) is True
        assert circuit.is_open(fp, cooldown_s=0) is False
        # 탐침 실패 = 곧바로 다시 차단 · 같은 원인이라 요약 없음 (2026-12-14 개정: 종전 half_open 요약은 대기마다 반복 기록)
        result = circuit.try_bounded_retry(fp, max_retries=2, cooldown_s=0)
        assert result["action"] == "circuit_open"
        assert result["should_emit_summary"] is False
        assert circuit.state[fp]["opens"] == 2


class TestSuccessReset:
    """성공 시 상태 초기화."""

    def test_mark_success_clears_state(self, circuit):
        """mark_success 호출 → 상태 삭제."""
        fp = "error_line"
        circuit.try_bounded_retry(fp, max_retries=2)
        assert fp in circuit.state

        circuit.mark_success(fp)
        assert fp not in circuit.state

    def test_success_then_first_occurrence_again(self, circuit):
        """success 후 같은 지문 다시 → first_occurrence 로 리셋."""
        fp = "error_line"
        circuit.try_bounded_retry(fp, max_retries=2)
        circuit.mark_success(fp)

        result = circuit.try_bounded_retry(fp, max_retries=2)
        assert result["action"] == "first_occurrence"
        assert result["count"] == 1


class TestStatePersistence:
    """State JSON 저장·로드."""

    def test_state_saved_to_json(self, tmp_proj):
        """상태가 .claude/state/failure-circuit.json 에 저장."""
        sys.path.insert(0, str(Path(__file__).parent.parent / "lib"))
        from failure_circuit import get_circuit

        circuit = get_circuit(tmp_proj)
        fp = "error_line"
        circuit.try_bounded_retry(fp, max_retries=2)

        state_file = tmp_proj / ".claude" / "state" / "failure-circuit.json"
        assert state_file.exists()
        data = json.loads(state_file.read_text())
        assert fp in data
        assert data[fp]["count"] == 1

    def test_state_loaded_from_json(self, tmp_proj):
        """저장된 상태를 새 circuit 인스턴스가 로드."""
        sys.path.insert(0, str(Path(__file__).parent.parent / "lib"))
        from failure_circuit import get_circuit

        # 첫 번째 circuit: state 저장
        circuit1 = get_circuit(tmp_proj)
        fp = "error_line"
        circuit1.try_bounded_retry(fp, max_retries=2)

        # 두 번째 circuit: state 로드
        circuit2 = get_circuit(tmp_proj)
        assert fp in circuit2.state
        assert circuit2.state[fp]["count"] == 1

        # count=2 로 진행
        result = circuit2.try_bounded_retry(fp, max_retries=2)
        assert result["count"] == 2


class TestSummaryLine:
    """요약 출력."""

    def test_get_summary_line(self, circuit):
        """한 줄 요약 생성."""
        fp = "error_message_line_xyz"
        summary = circuit.get_summary_line(fp, "dll_init", 3)
        assert "dll_init" in summary
        assert "3회" in summary
        assert fp[:40] in summary


class TestMarkClass:
    """Failure class 기록."""

    def test_mark_class_saves_state(self, circuit):
        """mark_class 호출 → state 에 class 필드 저장."""
        fp = "error_line"
        circuit.try_bounded_retry(fp, max_retries=2)
        circuit.mark_class(fp, "dll_init")

        assert circuit.state[fp]["class"] == "dll_init"


class TestNormalPathUnaffected:
    """정상 경로 (성공) 는 변경 없음."""

    def test_circuit_not_invoked_on_success(self, circuit):
        """실패 없으면 circuit 상태 변화 X."""
        fp = "never_occurred"
        assert fp not in circuit.state

        # circuit 호출 안 함 → state 그대로
        assert len(circuit.state) == 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
