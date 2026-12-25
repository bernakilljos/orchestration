"""unproven_failure: 사실 표기 [추정] 은 같은 문장에 실패·원인 낱말이 있을 때만 «원인 미확인» (12-26 R375 B14).

실측 오판 (12-25 18:08 설계 검증 중간 보고): 표 한 칸에 «worktree 생성 실패» 를 재현해 적고, 다른 문장의 곁 관찰
(«지운 뒤 하위 프로세스가 sessions.db 를 다시 만든 것으로 보임») 에 [추정] 을 붙였는데 «실패 원인 추정만» 으로 기록됐다.
[추정] 은 failure-mode 규칙상 어디에나 붙이는 표식이라 보고 전체 동시 출현만으로 세면 안 된다.
"""
import sys

import pytest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import real_repair_chain as rrc  # noqa: E402

CASE = ("| **D1** | retention.json:15-18 | ① 실제 폴더가 등록 없이 남은 상태 ② 같은 꼴 폴더에 worktree add 를 하면 rc 128 "
        "③ 그래서 같은 트리를 다시 게이트하면 :411 「worktree 생성 실패」로 rc 1 | 새 규칙은 -pub 만 덮습니다. "
        "[추정] 지운 뒤 남은 하위 프로세스가 sessions.db 를 다시 만든 것으로 보입니다 (journal 파일이 남아 있음). |\n"
        "| D2 | 근거 문장 | – | 정상 종료 경로에서 remove 가 폴더 자체를 못 지운 뒤 prune 만 된 흔적입니다 [추정]. |")


def test_side_observation_estimate_not_unproven():
    assert rrc.unproven_failure(CASE)["unproven"] is False


def test_estimate_in_failure_sentence_still_unproven():
    assert rrc.unproven_failure("시험 test_x 가 실패했습니다 [추정] 부하가 원인입니다.")["unproven"] is True


def test_estimate_with_cause_word_next_sentence_still_unproven():
    assert rrc.unproven_failure("test_x 실패. [추정] 원인은 디스크 부족입니다.")["unproven"] is True


def test_other_cause_patterns_unchanged():
    assert rrc.unproven_failure("기존 실패 test_y. 원인 미확인.")["unproven"] is True
    assert rrc.unproven_failure("test_z 실패 · 간헐적인 것으로 보임")["unproven"] is True


# 12-26 설계 검증 4차 D2: 실패 바로 다음 단위(문장·표 칸·목록 줄)의 [추정] 은 원인 추정이다
def test_estimate_in_table_cause_column_unproven():
    assert rrc.unproven_failure("| test_x | 실패 | [추정] 디스크 부족 |")["unproven"] is True


def test_estimate_in_next_sentence_unproven():
    assert rrc.unproven_failure("test_x 가 실패했다. [추정] 디스크 부족으로 보인다.")["unproven"] is True


def test_estimate_in_sub_list_line_unproven():
    assert rrc.unproven_failure("- test_x 실패\n  - [추정] 디스크 부족")["unproven"] is True


# 12-26 설계 검증 5차 D4: 표 상태 칸이 떨어져 있어도 · 목록 둘째 하위 줄이어도 원인 미확인
def test_estimate_in_distant_table_cell_and_deeper_sub_item_unproven():
    assert rrc.unproven_failure("| test_x | 실패 | 2.1s | [추정] 메모리 부족 |")["unproven"] is True
    assert rrc.unproven_failure("- test_x 실패\n  - 시각 03:00\n  - [추정] 메모리 부족")["unproven"] is True


# 12-26 설계 검증 5차 D5: 원인 낱말만 있는 곁 관찰 [추정] (다른 문단) 은 세지 않는다
def test_cause_word_only_side_observation_not_unproven():
    assert rrc.unproven_failure("test_x 실패.\n\n느린 이유 [추정] 은 디스크입니다.")["unproven"] is False
    assert rrc.unproven_failure("test_x 실패.\n\n다른 이야기. 이건 로그 회전 때문 [추정].")["unproven"] is False


