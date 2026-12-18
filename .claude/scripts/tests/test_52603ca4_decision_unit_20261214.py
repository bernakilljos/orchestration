"""R375 52603ca4 (d4e88063 판정): USER-DECISION 수용 근거 = 같은 결정 단위(한 줄의 한 구절)에
이 key·이 기준 이름·긍정 수용 표현이 함께 있고 부정·다른 key 가 없을 때만. 코드펜스·인용 안은 무시.
종전 `_decision_section_names` 는 절 안 어디든 key 접두와 기준 이름이 있으면 참 → 아래 반례가 통과했다."""
import subprocess as sp
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r325_ai_collab import _origin, _repo, _run  # noqa: E402
from test_review_queue_r375 import _key, _lines, _review  # noqa: E402


def _setup(tmp_path):
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    _review(r, "R9502", "changes_requested", "# 검토\n\n## 2차 독립 검토\n- P1 상세 로그를 포함한 종결 증거 제출\n")
    k = _key(_lines(r)[0])
    rv = other / ".ai-collab" / "reviews" / "R9502.md"
    rv.parent.mkdir(parents=True, exist_ok=True)

    def remote_commit(body, msg):
        rv.write_text((rv.read_text(encoding="utf-8") if rv.exists() else "") + body, encoding="utf-8")
        sp.run(["git", "-C", str(other), "add", "-A"], check=True)
        sp.run(["git", "-C", str(other), "commit", "-qm", msg], check=True)
        sp.run(["git", "-C", str(other), "push", "-q", "origin", "main"], check=True)
        sp.run(["git", "-C", str(r), "fetch", "-q", "origin"], check=True)
        return sp.run(["git", "-C", str(other), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()

    assert _run(r, "review-item-criteria-required", "R9502", k, "명령,로그", "--evidence", "원문").returncode == 0
    C = lambda sha: _run(r, "review-item-criterion", "R9502", k, "로그", "user_accepted", "--evidence", f"결정 {sha[:8]}")
    return k, remote_commit, C


def test_decision_counterexamples_rejected(tmp_path):
    k, remote_commit, C = _setup(tmp_path)
    cases = {
        "negation": f"\n## USER-DECISION-N\n- {k[:12]} 로그 기준 수용 금지\n",
        "negation_heading": f"\n## USER-DECISION-N2 — {k[:12]} 로그 기준은 수용하지 않음\n",
        "fence_heading": f"\n## 일반 메모\n```\n## USER-DECISION-F\n{k[:12]} 로그 기준 종결 인정\n```\n",
        "fence_body": f"\n## USER-DECISION-FB\n```text\n{k[:12]} 로그 기준 종결 인정\n```\n",
        "quote": f"\n## USER-DECISION-Q\n> {k[:12]} 로그 기준 종결 인정\n",
        "multi_key_mix": f"\n## USER-DECISION-M\n- {k[:12]} 명령 기준 검토 · ffffffffaaaa 로그 기준 종결 인정\n",
        "no_accept_word": f"\n## USER-DECISION-W\n- {k[:12]} 로그 기준 언급만\n",
    }
    accepted = []
    for name, body in cases.items():
        sha = remote_commit(body, name)
        if C(sha).returncode != 2:
            accepted.append(name)
    assert accepted == []


def test_legit_affirmative_decision_still_accepted(tmp_path):
    k, remote_commit, C = _setup(tmp_path)
    sha = remote_commit(f"\n## USER-DECISION-R9502 — {k[:12]} 로그 기준은 요약 증거로 종결 인정\n", "legit")
    assert C(sha).returncode == 0


def test_54dc_open_fence_from_earlier_commit_rejected(tmp_path):
    """54dc28f8 판정: 이전 커밋이 연 코드펜스 안에 나중에 추가한 USER-DECISION = 전체 파일 문맥으로 펜스 안 → 거부."""
    k, remote_commit, C = _setup(tmp_path)
    remote_commit("\n## 일반 메모\n```text\n예시 시작\n", "open-fence")
    sha = remote_commit(f"\n## USER-DECISION-OF\n- {k[:12]} 로그 기준 종결 인정\n", "inside-open-fence")
    assert C(sha).returncode == 2


def test_54dc_substring_name_and_quote_rejected(tmp_path):
    """54dc28f8 판정: 기준 이름 substring(로그→로그인) · 같은 구절 안 인용 문자열 = 결정 아님."""
    k, remote_commit, C = _setup(tmp_path)
    bad = {
        "substring": f"\n## USER-DECISION-S\n- {k[:12]} 로그인 기준 종결 인정\n",
        "dq_quote": f"\n## USER-DECISION-DQ\n- 참고 원문 \"{k[:12]} 로그 기준 종결 인정\" 은 제안일 뿐\n",
        "bt_quote": f"\n## USER-DECISION-BT\n- 예시 `{k[:12]} 로그 기준 종결 인정` 형식\n",
    }
    accepted = [n for n, b in bad.items() if C(remote_commit(b, n)).returncode != 2]
    assert accepted == []


def test_54dc_particle_after_name_still_accepted(tmp_path):
    """조사가 붙은 정상 결정(로그는·로그를)은 계속 수용."""
    k, remote_commit, C = _setup(tmp_path)
    sha = remote_commit(f"\n## USER-DECISION-P\n- {k[:12]} 로그를 요약 증거로 종결 인정\n", "particle")
    assert C(sha).returncode == 0


def test_8701_quote_with_key_outside_and_prefix_word_rejected(tmp_path):
    """8701ada5 판정: key 는 인용 밖·수용 표현은 인용 안 = 결정 아님 · 기준명 뒤 한글이 조사가 아닌 단어(로그이력) = 다른 기준."""
    k, remote_commit, C = _setup(tmp_path)
    bad = {
        "quote_accept_only": f"\n## USER-DECISION-QA\n- {k[:12]} 로그 기준 \"종결 인정\" 이라는 제안 문구\n",
        "prefix_word": f"\n## USER-DECISION-PW\n- {k[:12]} 로그이력 기준 종결 인정\n",
    }
    accepted = [n for n, b in bad.items() if C(remote_commit(b, n)).returncode != 2]
    assert accepted == []


def test_42bf_full_key_closure_quoted_rejected_and_plain_accepted(tmp_path):
    """42bff423 판정: key 전체 종결 분기(_scope_closure_affirmed)도 인용 제거 뒤 판정 — 전체 16자리 key + 인용된 종결 표현만 = 거부 ·
    인용 없는 명시 결정(결정: 종결)은 계속 수용."""
    k, remote_commit, C = _setup(tmp_path)
    for name, body in {"dq": f"\n## USER-DECISION-KQ\n- {k} 참고 \"범위 종결\" 문구\n",
                       "bt": f"\n## USER-DECISION-KB\n- {k} 예시 `결정: 종결`\n"}.items():
        assert C(remote_commit(body, name)).returncode == 2, name
    assert C(remote_commit(f"\n## USER-DECISION-KOK\n- {k} 결정: 종결\n", "ok")).returncode == 0


def test_72fb_full_key_closure_needs_same_clause_single_key(tmp_path):
    """72fb626b 판정: 전체 종결 분기도 같은 결정 단위(구절)에 이 key 와 종결 표현 · 다른 16진 key 혼합 거부 ·
    «대상KEY 참고; 다른KEY 결정: 종결» = 거부 · 정상 백틱 식별자 결정은 유지."""
    k, remote_commit, C = _setup(tmp_path)
    other = "fedcba9876543210"
    for name, body in {"mixed_clause": f"\n## USER-DECISION-MX\n- {k} 참고; {other} 결정: 종결\n",
                       "same_clause_two_keys": f"\n## USER-DECISION-MY\n- {k} {other} 범위 종결\n"}.items():
        assert C(remote_commit(body, name)).returncode == 2, name
    assert C(remote_commit(f"\n## USER-DECISION-OK2\n- N3 `{k}`: 범위 종결\n", "ok")).returncode == 0


def test_6a0d_decision_for_another_criterion_does_not_spread(tmp_path):
    """6a0dbded 판정: 전체 key 한 줄에 다른 기준을 지목한 결정 = 그 기준만 · 요청한 «로그» 는 거부. 전체 결정 형태는 계속 수용."""
    k, remote_commit, C = _setup(tmp_path)
    for name, body in {"unlisted": f"\n## USER-DECISION-A\n- {k} 화면 기준 범위 제외\n",
                       "registered": f"\n## USER-DECISION-B\n- {k} 명령 범위 제외.\n",
                       "field": f"\n## USER-DECISION-C\n- {k} 화면 기준: 결정: 범위 제외\n"}.items():
        assert C(remote_commit(body, name)).returncode == 2, name
    assert C(remote_commit(f"\n## USER-DECISION-D\n- {k} 남은 기준 전체 범위 종결\n", "whole")).returncode == 0


def _acr():
    import importlib.util
    p = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
    spec = importlib.util.spec_from_file_location("acr_0f0b", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_0f0b7422_question_request_condition_not_decision():
    """0f0b7422 독립 검토: 긍정 표현(종결·수용)이 있어도 질문·확인/검토 요청·조건·계획이면 결정 아님 · 정상 결정은 그대로."""
    m = _acr()
    k = "52603ca4aaaabbbb"
    rejected = [
        "결정: 종결 여부 확인", "결정: 종결할지 검토", "결정: 범위 종결?", "결정: 종결 검토 요청",
        "결정: 테스트 통과하면 종결", "결정: 증거 제출 후 종결", "결정: 조건부 종결", "결정: 종결 예정",
        "범위 종결 여부 확인 바람", "범위 종결 판정 요청", "범위 종결 고려",
    ]
    for t in rejected:
        assert not m._scope_closure_affirmed(t), t
        assert not m._decision_section_names([f"{k[:12]} 로그 기준 {t}"], k, {"로그"}), t
    accepted = ["결정: 종결", "결정=범위 제외", "N3 `52603ca4aaaabbbb`: 범위 종결",
                "결정: 범위 종결 · 설명: 다른 것은 하지 말라", "범위 종결하되 설명은 확인 필요"]
    for t in accepted:
        assert m._scope_closure_affirmed(t), t
    for t in [f"{k[:12]} 로그 기준 종결 인정", f"{k[:12]} 로그를 요약 증거로 종결 인정",
              f"{k[:12]} 로그 기준은 요약 증거로 종결 인정"]:
        assert m._decision_section_names([t], k, {"로그"}), t


# dafedea4 독립 검토: 금지어 사전이 아니라 «명시 긍정 결정 값으로 끝나는 구절» 허용 목록 (fail-closed) — 대표 양성/음성 행렬
_POS = ["결정: 종결", "결정=범위 제외", "결정: 종결함", "결정: 종결한다", "결정: 범위 종결 확정", "결정: 종결 처리",
        "- 결정: 범위 종결 · 설명: 다른 것은 하지 말라", "N3 `52603ca4aaaabbbb`: 범위 종결",
        "N3 `52603ca4aaaabbbb`: 사용자 범위 조정으로 잔여 종결 처리 (기술 PASS 아님)",
        "사용자 범위 조정으로 R354 잔여 종결 처리하되 기술 검증 PASS로 위장하지 말라.",
        "HWPX 검증은 종결 조건에서 제외하며 기존 증거는 보존한다.", "범위 종결하되 설명은 확인 필요"]
_NEG = ["결정: 종결 제안", "결정: 종결 대상 아님", "결정: 종결 대상에서 제외", "결정: 종결 후보", "결정: 종결 검토",
        "결정: 종결 가능", "결정: 종결 미정", "결정: 종결 전 확인", "결정: 범위 종결 논의", "결정: 종결 의견",
        "결정: 종결 여부 확인", "결정: 범위 종결?", "결정: 테스트 통과하면 종결", "결정: 조건부 종결", "결정: 종결 예정",
        "결정: 종결 금지", "결정: 종결 보류", "종결하지 말라", "이 항목 종결 처리는 금지", "범위 종결 판정 요청"]


def test_dafedea4_affirmative_value_matrix():
    m = _acr()
    k = "52603ca4aaaabbbb"
    for t in _POS:
        assert m._scope_closure_affirmed(t), t
    for t in _NEG:
        assert not m._scope_closure_affirmed(t), t
    ok = ["로그 기준 종결 인정", "로그를 요약 증거로 종결 인정", "로그 기준은 요약 증거로 종결 인정", "로그 수용", "로그 기준 채택"]
    bad = ["로그 기준 종결 인정 제안", "로그 기준 수용 대상 아님", "로그 기준 인정 여부", "로그 기준 수용 검토",
           "로그 기준 종결 인정 후보", "로그 기준 수용 가능", "로그 기준 인정 예정"]
    for t in ok:
        assert m._decision_section_names([f"{k[:12]} {t}"], k, {"로그"}), t
    for t in bad:
        assert not m._decision_section_names([f"{k[:12]} {t}"], k, {"로그"}), t


def test_dafedea4_git_fixture_tentative_decision_rejected(tmp_path):
    """실제 Git fixture: 원격 커밋의 USER-DECISION 절 — 미확정 «제안»·«대상 아님» 은 user_accepted 거부, 정상 결정은 수용."""
    k, remote_commit, C = _setup(tmp_path)
    assert C(remote_commit(f"\n## USER-DECISION-TP\n- {k[:12]} 로그 기준 종결 인정 제안\n", "tentative")).returncode == 2
    assert C(remote_commit(f"\n## USER-DECISION-TN\n- {k[:12]} 로그 기준 수용 대상 아님\n", "not-target")).returncode == 2
    assert C(remote_commit(f"\n## USER-DECISION-TK\n- {k} 결정: 종결 제안\n", "field-tentative")).returncode == 2
    assert C(remote_commit(f"\n## USER-DECISION-TOK\n- {k[:12]} 로그 기준 종결 인정\n", "legit")).returncode == 0


_TENTATIVE = ["결정: 가정: 종결", "결정: 예시로 종결", "결정: 제안 — 범위 종결", "결정: 예시) 범위 종결", "예시: 범위 종결",
              "가정: 종결", "결정: 만약 종결", "결정: 임시 종결", "결정: 잠정 종결", "결정: 종결 (예시)", "결정: 아마 종결",
              "결정: 이번엔 종결", "결정: 종결 초안", "N3 `52603ca4aaaabbbb`: 잠정 범위 종결"]


def test_5260_tentative_label_before_decision_field_rejected():
    """2026-12-15 5260 잔여: 필드 값만 보고 필드 앞 미확정 표지를 안 봤다 («가정: 결정: 종결한다» 가 결정으로 통과) ·
    줄 앞쪽 설명의 일반 단어(«S 후보 … 결정: 종결»)는 종전대로 결정."""
    m = _acr()
    for t in ["가정: 결정: 종결한다", "(예시) 결정: 종결", "제안 — 결정: 범위 종결", "예시) 결정=종결", "잠정 결정: 종결"]:
        assert not m._scope_closure_affirmed(t), t
    for t in ["S 후보 52603ca4 결정: 종결", "52603ca4 사용자 결정: 종결한다", "결정: 종결"]:
        assert m._scope_closure_affirmed(t), t


def test_cbd4e280_tentative_prefix_and_exact_field_value_rejected():
    """cbd4e280 독립 검토: 미확정 접두·표지가 긍정 어미로 끝나도 결정 아님 · 명시 결정 필드는 값 전체 정확 일치."""
    m = _acr()
    for t in _TENTATIVE:
        assert not m._scope_closure_affirmed(t), t
    for t in _POS + ["결정: 종결 (기술 PASS 아님)"]:
        assert m._scope_closure_affirmed(t), t


# ── INDEPENDENT-20261217-6F8A3447-TWO-CRITERIA 2번: 결정 단위 = (정확한 key · 기준 또는 명시적 전체 범위 · 긍정 결정 · 출처) ──
# 종전: 요청 기준 이름이 줄 어디에든 있으면 «다른 기준 한정 아님», 종결 표현은 같은 줄 다른 구절 것도 수용
#   → 요청 기준은 언급·부정만 되고 다른 기준만 승인된 줄로도 요청 기준이 user_accepted 됐다.
def _cross_clause_rejects(k):
    other = "fedcba9876543210"
    return {
        "mention_then_registered_other": f"\n## USER-DECISION-X1\n- {k} 로그 참고. 명령 범위 제외\n",
        "mention_then_unlisted_other": f"\n## USER-DECISION-X2\n- {k} 로그 참고. 화면 기준 범위 제외\n",
        "negated_requested_other_closed": f"\n## USER-DECISION-X3\n- {k} 로그 기준은 종결하지 않는다. 명령 범위 제외\n",
        "negated_requested_rest_closed": f"\n## USER-DECISION-X4\n- {k} 로그 기준은 종결하지 않는다. 그 밖은 범위 종결\n",
        "remainder_excludes_requested": f"\n## USER-DECISION-X5\n- {k} 로그 기준은 재시험. 나머지 기준 범위 종결\n",
        "same_key_two_clauses": f"\n## USER-DECISION-X6\n- {k} 명령 기준 범위 제외; 로그 기준은 보류\n",
        "field_for_other": f"\n## USER-DECISION-X7\n- {k} 로그 참고. 화면 기준: 결정: 범위 제외\n",
        "one_clause_mention_other_affirmed": f"\n## USER-DECISION-X8\n- {k[:12]} 로그 참고하여 명령 기준 종결 인정\n",
        "mixed_keys_mention_other": f"\n## USER-DECISION-X9\n- {k} 로그 참고 명령 범위 제외; {other} 결정: 종결\n",
        "only_other_decided": f"\n## USER-DECISION-X10\n- {k} 명령 기준 범위 제외\n",
        "requested_query_rest_closed": f"\n## USER-DECISION-X11\n- {k} 로그 기준 수용 여부 확인. 전체 범위 종결\n",
        # 12-18 독립 검토(e0015691) 3번: 보고 6절 한계 2건 — «기준» 없는 미등록 다른 범위 · 결정 표현에서 떨어진 다른 기준
        "unlisted_other_without_word": f"\n## USER-DECISION-X12\n- {k} 로그 참고. 화면 범위 제외\n",
        "detached_other_criterion": f"\n## USER-DECISION-X13\n- {k[:12]} 명령 기준은 요약 증거로 종결 인정, 로그 참고\n",
        "detached_other_only": f"\n## USER-DECISION-X14\n- {k} 명령 기준은 요약 증거로 종결 인정\n",
    }


def test_6f8a_cross_clause_scope_does_not_spread(tmp_path):
    """요청 기준(로그)은 언급·부정만 되고 다른 기준만 긍정 결정된 줄 = 로그 근거 아님 (구절이 달라도 · 한 구절 안이어도)."""
    k, remote_commit, C = _setup(tmp_path)
    accepted = [n for n, b in _cross_clause_rejects(k).items() if C(remote_commit(b, n)).returncode != 2]
    assert accepted == []


def test_6f8a_whole_and_exact_criterion_decisions_still_accepted(tmp_path):
    """정상 전체 결정·정상 해당 기준 결정은 계속 수용 (다른 구절에 다른 기준 설명이 있어도 결정 구절이 요청 기준이면 수용)."""
    k, remote_commit, C = _setup(tmp_path)
    ok = {
        "whole_field": f"\n## USER-DECISION-Y1\n- {k} 결정: 종결\n",
        "whole_with_plain_mention": f"\n## USER-DECISION-Y2\n- {k} 로그 설명은 위와 같다. 전체 범위 종결\n",
        "exact_criterion": f"\n## USER-DECISION-Y3\n- {k} 로그 기준 범위 제외\n",
        "exact_after_other_note": f"\n## USER-DECISION-Y4\n- {k} 명령은 계속 검증한다. 로그 기준 범위 제외\n",
        "coordinated_list": f"\n## USER-DECISION-Y5\n- {k} 명령·로그 기준 범위 제외\n",
        "criterion_branch": f"\n## USER-DECISION-Y6\n- {k[:12]} 로그 기준은 요약 증거로 종결 인정\n",
        "criterion_branch_list": f"\n## USER-DECISION-Y7\n- {k[:12]} 명령과 로그 기준 종결 인정\n",
    }
    rejected = [n for n, b in ok.items() if C(remote_commit(b, n)).returncode != 0]
    assert rejected == []


def test_6f8a_blocks_kept_for_whole_decision(tmp_path):
    """유지: 금지 기준(시험·독립 승인)은 전체 결정으로도 불가 · 이 작업본이 만든 로컬 커밋·코드 펜스·인용은 거부."""
    k, remote_commit, C = _setup(tmp_path)
    fence = remote_commit(f"\n## USER-DECISION-Z2\n```\n- {k} 로그 기준 범위 제외\n```\n", "fence")
    quote = remote_commit(f"\n## USER-DECISION-Z3\n> - {k} 로그 기준 범위 제외\n", "quote")
    inline = remote_commit(f"\n## USER-DECISION-Z4\n- {k} 참고 \"로그 기준 범위 제외\" 문구\n", "inline-quote")
    whole = remote_commit(f"\n## USER-DECISION-Z1\n- {k} 결정: 종결\n", "whole")
    r = Path(tmp_path) / "작업 폴더"
    for bad in ("표적시험", "독립승인", "보안검사"):
        assert _run(r, "review-item-criterion", "R9502", k, bad, "user_accepted", "--evidence", f"결정 {whole[:8]}").returncode == 2, bad
    rv = r / ".ai-collab" / "reviews" / "R9502.md"
    rv.write_text(rv.read_text(encoding="utf-8") + f"\n## USER-DECISION-LOCAL\n- {k} 결정: 종결\n", encoding="utf-8")
    sp.run(["git", "-C", str(r), "add", "-A"], check=True, capture_output=True)
    sp.run(["git", "-C", str(r), "commit", "-qm", "local forged decision"], check=True, capture_output=True)
    local = sp.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    assert C(local).returncode == 2                                  # 미승인 로컬 커밋
    for sha in (fence, quote, inline):
        assert C(sha).returncode == 2, sha


def test_6f8a_decision_unit_scope_matrix():
    """공통 결정 단위(_decision_unit): 긍정 결정 구절이 가리키는 범위 — requested / whole 만 근거, other·상충·나머지 제외는 None."""
    m = _acr()
    k, names, known = "52603ca4aaaabbbb", {"로그"}, {"명령", "로그"}

    def unit(line, pick):
        spans = m._clause_spans(line)
        i = next(i for i, (_p, c) in enumerate(spans) if pick in c)
        return m._decision_unit(line, i, k, names, known)

    assert unit(f"{k} 로그 기준 범위 제외", "제외")["scope"] == "requested"
    assert unit(f"{k} 결정: 종결", "종결")["scope"] == "whole"
    assert unit(f"{k} 명령·로그 기준 범위 제외", "제외")["scope"] == "requested"
    assert unit(f"{k} 명령은 계속 검증한다. 로그 기준 범위 제외", "제외")["criterion"] == "로그"
    for line, pick in [(f"{k} 로그 참고. 명령 범위 제외", "제외"), (f"{k} 로그 참고. 화면 기준 범위 제외", "제외"),
                       (f"{k} 로그와 달리 명령 기준 범위 제외", "제외"), (f"{k} 로그 기준은 종결하지 않는다. 그 밖은 범위 종결", "그 밖"),
                       (f"{k} 로그 기준은 재시험. 나머지 기준 범위 종결", "나머지"), (f"{k} 로그 기준 수용 여부 확인. 전체 범위 종결", "전체"),
                       (f"{k} 로그 참고. 화면 범위 제외", "제외"), (f"{k} 명령 기준은 요약 증거로 종결 인정, 로그 참고", "종결"),
                       (f"{k} 명령 기준은 요약 증거로 종결 인정", "종결")]:
        assert unit(line, pick) is None, line
    u = unit(f"{k} 결정: 종결", "종결")
    assert u["key"] == k and u["affirmative"] is True and u["text"]


def test_f6bd1983_only_particle_scope_rejected_both_paths(tmp_path):
    """12-18 긴급 지시 f6bd1983 3번: «화면만 종결»·«화면 범위만 종결» 처럼 «만» 으로 다른 범위를 한정한 결정이
    key 전체(whole) 결정으로 수용돼 요청 기준(로그)의 근거가 되던 것 — 실제 Git 소비 경로 두 갈래(key 앞 12자리 절 판정 · key 전체 줄 판정)."""
    k, remote_commit, C = _setup(tmp_path)
    bad = []
    for i, tail in enumerate(["로그 참고. 화면만 종결", "로그 참고. 화면 범위만 종결", "로그 참고. 화면만 범위에서 제외",
                              "화면만 종결", "로그 참고. 화면만 범위 종결"]):
        for kk in (k, k[:12]):
            sha = remote_commit(f"\n## USER-DECISION-O{i}\n- {kk} {tail}\n", f"only-{i}-{len(kk)}")
            if C(sha).returncode != 2:
                bad.append((tail, len(kk)))
    assert bad == []


def test_f6bd1983_only_particle_unit_matrix():
    m = _acr()
    k, names, known = "52603ca4aaaabbbb", {"로그"}, {"명령", "로그"}

    def units(line):
        spans = m._clause_spans(line)
        return [m._decision_unit(line, i, k, names, known) for i in m._closure_clause_indexes(line, spans)]

    for line in [f"{k} 로그 참고. 화면만 종결", f"{k} 로그 참고. 화면 범위만 종결", f"{k} 화면만 종결",
                 f"{k} 로그 참고. 화면만 범위 종결"]:
        assert not any(units(line)), line
    # 정상 결정은 그대로 수용: 요청 기준만 · 전체 · 정확 기준 · 증거 서술의 «로 종결»
    assert units(f"{k} 로그만 종결")[0]["scope"] == "requested"
    assert units(f"{k} 로그 범위만 종결")[0]["scope"] == "requested"
    assert units(f"{k} 결정: 종결")[0]["scope"] == "whole"
    assert units(f"{k} 전체 범위 종결")[0]["scope"] == "whole"
    assert units(f"{k} 로그 기준은 요약 증거로 종결 인정")[0]["scope"] == "requested"


# ── 18b6beed 독립 판정(7401dbc9) 52603ca4 새 반례: «만»·«기준»·«범위» 없이 종결 표현 바로 앞에 붙은 미등록 범위
#    («화면 종결»·«화면에 대한 종결») 가 key 전체(whole) 결정으로 수용됐다 → 불명확 범위 = fail-closed
_BARE_OTHER = ["로그 참고. 화면 종결", "화면 종결", "로그 참고. 화면에 대한 종결", "로그 참고. 화면에 종결",
               "로그 참고. 화면을 종결", "로그 참고. 화면의 종결"]


def test_18b6beed_bare_other_scope_unit_matrix():
    m = _acr()
    k, names, known = "52603ca4aaaabbbb", {"로그"}, {"명령", "로그"}

    def units(line):
        spans = m._clause_spans(line)
        return [m._decision_unit(line, i, k, names, known) for i in m._closure_clause_indexes(line, spans)]

    for tail in _BARE_OTHER:
        assert not any(units(f"{k} {tail}")), tail
    # 정상 결정 유지: 요청 기준 · 명시 전체 · 증거 서술 «로 종결» · 잔여·남은 · key 직후 종결
    for tail, scope in [("로그만 종결", "requested"), ("로그 종결", "requested"), ("결정: 종결", "whole"),
                        ("전체 범위 종결", "whole"), ("전체 종결", "whole"), ("잔여 종결 처리", "whole"),
                        ("로그 기준은 요약 증거로 종결 인정", "requested"), ("범위 종결", "whole")]:
        u = units(f"{k} {tail}")
        assert u and u[0] and u[0]["scope"] == scope, tail
    assert units(f"`{k}`: 범위 종결")[0]["scope"] == "whole"
    assert units(f"{k} 종결")[0]["scope"] == "whole"


def test_18b6beed_bare_other_scope_rejected_both_paths(tmp_path):
    """실제 Git 소비 경로 두 갈래(key 앞 12자리 · key 전체) 모두 거부 · 정상 전체 결정은 수용."""
    k, remote_commit, C = _setup(tmp_path)
    bad = []
    for i, tail in enumerate(_BARE_OTHER):
        for kk in (k, k[:12]):
            if C(remote_commit(f"\n## USER-DECISION-B{i}\n- {kk} {tail}\n", f"bare-{i}-{len(kk)}")).returncode != 2:
                bad.append((tail, len(kk)))
    assert bad == []
    assert C(remote_commit(f"\n## USER-DECISION-BOK\n- {k} 전체 범위 종결\n", "bare-ok")).returncode == 0
