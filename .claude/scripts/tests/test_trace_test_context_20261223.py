"""시험 맥락에서 운영 trace 기록 차단 (12-23 · 반복 실패 실기록).

재현 [확인]: test_hook_resource_r375 (20건) 1회 실행 → 운영 .claude/logs/trace-events.jsonl +7줄 («git commit -m x» blocked) ·
12월 tool blocked 874건 중 348건이 시험 입력 = 운영 통계 오염. 원인: 운영 DB 쓰기가 시험 맥락에서 막히면 jsonl 로 우회.
"""
import importlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))


def _trace(monkeypatch, kit: Path, protected: Path):
    monkeypatch.setenv("ORCH_RUN_CONTEXT", "test")
    monkeypatch.setenv("ORCH_PROTECTED_STATE_DB", str(protected))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(kit))
    import trace as _t  # noqa: F401  (표준 trace 와 이름이 같아 lib 경로 우선 확인)
    t = importlib.import_module("trace")
    if not hasattr(t, "emit"):
        sys.modules.pop("trace", None)
        t = importlib.import_module("trace")
    return t


def _kit(tmp_path: Path, name: str) -> Path:
    k = tmp_path / name
    (k / ".claude" / "state").mkdir(parents=True)
    (k / ".claude" / "logs").mkdir(parents=True)
    return k


def test_protected_kit_gets_no_trace_rows(tmp_path, monkeypatch):
    kit = _kit(tmp_path, "op")
    import orch_names
    prot = orch_names.state_db_path(kit)
    t = _trace(monkeypatch, kit, prot)
    assert t.emit("tool", "Bash", "blocked", trace_id="tid-1", detail={"input": "git commit -m x"}) == "none"
    assert not (kit / ".claude" / "logs" / "trace-events.jsonl").exists()
    res = t.record_permission_event({"key": "k1", "event": "PreToolUse"}, root=kit)
    assert res["stored"] is False
    t.set_current("tid-1")
    assert not (kit / ".claude" / "state" / "current-trace.json").exists()


def test_other_kit_in_test_context_still_records(tmp_path, monkeypatch):
    kit = _kit(tmp_path, "tmpkit")
    other = _kit(tmp_path, "op")
    import orch_names
    t = _trace(monkeypatch, kit, orch_names.state_db_path(other))
    assert t.emit("tool", "Bash", "blocked", trace_id="tid-2") == "jsonl"
    rows = (kit / ".claude" / "logs" / "trace-events.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(rows[-1])["trace_id"] == "tid-2"
