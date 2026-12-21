"""R375 0489578f (12-20): 게이트 재사용 지문 환경 변수 의미별 분류 — 레거시 alias 와 정본 이름이 같은 지문 규칙을 따르는지.
재현(수정 전): ORCH_IMPACT_INDEX 는 지문에 들어가고 같은 설정의 레거시 이름은 빠짐."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import gate_env_inputs as g  # noqa: E402
import orch_names  # noqa: E402

LEG_IMPACT = orch_names.legacy_env_name("IMPACT_INDEX")

BASE = {"PATH": "x", "HOME": "h"}


def names(env):
    return {k for k, _ in g.gate_env_items(env)}


@pytest.mark.parametrize("suffix", ["IMPACT_INDEX", "GATE_WORKERS", "GATE_MEM_WAIT_SEC", "GATE_CHUNKS"])
def test_operator_setting_counts_under_both_names(suffix):
    assert "ORCH_" + suffix in names({**BASE, "ORCH_" + suffix: "1"})
    assert "ORCA_" + suffix in names({**BASE, "ORCA_" + suffix: "1"})


def test_impact_index_change_changes_fingerprint_items():
    a = g.gate_env_items({**BASE, LEG_IMPACT: "0"})
    b = g.gate_env_items({**BASE, LEG_IMPACT: "1"})
    assert a != b


@pytest.mark.parametrize("k", ["ORCH_BATCH_OUTCOMES", "ORCH_BATCH_PLANNED", "ORCH_BATCH_STATUS", "ORCH_PSF",
                               "ORCH_TEST_MODE", "ORCH_GATE_WORKTREE", "ORCH_GATE_HISTORY_DIR", "PYTEST_CURRENT_TEST"])
def test_internal_channels_and_run_state_excluded(k):
    assert k not in names({**BASE, k: "C:/tmp/run-123"})


@pytest.mark.parametrize("k", ["PYTHONHASHSEED", "PYTEST_ADDOPTS", "PYTEST_DISABLE_PLUGIN_AUTOLOAD",
                               "REGRESSION_GATE_FULL", "ORCH_WEB_CONTROL", "STATUSLINE_CACHE_SEC"])
def test_semantic_classes_included(k):
    assert k in names({**BASE, k: "1"})


def test_unrelated_env_ignored():
    assert names({**BASE, "USERNAME": "u", "OTHERTOOL_UNRELATED_FLAG": "1"}) == set()
