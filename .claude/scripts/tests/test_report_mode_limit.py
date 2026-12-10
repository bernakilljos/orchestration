"""12-10: 작업량 제한 지시(토큰 아껴·한두 개만)도 멈춤으로 판정 — 병렬 진행 알림 반복 방지."""
import importlib.util
from pathlib import Path

_p = Path(__file__).resolve().parents[1] / "request-ledger.py"
_spec = importlib.util.spec_from_file_location("request_ledger_rm", _p)
rl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rl)


def test_limit_phrases_stop():
    for t in ("한두개만만 하자... 토큰아껴써야해서", "토큰을 아껴 써야 해", "두 개만 하고 끝", "여기까지만 해"):
        assert rl.detect_report_mode(t) == "stop", t


def test_negated_continue_still_stops_but_negated_stop_continues():
    """64d9352c: 부정된 «계속·진행» 은 이어가라는 말이 아님 · «멈추지 말고» 처럼 멈춤을 부정하면 이어감."""
    for t in ("나머지는 진행하지 말고 여기까지만", "계속하지 말고 한두 개만 하자", "토큰 아껴야 하니 더 진행하지 마",
              "한두 개만 하자 나머지는 내일", "전부 하지 말고 두 개만 하고 끝"):
        assert rl.detect_report_mode(t) == "stop", t
    for t in ("멈추지 말고 토큰 아껴서 계속 진행해", "토큰 아껴 쓰되 중단하지 말고 나머지도 해줘", "여기까지만 확인하지 말고 전부 진행해"):
        assert rl.detect_report_mode(t) != "stop", t


def test_unrelated_not_stop():
    for t in ("R375 이어서 해줘", "한 개씩 보고해", "토큰 사용량 보여줘", "하나만 고쳐서 다 끝내",
              "버튼 한 개만 해줘", "이 화면 두 개만 하고 나머지는 계속해", "여기까지만 읽고 나머지 진행해",
              "그만 하자는 말이 아니라 계속해", "토큰 아껴서 계속 진행해"):
        assert rl.detect_report_mode(t) != "stop", t
    assert rl.detect_report_mode("전부 끝내고 마지막에 한 번 보고") == "final_once"
