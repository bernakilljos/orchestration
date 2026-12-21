"""R375 e1acb710 (12-22): 3-way 병합의 기준판(base) SHA·충돌 구간 수 기록 — 종전엔 조상을 추정만 하고 남기지 않아
충돌·예외의 근거가 없었다. 실제 git 이력(tmp 저장소)으로 merged·conflict·no-base 세 경우 확인 · 다른 대상 기록 섞임 방지."""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests._gitkit import init_repo  # noqa: E402

_P = Path(__file__).resolve().parents[1] / "merge-to-target.py"
REL = "a.txt"


def _load():
    spec = importlib.util.spec_from_file_location("merge_to_target_tw", _P)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _commit(kit, text, msg):
    (kit / REL).write_bytes(text.encode())
    subprocess.run(["git", "-C", str(kit), "add", "-A"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(kit), "commit", "-q", "-m", msg], check=True, capture_output=True)
    return subprocess.run(["git", "-C", str(kit), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


@pytest.fixture
def kit(tmp_path, monkeypatch):
    k = tmp_path / "kit"
    k.mkdir()
    init_repo(k)
    m = _load()
    monkeypatch.setattr(m, "KIT", k)
    monkeypatch.setattr(m, "_SNAP_CUR", None)
    m._TW_LOG.clear()
    return m, k


def test_merged_records_base_rev_and_zero_conflicts(kit):
    m, k = kit
    v1 = _commit(k, "l1\nl2\nl3\nl4\nl5\n", "v1")
    _commit(k, "l1\nl2\nl3\nl4\nKIT5\n", "v2")
    out = m.three_way(REL, b"TGT1\nl2\nl3\nl4\nl5\n")          # 대상은 v1 에서 갈라져 첫 줄만 고침
    assert out == b"TGT1\nl2\nl3\nl4\nKIT5\n"
    e = m._TW_LOG[REL]
    assert e["result"] == "merged" and e["base_rev"] == v1 and e["conflicts"] == 0 and len(e["base_sha256"]) == 64


def test_conflict_counts_regions_and_keeps_target(kit):
    m, k = kit
    v1 = _commit(k, "a\nb\nc\nd\ne\nf\n", "v1")
    _commit(k, "a\nKIT\nc\nd\ne\nF2\n", "v2")
    assert m.three_way(REL, b"a\nTGT\nc\nd\ne\nf\n") is None           # 충돌 = 병합 안 함 (종전대로 보존)
    e = m._TW_LOG[REL]
    assert e["result"] == "conflict" and e["conflicts"] == 1 and e["base_rev"] == v1


def test_target_equals_kit_history_base_is_kit(kit):
    m, k = kit
    _commit(k, "x\n", "v1")
    assert m.three_way(REL, b"y\n") is None                   # 가장 가까운 조상 = 지금 kit 판 → 3-way 의미 없음
    assert m._TW_LOG[REL]["result"] == "base-is-kit"


def test_ledger_line_carries_three_way_and_clears_per_target(kit, tmp_path, monkeypatch):
    m, k = kit
    led = tmp_path / "led.jsonl"
    monkeypatch.setenv("ORCH_PROPAGATION_LEDGER", str(led))
    m._TW_LOG["x.md"] = {"result": "conflict", "base_rev": "r", "base_sha256": "s", "conflicts": 2}
    m._propagation_ledger(tmp_path / "t", {"files": {}, "status": "partial"}, {}, [], [], 1, [])
    import json
    line = json.loads(led.read_text(encoding="utf-8").splitlines()[0])
    assert line["three_way"]["x.md"]["conflicts"] == 2
    m._TW_LOG.clear()
    m._propagation_ledger(tmp_path / "t", {"files": {}, "status": "no-change"}, {}, [], [], 0, [])
    assert "three_way" not in json.loads(led.read_text(encoding="utf-8").splitlines()[1])
