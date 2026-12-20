"""R375 7574aec3 (2026-12-20): 보고 head 갱신 ↔ 미소비 승인 경합.

실측(기존 git 이력): 375ef37f(15:47 · evidence_sha 5af8e0b2 = 당시 head) 와 d926cac5(17:04 · fae4979e = 당시 head) 두 승인 블록이
10~14분 뒤 Claude 보고(15:57 bd046c92 · 17:18 25e74a50)가 head 를 옮겨 «마지막 보고 head 아님» 으로 영구 거부될 수 있었다.
report 는 새 head 를 기록하기 전에 승인 신호를 판정하지 않았다 (review-approvals·queue 에서만).

최소 해결(기존 계약 그대로): report 가 head 를 바꾸기 직전, **바뀌기 전 head** 기준으로 같은 판정 함수(_run_approvals)를 먼저 돌려
통과분만 적용. 판정 기준(출처·원격 판 일치·SHA·기준 완전성)·신뢰 설정(AI_COLLAB_TRUST_REMOTE_APPROVAL) 은 바꾸지 않는다.
격리: tmp git 저장소 (운영 state·원장 미접촉).
"""
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r325_ai_collab import _commit, _run  # noqa: E402
from test_review_queue_r375 import _appr_env, _push_review, _sig, _st, _ci_session_env  # noqa: E402,F401

ITEM = "경합 승인 대상"


def _prepare(tmp_path, monkeypatch, trust: bool):
    if trust:
        monkeypatch.setenv("AI_COLLAB_TRUST_REMOTE_APPROVAL", "1")
    else:
        monkeypatch.delenv("AI_COLLAB_TRUST_REMOTE_APPROVAL", raising=False)
    r, other, head, key = _appr_env(tmp_path, ITEM)
    _push_review(r, other, head, ITEM)                       # 신호 없는 검토 → 큐가 항목 등록
    assert _run(r, "queue").returncode == 0
    assert _run(r, "review-item-criteria-required", "R1", key, "코드,캡처", "--evidence", "원문: 코드·캡처").returncode == 0
    return r, other, head, key


def test_report_consumes_pending_approval_before_head_moves(tmp_path, monkeypatch):
    r, other, head, key = _prepare(tmp_path, monkeypatch, trust=True)
    _push_review(r, other, head, ITEM, [_sig(key, head)])   # 승인 블록 = 지금 head (아직 소비 전)
    _commit(r, "b.txt", "3")                                 # 새 작업 커밋 (R1) → 다음 보고가 head 를 옮긴다
    a = _run(r, "report", "R1")
    assert a.returncode == 0, a.stderr
    st = _st(r)
    assert st["requests"]["R1"]["head_commit"] != head      # head 는 정상적으로 이동
    assert key in (st.get("review_items_done") or {}), a.stdout + a.stderr
    assert st["review_approvals"][-1]["evidence_sha"] == head
    assert "완료 연결" in a.stdout


def test_report_does_not_apply_without_trust_and_keeps_rejections(tmp_path, monkeypatch):
    r, other, head, key = _prepare(tmp_path, monkeypatch, trust=False)
    _push_review(r, other, head, ITEM, [_sig(key, head)])
    _commit(r, "b.txt", "3")
    a = _run(r, "report", "R1")
    assert a.returncode == 0, a.stderr
    st = _st(r)
    assert key not in (st.get("review_items_done") or {})   # 신뢰 설정 없으면 기존처럼 적용 X
    assert not st.get("review_approvals")


def test_report_pre_consume_keeps_criteria_check(tmp_path, monkeypatch):
    r, other, head, key = _prepare(tmp_path, monkeypatch, trust=True)
    partial = {"코드": {"verdict": "verified", "evidence": "diff"}}              # 캡처 기준 누락
    _push_review(r, other, head, ITEM, [_sig(key, head, criteria=partial)])
    _commit(r, "b.txt", "3")
    a = _run(r, "report", "R1")
    assert a.returncode == 0, a.stderr
    st = _st(r)
    assert key not in (st.get("review_items_done") or {})   # 기준 완전성 검증 그대로
    assert "누락" in (a.stdout + a.stderr)                   # 거부 사유 진단 출력


def test_report_same_head_does_not_touch_approvals(tmp_path, monkeypatch):
    r, other, head, key = _prepare(tmp_path, monkeypatch, trust=True)
    before = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    a = _run(r, "report", "R1")                              # 새 작업 커밋 없음 = head 그대로
    assert a.returncode == 0, a.stderr
    assert "승인 신호" not in a.stdout
    assert subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout == before
