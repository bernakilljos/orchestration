"""12-14 사용자 «불필요한 대기를 줄이자» — 다음 작업 선택기(independent_next)가 지금 Claude 가 할 수 없는 후보를 거른다.
병목 실측(dispatch-log 12-14): Stop 안내 후보 수동 보류 12건 = 회귀 중 실측 7 · 판정 대기 3 · 진행 중 에이전트 1 · 묶음 1 · 배정 기록 0."""
import importlib.util
from pathlib import Path

S = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rl_idle", S / "request-ledger.py")
rl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rl)


def st_of(crit, names=None):
    return {"review_items_criteria": {"k": crit}, "review_items_required": {"k": {"names": names or list(crit)}}}


def test_review_only_by_evidence_or_name():
    assert rl.candidate_kind(st_of({"독립검토": {"state": "pending"}}), "R1@k") == "review_only"
    assert rl.candidate_kind(st_of({"원문대조": {"state": "pending", "evidence": "de635b7d 보류: 검토자 직접 대조 미완료 · reviewer_pending"}}), "R1@k") == "review_only"
    assert rl.candidate_kind(st_of({"구현": {"state": "pending"}, "독립검토": {"state": "pending"}}), "R1@k") == ""   # 내 일 남음


def test_measure_only_and_mixed_with_review():
    assert rl.candidate_kind(st_of({"동일부하전후p95": {"state": "pending"}, "RSS추세": {"state": "pending"}}), "R1@k") == "measure"
    assert rl.candidate_kind(st_of({"M03질문p95개선": {"state": "pending"}, "독립판정": {"state": "pending"}}), "R1@k") == "measure"
    assert rl.candidate_kind(st_of({"구현": {"state": "pending"}, "p95": {"state": "pending"}}), "R1@k") == ""


def test_done_or_unknown_stays_runnable_conservatively():
    assert rl.candidate_kind(st_of({"독립검토": {"state": "verified"}}), "R1@k") == ""   # 남은 것 없음 = 판단 안 함
    assert rl.candidate_kind({}, "R1@k") == "" and rl.candidate_kind({}, "R1#3") == ""      # 기록 없음 = 실행 후보 유지
    assert rl.candidate_kind(st_of({"x": {"state": "external_blocked"}, "독립검토": {"state": "pending"}}), "R1@k") == "review_only"
