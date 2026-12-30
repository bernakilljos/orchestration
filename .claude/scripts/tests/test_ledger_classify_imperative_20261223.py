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


def test_linking_ending_is_execute():
    """12-31: ledger-raw 9238·9239 행 등 실제 문구 — 이어 말하는 꼴로 끝난 지시가 원장에 안 올라갔다."""
    m = _m()
    for t in ("15건도 종결부탁하고", "chatgpt지시서도 얼로 확인해서 해결하고", "push하고", "전파하고", "10분마다 3개 하고",
              "판정도 올렸으니 확인해서 올려주고", "종결 지시서좀 보고 원장에 반영하고", "지금 긴급 지시서 확인해봐 결함 수정도하고",
              "나머지 건도 종결 부탁해", "이것도 종결 부탁드립니다."):
        assert m._classify(t) == "execute", t


def test_linking_ending_counterexamples():
    m = _m()
    for t in ("이거 우선 중지하고", "실험은 잠깐 보류하고", "그건 그만하고", "그건 아직 못하고", "아까 된다고 하고",
              "왜 자꾸 멈추고 이상하게 하고", "뭐 하고", "push하고?", "서버가 두 개고"):
        assert m._classify(t) != "execute", t