@pytest.mark.parametrize("text", [
    "전부 통과 · 실패 0건. [추정] 부하 때문에 느렸음",
    "2300 passed, 0 failed. [추정] 캐시 탓",
    "실패 없음. [추정] 원인은 캐시",
    "failures: 0 · [추정] 디스크 탓",
])
def test_zero_failure_count_is_not_failure(text):
    """12-26 설계 검증 8차 D4: «실패 0건»·«0 failed»·«실패 없음» 을 실패로 세서 전부 통과 보고의 [추정] 곁 관찰을 원인 미확인으로 오판."""
    assert rrc.unproven_failure(text)["unproven"] is False


@pytest.mark.parametrize("text", [
    "10 failed. [추정] 부하 때문",
    "실패 10건 [추정] 부하",
    "실패 1건, 오류 0건. [추정] 원인은 디스크",
])
def test_nonzero_failure_count_still_failure(text):
    assert rrc.unproven_failure(text)["unproven"] is True


@pytest.mark.parametrize("text", ["시험 실패 영역", "실패 영향", "오류 영구 재발", "0건 실패 아님", "실패가 0이 아니다",
                                  "오류가 0이 아닌 1로 끝남", "실패 0.5%", "실패 0건 중 1건"])
def test_zero_like_words_do_not_hide_failure(text):
    """12차 F4: «영»(영역·영향·영구)·부정 꼬리(아님·아닌)·0 이 아닌 비율이 실패 낱말을 지웠다."""
    assert rrc._has_fail(text) is True


@pytest.mark.parametrize("text", ["FAIL 0", "PASS 12 FAIL 0.", "0 fail", "timeout 0건", "실패한 시험 없음", "실패 건수 0", "failed tests: 0"])
def test_more_zero_failure_forms_are_not_failure(text):
    """12차 F5: `FAIL 0`·`0 fail`·`timeout 0건`·문장 끝 마침표 꼴이 실패로 세졌다."""
    assert rrc._has_fail(text) is False


def test_zero_fail_with_side_estimate_not_unproven():
    assert rrc.unproven_failure("PASS 12 FAIL 0. 곁 관찰 [추정] 캐시 때문.")["unproven"] is False
    assert rrc.unproven_failure("시험 실패 영향 범위: 로그인. 원인은 미확인.")["unproven"] is True


# 13차 결함 2: «0 failures» 를 지운 뒤 같은 문장의 «2 errors» 는 실패로 남아야 한다
@pytest.mark.parametrize("text", ["0 failures but 2 errors", "= 0 failed, 2 errors in 1.2s =", "failed: 0, errors: 2", "1 error"])
def test_nonzero_errors_after_zero_failures_still_failure(text):
    assert rrc._has_fail(text) is True


def test_zero_failures_with_errors_and_unknown_cause_unproven():
    assert rrc.unproven_failure("0 failures but 2 errors. 원인 미확인 — 부하 탓.")["unproven"] is True


# 13차 결함 1: possessive 수량자·원자 그룹은 Python 3.11+ 전용 (pyproject requires-python >=3.10) — 모듈 import 가 3.10 에서 깨진다
def test_regex_has_no_311_only_syntax():
    import io
    import re as _re
    import tokenize
    src = Path(rrc.__file__).read_text(encoding="utf-8")
    bad = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.STRING and tok.string[:1] in "rR":
            body = _re.sub(r"\[(?:\\.|[^\]\\])*\]", "", tok.string)   # 문자 집합 안의 *+ 는 수량자가 아님
            if _re.search(r"(?<!\\)[?*+}]\+", body) or "(?>" in body:
                bad.append((tok.start[0], body[:60]))
    assert bad == []


