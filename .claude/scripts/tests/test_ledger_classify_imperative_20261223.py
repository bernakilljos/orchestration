"""12-23 실기록: 짧은 실행 지시가 «왜»·«몇»·«안해» 글자 때문에 조회·취소로 빠져 원장에 등록되지 않던 것.
사용자 원문 «너 제대로 개발 안하고있어.... 상으로 너 왜 개발 제대로 안하는지 증명해서 수정하고 보완하고 누락방지해» 가
status·skipped_non_exec 로 기록됐다 (.claude/logs/ledger-raw.jsonl 12-23 13:06:04) → Stop 원장 게이트가 이 지시를 추적하지 못함."""
import importlib.util
from pathlib import Path

P = Path(__file__).resolve().parents[2] / "hooks" / "prompt" / "ledger_auto_register.py"


def _m():
    spec = importlib.util.spec_from_file_location("lar_imp_20261223", P)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_short_imperative_with_why_is_execute():
    m = _m()
    t = "너 제대로 개발 안하고있어.... 상으로 너 왜 개발 제대로 안하는지 증명해서 수정하고 보완하고 누락방지해"
    assert m._classify(t) == "execute"


def test_hara_go_ending_is_execute():
    m = _m()
    assert m._classify("그거 설계하라고") == "execute"


def test_variants_execute():
    m = _m()
    for t in ("왜 안 되는지 찾아서 고쳐", "몇 개 빠졌는지 보고 전부 보완해", "상태 보고 개발해줘"):
        assert m._classify(t) == "execute", t


def test_counterexamples_unchanged():
    m = _m()
    assert m._classify("왜 수정 안 했어") == "status"          # 질문 (명령형 끝 아님)
    assert m._classify("개발 그만해") == "cancel"               # 끝이 취소
    assert m._classify("수정하지 마") == "cancel"
    assert m._classify("자기개선 안해?") != "execute"           # 물음표 = 질문
    assert m._classify("몇개야 agent?") != "execute"
    assert m._classify("지금 뭐하는거야?") != "execute"
    assert m._classify("현황 보여줘") == "status"
