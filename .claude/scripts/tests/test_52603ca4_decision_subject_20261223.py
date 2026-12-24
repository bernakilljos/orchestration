"""R375 52603ca4 (7f99667b P0 · 12-23 재현): 결정 표현(종결·범위 제외·수용·인정·채택) 바로 앞 낱말로 범위를 판정하던 규칙 ④⑤ 가
«공백 하나» 로 붙은 꼴만 봐서, 같은 뜻의 다른 표기가 key 전체(whole) 또는 요청 기준 결정으로 수용됐다:
  붙여 쓰기 «화면종결» · 구두점 «화면: 종결»·«화면, 종결»·«화면 - 종결»·«화면 → 종결»·«화면(UI) 종결»·«화면/종결» ·
  보조사 «UI는 종결»·«화면에서는 종결» · 작업 단위 뒤 구두점 «화면 항목: 종결»·«화면 범위: 종결» · «화면범위 제외» ·
  기준 지목 분기의 종결 아닌 결정 표현 «로그 참고, 화면 수용»·«로그 참고하여 화면 인정»·«로그와 달리 화면 채택».
결정 표현의 «대상 낱말» 을 구분자·조사와 무관하게 거슬러 올라가 판정 (불명확 = fail-closed) · 정상 결정은 그대로 수용.
옛 판 역검증: ACR_SCRIPT_UNDER_TEST=<옛 판 ai-collab-report.py 경로> 로 단위 행렬 시험을 옛 판에 돌린다."""
import importlib.util
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_52603ca4_decision_unit_20261214 import _setup  # noqa: E402

K, NAMES, KNOWN = "52603ca4aaaabbbb", {"로그"}, {"명령", "로그"}

# key 전체 종결 분기 (줄에 key 16자리 + 종결 표현) — 다른 범위를 가리키는 결정
_WHOLE_BAD = ["화면종결", "로그 참고. 화면종결", "화면: 종결", "화면, 종결", "화면 - 종결", "화면 → 종결", "화면(UI) 종결",
              "화면 = 종결", "화면/종결", "UI는 종결", "API는 종결", "대시보드는 종결", "문서는 종결", "화면에서는 종결",
              "화면까지는 종결", "화면범위 제외", "화면 범위: 종결", "화면 항목: 종결", "화면 항목은: 종결",
              "화면 결정: 종결", "로그 참고. 화면 결정: 종결", "화면 결정=범위 제외", "로그인 종결", "권한 종결", "화면으로 종결"]
_WHOLE_GOOD = [("결정: 종결", "whole"), ("전체 범위 종결", "whole"), ("범위 종결", "whole"), ("종결", "whole"),
               ("이 key 종결", "whole"), ("R371 개발을 종결", "whole"), ("전체 항목 종결", "whole"), ("남은 작업 종결", "whole"),
               ("즉시 종결", "whole"), ("모두 종결", "whole"), ("잔여 종결 처리", "whole"), ("전체 종결", "whole"),
               ("사용자 결정으로 종결", "whole"), ("사용자 결정: 종결", "whole"), ("한계는 문서화함 — 결정: 종결", "whole"),
               ("(위장하지 말라) 결정: 범위 제외", "whole"), ("해당 key는 종결", "whole"),
               ("2026-12-23 전체 범위 종결", "whole"), ("명령, 환경, 전후 SHA를 충분한 종결 증거로 인정한다", "whole"),
               ("로그 종결", "requested"), ("로그는 종결", "requested"), ("로그: 종결", "requested"), ("로그만 종결", "requested"),
               ("로그 항목 종결", "requested"), ("로그 기준은 요약 증거로 종결 인정", "requested")]
# 기준 지목 분기 (USER-DECISION 절 · key 앞 12자리 + 기준 이름 + 수용 표현) — 이름은 언급뿐이고 결정은 다른 대상
_CRIT_BAD = ["로그 참고, 화면 수용", "로그 참고, 화면: 수용", "로그 참고하여 화면 인정", "로그와 달리 화면 채택", "로그 참고, 화면: 종결",
             "로그 참고, 화면종결", "로그 참고, UI는 종결", "로그 참고, 화면은 수용", "로그 참고 화면 범위: 종결"]