# 12-26 설계 검증 14차 결함 1·2·8: 16진 오류 코드·«아닙니다»·«초과» 는 실패를 지우지 않는다
@pytest.mark.parametrize("text", ["오류 0xC0000135 발생", "Error 0x80070005", "실패 0건이 아닙니다", "실패가 0이 아닙니다", "실패 0건 초과"])
def test_hex_code_and_polite_negation_still_failure(text):
    assert rrc._has_fail(text)


def test_hex_error_code_with_unknown_cause_unproven():
    assert rrc.unproven_failure("오류 0xC0000135 발생. 원인 미확인")["unproven"]
    assert rrc.unproven_failure("Error 0x80070005. cause unknown")["unproven"]


# 14차 결함 4·5: «0 실패» 꼴과 파일 이름 속 error 는 실패 낱말이 아니다
@pytest.mark.parametrize("text", ["0 tests failed", "no failed tests", "실패한 항목 없음", "실패율 0%", "오류율 0%", "zero failures"])
def test_zero_failure_forms_round14_not_failure(text):
    assert not rrc._has_fail(text)


def test_zero_count_status_row_and_error_filename_not_unproven():
    assert not rrc.unproven_failure("| 실패 | 0 | [추정] 측정 잡음 |")["unproven"]
    assert not rrc.unproven_failure("error.log 회전 추가. [추정] 용량이 줄 것")["unproven"]
    assert rrc.unproven_failure("| 실패 | 2 | [추정] 측정 잡음 |")["unproven"]



@pytest.mark.parametrize("text,key,want", [
    ("| 실패 | 0 |\n\n간헐적 지연", "unproven", False),                      # 결함 5: 표 칸 0건
    ("실패 0은 아니다. 원인 미확인", "unproven", True),                       # 결함 6
    ("실패 0건은 아닙니다. 원인 미확인", "unproven", True),
    ("시험 1건 실패했습니다. 로그를 봤습니다. 원인은 [추정] 부하입니다.", "unproven", True),   # 결함 7 (회귀)
    ("error handling 경로를 정리했다. [추정] 성능 영향 없음", "unproven", False),   # 결함 8 (회귀)
    ("C:\\x\\error\\a 를 봤다", "fail", False),
    ("2 errors in 3.0s. 원인 미확인", "unproven", True),
    ("ERROR: boom. 원인 미확인", "unproven", True),
    ("실패율 0.0% · [추정] 무관", "fail", False),                             # 결함 9
    ("실패 00건 · 원인 미확인", "unproven", False),
    ("실패율 0.5%. 원인 미확인", "unproven", True),
    ("실패 0건 이상. 원인 미확인", "unproven", True),                         # 결함 10
    ("실패 0건 넘게 남음. 원인 미확인", "unproven", True),
    ("| a | 실패 |\n| [추정] 통과 | b |", "unproven", False),                 # 결함 11
])
def test_round15_counterexamples(text, key, want):
    """15차 설계 검증 결함 5~11."""
    assert rrc.unproven_failure(text)[key] is want, rrc.unproven_failure(text)


# 12-26 설계 검증 18차 D1: 원인 낱말 있는 표 행 [추정] 이 같은 문단 다른 표 행의 실패와 이어졌다 (표의 다른 행끼리는 잇지 않음)
@pytest.mark.parametrize("text,want", [
    ("| a | 실패 |\n| b | [추정] 캐시 때문 |", False),   # «부하 때문» 은 전체 글 핑계 문구(_UNP_CAUSE_RX)라 따로 잡힘
    ("| 시험 | 실패 |\n| 비고 | 원인은 [추정] 캐시 |", False),
    ("| a | 실패 [추정] 캐시 때문 |", True),                                  # 같은 행은 그대로
    ("시험 1건 실패했습니다.\n| 원인 | [추정] 캐시 때문 |", True),            # 표 밖 글의 실패는 그대로 잇는다
])
def test_round18_table_rows_not_linked(text, want):
    assert rrc.unproven_failure(text)["unproven"] is want
