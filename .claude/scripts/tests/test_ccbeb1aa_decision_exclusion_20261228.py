"""R375 ccbeb1aa (402f0735 검토 3항): 사용자 결정문이 아닌데 user_accepted 로 받아들여지던 꼴 3가지.
  ① «로그를 뺀 나머지 종결» — 제외한 기준 «로그» 가 닫힘  ② «(예시) <key> 결정: 종결» — 예시 줄이 결정으로 읽힘
  ③ 공백 4칸 들여쓴 코드 줄 «<key> 결정: 종결»
정상 «- <key> 결정: 종결» · 목록 안에 들여쓴 정상 결정은 유지.
옛 판 역검증: ACR_SCRIPT_UNDER_TEST=<옛 판 경로> (단위 시험만 적용)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_52603ca4_decision_subject_20261223 import K, KNOWN, NAMES, _acr, _units  # noqa: E402
from test_52603ca4_decision_unit_20261214 import _setup  # noqa: E402

_EXCLUDED = ["로그를 뺀 나머지 종결", "로그 기준을 뺀 나머지 종결", "로그 빼고 종결", "로그는 빼고 전체 종결", "로그 제외하고 종결",
             "로그를 제외한 나머지 기준 종결", "로그 외 나머지 종결", "로그 이외 종결", "로그 말고 나머지 종결", "로그만 남기고 종결",
             "로그와 명령을 뺀 나머지 종결", "모르는것을 뺀 나머지 종결"]
_KEPT = ["명령을 뺀 나머지 종결", "로그 기준 범위 제외", "결정: 범위 제외", "나머지 종결"]


@pytest.mark.parametrize("tail", _EXCLUDED)
def test_excluded_criterion_is_not_closed(tail):
    assert _units(_acr(), tail) == []


@pytest.mark.parametrize("tail", _KEPT)
def test_other_exclusion_and_plain_decisions_kept(tail):
    assert _units(_acr(), tail) != []


@pytest.mark.parametrize("line", [f"- (예시) {K} 결정: 종결", f"- 예시: {K} 결정: 종결", f"(예시) `{K}` 결정: 종결",
                                  f"- **예시**: {K} 결정: 종결", f"- [초안] {K} 결정: 종결", f"- {K} (예시) 설명 결정: 종결",
                                  f"- 예) {K} 결정: 종결"])
def test_example_marked_line_is_not_a_decision(line):
    m = _acr()
    assert m._scope_closure_affirmed(m._strip_quotes(line)) is False


_SAMPLE = ["샘플", "견본", "보기", "본보기", "예문", "예제", "템플릿", "양식", "서식", "형식", "모의", "가짜", "시험용", "참고용", "example", "Sample", "template", "dummy",
           "처음 보는 표지", "xyz"]                       # 마지막 둘 = 낱말 목록에 없는 표지도 거부되는지 (목록이 아니라 «아는 것만 허용»)


@pytest.mark.parametrize("w", _SAMPLE)
def test_unknown_label_before_key_is_not_a_decision(w):
    """ChatGPT a9ea0c67: «(샘플) <key> 결정: 종결» 처럼 예시가 아닌 다른 표지가 붙은 줄도 결정으로 받지 않는다."""
    m = _acr()
    forms = [f"- ({w}) {K} 결정: 종결", f"- (`{w}`) {K} 결정: 종결", f"- [{w}] `{K}` 결정: 종결", f"- **{w}** {K} 결정: 종결", f"({w}) {K} 종결"]
    forms += [f"- {w}: {K} 결정: 종결"] if " " not in w else []
    assert [f for f in forms if m._scope_closure_affirmed(m._strip_quotes(f))] == []


@pytest.mark.parametrize("w", ["샘플", "견본", "템플릿", "예시", "example", "모의"])
def test_sample_note_at_line_end_is_not_a_decision(w):
    m = _acr()
    assert m._scope_closure_affirmed(m._strip_quotes(f"- {K} 결정: 종결 ({w})")) is False


@pytest.mark.parametrize("line", [f"- **{K}** 결정: 종결", f"- [x] {K} 결정: 종결", f"- (사용자 결정) {K} 결정: 종결", f"- [P1] {K} 결정: 종결",
                                  f"- (1) {K} 결정: 종결", f"- 대표: {K} 결정: 종결", f"- {K} 결정: 종결 (샘플 20건 회귀는 별도)"])
def test_known_label_and_free_note_still_a_decision(line):
    m = _acr()
    assert m._scope_closure_affirmed(m._strip_quotes(line)) is True


@pytest.mark.parametrize("line", [f"- {K} 결정: 종결", f"- `{K}` 결정: 종결", f"1. {K} 결정: 종결 (기술 PASS 아님)",
                                  f"- S 후보 {K} 결정: 종결"])
def test_plain_decision_line_is_a_decision(line):
    m = _acr()
    assert m._scope_closure_affirmed(m._strip_quotes(line)) is True


def test_git_path_rejects_three_forms_and_keeps_normal(tmp_path):
    """실제 소비 경로: 원격 커밋의 USER-DECISION 절 → review-item-criterion user_accepted."""
    k, remote_commit, C = _setup(tmp_path)
    bad = {"excluded": f"- {k} 로그를 뺀 나머지 종결", "example": f"- (예시) {k} 결정: 종결",
           "code": f"형식은 다음과 같음\n\n    {k} 결정: 종결", "tab": f"형식\n\n\t{k} 결정: 종결",
           "sample": f"- (샘플) {k} 결정: 종결", "sample_tail": f"- {k} 결정: 종결 (샘플)",
           "code_marker": f"형식\n\n    - {k} 결정: 종결", "code_in_list": f"- 형식\n\n      - {k} 결정: 종결"}
    got = {}
    for i, (n, body) in enumerate(bad.items()):
        sha = remote_commit(f"\n## USER-DECISION-B{i}\n\n{body}\n", n)
        got[n] = C(sha).returncode
    assert got == {n: 2 for n in bad}
    good = {"plain": f"- {k} 결정: 종결", "nested": f"- 이번 결정\n    - {k} 결정: 종결"}
    for i, (n, body) in enumerate(good.items()):
        sha = remote_commit(f"\n## USER-DECISION-G{i}\n\n{body}\n", n)
        got[n] = C(sha).returncode
    assert {n: got[n] for n in good} == {"plain": 0, "nested": 0}


# ── 12-28 설계 검증 결함 6·7·8 ──
@pytest.mark.parametrize("tail", ["로그를 제외하며 종결", "로그를 제외하여 종결", "로그 제외, 나머지 종결", "나머지 종결(로그 제외)", "나머지 종결 (로그는 빼고)",
                                  "로그가 빠진 나머지 종결", "로그 아닌 나머지 종결", "로그를 빼서 종결", "로그 미포함 종결", "로그 제외 후 종결", "로그는 제외하되 나머지 종결"])
def test_more_exclusion_forms_not_closed(tail):
    assert _units(_acr(), tail) == []


@pytest.mark.parametrize("tail", ["예외 없이 종결", "의외로 문제 없어 종결", "해외 결제 자료 확인 종결", "국외 자료 확인 종결", "범위 제외"])
def test_words_containing_exclusion_letters_are_not_exclusions(tail):
    assert _acr()._excludes_requested(tail, {"로그"}, {"로그", "명령"}) is False


@pytest.mark.parametrize("line", [f"- (예) {K} 결정: 종결", f"- 예시 {K} 결정: 종결", f"- (예: 형식) {K} 결정: 종결", f"- (작성 예시) {K} 결정: 종결",
                                  f"- 작성 예시: {K} 결정: 종결", f"- 예시 - {K} 결정: 종결", f"- <예시> {K} 결정: 종결", f"- e.g. {K} 결정: 종결",
                                  f"- [ ] 예시: {K} 결정: 종결", f"| 예시 | {K} 결정: 종결", f"- (예시임) {K} 결정: 종결", f"- (예시) {K} 종결",
                                  f"- 예시: {K} 종결"])
def test_more_example_forms_are_not_decisions(line):
    m = _acr()
    assert m._scope_closure_affirmed(m._strip_quotes(line)) is False


@pytest.mark.parametrize("line", [f"- 예외 없음 {K} 결정: 종결", f"- 예정대로 {K} 결정: 종결", f"- {K} 종결"])
def test_words_starting_like_example_kept(line):
    m = _acr()
    assert m._scope_closure_affirmed(m._strip_quotes(line)) is True


def test_wrapped_paragraph_lines_are_not_code(tmp_path):
    """앞줄에 이어진 들여쓴 줄은 Markdown 에서 본문이다 (빈 줄 뒤 들여쓰기만 코드)."""
    k, remote_commit, C = _setup(tmp_path)
    body = {"continuation": f"- 이번 결정:\n    {k} 결정: 종결", "wrapped_item": f"- 긴 항목\n이어지는 줄\n    - {k} 결정: 종결",
            "blank_nested": f"- 이번 결정\n\n    - {k} 결정: 종결"}
    got = {}
    for i, (n, b) in enumerate(body.items()):
        got[n] = C(remote_commit(f"\n## USER-DECISION-W{i}\n\n{b}\n", n)).returncode
    bad = {"after_blank": f"- 형식은 다음과 같음\n\n형식\n\n    {k} 결정: 종결", "after_heading": f"- a\n# x\n    {k} 결정: 종결"}
    for i, (n, b) in enumerate(bad.items()):
        got[n] = C(remote_commit(f"\n## USER-DECISION-V{i}\n\n{b}\n", n)).returncode
    assert got == {"continuation": 0, "wrapped_item": 0, "blank_nested": 0, "after_blank": 2, "after_heading": 2}


@pytest.mark.timing
def test_long_whitespace_stays_fast():
    import time
    t0 = time.perf_counter()
    _acr()._excludes_requested("로그" + " " * 20000 + "x", {"로그"}, {"로그"})
    assert time.perf_counter() - t0 < 1.0
