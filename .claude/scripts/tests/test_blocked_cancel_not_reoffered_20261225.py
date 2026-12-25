"""12-25 실측(세션 116ad088): dispatch-end --result cancelled --evidence "BLOCKED: …" 로 막힘을 기록한 후보(R344#1·R354#25·
R375#1·R375#5 · 3eb9e34e·23538762)를 Stop 훅 [병렬 진행] 이 같은 턴에 곧바로 다시 «다음 작업» 으로 내밀었다.
independent_next 의 제외 기준이 held(보류) · busy(실행 중·판정 대기) 뿐이라 BLOCKED 취소는 아무 데도 걸리지 않았다.
보완: hold-next 와 같은 사유 검증(_hold_reason_audit)의 강한 범주(승인·외부/사용자 결정·실측된 자원)가 유효한 BLOCKED 취소만
일정 시간(기본 90분 · ORCH_BLOCKED_CANCEL_TTL_MIN) 안내에서 뺀다 — 근거 없는 취소로 기아 상한을 피하는 구멍은 만들지 않는다.
운영 원장·state 는 건드리지 않는다 (경로 전부 tmp). 각 단언의 기대값은 하나."""
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"
SID = "sess-test-bc25"
KEYS = ["aaaaaaaaaaaaaaaa", "bbbbbbbbbbbbbbbb"]
HARD = "BLOCKED(장비): 외부/사용자 결정 — ReFS 볼륨 없음 · 재평가 조건 = 장비"
SOFT = "BLOCKED: 그냥 나중에 함"


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_bc25", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".ai-collab").mkdir()
    st = {"runnable": [{"id": f"R375@{k}", "text": f"작업 {k[:4]}"} for k in KEYS]}
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", SID)
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    for k in ("usage", "memory", "cpu"):
        monkeypatch.setattr(m, f"_hold_measure_{k}", lambda k=k: {"state": "low", "text": f"{k} low (주입)"})
    return m


def _cancel(rl, cid, evidence):
    rl.cmd_dispatch("start", cid, agent="claude")
    gen = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()
           if json.loads(x).get("cid") == cid and json.loads(x).get("event") == "start"][-1]["gen"]
    rl.cmd_dispatch("end", cid, result="cancelled", evidence=evidence, token=gen)


