"""12-22 R375 (사용자 «절대 미룰 수 없어 · 증명해 · 완전봉쇄 · 무조건 개발»): request-ledger.py hold-next 사유의 범주별 실측 대조.

실측 결함 (dispatch-log 2026-12-22T10:14:00~10:19:31Z · gate113 대기 중 후보 12건 --blocked 수락 → 개발 0건):
  1 «자원(토큰): 세션 사용량 93%» (실측 13%)   2 «자원(CPU): 부하 69~78%» (실측 0% · 18:16 게이트 로그 옮겨 적음)
  3 «파일 충돌: … gate113 스테이징» + 다른 범주 글자로 _gate_file_conflict_only 우회   4 «선행 의존: gate113 커밋·push 뒤»
  5 판정 대기를 «외부/사용자 결정» 범주 이름으로 적어 R995 우회
사유 원문은 그 기록 그대로 · 측정값은 monkeypatch 로 주입 · 운영 원장·state 무수정 (경로 전부 tmp).
정본 = .claude/scripts/request-ledger.py (_hold_reason_audit · cmd_hold_next · _held_now)."""
import contextlib
import importlib.util
import io
import json
import os
import time
from pathlib import Path

import pytest

SCRIPT = Path(os.environ.get("HOLD_AUDIT_LEDGER") or Path(__file__).resolve().parents[1] / "request-ledger.py")
SID = "sess-hold-measured"
K_DEV, K_NONE = "aaaaaaaaaaaaaaaa", "cccccccccccccccc"
REVIEW = f"""# R375 리뷰
{K_DEV}: 반례 시험 보완 필요 — 미충족 기준 2건 제출
"""

LOW = {"disk": {"state": "low", "text": "디스크 여유 120.0GB ≥ 최소 10GB"}, "approvals": {"state": "low", "text": "대기 중 승인 요청 0건"},
       "usage": {"state": "low", "text": "사용량 13% < 멈춤선 99%"},
       "memory": {"state": "low", "text": "물리 RAM 61% < 80%"},
       "cpu": {"state": "low", "text": "CPU 부하 0% < 80%"}}
HIGH = {"disk": {"state": "high", "text": "디스크 여유 2.0GB < 최소 10GB"},
        "usage": {"state": "high", "text": "사용량 99.5% ≥ 멈춤선 99%"},
        "memory": {"state": "high", "text": "물리 RAM 86% ≥ 80%"},
        "cpu": {"state": "high", "text": "CPU 부하 93% ≥ 80%"}}
UNK = {k: {"state": "unknown", "text": f"{k} [UNKNOWN] 측정 실패"} for k in LOW}


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_hold_measured", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reviews").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reviews" / "R375.md").write_text(REVIEW, encoding="utf-8")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    _facts(m, monkeypatch, LOW)
    # 12-24 «설계 100개 점검» 2번: 승인 번호·다른 세션·선행 R번호는 실제 기록과 대조 — 유효 사례 시험은 그 기록을 주입
    monkeypatch.setattr(m, "_hold_waiting_approval_ids", lambda: {"appr-1234abcd"}, raising=False)
    monkeypatch.setattr(m, "_hold_other_session_dispatches",
                        lambda: [{"sid": "other-sess", "cid": "R375@x", "files": [".claude/scripts/request-ledger.py"]}], raising=False)
    monkeypatch.setattr(m, "_hold_open_refs", lambda refs: set(refs), raising=False)
    return m


def _facts(m, monkeypatch, f):
    """측정 주입 — 수정 전 판에는 이 함수들이 없다 (raising=False · 수정 전 판에서는 사유 글자만으로 수락되어 시험이 실패한다)."""
    monkeypatch.setattr(m, "_hold_measure_usage", lambda: f["usage"], raising=False)
    monkeypatch.setattr(m, "_hold_measure_memory", lambda: f["memory"], raising=False)
    monkeypatch.setattr(m, "_hold_measure_cpu", lambda: f["cpu"], raising=False)
    monkeypatch.setattr(m, "_hold_measure_disk", lambda: f.get("disk", LOW["disk"]), raising=False)
    monkeypatch.setattr(m, "_hold_measure_approvals", lambda: f.get("approvals", LOW["approvals"]), raising=False)


