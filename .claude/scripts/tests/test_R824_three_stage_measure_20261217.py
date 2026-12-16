"""T8 증거 집계기: 압축 P/E nodeid 집합과 실행 완결성을 재검증한다."""
import base64
import importlib.util
import zlib
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
ANALYZER = ROOT / ".ai-collab" / "evidence" / "R375" / "R824_three_stage_measure_20261217.py"


def _load():
    spec = importlib.util.spec_from_file_location("r824_three_stage_measure", ANALYZER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _z(text):
    return base64.b64encode(zlib.compress(text.encode("utf-8"))).decode("ascii")


def test_nodeid_sets_compare_identity_not_only_counts():
    mod = _load()
    exact = mod.summarize_node_sets({
        "complete": True, "runs": 1, "runs_recorded": 1, "planned": 2, "executed": 2,
        "missing": 0, "extra": 0, "planned_z": _z("a::one\nb::two\n"),
        "executed_z": _z("a::one\tpassed\nb::two\tskipped\n"), "planned_sha": "fixture",
    })
    assert exact["completeness"] == "COMPLETE" and exact["outcomes"] == {"passed": 1, "skipped": 1}

    same_count_different_ids = mod.summarize_node_sets({
        "complete": True, "runs": 1, "runs_recorded": 1, "planned": 2, "executed": 2,
        "missing": 1, "extra": 1, "planned_z": _z("a::one\nb::two\n"),
        "executed_z": _z("a::one\tpassed\nc::three\tpassed\n"),
    })
    assert same_count_different_ids["planned_rows"] == same_count_different_ids["executed_rows"] == 2
    assert same_count_different_ids["missing"] == same_count_different_ids["extra"] == 1
    assert same_count_different_ids["completeness"] == "INCOMPLETE/UNKNOWN"


def test_equal_sets_with_unrecorded_run_is_not_complete():
    mod = _load()
    result = mod.summarize_node_sets({
        "complete": False, "runs": 2, "runs_recorded": 1, "planned": 1, "executed": 1,
        "missing": 0, "extra": 0, "planned_z": _z("a::one\n"),
        "executed_z": _z("a::one\tpassed\n"),
    })
    assert result["set_equal"] is True
    assert result["completeness"] == "INCOMPLETE/UNKNOWN"
