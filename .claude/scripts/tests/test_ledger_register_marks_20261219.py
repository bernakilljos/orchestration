"""R375 a60ef0ea 후속 (12-19): ledger-auto-register 가 prompt-dispatch 구간 표시(ctx.mark)를 남긴다.

배경: prompt-dispatch.log 2,891건 집계에서 ledger-auto-register p95 1,184ms · p50 27ms — 간헐 지연의 구간을 알 수 없었다.
계약: 동작(반환값·분류)은 그대로이고, mark 가 없는 ctx(CLI·기존 시험의 Mock)에서도 예외 없이 돈다.
"""
import importlib.util
import json
from pathlib import Path

HOOK = Path(__file__).resolve().parents[2] / "hooks" / "prompt" / "ledger_auto_register.py"


def _load():
    sp = importlib.util.spec_from_file_location("lar_marks_test", HOOK)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


class _Ctx:
    def __init__(self, payload, with_mark=True):
        self.payload = payload
        self.labels = []
        if with_mark:
            self.mark = self.labels.append


def _isolated(tmp_path, monkeypatch):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.chdir(tmp_path)


def test_question_path_marks_classify_and_keeps_result(tmp_path, monkeypatch):
    _isolated(tmp_path, monkeypatch)
    m = _load()
    ctx = _Ctx({"prompt": "지금 상태가 어때?", "session_id": "s-marks"})
    out = m.run(ctx)
    assert "classify" in ctx.labels                       # 분류 구간 표시
    assert "ledger-write" not in ctx.labels               # 질문은 원장 등록 안 함 (동작 그대로)
    assert not (tmp_path / ".claude" / "state" / "request-ledger.json").exists() or \
        not json.loads((tmp_path / ".claude" / "state" / "request-ledger.json").read_text(encoding="utf-8")).get("requests")
    assert isinstance(out, str)


def test_no_mark_ctx_still_runs(tmp_path, monkeypatch):
    _isolated(tmp_path, monkeypatch)
    m = _load()
    ctx = _Ctx({"prompt": "지금 상태가 어때?", "session_id": "s-nomark"}, with_mark=False)
    assert isinstance(m.run(ctx), str)                    # mark 없는 Mock ctx 도 예외 없이