def _hold(m, cid, reason, blocked=True):
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        rc = m.cmd_hold_next(cid, reason, blocked=blocked)
    return rc, err.getvalue()


def _seen(m):
    p = m._auto_file(SID)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def _events(m, ev):
    p = m.DISPATCH_LOG
    return [x for x in map(json.loads, p.read_text(encoding="utf-8").splitlines()) if x.get("event") == ev] if p.exists() else []


# ── 실기록 원문 (dispatch-log 10:14:00~10:19:31Z) ──
REAL_1 = ("자원(CPU): 부하 69~78%로 gate113 이 직렬 실행 중 · 자원(토큰): 플랜 세션 사용량 93% · 선행 의존: gate113 커밋(afd6633e 위 66파일)이 "
          "request-ledger.py 를 바꿈 → 같은 파일 충돌 · 재평가: gate113 커밋·push 뒤")
REAL_2 = ("파일 충돌: 대상 lib/independent_verifier.py 가 gate113 스테이징+abfb 미스테이징 수정 중(admission·직렬 판정 5168~5275) · "
          "자원(CPU): 부하 69~78% gate113 직렬 · 자원(토큰): 세션 사용량 93% · 재평가: gate113 커밋·push 뒤")
REAL_3 = ("파일 충돌: AUTO_DEV 정책은 setup/modules/15-auto-dev.bat·sandbox-policy.json 을 고치는데 둘 다 gate113 스테이징 묶음에 들어 있음 · "
          "자원(토큰): 세션 사용량 93% · 재평가: gate113 커밋·push 뒤")
REAL_4 = ("선행 의존: 종료 게이트 격리 시험 대상(request-ledger.py·stop-six-guards.sh·track_agent_dispatch.py)이 gate113 스테이징 판과 HEAD 판이 달라, "
          "커밋 전에 시험을 쓰면 어느 판 기준인지 확정 불가 · 자원(토큰): 세션 사용량 93% · 재평가: gate113 커밋·push 뒤")
REAL_4B = ("선행 의존: «큐의 [claude] 항목 전부»를 묶는 상위 항목이라, 같은 큐의 R375@86fb5f66·ce4fcf09·5b3bc151(gate113 커밋 대기·파일 충돌로 차단)이 "
           "풀린 뒤에만 의미 있음 · 자원(토큰): 세션 사용량 93% · 재평가: gate113 커밋·push 뒤")
REAL_5 = "개발 단계 완료: 보고서 8747줄 «리뷰 잔여 문장 없음» · 외부/사용자 결정: 판정대기 · 재평가: 리뷰 R375.md 에 a550b6ed 판정이 올라오면"
REAL_5B = ("개발 단계 완료: adaptive_shadow.summarize()·CLI summary·시험 4개를 오늘 개발해 보고서 8593줄로 제출 · 외부/사용자 결정: 8660줄 판정대기 · "
           "재평가: 리뷰 R375.md 에 3a432280 판정이 올라오면")
REAL_6 = ("실측 조건: 장시간 RSS·핸들·자식 프로세스 추세 측정은 무부하 기준선이 필요한데 지금 gate113 이 CPU 69~78% 로 직렬 실행 중이라 측정값 오염 · "
          "자원(토큰): 세션 사용량 93% · 재평가: gate113 종료 뒤 부하 50% 미만")


