"""R375 ccbeb1aa (402f0735 검토 3항): 사용자 결정문이 아닌데 user_accepted 로 받아들여지던 꼴 3가지.
  ① «로그를 뺀 나머지 종결» — 제외한 기준 «로그» 가 닫힘  ② «(예시) <key> 결정: 종결» — 예시 줄이 결정으로 읽힘
  ③ 공백 4칸 들여쓴 코드 줄 «<key> 결정: 종결»
정상 «- <key> 결정: 종결» · 목록 안에 들여쓴 정상 결정은 유지.
옛 판 역검증: ACR_SCRIPT_UNDER_TEST=<옛 판 경로> (단위 시험만 적용)."""
import sys
import time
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


@pytest.mark.parametrize("w", [*_SAMPLE, "검토 중", "N2 샘플", "사용자 결정 견본", "이 줄은 결정문을 적는 방법을 길게 설명하는"])
def test_unknown_bare_words_before_key_are_not_a_decision(w):
    """12-29: 괄호도 콜론도 없이 붙은 말(«- 샘플 <key> 결정: 종결»)은 표지로 보지 않아 결정으로 받아들여졌다."""
    m = _acr()
    forms = [f"- {w} {K} 결정: 종결", f"{w} `{K}` 결정: 종결", f"1. {w} {K} 종결", f"- [x] {w} {K} 화면 개선 결정: 종결", f"- {w} {K} 범위 제외", f"- {w} {K}를 종결", f"- {w} {K}의 결정: 종결"]
    assert [f for f in forms if m._scope_closure_affirmed(m._strip_quotes(f))] == []


@pytest.mark.parametrize("line", [f"- N2 {K} 결정: 종결", f"- 사용자 결정 {K} 결정: 종결", f"- 기존 `{K}` 종결", f"- R375@{K} 결정: 종결",
                                  f"- 화면은 확인함. {K} 결정: 종결"])
def test_known_bare_words_before_key_still_a_decision(line):
    m = _acr()
    assert m._scope_closure_affirmed(m._strip_quotes(line)) is True


@pytest.mark.parametrize("line", [f"- 키워드설명 {K} 결정: 종결", f"- 결정형식 {K} 결정: 종결", f"- 대상아님 {K} 결정: 종결", f"- P1작성법 {K} 결정: 종결", f"- P10작성법 {K} 결정: 종결", f"- 12번형식 {K} 결정: 종결", f"- 범위외 {K} 결정: 종결", f"- 승인거절 {K} 결정: 종결", f"- N2표본 {K} 결정: 종결", f"- 승인되지않음 {K} 결정: 종결", f"- {K} 결정: 종결 (샘플 문구임)", f"- 승인불가 {K} 결정: 종결", f"- 사용자미승인 {K} 결정: 종결", f"- 범위밖 {K} 결정: 종결", f"- 종결미정 {K} 결정: 종결", f"- 1차검토 {K} 결정: 종결", f"- 사용자 거절. {K} 결정: 종결", f"- {K} 결정: 종결 (거절)", f"- {K} 결정: 종결 (사용자 반려) (12-28)", f"- {K} 결정: 종결 (이건 샘플)", f"- {K} 결정: 종결 (거절 처리)", f"- {K} 결정: 종결 · 거절됨", f"- {K} 결정: 종결 (불채택)", f"- {K} 결정: 종결 (rejected)", f"- {K} 결정: 종결 (아직 안 정함)", f"- {K} 결정: 종결 (사용자 거절함, 12-29)", f"- {K} 형식 설명 결정: 종결", f"- {K} 결정: 종결 · 보류", f"- {K} 종결 (철회)",
                                  f"| 낱말모름 | {K} | 결정: 종결 |", f"낱말모름. {K} 결정: 종결", f"아래는 샘플이다. {K} 결정: 종결",
                                  f"- {K} 결정: 종결 · 견본", f"{K} 은 견본이며 결정: 종결", f"| 견본 문서 | {K} | 결정: 종결 |", f"| {K} | 결정: 종결 | 샘플 |",
                                  f"- 샘플. {K} 결정: 종결", f"- 샘플 · {K} 결정: 종결", f"| 견본 | {K} 결정: 종결 |", f"- 검토 중; {K} 결정: 종결", f"- {K} 견본 결정: 종결",
                                  f"- {K} (검토 중) 종결", f"- 결정예시 {K} 결정: 종결", f"- 1번샘플 {K} 결정: 종결", f"- A안견본 {K} 결정: 종결", "- 샘플 0123abcd 결정: 종결",
                                  f"- 샘플 {K.upper()} 결정: 종결",
                                  f"- 낱말모름 0123abcd {K} 결정: 종결", f"- 테스트. {K} 결정: 종결", f"| 보기 | {K} 결정: 종결 |", f"- {K} 의 견본 결정: 종결", "- 샘플 12345678 결정: 종결"])
