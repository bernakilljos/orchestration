"""R375 12-22 R995 (사용자 «왜 저절로 개발을 안 해 · 증명해»): 판정 대기 보류(--blocked)가 리뷰가 «미충족만 독립 개발» 이라 적은
key 까지 «개발 불가» 로 묶어 후보 0 → Stop «정상 대기» 통과. 수정: 리뷰 key 별 마지막 잔여 문장 분류(dev_residual) ·
판정 대기만인 --blocked 거부 · Claude 잔여가 있으면 보류 거부·기존 보류 해제 · lanes 종류별 집계. 운영 원장·state 는 tmp 로 주입."""
import importlib.util
import json
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"
K_DEV, K_REV, K_MEAS, K_NONE = "a" * 16, "b" * 16, "c" * 16, "d" * 16
REVIEW = "\n".join([
    f"- {K_DEV}: 부분 인정. 운영 호출자 0곳은 잔여. 기존 운영 경로 재사용 가능성 확인 후 실제 연결 증거 제출.",
    f"- {K_REV}: 75/75 인정. 기존 247행 독립 대조는 잔여. 회복 증거 재제출 금지.",
    '{"request_id":"R375","verdict":"partial","key":"' + K_MEAS + '","criteria":{},"remaining":"동일 조건 A/B 최소 3회 조건 부족분만 보완."}',
    f"- {K_DEV} 이전 판정: 이 줄은 key 뒤 콜론이 없어 무시",
])
J = "판정 대기: 종결 요청 제출 · 개발 단계 완료: 재대조 / 불가: 판정 전 done·재제출 · 재평가: 이 key 판정 도착"


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_r995", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reviews").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reviews" / "R375.md").write_text(REVIEW + "\n", encoding="utf-8")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-r995")
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    return m


def _seen(rl):
    p = rl._auto_file("sess-r995")
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def test_dev_residual_owner_classification(rl):
    r = rl.dev_residual("R375")
    assert r[K_DEV]["owner"] == "claude" and r[K_DEV]["src"] == "prose"
    assert r[K_REV]["owner"] == "reviewer"
    assert r[K_MEAS]["owner"] == "measure" and r[K_MEAS]["src"] == "json"
    assert K_NONE not in r


def test_dev_residual_missing_review_is_empty(rl):
    assert rl.dev_residual("R999") == {}


def test_judge_only_blocked_refused(rl):
    assert rl.cmd_hold_next(f"R375@{K_REV}", J, blocked=True) == 4
    assert f"R375@{K_REV}" not in (_seen(rl).get("held") or {})


def test_judge_only_hold_allowed_when_only_reviewer_residual(rl):
    assert rl.cmd_hold_next(f"R375@{K_REV}", J) == 0
    assert f"R375@{K_REV}" in rl._held_now(_seen(rl))


@pytest.mark.parametrize("key", [K_DEV, K_MEAS])
def test_judge_hold_refused_when_claude_residual(rl, key):
    assert rl.cmd_hold_next(f"R375@{key}", J) == 4


def test_judge_hold_allowed_after_residual_done(rl):
    cid = f"R375@{K_DEV}"
    assert rl.cmd_hold_next(cid, J + " · 잔여 처리: 커밋 1234abcd 증거 x.md") == 0
    assert cid in rl._held_now(_seen(rl))


def test_other_constraint_blocked_unchanged(rl):
    cid = f"R375@{K_DEV}"
    assert rl.cmd_hold_next(cid, "승인: 유료 모델 승인 전 사용 금지 · 판정 대기 · 개발 단계 완료", blocked=True) == 0
    assert cid in rl._held_now(_seen(rl))


def test_existing_blocked_judge_hold_released_by_held_now(rl):
    """수정 전에 기록된 판정 대기 --blocked 보류도 Claude 잔여가 있으면 후보로 돌아온다."""
    import time
    seen = {"held": {f"R375@{K_DEV}": {"reason": J, "at": int(time.time()), "blocked": True, "review_fp": rl._review_fp("R375@x")},
                     f"R375@{K_REV}": {"reason": J, "at": int(time.time()), "blocked": True, "review_fp": rl._review_fp("R375@x")}}}
    held = rl._held_now(seen)
    assert f"R375@{K_DEV}" not in held and f"R375@{K_REV}" in held


def test_hold_kind(rl):
    assert rl.hold_kind("승인: 유료") == "승인"
    assert rl.hold_kind("외부 PC 필요") == "외부"
    assert rl.hold_kind("실측 조건: 단독 CPU") == "실측"
    assert rl.hold_kind(J) == "판정대기"
    assert rl.hold_kind("그냥") == "기타"


def test_answered_when_report_later(rl, tmp_path):
    rev = "#### 2026-12-20 16:10 개별 판정\n" + f"- {K_DEV}: 실제 연결 증거 제출 필요.\n"
    rep = "### 추가 보고 — 2026-12-22 gate\n" + f"| {K_DEV[:8]} | 연결 증거 x | 종결해 주세요 |\n"
    r = rl.dev_residual("R375", text=rev, report_text=rep)
    assert r[K_DEV]["owner"] == "answered"


