"""12-24 검토 A MUST2: 12-23 명령형 분기(«하라고·하도록» 끝 · 명령형 끝)가 띄어 쓴 중단 지시와 «왜 하라고» 질문을 execute 로 뒤집던 것.
«그만 하라고»·«커밋 취소 하도록»·«수정 그만 고쳐» 는 12-23 이전 판에서 cancel · «왜 하라고» 는 status 였다.
LAR_PATH 환경 변수로 다른 판(역검증용 옛 사본)을 시험할 수 있다."""
import importlib.util
import os
from pathlib import Path

P = Path(os.environ.get("LAR_PATH") or Path(__file__).resolve().parents[2] / "hooks" / "prompt" / "ledger_auto_register.py")


def _m():
    spec = importlib.util.spec_from_file_location("lar_cancel_20261224", P)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_spaced_cancel_stays_cancel():
    m = _m()
    for t in ("수정 그만 하라고", "그만 하라고", "이제 개발 그만 하도록", "커밋 그만 좀 하라고",
              "수정 그만 고쳐", "개발 멈춰 그만 해", "커밋 취소 하도록"):
        assert m._classify(t) == "cancel", t


def test_why_harago_is_not_execute():
    m = _m()
    assert m._classify("왜 하라고") != "execute"


def test_stop_word_harago_not_execute():
    m = _m()
    assert m._classify("push 중단 하라고") != "execute"


def test_imperatives_still_execute():
    m = _m()
    for t in ("그거 설계하라고", "왜 안 되는지 찾아서 고쳐", "개발 멈추지 말고 계속해",
              "너 제대로 개발 안하고있어.... 상으로 너 왜 개발 제대로 안하는지 증명해서 수정하고 보완하고 누락방지해"):
        assert m._classify(t) == "execute", t