def test_separated_or_attached_sample_words_are_not_a_decision(line):
    """12-29: 표지와 key 사이의 마침표·칸 구분, key 뒤 표지, 아는 낱말로 시작하는 표지, 짧은·대문자 key 는 결정으로 받아들여졌다."""
    m = _acr()
    assert m._scope_closure_affirmed(m._strip_quotes(line)) is False


@pytest.mark.parametrize("line", [f"- 결정사항 {K} 결정: 종결", f"- 사용자 직접 결정 {K} 결정: 종결", f"- USER-DECISION {K} 결정: 종결", f"- 잔여 {K} 결정: 종결", f"- 입력 거부. {K} 결정: 종결", f"- {K} 결정: 종결 (반려 이력 없음)", f"- 1번 {K} 결정: 종결", f"- A2안 {K} 결정: 종결", f"- N12 {K} 결정: 종결", f"- 2026-12-29 {K} 결정: 종결", f"- R375 {K} 결정: 종결", f"- {K} 결정: 종결 (기술 PASS 아님)", f"| N2 | {K} | 결정: 종결 |", f"| {K} | 결정: 종결 | 샘플 화면 고침 |", f"- 화면은 확인함. {K} 결정: 종결",
                                  f"- {K} 가짜 완료 표시 차단 결정: 종결", f"- 샘플 화면의 표시 문구를 모두 고침. {K} 결정: 종결", f"- 20261229 {K} 결정: 종결", f"- 더미 데이터 제거. {K} 결정: 종결",
                                  "2. b31 마무리: b14ada78, a4ca50f0 종결."])
def test_sample_words_inside_a_description_keep_the_decision(line):
    m = _acr()
    assert m._scope_closure_affirmed(m._strip_quotes(line)) is True


def test_git_path_rejects_three_forms_and_keeps_normal(tmp_path):
    """실제 소비 경로: 원격 커밋의 USER-DECISION 절 → review-item-criterion user_accepted."""
    k, remote_commit, C = _setup(tmp_path)
    bad = {"excluded": f"- {k} 로그를 뺀 나머지 종결", "example": f"- (예시) {k} 결정: 종결",
           "code": f"형식은 다음과 같음\n\n    {k} 결정: 종결", "tab": f"형식\n\n\t{k} 결정: 종결",
           "sample": f"- (샘플) {k} 결정: 종결", "sample_tail": f"- {k} 결정: 종결 (샘플)", "bare": f"- 샘플 {k} 결정: 종결", "bare_review": f"- 검토 중 {k} 결정: 종결",
           "code_marker": f"형식\n\n    - {k} 결정: 종결", "code_in_list": f"- 형식\n\n      - {k} 결정: 종결"}
    got = {}
    for i, (n, body) in enumerate(bad.items()):
        sha = remote_commit(f"\n## USER-DECISION-B{i}\n\n{body}\n", n)
        got[n] = C(sha).returncode
    assert got == {n: 2 for n in bad}
    good = {"plain": f"- {k} 결정: 종결", "n2": f"- N2 {k} 결정: 종결", "s": f"- S 후보 {k} 결정: 종결", "nested": f"- 이번 결정\n    - {k} 결정: 종결"}
    for i, (n, body) in enumerate(good.items()):
        sha = remote_commit(f"\n## USER-DECISION-G{i}\n\n{body}\n", n)
        got[n] = C(sha).returncode
    assert {n: got[n] for n in good} == {"plain": 0, "n2": 0, "s": 0, "nested": 0}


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


@pytest.mark.parametrize("line, want", [(f"- {K} 로그 기준 수용", True), (f"- 사용자 결정 {K} 로그 기준 수용", True), (f"- 샘플 {K} 로그 기준 수용", False), (f"- 범위밖 {K} 로그 기준 수용", False), (f"- {K} 로그 기준 수용 (거절)", False), (f"- 샘플. {K} 로그 기준 수용", False), (f"- {K} 로그 기준 수용 (취소 버튼 문구는 유지)", True)])
def test_criterion_acceptance_uses_the_same_label_rule(line, want):
    assert _acr()._decision_section_names([line], K, {"로그"}, {"로그"}) is want


def test_long_line_with_many_ids_is_judged_quickly():
    m = _acr()
    t = time.perf_counter()
    m._unknown_label("- " + "52603ca4 " * 20000)
    assert time.perf_counter() - t < 5


@pytest.mark.parametrize("lead", ["사용자 결정(12-29)", "결정(사용자)", "최종 결정(12-29)", "사용자 확정(채팅)", "사용자 결정(2026-12-29):"])
def test_parenthesis_glued_to_a_known_label_keeps_the_decision(lead):
    assert _acr()._scope_closure_affirmed(f"- {lead} {K} 종결") is True


