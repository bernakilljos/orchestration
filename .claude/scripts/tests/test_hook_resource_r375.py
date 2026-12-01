"""R375 개선 19 (2026-12-01): Hook 별 CPU 시간 + 디스패처 최대 메모리 기록 — 기존 tool-dispatch.log 형식 불변 · 별도 jsonl."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[2] / "hooks" / "tool-dispatch.py"


def _load():
    sys.path.insert(0, str(HOOK.parent))
    spec = importlib.util.spec_from_file_location("td_res_test", HOOK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_resource_log_written_with_cpu_and_peak(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    m._write_resource_log("pre", "Bash", 12.5, [("a", 3.0, 1.5), ("b[spawn]", 9.0, None)])
    row = json.loads((tmp_path / ".claude" / "logs" / "hook-resource.jsonl").read_text(encoding="utf-8"))
    assert row["event"] == "pre" and row["hooks"] == {"a": [3.0, 1.5], "b[spawn]": [9.0, None]}
    assert row["peak_rss_mb"] is None or row["peak_rss_mb"] > 0


@pytest.mark.skipif(os.name != "nt", reason="Windows 의사 핸들 인자 형식 회귀")
def test_peak_rss_measured_on_windows():
    """실측 결함 회귀: GetProcessMemoryInfo 인자 형식이 없으면 의사 핸들(-1) OverflowError 로 늘 None."""
    assert (_load()._peak_rss_mb() or 0) > 0


@pytest.mark.skipif(os.name != "nt", reason="Windows 프로세스 핸들 CPU")
def test_child_cpu_ms_after_exit():
    m = _load()
    p = subprocess.Popen([sys.executable, "-c", "s=0\nfor i in range(3_000_000): s+=i"])
    p.wait()
    v = m._child_cpu_ms(p)
    assert v is not None and v > 0


def test_resource_log_rotates_over_cap(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    lp = tmp_path / ".claude" / "logs" / "hook-resource.jsonl"
    lp.parent.mkdir(parents=True)
    lp.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    m._write_resource_log("post", "Edit", 1.0, [])
    assert (lp.parent / "hook-resource.jsonl.1").exists() and lp.stat().st_size < 1024


def test_62_calls_keep_order_duplicates_outcome_and_cid(tmp_path, monkeypatch):
    """62차 M06: 이름 dict 는 같은 hook 2회 호출을 하나로 합침 → calls 에 호출 단위(순서·결과·상관 ID) 보존."""
    m = _load()
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    m._write_resource_log("pre", "Bash", 5.0, [("a", 1.0, 0.5), ("a", 2.0, None), ("b", 1.0, 0.1)],
                          ["ok", "block", "error"], "toolu_x")
    row = json.loads((tmp_path / ".claude" / "logs" / "hook-resource.jsonl").read_text(encoding="utf-8"))
    assert row["cid"] == "toolu_x"
    assert [(c["seq"], c["name"], c["outcome"]) for c in row["calls"]] == [(0, "a", "ok"), (1, "a", "block"), (2, "b", "error")]
    assert list(row["hooks"]) == ["a", "b"]                         # 종전 dict 는 호환 유지 (중복이 사라지는 것이 결함 원인)