def _msg(rl):
    payload = {"session_id": SID, "hook_event_name": "Stop",
               "background_tasks": [{"status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]}
    return rl.independent_next(payload, data={"requests": []})


def test_hard_blocked_cancel_not_reoffered(rl):
    _cancel(rl, f"R375@{KEYS[0]}", HARD)
    msg = _msg(rl)
    assert (KEYS[0][:4] in msg, KEYS[1][:4] in msg) == (False, True)


def test_soft_cancel_still_reoffered(rl):
    _cancel(rl, f"R375@{KEYS[0]}", SOFT)
    assert KEYS[0][:4] in _msg(rl)


def test_unmeasured_resource_claim_still_reoffered(rl):
    """자원 주장은 실측이 high 일 때만 강한 범주 — 지금 low 면 근거 아님 (hold-next 와 같은 기준)."""
    _cancel(rl, f"R375@{KEYS[0]}", "BLOCKED: 회귀 게이트가 도는 중 CPU 부하 오염 · 재평가 조건 = 게이트 뒤")
    assert KEYS[0][:4] in _msg(rl)


def test_blocked_cancel_expires_after_ttl(rl):
    cid = f"R375@{KEYS[0]}"
    _cancel(rl, cid, HARD)
    rows = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()]
    old = (datetime.now(timezone.utc) - timedelta(minutes=91)).isoformat(timespec="seconds")
    for r in rows:
        r["at"] = old
    rl.DISPATCH_LOG.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    assert KEYS[0][:4] in _msg(rl)


def test_recent_blocked_helper_ignores_done_and_broken_rows(rl):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ev = [{"event": "end", "cid": "R1@x", "result": "done", "evidence": HARD, "at": now},
          {"event": "end", "cid": "R1@y", "result": "cancelled", "evidence": HARD, "at": "깨진 시각"},
          {"event": "end", "cid": "R1@z", "result": "cancelled", "evidence": HARD, "at": now}]
    assert rl.dispatch_recent_blocked(ev) == {"R1@z"}


def test_hard_categories_recorded_at_cancel_and_not_remeasured(rl, monkeypatch):
    """설계 검증(12-25): 판정에 쓸 강한 범주를 취소 기록 때 한 번 재서 남긴다 → Stop 때 사유 검증(자원 측정)을 다시 하지 않음."""
    cid = f"R375@{KEYS[0]}"
    _cancel(rl, cid, HARD)
    row = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()][-1]
    calls = []
    monkeypatch.setattr(rl, "_hold_reason_audit", lambda *a, **k: calls.append(1) or {"valid": []})
    assert (row.get("hard"), cid in rl.dispatch_recent_blocked(), calls) == (["외부/사용자 결정"], True, [])


def test_resource_only_block_is_remeasured(rl, monkeypatch):
    """설계 검증 반례(12-25): 자원 주장만으로 막은 취소는 기록 때 high 였어도 지금 low 면 다시 안내 (hold 규칙과 같은 재측정)."""
    cid = f"R375@{KEYS[0]}"
    for k in ("usage", "memory", "cpu"):
        monkeypatch.setattr(rl, f"_hold_measure_{k}", lambda k=k: {"state": "high", "text": f"{k} high (주입)"})
    _cancel(rl, cid, "BLOCKED: 자원(CPU) 단독 실측 항목인데 회귀 게이트 부하 높음 · 개발 단계 완료: 측정 스크립트 준비 · 재평가 조건 = 게이트 뒤")
    row = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()][-1]
    high = cid in rl.dispatch_recent_blocked()
    for k in ("usage", "memory", "cpu"):
        monkeypatch.setattr(rl, f"_hold_measure_{k}", lambda k=k: {"state": "low", "text": f"{k} low (주입)"})
    assert (row.get("hard"), high, cid in rl.dispatch_recent_blocked()) == (["자원(CPU)"], True, False)


# 12-25 실측 2: R791#2 근거 «외부/사용자 결정: … 미측정 유지 · … «다른 PC 실측» 조건 …» 가 측정 낱말 때문에 실측 조건으로만 분류
#   → hard 칸이 빈 채 기록돼 Stop 훅이 같은 후보를 다시 안내했다. 절 머리 범주 이름·«다른 PC» 조건이 측정 낱말보다 먼저.
import os as _os

_AUDIT_PATH = Path(_os.environ.get("RL_AUDIT_PATH") or SCRIPT)


def _audit_mod():
    spec = importlib.util.spec_from_file_location("rl_bc25_audit", _AUDIT_PATH)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_leading_external_label_beats_measure_word():
    m = _audit_mod()
    a = m._hold_reason_audit("BLOCKED: 외부/사용자 결정: 창 생성 이벤트 계측은 양성 대조 실패로 미측정 유지", True, {})
    assert a["valid"] == ["외부/사용자 결정"]


def test_other_pc_condition_is_external_not_measure():
    m = _audit_mod()
    a = m._hold_reason_audit("BLOCKED: 다른 PC 실측 조건 사용자 답 대기", True, {})
    assert a["valid"] == ["외부/사용자 결정"]


def test_plain_measure_still_measure():
    m = _audit_mod()
    a = m._hold_reason_audit("BLOCKED: 유휴 시간 단독 실측 필요 — 훅 분배 지연 같은 조건 반복", True, {})
    assert a["valid"] == ["실측 조건"]



