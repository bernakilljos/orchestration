"""12-24 검토 A SHOULD3: 보고 줄 상태 판정(_closure_state_lines)이 «종결 요청하지 않음·종결 보류» 는 부정으로 읽지만
«인정 요청하지 않음»·«인정 보류» 는 부정식이 없어 긍정(인정 요청 = 종결 요청)으로 읽던 결함 (ack.py 재현).
RL_PATH 로 옛 사본 역검증."""
import importlib.util
import os
from pathlib import Path

P = Path(os.environ.get("RL_PATH") or Path(__file__).resolve().parents[1] / "request-ledger.py")


def _m():
    spec = importlib.util.spec_from_file_location("rl_ack_neg_20261224", P)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _state(line):
    return _m()._closure_state_lines(["a1b2c3d4e5f60718 " + line]).get("a1b2c3d4")


def test_ack_negation_is_not_request():
    assert _state("인정 요청하지 않음") == (1, False)
    assert _state("인정 보류 — 인정 요청은 다음 차수") == (1, False)


def test_closure_negation_unchanged():
    assert _state("종결 요청하지 않음") == (1, False)
    assert _state("종결 보류") == (1, False)


def test_positive_requests_unchanged():
    assert _state("인정 요청") == (1, True)
    assert _state("종결 요청") == (1, True)
    assert _state("상태 설명만") is None