@pytest.mark.parametrize("reason,needles", [
    (REAL_1, ["사용량 13% < 멈춤선 99%", "CPU 부하 0% < 80%", "고정 사본"]),     # 결함 1·2·4
    (REAL_2, ["사용량 13% < 멈춤선 99%", "CPU 부하 0% < 80%", "고정 사본"]),     # 결함 1·2·3
    (REAL_3, ["사용량 13% < 멈춤선 99%", "고정 사본"]),                          # 결함 1·3 (다른 범주 글자를 붙여 우회)
    (REAL_4, ["사용량 13% < 멈춤선 99%", "고정 사본"]),                          # 결함 1·4
    (REAL_4B, ["사용량 13% < 멈춤선 99%", "고정 사본"]),                         # 결함 4 (다른 후보의 게이트 커밋 대기에 종속)
    (REAL_6, ["사용량 13% < 멈춤선 99%", "CPU 부하 0% < 80%"]),                  # 수치를 적은 CPU 주장은 «실측 조건» 절이어도 대조
])
@pytest.mark.parametrize("blocked", [True, False])
def test_real_records_rejected_with_measured_values(rl, reason, needles, blocked):
    """실측과 다른 자원 주장 + 게이트 근거 파일 충돌/선행 의존만 남으면 거부 (rc 4) · 거부 문구에 실측값 · 원장에 보류 기록 없음."""
    cid = f"R375@{K_NONE}"
    rc, err = _hold(rl, cid, reason, blocked)
    assert rc == 4, err
    for n in needles:
        assert n in err, (n, err)
    assert cid not in (_seen(rl).get("held") or {})
    assert _events(rl, "blocked") == [] and _events(rl, "hold") == []
    rej = _events(rl, "hold_rejected")
    assert len(rej) == 1 and rej[0]["cid"] == cid and rej[0]["invalid"]          # 거부도 기록에 남는다 (조용한 소실 X)


def test_defect1_token_claim_alone(rl):
    rc, err = _hold(rl, f"R375@{K_NONE}", "자원(토큰): 플랜 세션 사용량 93% · 재평가: 리셋 뒤")
    assert rc == 4 and "사용량 13% < 멈춤선 99%" in err


def test_defect2_cpu_claim_copied_from_old_log(rl):
    rc, err = _hold(rl, f"R375@{K_NONE}", "자원(CPU): 부하 69~78% · 재평가: 부하 50% 미만")
    assert rc == 4 and "CPU 부하 0% < 80%" in err
    rc, err = _hold(rl, f"R375@{K_NONE}", "자원(CPU): 게이트가 CPU 를 쓰는 중이라 불가")          # 수치 없음 · «개발 단계» 없음 · --blocked
    assert rc == 4 and "CPU 부하 0% < 80%" in err


def test_defect3_gate_file_conflict_with_other_category_appended(rl):
    """종전: «자원(토큰)…» 글자가 _OTHER_CONSTRAINT_RX 에 걸려 _gate_file_conflict_only 가 False → 수락 (5회 우회 실측)."""
    for extra in ["자원(토큰): 세션 사용량 93%", "자원(CPU): 부하 78%", "자원(메모리): RAM 91%"]:
        rc, err = _hold(rl, f"R375@{K_NONE}", f"파일 충돌: conftest.py·pytest.ini 가 gate113 스테이징 묶음에 있음 · {extra}")
        assert rc == 4 and "고정 사본" in err, (extra, err)


def test_defect4_gate_commit_push_dependency(rl):
    rc, err = _hold(rl, f"R375@{K_NONE}", "선행 의존: gate113 커밋·push 뒤에만 가능 · 재평가: gate113 커밋·push 뒤")
    assert rc == 4 and "고정 사본" in err
    # 게이트 언급이 다른 절에만 있어도, 구체적 다른 작업자·앞 작업을 밝히지 않은 파일 충돌은 게이트 근거로 본다
    rc, err = _hold(rl, f"R375@{K_NONE}", "파일 충돌: request-ledger.py 수정 중 · 자원(토큰): 사용량 93% (gate113 뒤 재평가)")
    assert rc == 4, err


@pytest.mark.parametrize("reason", [REAL_5, REAL_5B, "외부/사용자 결정: 검토자 결정 대기 — 리뷰에 판정이 올라오면 · 개발 단계 완료",
                                    "사용자 결정: 하위 key 판정이 올라오면 · 개발 단계 완료"])
def test_defect5_judge_wait_under_other_category_name_is_not_blocked(rl, reason):
    """판정 대기를 «외부/사용자 결정» 등 다른 범주 이름으로 적어도 BLOCKED 로 기록되지 않는다 (R995 · 리뷰 지문 보류로만)."""
    cid = f"R375@{K_NONE}"
    rc, err = _hold(rl, cid, reason, blocked=True)
    assert rc == 0 and "차단(BLOCKED) 아님" in err, err
    v = _seen(rl)["held"][cid]
    assert not v.get("blocked") and v.get("review_fp")
    assert _events(rl, "blocked") == [] and len(_events(rl, "hold")) == 1