# 12-25 실측 3: 기록 때 CPU 가 순간 80% 아래로 재져 hard=[] 로 남은 «자원(CPU): 개발 단계 완료: …» 취소를
#   dispatch_recent_blocked 가 다시 재지 않고 건너뜀 → CPU 99% 인데도 8df4da0f 가 재안내됐다.
def test_empty_hard_with_resource_claim_is_remeasured(rl, monkeypatch):
    now = datetime.now(timezone.utc)
    ev = {"at": now.isoformat(), "event": "end", "cid": "R375@aaaaaaaaaaaaaaaa", "result": "cancelled", "hard": [],
          "evidence": "BLOCKED: 자원(CPU): 개발 단계 완료: 강제 종료 계측 재실행은 단독 측정 · 회귀 시험 묶음 실행 중 CPU 점유"}
    monkeypatch.setattr(rl, "_hold_measure_cpu", lambda: {"state": "high", "text": "CPU 99% (주입)"})
    assert rl.dispatch_recent_blocked([ev], now.timestamp() + 60) == {"R375@aaaaaaaaaaaaaaaa"}


def test_empty_hard_without_resource_claim_not_remeasured(rl, monkeypatch):
    now = datetime.now(timezone.utc)
    ev = {"at": now.isoformat(), "event": "end", "cid": "R375@aaaaaaaaaaaaaaaa", "result": "cancelled", "hard": [],
          "evidence": "BLOCKED: 파일 충돌·선행 의존: 앞 작업 결과 필요"}
    monkeypatch.setattr(rl, "_hold_measure_cpu", lambda: {"state": "high", "text": "CPU 99% (주입)"})
    assert rl.dispatch_recent_blocked([ev], now.timestamp() + 60) == set()



# 12-25 실측 4: Stop 안내 «못 하면 그 줄에 구체 제약 기록» 대로 적어도 _dev_backlog 가 «미착수» 낱말만 보고 계속 «남은 개발» 로 내밈
def _backlog_mod(tmp_path, text):
    m = _audit_mod()
    (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".claude" / "state" / "next-actions.md").write_text(text, encoding="utf-8")
    m.ROOT = tmp_path
    return m


def test_backlog_skips_line_with_constraint(tmp_path):
    m = _backlog_mod(tmp_path, "- 후보 A(미착수 [제약: 사용자 결정 대기]) 내용\n- 후보 B(미착수) 다른 내용\n")
    assert m._dev_backlog() == ["후보 B(미착수) 다른 내용"]


def test_backlog_skips_line_marked_resolved(tmp_path):
    m = _backlog_mod(tmp_path, "- 후보 C 미착수 [해결 · 커밋 abc]\n")
    assert m._dev_backlog() == []


def test_backlog_keeps_plain_pending(tmp_path):
    m = _backlog_mod(tmp_path, "- 후보 D 미착수 · 다음 = 코드 수정\n")
    assert m._dev_backlog() == ["후보 D 미착수"]


# 12-25 실측 3 (d09a9756): 절 머리 «외부/사용자 결정 —» 뒤의 «독립 검토 불합격»(이미 나온 결과)이 판정 대기로 잡혀 hard 빈 칸
D09 = ("BLOCKED: 외부/사용자 결정 — 재설계 2차 독립 검토 불합격(evidence/R375/x_design.md) · 동일작업 비교는 무작위 배정 없이는 "
       "측정 불가 · 재평가 조건 = 사용자가 무작위 배정 허용 여부 결정")


def test_label_with_past_review_result_is_external(rl):
    assert "외부/사용자 결정" in rl._hold_reason_audit(D09, True, {})["valid"]


@pytest.mark.parametrize("ev", ["BLOCKED: 외부/사용자 결정 — ChatGPT 판정 대기 · 개발 단계 완료",
                                "BLOCKED: 외부/사용자 결정: 독립 검토 불합격 뒤 재검토 요청 · 개발 단계 완료"])
def test_label_with_pending_review_stays_judge(rl, ev):
    a = rl._hold_reason_audit(ev, True, {})
    assert (a["judge"], "외부/사용자 결정" in a["valid"]) == (True, False)


def test_unlabeled_past_review_result_not_external(rl):
    a = rl._hold_reason_audit("BLOCKED: 재설계 독립 검토 불합격 · 나중에", True, {})
    assert "외부/사용자 결정" not in a["valid"]