_CRIT_GOOD = ["로그 기준 종결 인정", "로그 기준은 요약 증거로 종결 인정", "로그를 요약 증거로 종결 인정", "명령과 로그 기준 종결 인정",
              "로그 기준 범위 제외", "로그 수용", "로그: 수용", "로그 기준 수용", "로그 종결", "로그는 종결", "로그 기준은 한계 수용"]


def _acr():
    p = os.environ.get("ACR_SCRIPT_UNDER_TEST") or str(Path(__file__).resolve().parents[1] / "ai-collab-report.py")
    spec = importlib.util.spec_from_file_location("acr_52603_subject", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _units(m, tail):
    line = f"{K} {tail}"
    if not m._scope_closure_affirmed(line):
        return []
    return [u for u in (m._decision_unit(line, i, K, NAMES, KNOWN) for i in m._closure_clause_indexes(line, m._clause_spans(line))) if u]


def test_whole_branch_other_subject_rejected_matrix():
    m = _acr()
    assert [t for t in _WHOLE_BAD if _units(m, t)] == []


def test_whole_branch_legit_decisions_keep_scope():
    m = _acr()
    wrong = [(t, s) for t, s in _WHOLE_GOOD if not (_units(m, t) and _units(m, t)[0]["scope"] == s)]
    assert wrong == []


def test_criterion_branch_other_subject_rejected_matrix():
    m = _acr()
    acc = lambda t: m._decision_section_names(["## USER-DECISION-T", f"- {K[:12]} {t}"], K, NAMES, KNOWN)
    assert [t for t in _CRIT_BAD if acc(t)] == []
    assert [t for t in _CRIT_GOOD if not acc(t)] == []


def test_other_subject_rejected_git_path(tmp_path):
    """실제 Git 소비 경로(review-item-criterion user_accepted) 두 갈래 — key 전체 줄 판정 · key 앞 12자리 절 판정."""
    k, remote_commit, C = _setup(tmp_path)
    bad = []
    for i, tail in enumerate(["화면: 종결", "화면종결", "UI는 종결", "화면 항목: 종결"]):
        if C(remote_commit(f"\n## USER-DECISION-S{i}\n- {k} {tail}\n", f"subj-{i}")).returncode != 2:
            bad.append(tail)
    for i, tail in enumerate(["로그 참고, 화면 수용", "로그 참고하여 화면 인정"]):
        if C(remote_commit(f"\n## USER-DECISION-C{i}\n- {k[:12]} {tail}\n", f"crit-{i}")).returncode != 2:
            bad.append(tail)
    assert bad == []
    assert C(remote_commit(f"\n## USER-DECISION-SOK\n- {k[:12]} 로그: 수용\n", "subj-ok")).returncode == 0


# 12-23 21:45 설계 검증(메인): 요청 기준 이름 바로 앞(공백만)의 맨 낱말이 그 기준을 한정 («화면 로그 종결») = 애매 → requested 로 수용 금지 (검토 3873 «불명확 범위 fail closed»)
_QUAL_BAD = ["화면 로그 종결", "UI 로그 종결", "로그 참고. 화면 로그 종결", "대시보드 로그 수용"]
_QUAL_GOOD = ["로그 종결", "충분한 로그 종결", "명령과 로그 종결", "명령 및 로그 종결", "R375 로그 종결", "로그 항목 종결"]


def test_qualified_criterion_name_not_requested():
    m = _acr()
    bad = [t for t in _QUAL_BAD if any(u["scope"] in ("requested", "whole") for u in _units(m, t))]
    assert bad == []
    good = [t for t in _QUAL_GOOD if not any(u["scope"] == "requested" for u in _units(m, t))]
    assert good == []
