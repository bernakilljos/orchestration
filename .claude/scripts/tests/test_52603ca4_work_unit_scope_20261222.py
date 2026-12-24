"""R375 52603ca4 (18b6beed «화면 종결» 반례의 같은 종류 · 12-22 재현): 범위 말 뒤에 일반 작업 단위
(항목·작업·건·요청·과제·개발) 또는 «범위» + 조사(을·를·의)가 끼면 ④ 의 «종결 바로 앞 낱말» 이 작업 단위·«범위» 가 되어
제외 목록에 걸려 key 전체(whole) 결정으로 수용됐다 («화면 항목 종결»·«화면 범위를 종결» → True).
불명확 범위 = fail-closed · 실제 결정(«R371 개발을 종결»·«이 key 종결»·«범위 종결»)은 그대로 수용."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_52603ca4_decision_unit_20261214 import _acr, _setup  # noqa: E402

_WORK_UNIT_OTHER = ["화면 항목 종결", "화면 작업 종결", "화면 건 종결", "화면 요청 종결", "화면 항목을 종결",
                    "로그 참고. 화면 과제 종결", "화면 범위를 종결", "화면 범위의 종결", "로그 참고. 화면 범위에 대한 종결",
                    "화면 개발 종결"]
_LEGIT = [("R371 개발을 종결", "whole"), ("이 key 종결", "whole"), ("범위 종결", "whole"), ("전체 범위 종결", "whole"),
          ("전체 항목 종결", "whole"), ("남은 작업 종결", "whole"), ("로그 항목 종결", "requested"),
          ("로그 범위를 종결", "requested"), ("결정: 종결", "whole"), ("종결", "whole")]


def _units(m, line, k, names, known):
    spans = m._clause_spans(line)
    return [m._decision_unit(line, i, k, names, known) for i in m._closure_clause_indexes(line, spans)]


def test_work_unit_after_other_scope_rejected_matrix():
    m = _acr()
    k, names, known = "52603ca4aaaabbbb", {"로그"}, {"명령", "로그"}
    accepted = [t for t in _WORK_UNIT_OTHER if any(_units(m, f"{k} {t}", k, names, known))]
    assert accepted == []


def test_legit_decisions_keep_scope():
    m = _acr()
    k, names, known = "52603ca4aaaabbbb", {"로그"}, {"명령", "로그"}
    wrong = []
    for tail, scope in _LEGIT:
        u = _units(m, f"{k} {tail}", k, names, known)
        if not (u and u[0] and u[0]["scope"] == scope):
            wrong.append((tail, u))
    assert wrong == []


def test_work_unit_other_rejected_git_path(tmp_path):
    """실제 Git 소비 경로(review-item-criterion user_accepted) — key 전체·앞 12자리 모두 거부 · 정상 전체 결정 수용."""
    k, remote_commit, C = _setup(tmp_path)
    bad = []
    for i, tail in enumerate(_WORK_UNIT_OTHER[:4] + ["화면 범위를 종결"]):
        for kk in (k, k[:12]):
            if C(remote_commit(f"\n## USER-DECISION-W{i}\n- {kk} {tail}\n", f"wu-{i}-{len(kk)}")).returncode != 2:
                bad.append((tail, len(kk)))
    assert bad == []
    assert C(remote_commit(f"\n## USER-DECISION-WOK\n- {k} 전체 항목 종결\n", "wu-ok")).returncode == 0
