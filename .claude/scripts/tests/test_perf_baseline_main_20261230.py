"""12-30 결함 점검: 격리 게이트의 «전보다 30% 느려짐» 판정이 기준선 없이 돌던 것 — 기준선은 메인 저장소 것을 읽고 쓴다."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402


@pytest.fixture
def gate(tmp_path, monkeypatch):
    """worktree(기준선 없음) + 메인 state 를 흉내 낸다."""
    wt, main = tmp_path / "wt", tmp_path / "main-state"
    (wt / ".claude" / "config").mkdir(parents=True)
    main.mkdir()
    (wt / ".claude" / "config" / "perf-budget.json").write_text(json.dumps({"items": [{"name": "x", "cmd": ["x"], "max_regress_pct": 30, "runs": 1}]}), encoding="utf-8")
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(main))
    monkeypatch.setattr(iv, "_perf_measure_head", lambda *a, **k: None)
    return wt, main / "perf-baseline.json"


def _run(monkeypatch, wt, ms):
    monkeypatch.setattr(iv, "_perf_measure", lambda *a, **k: ms)
    return iv.perf_gate(wt, ["a.py"])


def test_gate_reads_main_baseline_and_detects_slowdown(gate, monkeypatch):
    wt, base = gate
    monkeypatch.setattr(iv, "_SELF_ROOT", wt.resolve())
    base.write_text(json.dumps({"x": {"samples": [200, 200, 200]}}), encoding="utf-8")
    r = _run(monkeypatch, wt, 900.0)
    assert r["items"][0]["baseline_ms"] == 200 and r["status"] == "perf_regression"


def test_pass_is_saved_to_main_and_leaves_no_temp(gate, monkeypatch):
    wt, base = gate
    monkeypatch.setattr(iv, "_SELF_ROOT", wt.resolve())
    assert _run(monkeypatch, wt, 210.0)["status"] == "pass"
    assert json.loads(base.read_text(encoding="utf-8"))["x"]["samples"] == [210.0]
    assert [p.name for p in base.parent.iterdir()] == ["perf-baseline.json"] and not (wt / iv.PERF_BASELINE).exists()


def test_other_folder_never_touches_main(gate, monkeypatch):
    wt, base = gate                                   # 시험이 만든 임시 저장소 = 이 파일의 저장소가 아님
    assert _run(monkeypatch, wt, 210.0)["status"] == "pass"
    assert not base.exists() and (wt / iv.PERF_BASELINE).is_file()


def test_overlapping_gate_entries_are_kept(gate, monkeypatch):
    wt, base = gate
    monkeypatch.setattr(iv, "_SELF_ROOT", wt.resolve())

    def measure(*a, **k):                              # 이 게이트가 재는 동안 다른 게이트가 먼저 저장함
        base.write_text(json.dumps({"other": {"samples": [50], "ms": 50}}), encoding="utf-8")
        return 210.0
    monkeypatch.setattr(iv, "_perf_measure", measure)
    assert iv.perf_gate(wt, ["a.py"])["status"] == "pass"
    assert set(json.loads(base.read_text(encoding="utf-8"))) == {"other", "x"}
