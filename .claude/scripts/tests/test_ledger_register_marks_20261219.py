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


# ── 12-20 R375 a60ef0ea 잔여: 실사용 ledger-write 417~1,277ms vs 유휴 단계 합 ≈84ms → 원장 잠금 안쪽 구간 표시 ──
RL = Path(__file__).resolve().parents[1] / "request-ledger.py"


def test_locked_update_marks_inner_segments_in_order(monkeypatch):
    sp = importlib.util.spec_from_file_location("rl_marks_test", RL)
    rl = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(rl)

    class _L:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    saved = []
    monkeypatch.setattr(rl, "_guard_operational", lambda *a, **k: None)
    monkeypatch.setattr(rl, "_Lock", _L)
    monkeypatch.setattr(rl, "_load", lambda: {"requests": []})
    monkeypatch.setattr(rl, "_save", lambda d: saved.append(d))
    labels = []
    assert rl.locked_update(lambda d: True, mark=labels.append) is True
    assert labels == ["lock-wait", "load", "apply", "save"] and saved
    labels.clear()
    assert rl.locked_update(lambda d: None, mark=labels.append) is None   # 저장 안 함 = save 표시 없음 (동작 그대로)
    assert labels == ["lock-wait", "load", "apply"]
    assert rl.locked_update(lambda d: None) is None                       # mark 없는 기존 호출 그대로


def test_append_entry_forwards_prefixed_marks_and_falls_back(monkeypatch):
    m = _load()
    calls = []

    class _New:
        @staticmethod
        def locked_update(fn, mark=None):
            calls.append("new")
            mark("lock-wait")
            return None

    class _Old:                        # 옛 판·시험 대역 — mark 인자 없음
        @staticmethod
        def locked_update(fn):
            calls.append("old")
            return None
    for stub in (_New, _Old):
        for attr in ("extract_items", "extract_counterexamples"):
            setattr(stub, attr, staticmethod(lambda *a, **k: []))
    got = []
    monkeypatch.setattr(m, "_ledger_module", lambda: _New)
    m._append_ledger_entry("가 고쳐줘", "s-x", "execute", mark=lambda lb: got.append("ledger-write." + lb))
    assert got == ["ledger-write.lock-wait"]
    monkeypatch.setattr(m, "_ledger_module", lambda: _Old)
    m._append_ledger_entry("가 고쳐줘", "s-x", "execute", mark=lambda lb: got.append(lb))
    assert calls == ["new", "old"]                                         # TypeError → 종전 호출로 대체
