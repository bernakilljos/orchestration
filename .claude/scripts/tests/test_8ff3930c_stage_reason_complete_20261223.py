"""R375 8ff3930c 잔여 «skip 사유 누락» 나머지 경로 (12-23 · regression_stages 전체 대조).

test_8ff3930c_stage_skip_reason_20261223 은 Impact·Full 의 선행 실패 생략만 고쳤다. 남아 있던 빈 사유:
 ① Core·Extension·Integration 이 unmeasured 인데 detail 없음 (회귀를 안 돌았을 때 · 분류된 시험이 없을 때 · 앞 단계가 생략시켰을 때)
 ② 실행 증거 state 가 blocked(pytest 종료 코드 0·1 아님 · 실행 기록 불완전)·unmeasured(결과 없음)인데 execution.reason = None
 ③ Full 이 skip 인데 단계 사건 사유가 «계획 nodeid 없음»(=시험이 없어서로 읽힘) · Impact blocked 사유가 «영향 선택 N파일» (사유 아님)
상태 값은 바꾸지 않는다 (미측정·blocked 를 통과로 만들지 않음) — 사유만 채운다.
역검증: IV_SRC=<수정 전 판 independent_verifier.py> 이면 실패해야 한다.
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
SRC = Path(os.environ.get("IV_SRC") or (LIB / "independent_verifier.py")).resolve()
sys.path.insert(0, str(LIB))
_spec = importlib.util.spec_from_file_location("iv_8ff3930c_reason", SRC)
iv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(iv)

RULES = {"order": ["integration", "core", "extension"], "integration": ["merge-to-target"], "core": ["approval"],
         "extension": ["plugins/"]}
IDS = ["tests/test_a.py::t1", "tests/test_m.py::t2"]


def _base(tmp_path, monkeypatch):
    monkeypatch.setattr(iv, "_stage_rules", lambda: RULES)
    monkeypatch.setattr(iv, "_test_bases", lambda cwd: [Path(cwd)])
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_a.py").write_text("# approval gate\n", encoding="utf-8")       # core
    (t / "test_m.py").write_text("# merge-to-target\n", encoding="utf-8")     # integration
    return {"tests": ["tests"], "tree": "ab" * 20, "perf": {}}


def _phase(rc=0, outcomes=None, coverage=True):
    oc = {n: "passed" for n in IDS} if outcomes is None else outcomes
    return {"phase": "targeted", "state": "completed" if rc == 0 else "blocked", "planned_ids": IDS, "executed_ids": IDS,
            "outcomes": oc, "runs": 1, "runs_recorded": 1, "coverage_complete": coverage,
            "run_events": [{"run_id": "r1", "returncode": rc}], "started_at": "2026-12-23T00:00:00+00:00"}


def _stages(tmp_path, res):
    return {s["name"]: s for s in iv.regression_stages(tmp_path, res)}


def _assert_every_non_pass_has_reason(st):
    for name, s in st.items():
        if s["status"] == "pass":
            continue
        reason = s["stage_event"]["reason"]
        assert isinstance(reason, str) and reason.strip(), (name, s["status"], reason)
        if s["status"] in ("skip", "unmeasured"):
            assert (s.get("detail") or "").strip() or (s["execution"].get("reason") or "").strip(), (name, s)
        if s["execution"].get("state") in ("blocked", "unmeasured", "failed") and "planned_ids" in s["execution"] \
                and name not in ("Preflight", "Performance"):
            assert (s["execution"].get("reason") or "").strip(), (name, s["execution"].get("state"))


def test_normal_pass_unchanged(tmp_path, monkeypatch):
    """정상 입력 (옛 판에서도 통과): 끝까지 돈 단계는 pass · 사유 없음."""
    res = {**_base(tmp_path, monkeypatch), "status": "pass", "summary": "2 passed", "new_failures": [],
           "targeted_first": {"phase_evidence": _phase(), "scope_tests": ["tests"]}}
    st = _stages(tmp_path, res)
    assert st["Core"]["status"] == st["Integration"]["status"] == st["Impact"]["status"] == "pass"
    assert st["Core"]["execution"]["reason"] is None and "detail" not in st["Core"]
    assert st["Extension"]["status"] == "unmeasured" and st["Full"]["status"] == "skip"


def test_gate_not_run_names_the_verdict(tmp_path, monkeypatch):
    """회귀를 돌지 않은 판정(skip·사전 검사 실패): 2·3·5 단계 사유에 그 판정과 원인이 들어간다."""
    res = {**_base(tmp_path, monkeypatch), "status": "skip", "reason": "문서만 변경"}
    st = _stages(tmp_path, res)
    for name in ("Core", "Integration"):
        assert st[name]["status"] == "unmeasured"
        assert "회귀 실행 없음" in st[name]["detail"] and "skip" in st[name]["detail"] and "문서만 변경" in st[name]["detail"]
    assert st["Full"]["status"] == "skip"
    assert st["Full"]["stage_event"]["reason"] == "영향 범위만 (전체 회귀 조건 아님)"     # skip 사유 = 조건 아님 («계획 nodeid 없음» 아님)
    _assert_every_non_pass_has_reason(st)


def test_stage_without_files_says_so(tmp_path, monkeypatch):
    res = {**_base(tmp_path, monkeypatch), "status": "pass", "summary": "2 passed", "new_failures": [],
           "targeted_first": {"phase_evidence": _phase(), "scope_tests": ["tests"]}}
    st = _stages(tmp_path, res)
    assert st["Extension"]["status"] == "unmeasured" and st["Extension"]["files"] == 0
    assert st["Extension"]["detail"] == "이 단계로 분류된 시험 파일 없음"
    _assert_every_non_pass_has_reason(st)


def test_upstream_skip_reaches_classified_stages(tmp_path, monkeypatch):
    """바뀐 함수 시험 실패로 뒤를 생략 → Core·Integration 의 미측정 사유에도 그 원인 (종전: Impact·Full 만)."""
    res = {**_base(tmp_path, monkeypatch), "status": "regression", "full": "공통 모듈", "summary": "1 failed",
           "new_failures": ["tests/test_a.py::t1"],
           "targeted_first": {"tests": 5, "full_run": "생략 — 바뀐 함수 시험 실패", "sec": None}}
    st = _stages(tmp_path, res)
    assert st["Core"]["status"] == "fail"                                        # 새 실패가 든 단계는 그대로 fail
    assert st["Integration"]["status"] == "unmeasured"
    assert "생략 — 바뀐 함수 시험 실패" in st["Integration"]["detail"]
    assert "생략 — 바뀐 함수 시험 실패" in st["Integration"]["execution"]["reason"]
    assert "생략 — 바뀐 함수 시험 실패" in st["Impact"]["execution"]["reason"]     # 기존 계약 유지
    _assert_every_non_pass_has_reason(st)


def test_blocked_by_returncode_has_reason(tmp_path, monkeypatch):
    res = {**_base(tmp_path, monkeypatch), "status": "blocked", "summary": "x", "reason": "pytest 내부 오류",
           "targeted_first": {"phase_evidence": _phase(rc=3), "scope_tests": ["tests"]}}
    st = _stages(tmp_path, res)
    for name in ("Core", "Integration", "Impact"):
        ex = st[name]["execution"]
        assert st[name]["status"] == "unmeasured" and ex["state"] == "blocked"
        assert "종료 코드" in ex["reason"] and "3" in ex["reason"], ex["reason"]
        assert "종료 코드" in st[name]["stage_event"]["reason"]
    _assert_every_non_pass_has_reason(st)


def test_blocked_by_incomplete_record_has_reason(tmp_path, monkeypatch):
    res = {**_base(tmp_path, monkeypatch), "status": "blocked", "summary": "x",
           "targeted_first": {"phase_evidence": _phase(coverage=False), "scope_tests": ["tests"]}}
    st = _stages(tmp_path, res)
    assert st["Core"]["execution"]["state"] == "blocked"
    assert "실행 기록 불완전" in st["Core"]["execution"]["reason"]
    _assert_every_non_pass_has_reason(st)


def test_unmeasured_without_outcomes_has_reason(tmp_path, monkeypatch):
    res = {**_base(tmp_path, monkeypatch), "status": "pass", "summary": "2 passed", "new_failures": [],
           "targeted_first": {"phase_evidence": _phase(outcomes={}), "scope_tests": ["tests"]}}
    st = _stages(tmp_path, res)
    ex = st["Core"]["execution"]
    assert ex["state"] == "unmeasured" and st["Core"]["status"] == "unmeasured"
    assert "결과" in ex["reason"], ex["reason"]
    _assert_every_non_pass_has_reason(st)


def test_existing_reason_texts_kept(tmp_path, monkeypatch):
    """기존 문구 계약: 계획 없음·결과 없는 계획·실패는 종전 문구 그대로."""
    base = _base(tmp_path, monkeypatch)
    st = _stages(tmp_path, {**base, "status": "blocked", "summary": "시간 초과", "full": "x"})
    assert st["Core"]["execution"]["reason"] == "계획 nodeid 없음"
    assert st["Core"]["detail"] == "실행 미완료(blocked) — 통과 증거 아님"
    assert st["Impact"]["detail"] == "전체 회귀에 포함"
    assert st["Full"]["execution"]["reason"] == "필수 나머지 전체 단계가 시작되지 않음"
    ph = _phase(outcomes={IDS[0]: "failed", IDS[1]: "passed"})
    ph["executed_ids"] = [IDS[0]]
    st2 = _stages(tmp_path, {**base, "status": "regression", "summary": "1 failed", "new_failures": [IDS[0]],
                             "targeted_first": {"phase_evidence": ph, "scope_tests": ["tests"]}})
    assert st2["Core"]["execution"]["reason"] == "pytest 실패 결과 존재"
    assert st2["Integration"]["execution"]["reason"] == "결과가 없는 계획 nodeid 있음"


def test_full_unmeasured_after_rest_ran_has_reason(tmp_path, monkeypatch):
    """나머지 단계는 끝났는데 판정이 blocked(다른 사유) → Full 은 unmeasured · 사유가 detail(«전체 회귀 · 트리…»)로 대체되지 않는다."""
    rest = {**_phase(), "phase": "rest"}
    res = {**_base(tmp_path, monkeypatch), "status": "blocked", "summary": "2 passed", "full": "공통 모듈",
           "reason": "비교 기준선 실행 시간 초과", "rest_phase": {"phase_evidence": rest},
           "node_sets": {"runs": 1, "runs_recorded": 1, "planned_z": "x", "complete": True}}
    st = _stages(tmp_path, res)
    full = st["Full"]
    assert full["status"] == "unmeasured"
    assert full["execution"]["reason"] == "판정 blocked — 끝까지 간 판정이 아님"
    assert full["stage_event"]["reason"] == full["execution"]["reason"]
    _assert_every_non_pass_has_reason(st)