def test_defect5_relabelled_judge_wait_refused_when_claude_residual(rl):
    """리뷰에 Claude 잔여가 있는 key 는 범주 이름을 바꿔도 보류 거부 (R995 규칙 그대로) · 저장돼 있던 것도 후보로 복귀."""
    cid = f"R375@{K_DEV}"
    rc, err = _hold(rl, cid, REAL_5, blocked=True)
    assert rc == 4 and "Claude 잔여" in err
    rl._auto_file(SID).write_text(json.dumps({"held": {cid: {"reason": REAL_5, "at": int(time.time()), "blocked": True,
                                                              "review_fp": rl._review_fp(cid)}}}, ensure_ascii=False), encoding="utf-8")
    assert cid not in rl._held_now(_seen(rl))
    assert cid in rl._held_now(_seen(rl), view=False)                                   # 기록은 보존


def test_plain_judge_wait_blocked_still_refused(rl):
    """기존 R995 계약 그대로: 범주 이름 없이 판정 대기만 적은 --blocked 는 거부 (rc 4)."""
    rc, err = _hold(rl, f"R375@{K_NONE}", "검토자 결정: 8763줄 판정대기 · 개발 단계 완료", blocked=True)
    assert rc == 4 and "종결 대기" in err


def test_unknown_measurement_is_not_accepted(rl, monkeypatch):
    """측정 실패 = UNKNOWN — 그 범주는 수락 근거가 아니다 (여유로도, 부족으로도 추정하지 않음)."""
    _facts(rl, monkeypatch, UNK)
    rc, err = _hold(rl, f"R375@{K_NONE}", "자원(토큰): 세션 사용량 93% · 자원(CPU): 부하 78%")
    assert rc == 4 and "UNKNOWN" in err


# ── 정상 대조군: 실제 제약은 그대로 수락 ──
@pytest.mark.parametrize("reason", [
    "자원(토큰): 플랜 세션 사용량 99% · 재평가: 리셋 뒤",
    "자원(CPU): 부하 93% — 남은 것은 무거운 시험 묶음 실행 · 개발 단계 완료: 코드·표적 시험 · 재평가: 부하 50% 미만",
    "자원(메모리): 물리 RAM 86% · 무거운 실행 대기",
    "자원(디스크): 여유 2GB · 대용량 사본 생성 불가",
    "자원: CPU 단독 실측 — gate45 부하가 측정 오염 · 개발 단계 완료: 측정 스크립트 작성",     # 실제로 바쁠 때만 «유휴 단독 실측» 대기가 성립
])
def test_control_real_high_load_accepted(rl, monkeypatch, reason):
    _facts(rl, monkeypatch, HIGH)
    cid = f"R375@{K_NONE}"
    rc, err = _hold(rl, cid, reason, blocked=True)
    assert rc == 0, err
    assert _seen(rl)["held"][cid].get("blocked") and len(_events(rl, "blocked")) == 1


@pytest.mark.parametrize("reason", [
    "승인: M02 독립 rubric 20사례는 유료 모델 호출이 필요해 비용 승인 대기 · 자원(토큰): 세션 사용량 93% · 재평가: 비용 승인 뒤",   # 10:16:48 실기록
    "승인 appr-1234abcd 대기 · gate113 커밋 뒤 실행",
    "사용자 결정 필요: «멈춰» 지시 · 재평가: 사용자 답변 뒤",
    "파일 충돌: 다른 세션이 request-ledger.py 수정 중 (Writer=1)",
    "선행 의존: R1128 앞 작업 결과 파일이 필요함",
    "실측 조건: 같은 PC 의 무부하 기준선 필요 · 개발 단계 완료: 측정 스크립트 작성",
    "외부 조건: 다른 PC 실측 증거 도착 전 · 개발 단계 불가: 외부 PC 필요",
    "외부/사용자 결정: 검토자에게 blind 문항 24개를 요청했고 리뷰에 아직 없음 · 재평가: 문항이 올라오면",                       # 10:17:58 실기록
])
def test_control_valid_constraints_still_accepted(rl, reason):
    cid = f"R375@{K_NONE}"
    rc, err = _hold(rl, cid, reason, blocked=True)
    assert rc == 0, err
    assert _seen(rl)["held"][cid].get("blocked")


