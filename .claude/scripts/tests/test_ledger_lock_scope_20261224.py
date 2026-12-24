"""12-24 검토 A MUST1: 예외 시 rc 3 집합(_MUTATING)을 원장 잠금 대상으로도 써서 closure-submitted·hold-next·dispatch-* 가
원장 _Lock 을 쥔 채 git 조회(R375 130 key = 58.2초 실측) → 그동안 프롬프트 훅 자동 등록이 원장에 못 씀.
원장 파일을 쓰는 명령만 원장 잠금 · 예외 시 rc 3 은 다섯 명령도 그대로. RL_PATH 로 옛 사본 역검증."""
import importlib.util
import os
import sys
from pathlib import Path

P = Path(os.environ.get("RL_PATH") or Path(__file__).resolve().parents[1] / "request-ledger.py")
NON_LEDGER = ("hold-next", "dispatch-start", "dispatch-beat", "dispatch-end", "closure-submitted")


def _m():
    spec = importlib.util.spec_from_file_location("rl_lock_20261224", P)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _run_main(m, monkeypatch, argv):
    entered = []

    class _Spy:
        def __enter__(self):
            entered.append(1)
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(m, "_Lock", _Spy)
    monkeypatch.setattr(m, "_dispatch", lambda ap, args: 0)
    monkeypatch.setattr(sys, "argv", ["request-ledger.py", *argv])
    m.main()
    return bool(entered)


def test_dispatch_ops_do_not_hold_ledger_lock(monkeypatch):
    m = _m()
    argvs = {"hold-next": ["hold-next", "R1@abc", "--reason", "파일 충돌 사유 여덟자 이상"],
             "dispatch-start": ["dispatch-start", "R1@abc"], "dispatch-beat": ["dispatch-beat", "R1@abc"],
             "dispatch-end": ["dispatch-end", "R1@abc"], "closure-submitted": ["closure-submitted", "R1", "--evidence", "x"]}
    for op in NON_LEDGER:
        assert _run_main(m, monkeypatch, argvs[op]) is False, op


def test_ledger_writers_still_locked(monkeypatch):
    m = _m()
    assert _run_main(m, monkeypatch, ["add", "무언가 해줘"]) is True
    assert _run_main(m, monkeypatch, ["clear"]) is True


def test_fatal_rc_unchanged_for_dispatch_ops(monkeypatch):
    m = _m()
    for op in NON_LEDGER + ("add", "complete"):
        monkeypatch.setattr(sys, "argv", ["request-ledger.py", op])
        assert m._fatal_rc() == 3, op
