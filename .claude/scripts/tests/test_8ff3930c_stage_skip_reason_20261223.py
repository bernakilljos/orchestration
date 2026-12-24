"""R375 8ff3930c 잔여 «skip 사유» (12-23 gate120 실기록): 바뀐 함수 시험(symbol_first) 실패로 영향·전체 회귀를 생략했는데
회귀 단계표 4 Impact 는 «계획 nodeid 없음» + detail «전체 회귀에 포함», 7 Full 은 «필수 나머지 전체 단계가 시작되지 않음» 만 남아
«시험이 없어서» 인지 «앞 단계가 막아서» 인지 기록으로 구분할 수 없었다. 생략 신호(targeted_first.full_run «생략 — …») 를 사유로 붙인다.
상태(unmeasured·blocked)는 그대로 — 미측정을 통과로 바꾸지 않는다 (independent_verifier 단계표 · 임시 폴더)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import independent_verifier as iv  # noqa: E402

RULES = {"order": ["integration", "core", "extension"], "integration": ["merge-to-target"], "core": ["approval"],
         "extension": ["plugins/"]}


def _base(tmp_path, monkeypatch):
    monkeypatch.setattr(iv, "_stage_rules", lambda: RULES)
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_a.py").write_text("# approval gate\n", encoding="utf-8")
    return {"status": "regression", "full": "공통 모듈 x 를 18개 파일이 참조", "tests": ["tests"], "tree": "ab" * 20,
            "new_failures": ["tests/test_a.py::test_x"], "perf": {},
            "summary": "[바뀐 함수 시험 먼저] 1 failed, 3 passed · 영향·전체 회귀 생략"}


def test_skipped_after_symbol_failure_names_upstream_cause(tmp_path, monkeypatch):
    res = {**_base(tmp_path, monkeypatch),
           "targeted_first": {"tests": 5, "full_run": "생략 — 바뀐 함수 시험 실패", "sec": None}}
    st = {s["name"]: s for s in iv.regression_stages(tmp_path, res)}
    imp, full = st["Impact"], st["Full"]
    assert imp["status"] == "unmeasured" and full["status"] == "unmeasured"          # 상태는 그대로 (통과 아님)
    assert "생략 — 바뀐 함수 시험 실패" in imp["execution"]["reason"]
    assert "전체 회귀에 포함" not in imp["detail"] and "생략 — 바뀐 함수 시험 실패" in imp["detail"]
    assert full["execution"]["state"] == "blocked"
    assert full["execution"]["reason"].startswith("필수 나머지 전체 단계가 시작되지 않음")   # 기존 문구 유지
    assert "생략 — 바뀐 함수 시험 실패" in full["execution"]["reason"]


def test_no_skip_signal_keeps_existing_text(tmp_path, monkeypatch):
    """생략 신호가 없으면 종전 문구 그대로 (기존 계약)."""
    res = _base(tmp_path, monkeypatch)
    st = {s["name"]: s for s in iv.regression_stages(tmp_path, res)}
    assert st["Impact"]["detail"] == "전체 회귀에 포함"
    assert st["Full"]["execution"]["reason"] == "필수 나머지 전체 단계가 시작되지 않음"
    res2 = {**res, "targeted_first": {"tests": 1, "full_run": "나머지 실행", "sec": 1.0}}
    st2 = {s["name"]: s for s in iv.regression_stages(tmp_path, res2)}
    assert st2["Impact"]["detail"] == "전체 회귀에 포함"
