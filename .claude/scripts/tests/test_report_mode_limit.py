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


def test_complaint_or_question_about_stopping_is_not_stop_20261221():
    """12-21 실측: «왜 멈춰 할게 많을텐데..» 가 stop 으로 판정돼 세션 열린 요청 27건에 퍼짐 → Stop 게이트가 독립 후보를 안 봄."""
    for t in ("왜 멈춰 할게 많을텐데..", "왜 멈춰?", "자꾸 멈춰", "또 중단해?", "멈춰?", "왜자꾸 개발을 멈추는거야 짱나게"):
        assert rl.detect_report_mode(t) != "stop", t
    for t in ("멈춰", "그만해", "작업 중단해", "stop"):
        assert rl.detect_report_mode(t) == "stop", t


def test_explicit_continue_clears_only_stop_20261221():
    for t in ("멈추지 말라고", "계속 돌아야해 375끝날대까지 개발은", "동적으로 계속 확인하고 개발해",
              "종결못해도 다른것도 개발은해야해", "게이트 돌면서 왜 개발안해?"):
        assert rl.detect_report_mode(t) == "continue", t
    assert rl.detect_report_mode("개발 계속하지 말고 멈춰") == "stop"     # 부정된 «계속» 은 이어가라는 말 아님
    data = {"requests": [{"id": "R1", "session_id": "s", "status": "pending", "report_mode": "stop"},
                         {"id": "R2", "session_id": "s", "status": "pending", "report_mode": "each"},
                         {"id": "R3", "session_id": "o", "status": "pending", "report_mode": "stop"}]}
    new = {"id": "R4", "session_id": "s"}
    assert rl.apply_report_mode(data, new, "continue") == ["R1"]
    r1, r2, r3 = data["requests"]
    assert "report_mode" not in r1 and r1["report_mode_by"] == "R4"
    assert r2["report_mode"] == "each" and r3["report_mode"] == "stop" and "report_mode" not in new
