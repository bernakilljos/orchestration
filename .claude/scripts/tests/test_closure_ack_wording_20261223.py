"""12-23: 보고 줄의 «(부분) 인정해 주세요»·«인정 요청» 도 명시 판정 요청(판정 대기) — R375 9~11차 보고 문구가 빠져
판정 대기 key(8f39808f·37432fa8)가 실행 후보로 다시 배정되던 것 (중복 개발). 부정(«인정 요청 아님») 은 제외 유지."""
import importlib.util
import os
from pathlib import Path

SRC = Path(os.environ.get("ORCH_TEST_RL_SRC") or Path(__file__).resolve().parents[1] / "request-ledger.py")
spec = importlib.util.spec_from_file_location("rl_ack", SRC)
rl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rl)


def test_partial_ack_request_counts_as_closure_request():
    lines = ["| 8f39808fe09f628e | 토큰 실측 | 부분 인정해 주세요 (유형 4 토큰 축) |",
             "37432fa824ed2bbe FTS 축 인정 요청"]
    st = rl._closure_state_lines(lines)
    assert st["8f39808f"] == (1, True) and st["37432fa8"] == (2, True)


def test_existing_closure_wording_unchanged():
    st = rl._closure_state_lines(["a1b2c3d4e5f60718 종결해 주세요", "b1b2c3d4e5f60718 부분 종결해 주세요",
                                   "c1b2c3d4e5f60718 종결 요청 아님", "d1b2c3d4e5f60718 진행 중 — 종결 요청"])
    assert st["a1b2c3d4"][1] and st["b1b2c3d4"][1] and not st["c1b2c3d4"][1] and not st["d1b2c3d4"][1]


def test_ack_negation_is_not_request():
    st = rl._closure_state_lines(["e1b2c3d4e5f60718 인정 요청 아님 — 미착수"])
    assert st["e1b2c3d4"] == (1, False)
