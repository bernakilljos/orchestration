"""R375 12-22 (사용자 «80건을 왜 기다려 개발해야지»): 판정 대기 보류가 90분마다 풀려 같은 후보를 같은 사유로 재보류만 반복하던 결함.
수정: 사유가 판정 대기면 리뷰 파일 지문(review_fp)을 함께 기록 → 리뷰가 안 바뀌면 90분 넘어도 유지(최대 JUDGE_HOLD_MAX_H) ·
리뷰가 바뀌면 90분 전이라도 즉시 다시 후보. 그 밖의 보류(자원·게이트 등)는 종전 90분 그대로. 운영 원장·state 는 tmp 로 주입."""
import importlib.util
import json
import os
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_judge_fp", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reviews").mkdir(parents=True)
    (tmp_path / ".ai-collab" / "reviews" / "R375.md").write_text("review v1\n", encoding="utf-8")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-judge-fp")
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    return m


def _res(m, monkeypatch, state):
    """자원 실측 주입 — 12-22 R375: 보류 사유의 자원(CPU·메모리·사용량) 주장은 실측과 대조된다 (request-ledger._hold_measure_*).
    시험이 실제 PC 부하에 좌우되지 않게 측정을 주입 · 계약 의미(실제로 자원이 높으면 보류 유지)는 그대로."""
    for k in ("usage", "memory", "cpu"):
        monkeypatch.setattr(m, f"_hold_measure_{k}", lambda k=k: {"state": state, "text": f"{k} {state} (주입)"})


def _seen(rl):
    return json.loads(rl._auto_file("sess-judge-fp").read_text(encoding="utf-8"))


def _age(rl, cid, sec):
    p = rl._auto_file("sess-judge-fp")
    d = json.loads(p.read_text(encoding="utf-8"))
    d["held"][cid]["at"] = int(time.time() - sec)
    p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")


J = "외부/사용자 결정: 보고 제출 → ChatGPT 판정 대기 · 개발 단계 완료"
R = "자원: 게이트 실행 중 CPU 부하 · 개발 단계 완료"


def test_judge_hold_records_review_fp(rl):
    cid = "R375@aaaaaaaaaaaaaaaa"
    assert rl.cmd_hold_next(cid, J, blocked=True) == 0
    assert _seen(rl)["held"][cid]["review_fp"] == rl._review_fp(cid)


def test_judge_hold_survives_90min_while_review_unchanged(rl):
    cid = "R375@aaaaaaaaaaaaaaaa"
    rl.cmd_hold_next(cid, J, blocked=True)
    _age(rl, cid, (rl.BG_MAX_MIN + 30) * 60)
    assert cid in rl._held_now(_seen(rl))                       # 종전엔 여기서 풀림(재보류 반복의 원인)


def test_judge_hold_released_when_review_changes(rl):
    cid = "R375@aaaaaaaaaaaaaaaa"
    rl.cmd_hold_next(cid, J, blocked=True)
    p = rl.ROOT / ".ai-collab" / "reviews" / "R375.md"
    p.write_text("review v1\nnew verdict\n", encoding="utf-8")
    st = p.stat()
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    assert cid not in rl._held_now(_seen(rl))                   # 새 판정이 오면 90분 전이라도 즉시 다시 후보


def test_judge_hold_capped(rl):
    cid = "R375@aaaaaaaaaaaaaaaa"
    rl.cmd_hold_next(cid, J, blocked=True)
    _age(rl, cid, rl.JUDGE_HOLD_MAX_H * 3600 + 60)
    assert cid not in rl._held_now(_seen(rl))                   # 상한 지나면 풀림 (영구 보류 X)


def test_resource_hold_keeps_90min_contract(rl, monkeypatch):
    _res(rl, monkeypatch, "high")                              # 실제로 자원이 높을 때의 계약 (12-22 실측 대조 · 기대값 그대로)
    cid = "R375@bbbbbbbbbbbbbbbb"
    rl.cmd_hold_next(cid, R, blocked=True)
    assert "review_fp" not in _seen(rl)["held"][cid]
    assert cid in rl._held_now(_seen(rl))
    _age(rl, cid, (rl.BG_MAX_MIN + 1) * 60)
    assert cid not in rl._held_now(_seen(rl))                   # 기존 계약 그대로


def test_missing_review_file_falls_back_to_90min(rl):
    cid = "R999@cccccccccccccccc"                                # 리뷰 파일 없음 → 지문 없음 → 종전 90분
    rl.cmd_hold_next(cid, J, blocked=True)
    assert "review_fp" not in _seen(rl)["held"][cid]
    _age(rl, cid, (rl.BG_MAX_MIN + 1) * 60)
    assert cid not in rl._held_now(_seen(rl))


X = "외부 조건: 다른 PC 실측 증거 도착 전 · 개발 단계 불가: 외부 PC 필요"
T = "실측 조건: 09:00 이후 회수 · 개발 단계 완료"


def test_external_hold_uses_review_fp(rl):
    cid = "R375@dddddddddddddddd"
    rl.cmd_hold_next(cid, X, blocked=True)
    fp = _seen(rl)["held"][cid].get("review_fp")
    assert fp and fp == rl._review_fp(cid)
    _age(rl, cid, (rl.BG_MAX_MIN + 30) * 60)
    assert cid in rl._held_now(_seen(rl))                       # 외부 조건도 리뷰가 안 바뀌면 90분 넘어 유지


def test_time_condition_hold_keeps_90min(rl):
    cid = "R375@cccccccccccccccc"
    rl.cmd_hold_next(cid, T, blocked=True)
    assert "review_fp" not in _seen(rl)["held"][cid]           # 시각 조건은 지문 보류 아님 (90분 뒤 재확인)


def test_resource_hold_refused_when_measured_low(rl, monkeypatch):
    """대조: 같은 사유(«자원: 게이트 실행 중 CPU 부하 · 개발 단계 완료»)라도 실측이 낮으면 차단 거부 · 저장돼 있던 것도 후보로 복귀."""
    _res(rl, monkeypatch, "low")
    cid = "R375@bbbbbbbbbbbbbbbb"
    assert rl.cmd_hold_next(cid, R, blocked=True) == 4
    assert cid not in (json.loads(rl._auto_file("sess-judge-fp").read_text(encoding="utf-8")).get("held") or {}
                       if rl._auto_file("sess-judge-fp").exists() else {})
    _res(rl, monkeypatch, "high")
    assert rl.cmd_hold_next(cid, R, blocked=True) == 0
    assert cid in rl._held_now(_seen(rl))
    _res(rl, monkeypatch, "low")
    assert cid not in rl._held_now(_seen(rl))                   # 부하가 내려가면 90분 전이라도 후보로
    assert cid in rl._held_now(_seen(rl), view=False)           # 기록은 보존