@pytest.mark.parametrize("note", ["표본 20건 회귀는 별도", "안정화 확인", "취소 버튼 문구는 유지", "폐기 대상 파일 정리됨", "무효 토큰 시험 통과", "거절 사유 없음", "사용자 거절 버튼 색 확인"])
def test_note_that_only_mentions_a_reject_word_keeps_the_decision(note):
    assert _acr()._scope_closure_affirmed(f"- {K} 결정: 종결 ({note})") is True


@pytest.mark.parametrize("tail", ["(반려 — 수정 후 재요청)", "(거절, 근거 없음)", "(승인 거절 — 수정 필요)", "(미승인, 해제 대기)", "(NOT approved)", "(거절 사유: 성능)", "· 거절 (12-29)"])
def test_rejection_with_a_following_reason_is_not_a_decision(tail):
    assert _acr()._scope_closure_affirmed(f"- {K} 결정: 종결 {tail}") is False


@pytest.mark.parametrize("word", ["거절", "불채택", "반려", "취소", "철회", "보류", "무효", "기각", "미승인", "미확정", "rejected"])
def test_reject_word_in_any_sentence_form_is_not_a_decision(word):
    """어미를 하나씩 허용하면 «거절합니다»·«취소 요청» 이 결정으로 샌다 → 거부가 기본이다."""
    m = _acr()
    forms = [p + word + e for p in ("", "사용자 ", "아직 ") for e in ("", "합니다", "되었습니다", "됐음", "입니다", " 상태임", " 건", "!", " 의사 밝힘", " 사항 있음", "해 주세요", " 요청", " by user", "이며 재검토", " — 수정 후", ", 근거 없음")]
    assert [f for f in forms if m._scope_closure_affirmed(f"- {K} 결정: 종결 ({f})")] == []


@pytest.mark.parametrize("note", ["반려 해소 필요", "거절 메시지 받음", "미승인 기능 포함", "반려 의견 해소 전", "거절 이유 삭제 요청", "반려 코드 수정 필요", "거절 해제 요청", "표본 3", "표본3 형식", "거절 사유 해소 안 됨", "반려 코드 수정 확인", "거절 해제 대기 확인", "취소 파일 복구 필요, 삭제", "반려 이력 없음 아님", "표본 1건", "표본 3건만 적음"])
def test_unresolved_rejection_in_the_note_is_not_a_decision(note):
    """거부 낱말이 물건을 꾸며도 괄호 끝이 끝난 일(유지·통과·없음·해소)이 아니면 미결이다."""
    assert _acr()._scope_closure_affirmed(f"- {K} 결정: 종결 ({note})") is False


# 20261229b
@pytest.mark.parametrize("line", ["승인 없음 {} 결정: 종결", "결정 없이 {} 종결", "{} 결정: 종결 (표본 1건 미달)", "{} 결정: 종결 (거절 파일 복구 실패 확인)", "{} 종결. 이 항목은 앞의 여러 시험을 모두 거친 뒤에 다시 살펴본 것임 (반려)"])
def test_missing_approval_or_distant_rejection_is_not_a_decision(line):
    assert _acr()._scope_closure_affirmed(line.format(K)) is False


@pytest.mark.parametrize("line", ["예외 없음 {} 결정: 종결", "{} 결정: 종결 (반려 이력 없음)"])
def test_none_word_about_something_else_keeps_the_decision(line):
    assert _acr()._scope_closure_affirmed(line.format(K)) is True


@pytest.mark.parametrize("word, bad", [("인정 (거절)", True), ("채택 (반려)", True), ("인정", False), ("채택", False)])
def test_rejection_after_accept_words_blocks_the_criterion(word, bad):
    part = f"{K} 로그 기준 {word}"
    assert _acr()._sampled_or_rejected(part, part) is bad


# 20261229c
@pytest.mark.parametrize("line", [f"승인 없음 {K[:8]} 결정: 종결", f"{K} 결정: 종결 (표본 1건 아직 미달)", f"{K} 결정: 종결 (표본 3건 불충분)", f"{K} 종결. 이 항목은 앞의 여러 시험을 모두 거친 뒤에 다시 살펴본 것임 (반려 — 재작업)"])
def test_short_key_and_reworded_shortage_are_not_a_decision(line):
    assert _acr()._scope_closure_affirmed(line) is False


# 20261229d
@pytest.mark.parametrize("line", [*(f"{K} 결정: 종결 ({x})" for x in ("표본 20건 전후 회귀 변동 없음", "표본 20건 오류 없음", "표본 3건 미달 해소")), f"지시 없이 진행한 e8e6b38d 확인. {K} 결정: 종결"])
def test_sample_count_with_a_good_result_keeps_the_decision(line):
    assert _acr()._scope_closure_affirmed(line) is True


def test_missing_approval_is_seen_behind_a_commit_number():
    assert _acr()._scope_closure_affirmed(f"b14ada78 반영 · 승인 없음 {K} 결정: 종결") is False