def test_not_answered_when_report_earlier_or_same_unknown(rl):
    rev = "#### 2026-12-22 개별 판정\n" + f"- {K_DEV}: 실제 연결 증거 제출 필요.\n"
    rep = "### 보고 — 2026-12-20\n" + f"| {K_DEV[:8]} | 예전 |\n"
    assert rl.dev_residual("R375", text=rev, report_text=rep)[K_DEV]["owner"] == "claude"
    rep2 = "### 보고 — 2026-12-22\n" + f"| {K_DEV[:8]} | 같은 날 |\n"
    assert rl.dev_residual("R375", text=rev, report_text=rep2)[K_DEV]["owner"] == "claude"


def test_storage_keeps_released_hold_record(rl):
    """보여 줄 때만 해제하고 저장 기록은 보존 (종전: 걸러진 목록을 다시 써 보류 기록이 지워짐)."""
    import time
    seen = {"held": {f"R375@{K_DEV}": {"reason": J, "at": int(time.time()), "blocked": True, "review_fp": rl._review_fp("R375@x")}}}
    assert f"R375@{K_DEV}" not in rl._held_now(seen)
    assert f"R375@{K_DEV}" in rl._held_now(seen, view=False)
    rl._auto_file("sess-r995").write_text(json.dumps(seen, ensure_ascii=False), encoding="utf-8")
    assert rl.cmd_hold_next(f"R375@{K_REV}", J) == 0
    stored = _seen(rl)["held"]
    assert f"R375@{K_DEV}" in stored and f"R375@{K_REV}" in stored


# --- R996: «개발할 게 없으면 다른 게 없는지» · 명시 일꾼 수가 동적 결정을 덮은 사실 기록 ---

def test_collab_pending_lines_fresh_stale_broken(rl, tmp_path):
    from datetime import datetime, timedelta, timezone
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    f = st / "ai-collab-pending.json"
    now = datetime.now(timezone.utc)
    f.write_text(json.dumps({"at": now.isoformat(), "ok": True,
                             "lines": ["- 리뷰 R354: 미처리 (`.ai-collab/reviews/R354.md`)", "기타 줄"]}), encoding="utf-8")
    assert rl._collab_pending_lines() == ["리뷰 R354: 미처리 (`.ai-collab/reviews/R354.md`)"]
    f.write_text(json.dumps({"at": (now - timedelta(hours=7)).isoformat(), "ok": True, "lines": ["- 리뷰 R354: 미처리"]}), encoding="utf-8")
    assert rl._collab_pending_lines() == []
    f.write_text(json.dumps({"at": now.isoformat(), "ok": False, "lines": ["- 리뷰 R354: 미처리"]}), encoding="utf-8")
    assert rl._collab_pending_lines() == []
    f.write_text("{깨짐", encoding="utf-8")
    assert rl._collab_pending_lines() == []


def test_explicit_gate_workers_records_dynamic_budget(monkeypatch):
    import sys as _s
    lib = str(Path(__file__).resolve().parents[1] / "lib")
    if lib not in _s.path:
        _s.path.insert(0, lib)
    import independent_verifier as iv
    monkeypatch.setenv("ORCH_GATE_WORKERS", "1")
    monkeypatch.setattr(iv, "_gate_cpu_budget", lambda: (5, "시험 동적"))
    assert iv._gate_workers(Path("."), ["tests"]) == 0
    why = iv._LAST_GATE_WORKERS["why"]
    assert "명시 ORCH_GATE_WORKERS=1" in why and "동적 CPU 예산이면 5" in why


def test_reviewer_owner_when_no_resubmit_required(rl):
    rev = f"{K_DEV}: 보완 응답 접수. 반례 수정 및 시험 제출 확인. 독립 승인 검토 우선 처리. 기존 보고 재제출 및 전체 게이트 재실행 요구 없음.\n"
    assert rl.dev_residual("R375", text=rev, report_text="")[K_DEV]["owner"] == "reviewer"


def test_reviewer_owned_hold_bypasses_starvation(rl, monkeypatch):
    monkeypatch.setattr(rl, "_starvation_hold_max", lambda: 1)
    cid = f"R375@{K_REV}"
    assert rl.cmd_hold_next(cid, J) == 0
    assert rl.cmd_hold_next(cid, J) == 0            # 검토자 몫 판정 대기 = 리뷰 지문 보류 · 기아 상한 대상 아님
    assert rl.cmd_hold_next(f"R375@{K_NONE}", "자원: CPU 부하 · 개발 단계 완료") == 0
    assert rl.cmd_hold_next(f"R375@{K_NONE}", "자원: CPU 부하 · 개발 단계 완료") == 3   # 그 밖의 보류는 상한 그대로
