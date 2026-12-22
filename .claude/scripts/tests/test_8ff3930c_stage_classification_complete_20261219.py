"""R375 8ff3930c (12-19): 회귀 7단계 정확성 — 시험 파일이 Core·Extension·Integration 어느 계층에도 분류되지 않으면
2·3·5 단계 표에서 빠지고 7 Full 에만 들어간다 (gate32 실측: «분류 안 된 시험 3파일» = task_state claim fencing ·
next-actions · watchdog 대체 경로). 정책(sandbox-policy.json regression_stages)에 규칙을 더해 분류하고,
새 시험이 다시 미분류로 남지 않게 감시한다. 규칙 추가가 다른 파일의 계층을 바꾸지 않았는지도 고정한다."""
import sys
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import independent_verifier as iv  # noqa: E402

pytestmark = pytest.mark.invariant   # 12-22: 저장소 전체 불변식 — 게이트가 항상 먼저 돌림 (independent_verifier.invariant_tests)

TESTS = ROOT / "tests"
FIXED = {
    "test_claim_fencing_callers_20261218.py": "core",
    "test_next_actions_dir_fail_fast_20261218.py": "core",
    "test_r375_996f_watchdog_fallback_flags_20261216.py": "core",
}


def test_no_unclassified_test_files():
    rules = iv._stage_rules()
    un = [f.name for f in sorted(TESTS.rglob("test_*.py")) if not iv.classify_test_stage(f, rules)]
    assert un == [], f"미분류 시험 파일 → sandbox-policy.json regression_stages 에 규칙 추가 필요: {un}"


def test_previously_unclassified_now_core():
    rules = iv._stage_rules()
    for name, stage in FIXED.items():
        assert iv.classify_test_stage(TESTS / name, rules) == stage, name


def test_new_rules_only_affect_previously_unclassified():
    """추가한 core 규칙 3개를 뺀 규칙과 비교 — 계층이 바뀐 파일은 미분류였던 3개뿐 (기존 분류 불변)."""
    rules = iv._stage_rules()
    old = dict(rules)
    old["core"] = [r for r in rules.get("core") or [] if r not in ("task_state", "next-actions", "watchdog")]
    changed = {}
    for f in sorted(TESTS.rglob("test_*.py")):
        a, b = iv.classify_test_stage(f, old), iv.classify_test_stage(f, rules)
        if a != b:
            changed[f.name] = (a, b)
    assert all(a == "" for a, _ in changed.values()), changed
    assert set(FIXED) <= set(changed)
