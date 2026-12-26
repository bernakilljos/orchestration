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


def test_82_request_line_without_key_binds_to_section_heading_key():
    # 12-27 영역2 2-1: R375.md 9042(제목 key)·9055(요청 줄 key 없음) 형식
    st = _m()._closure_state_lines(["### 12-23 a1b2c3d4e5f60718 — 기준 연결", "", "| 기준 | 판단 |",
                                    "요청: 기준 연결 범위 부분 인정해 주세요 (유형 2) · 전체 종결 요청 아님.",
                                    "### 12-23 정정 — 다른 절", "요청: 종결해 주세요"])
    assert st.get("a1b2c3d4") == (4, True)


def test_82_whole_scope_negation_alone_stays_negative():
    assert _state("전체 종결 요청 아님") == (1, False)
    assert _state("부분 종결해 주세요 · 전체 종결 요청 아님") == (1, True)


def test_82_section_without_key_heading_binds_nothing():
    st = _m()._closure_state_lines(["### 정정", "요청: 종결해 주세요"])
    assert st == {}


H83 = "### 12-27 a1b2c3d4e5f60718 — 절"


def test_83_body_status_of_other_items_does_not_override_request():
    """83차 #5: 요청 뒤 같은 절 본문 표의 «진행 중»·«미착수»(다른 항목 상태)가 요청을 부정으로 덮던 것."""
    m = _m()
    assert m._closure_state_lines([H83, "요청: 종결해 주세요 (유형 1)", "| 다른 시험 | 진행 중 |", "| 다음 차수 | 미착수 |"]) == {"a1b2c3d4": (2, True)}


def test_83_aggregate_sentence_is_not_request():
    """83차 #6: «이번 종결 요청 0»·«이 보고는 종결 요청이며» 같은 집계·설명 문장이 제목 key 의 요청으로 묶이던 것."""
    m = _m()
    assert m._closure_state_lines([H83, "이번 종결 요청 0 · 부분 종결 요청 1"]) == {}
    assert m._closure_state_lines([H83, "이 보고는 종결 요청이며 done 조작 없음"]) == {}


def test_83_code_comment_and_keyless_subheading_keep_section():
    """83차 #7: 코드 블록 안 «# 주석»·key 없는 더 깊은 하위 제목이 절 key 묶음을 비우던 것 · 같은 단계 key 없는 제목은 절을 끊는다."""
    m = _m()
    assert m._closure_state_lines([H83, "```bash", "# 재현 명령", "```", "요청: 부분 인정해 주세요 · 전체 종결 요청 아님."]) == {"a1b2c3d4": (5, True)}
    assert m._closure_state_lines([H83, "#### 근거", "요청: 종결해 주세요"]) == {"a1b2c3d4": (3, True)}
    assert m._closure_state_lines([H83, "### 다음 절", "요청: 종결해 주세요"]) == {}


def test_83_item_id_judge_request_counts_as_answered(tmp_path):
    """12-27: 요청서 항목(R375#5)은 key 가 없어 판정 대기 예외가 빠져 보류 상한에 걸리던 것 — 보고서의 마지막 언급이 판정 요청이면 답변 완료."""
    m = _m()
    rep = tmp_path / ".ai-collab" / "reports"
    rep.mkdir(parents=True)
    (rep / "R9.md").write_text("- R9#5 측정 시작\n판정 요청: R9#5 = 부분 인정해 주세요 (유형 2)\n- R9#50 진행 중\n- R9#6 진행 중\n", encoding="utf-8")
    m.ROOT = tmp_path
    assert m._item_judge_requested("R9", "R9#5") is True
    assert m._item_judge_requested("R9", "R9#50") is False      # 앞 번호에 묶이지 않음
    assert m._item_judge_requested("R9", "R9#6") is False       # 마지막 언급이 판정 요청 아님
    assert m._item_judge_requested("R8", "R8#1") is False       # 보고서 없음


def test_84_type_judge_request_same_line():
    """84차: 8유형 판정 요청(«외부 차단 판정해 주세요») 도 명시 판정 요청."""
    assert _m()._closure_state_lines(["| a1b2c3d4e5f60718 | N4 | in-progress | 외부 차단 판정해 주세요 | 6 |"]).get("a1b2c3d4") == (1, True)


def test_84_type_judge_request_keyless_under_heading():
    assert _m()._closure_state_lines(["### a1b2c3d4 창 계측", "요청: 외부 차단 판정해 주세요 (유형 6)"]).get("a1b2c3d4") == (2, True)


def test_86_request_with_other_judge_negation_stays_positive():
    """86차 #1: 부정식에 «판정» 을 넣으면 같은 줄 긍정 요청이 뒤집히던 회귀."""
    assert _m()._closure_state_lines(["a1b2c3d4e5f60718 종결해 주세요 (외부 판정 요청 없음)"]).get("a1b2c3d4") == (1, True)


def test_86_judge_aggregate_and_quote_not_request():
    """86차 #4·#5: «판정해 주세요 0건» 집계 · «> …» 리뷰 인용 줄은 요청 아님."""
    assert _m()._closure_state_lines(["a1b2c3d4e5f60718 판정해 주세요 0건"]).get("a1b2c3d4") is None
    assert _m()._closure_state_lines(["### a1b2c3d4 절", "진행 중", "> 외부 차단 판정해 주세요"]).get("a1b2c3d4") is None