def test_control_invalid_part_is_recorded_when_valid_part_remains(rl):
    """유효 범주가 남으면 수락하되, 실측과 다른 범주는 dispatch-log 에 무효로 남는다 (수락 근거에서 제외)."""
    cid = f"R375@{K_NONE}"
    rc, err = _hold(rl, cid, "승인: 유료 호출 비용 승인 대기 · 자원(토큰): 세션 사용량 93%", blocked=True)
    assert rc == 0 and "무효 범주" in err and "사용량 13% < 멈춤선 99%" in err
    ev = _events(rl, "blocked")[0]
    assert ev["valid"] == ["승인"] and ev["invalid"][0]["cat"] == "자원(토큰)"


# ── 이미 저장된 차단: 읽을 때 재검증 ──
def _store(m, held):
    now = int(time.time())
    m._auto_file(SID).write_text(json.dumps({"held": {k: {"reason": r, "at": now, "blocked": True} for k, r in held.items()}},
                                            ensure_ascii=False), encoding="utf-8")


def test_stored_invalid_blocks_return_to_candidates_but_record_kept(rl):
    a, b, c = "R375@1111111111111111", "R375@2222222222222222", "R375@3333333333333333"
    _store(rl, {a: REAL_1, b: REAL_3, c: "승인: 유료 호출 비용 승인 대기 · 자원(토큰): 세션 사용량 93%"})
    dropped: dict = {}
    now = rl._held_now(_seen(rl), dropped=dropped)
    assert a not in now and b not in now and c in now                 # 무효 차단은 후보에서 빼지 않는다 · 유효 차단은 유지
    assert "사용량 13% < 멈춤선 99%" in dropped[a] and "고정 사본" in dropped[b]
    assert set(rl._held_now(_seen(rl), view=False)) == {a, b, c}        # 저장용 = 기록 보존 (지우지 않음)
    assert set(_seen(rl)["held"]) == {a, b, c}


def test_stored_block_valid_again_when_load_really_high(rl, monkeypatch):
    a = "R375@1111111111111111"
    _store(rl, {a: "자원(CPU): 부하 93% — 남은 것은 무거운 시험 묶음 실행 · 개발 단계 완료: 코드·표적 시험 · 재평가: 부하 50% 미만"})
    assert a not in rl._held_now(_seen(rl))
    _facts(rl, monkeypatch, HIGH)
    assert a in rl._held_now(_seen(rl))                                 # 실측이 주장을 받치면 차단 유지


def test_stored_invalid_block_is_offered_again_and_marked_once(rl, tmp_path, monkeypatch):
    """Stop 평가(independent_next): 무효 차단 후보가 다시 안내되고 · 기록에는 무효 표시(invalid) · dispatch-log hold_invalid 1회."""
    a, b = "R375@1111111111111111", "R375@2222222222222222"
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(
        {"runnable": [{"id": a, "text": f"{a} 게이트 격리 시험 개발"}, {"id": b, "text": f"{b} 유료 rubric"}]}), encoding="utf-8")
    (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(rl, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(rl, "_memory_blocked", lambda: False)
    monkeypatch.setattr(rl, "_usage_exhausted", lambda: False)
    monkeypatch.setattr(rl, "_live_gate_reservations", lambda: 1)
    monkeypatch.delenv("ORCH_AUTO_CONTINUE", raising=False)
    _store(rl, {a: REAL_4, b: "승인: 유료 호출 비용 승인 대기"})
    data = {"requests": [{"id": "R9", "session_id": SID, "status": "pending", "desc": "R375 후속 개발"}]}
    gate = [{"status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]
    msg = rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": gate}, data=data)
    assert a in msg and b not in msg, msg
    held = _seen(rl)["held"]
    assert set(held) >= {a, b} and "고정 사본" in held[a]["invalid"] and "invalid" not in held[b]
    rl.independent_next({"session_id": SID, "hook_event_name": "Stop", "background_tasks": gate}, data=data)
    assert [e["cid"] for e in _events(rl, "hold_invalid")] == [a]


# ── 12-22 독립 검토(Opus) 반례: 낱말 덧붙이기·동의어·오탐 ──
@pytest.mark.parametrize("tail", ["실측 조건", "의존", "권한", "네트워크", "승인 필요", "외부", "사용자 결정", "파일 충돌", "실측", "선행 의존"])
@pytest.mark.parametrize("blocked", [True, False])
def test_review1_bare_category_word_appended_does_not_validate(rl, tail, blocked):
    """MUST 1: «자원(CPU): 부하 78% · <범주 낱말>» — 범주 낱말만 있는 절(대상·근거 없음)은 유효 범주가 아니다."""
    rc, err = _hold(rl, f"R375@{K_NONE}", f"자원(CPU): 부하 78% · {tail}", blocked)
    assert rc == 4, (tail, err)
    assert f"R375@{K_NONE}" not in (_seen(rl).get("held") or {})


def test_review1_recap_not_bypassed_by_bare_word(rl):
    """MUST 1: 재차단 상한도 범주 낱말 덧붙이기로 뚫리지 않는다."""
    cid = f"R375@{K_NONE}"
    dep = "선행 의존: R1128 앞 작업 결과 파일이 필요함"
    for _ in range(rl._starvation_hold_max() * 2):
        assert _hold(rl, cid, dep, True)[0] == 0
    assert _hold(rl, cid, dep, True)[0] == 3
    for tail in ("권한", "네트워크", "승인 필요", "외부"):
        assert _hold(rl, cid, f"{dep} · {tail}", True)[0] == 3, tail
    assert _hold(rl, cid, f"{dep} · 승인: 유료 호출 비용 승인 대기", True)[0] == 0


@pytest.mark.parametrize("reason", ["자원(CPU): 부하 높음 실측됨", "자원(메모리): 부족 — 실측 조건", "자원: 메모리 부족 측정됨 · 재평가: 회복 뒤",
                                    "실측 조건: CPU 부하가 높아 측정 오염"])
def test_review2_resource_word_checked_before_measure_word(rl, reason):
    """MUST 2: 같은 절에 CPU·메모리 낱말이 있으면 «실측» 글자가 있어도 자원 대조가 먼저."""
    rc, err = _hold(rl, f"R375@{K_NONE}", reason, True)
    assert rc == 4 and "<" in err, err


@pytest.mark.parametrize("reason", ["선행 의존: 회귀 커밋 뒤에 가능", "선행 의존: regression run 113 commit 뒤", "파일 충돌: 검증 묶음이 고정 중",
                                    "파일 충돌: 이 세션 작업 중인 파일", "선행 의존: 묶음 push 대기"])
def test_review3_dependency_without_holder_is_invalid(rl, reason):
    """MUST 3: 게이트 동의어로 적어도, 보유 주체(다른 세션·에이전트·앞 작업·R번호) 없는 파일 충돌·의존은 무효."""
    rc, err = _hold(rl, f"R375@{K_NONE}", reason, True)
    assert rc == 4 and "보유 주체" in err, err


@pytest.mark.parametrize("reason", ["외부/사용자 결정: ChatGPT 리뷰 대기 · 개발 단계 완료", "외부 조건: 검토 결과 기다림 · 개발 단계 완료",
                                    "외부/사용자 결정: 리뷰어 판정 회신 전 · 개발 단계 완료"])
def test_review4_judge_wait_synonyms_not_blocked(rl, reason):
    """MUST 4: 리뷰·검토·회신으로 바꿔 적어도 판정 대기 = BLOCKED 로 기록되지 않는다."""
    cid = f"R375@{K_NONE}"
    rc, err = _hold(rl, cid, reason, True)
    assert rc == 0 and "차단(BLOCKED) 아님" in err, err
    assert not _seen(rl)["held"][cid].get("blocked")
    assert _hold(rl, f"R375@{K_DEV}", reason, True)[0] == 4            # 리뷰에 Claude 잔여가 있는 key = 보류도 거부


def test_review5_user_approve_wait_is_approval(rl):
    """SHOULD 5: «승인: 사용자 /approve 대기 중» 은 승인 범주 (재차단 상한 뒤에도 허용) · 대상 없는 «승인 필요» 는 대기 승인 요청 수로 대조."""
    cid = f"R375@{K_NONE}"
    for _ in range(rl._starvation_hold_max() * 2 + 1):
        assert _hold(rl, cid, "승인: 사용자 /approve 대기 중", True)[0] == 0
    rc, err = _hold(rl, "R375@dddddddddddddddd", "승인 필요 — 대기", True)
    assert rc == 4 and "대기 중 승인 요청 0건" in err


def test_review5_bare_approval_valid_when_request_really_pending(rl, monkeypatch):
    _facts(rl, monkeypatch, {**LOW, "approvals": {"state": "high", "text": "대기 중 승인 요청 2건"}})
    assert _hold(rl, f"R375@{K_NONE}", "승인 필요 — 대기", True)[0] == 0


def test_review6_disk_and_vague_resource(rl, monkeypatch):
    """SHOULD 6: 디스크 주장은 여유 공간으로 대조 · 모호한 «자원 부족» 은 CPU 하나만 높아서는 통과하지 않는다."""
    rc, err = _hold(rl, f"R375@{K_NONE}", "자원: 디스크 여유 부족 2GB", True)
    assert rc == 4 and "디스크 여유 120.0GB" in err
    _facts(rl, monkeypatch, {**LOW, "disk": HIGH["disk"]})
    assert _hold(rl, f"R375@{K_NONE}", "자원: 디스크 여유 부족 2GB", True)[0] == 0
    _facts(rl, monkeypatch, {**LOW, "cpu": HIGH["cpu"]})
    assert _hold(rl, "R375@dddddddddddddddd", "자원 부족으로 대기", True)[0] == 4
    _facts(rl, monkeypatch, {**LOW, "memory": HIGH["memory"]})
    assert _hold(rl, "R375@dddddddddddddddd", "자원 부족으로 대기", True)[0] == 0


def test_review7_cpu_high_does_not_block_development(rl, monkeypatch):
    """SHOULD 7: CPU 가 실제로 높아도 «개발 단계 불가» 근거는 아니다 (무거운 시험·실측만 보류 · 개발은 진행)."""
    _facts(rl, monkeypatch, HIGH)
    for reason in ["자원(CPU): 부하 93% · 재평가: 부하 50% 미만", "자원(CPU): 게이트가 CPU 를 쓰는 중이라 불가",
                   "개발 단계 불가: 자원(CPU) gate113 부하 중"]:
        rc, err = _hold(rl, f"R375@{K_NONE}", reason, True)
        assert rc == 4 and "개발은 진행" in err, (reason, err)
    assert _hold(rl, f"R375@{K_NONE}", "자원(CPU): 부하 93% — 남은 것은 무거운 시험 묶음 실행 · 개발 단계 완료: 코드·표적 시험", True)[0] == 0


def test_review8_fingerprint_read_does_not_measure(rl, monkeypatch):
    """SHOULD 8: 상태 지문용 읽기(verify=False)는 측정하지 않고 저장된 그대로 · 재검증 측정은 세션 상태에 60초 보관."""
    a = "R375@1111111111111111"
    _store(rl, {a: "자원(CPU): 부하 93% · 재평가: 부하 50% 미만"})
    calls = []
    monkeypatch.setattr(rl, "_hold_measure_cpu", lambda: calls.append(1) or LOW["cpu"])
    assert a in rl._held_now(_seen(rl), verify=False) and calls == []
    seen = {**_seen(rl), "_hold_facts_keep": True}
    assert a not in rl._held_now(seen) and len(calls) == 1
    assert seen["_hold_facts"]["facts"]["cpu"]["state"] == "low"
    assert a not in rl._held_now(seen) and len(calls) == 1              # 60초 안 = 다시 재지 않음
    seen["_hold_facts"]["at"] -= rl.HOLD_FACTS_TTL_SEC + 5
    assert a not in rl._held_now(seen) and len(calls) == 2              # 수명 지나면 다시 측정


def test_hold_does_not_reset_repeat_count(rl):
    """Stop 경로 검토 1: 보류는 반복 횟수(count)를 0 으로 되돌리지 않는다 (보류만 하는 턴 ≠ 진척)."""
    rl._auto_file(SID).write_text(json.dumps({"mark": "m1", "count": 2}), encoding="utf-8")
    assert _hold(rl, f"R375@{K_NONE}", "선행 의존: R1128 앞 작업 결과 파일이 필요함", False)[0] == 0
    seen = _seen(rl)
    assert seen.get("count") == 2 and seen.get("mark") == "m1"
