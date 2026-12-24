"""verify-change.py (12-23 · 사용자 «역검증·줄바꿈을 한 번에»).

재발 [확인]: contract_tests_for 출력을 $(cat …) 로 pytest 에 넘기면 Windows 줄 끝 \\r 이 파일 이름에 붙어 «시험 0건» (이 세션 12-23 11:20).
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("verify_change", ROOT / ".claude" / "scripts" / "verify-change.py")
vc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(vc)


def test_norm_strips_crlf_quotes_backslashes():
    assert vc._norm(".claude/scripts/tests/test_x.py\r") == ".claude/scripts/tests/test_x.py"
    assert vc._norm('".claude\\scripts\\tests\\test_x.py"') == ".claude/scripts/tests/test_x.py"
    assert vc._norm(str(ROOT / ".claude" / "scripts" / "x.py")) == ".claude/scripts/x.py"


def test_contracts_for_returns_existing_normalized_paths():
    got = vc.contracts_for([".claude/scripts/lib/record_call.py\r"])
    assert got and all("\r" not in t and "\\" not in t for t in got)
    assert all((ROOT / t).is_file() for t in got)


def test_count():
    assert vc._count({"results": {"a": "passed", "b": "failed", "c": "passed"}}) == {"passed": 2, "failed": 1, "skipped": 0}


def test_base_collection_error_does_not_blank_contract_baseline(monkeypatch):
    """12-23 재발 [확인]: 기준 판에 없는 모듈을 import 하는 새 시험이 수집 오류를 내면 pytest 가 전체 중단 →
    기준 판 계약 576건 결과 0건인데 PASS (state/verify-change/20261223-114209.json). 새 시험·계약을 따로 돌려야 한다."""
    new_t = ".claude/scripts/tests/test_verify_change_20261223.py"
    con_t = ".claude/scripts/tests/test_x_contract.py"

    class G:
        @staticmethod
        def _clean_env():
            return {}

        @staticmethod
        def _git(cwd, *args, isolated=False):
            return "abc123\n" if args[0] == "rev-parse" else ""

    def fake_run(cwd, tests, env, tag, timeout):
        con = {"tests.test_x_contract::test_a": "passed"}
        new = {"tests.test_verify_change_20261223::test_n": "passed"}
        if tag == "after":
            return {"rc": 0, "results": {**con, **new}, "sec": 0, "tail": []}
        if new_t in tests:  # 기준 판: 새 시험이 끼면 수집 오류로 전체 중단 (실제 pytest 동작)
            return {"rc": 2, "results": {}, "sec": 0, "tail": ["Interrupted: 1 error during collection"]}
        return {"rc": 0, "results": con, "sec": 0, "tail": []}

    monkeypatch.setattr(vc, "_gate_mod", lambda: G)
    monkeypatch.setattr(vc, "contracts_for", lambda files: [con_t])
    monkeypatch.setattr(vc, "_run_pytest", fake_run)
    out = vc.verify([".claude/scripts/x.py"], [new_t])
    assert out["contract"]["before"]["passed"] == 1, out["contract"]
    assert out["verdict"] == "PASS"


# review1052 1회차 결함 1~3 (12-23) — 거짓 PASS·클래스 시험 누락·없는 경로 예외
_NEW = ".claude/scripts/tests/test_verify_change_20261223.py"
_CON = ".claude/scripts/tests/test_ledger_args_crlf_20261223.py"
_NK = ".claude.scripts.tests.test_verify_change_20261223"
_CK = ".claude.scripts.tests.test_ledger_args_crlf_20261223"


def _verify_with(monkeypatch, after, before_new, before_con, new=_NEW):
    class G:
        @staticmethod
        def _clean_env():
            return {}

        @staticmethod
        def _git(cwd, *a, isolated=False):
            return "abc\n" if a[0] == "rev-parse" else ""

    def fake(cwd, tests, env, tag, timeout):
        if tag == "after":
            return {"rc": 0, "results": after}
        if tag == "before-new":
            return {"rc": 1, "results": before_new}
        return {"rc": 0, "results": before_con}

    monkeypatch.setattr(vc, "_gate_mod", lambda: G)
    monkeypatch.setattr(vc, "contracts_for", lambda files: [_CON])
    monkeypatch.setattr(vc, "_run_pytest", fake)
    return vc.verify(["x.py"], [new])


def test_all_skipped_new_tests_is_not_pass(monkeypatch):
    o = _verify_with(monkeypatch, {f"{_NK}::t": "skipped", f"{_CK}::a": "passed"},
                     {f"{_NK}::t": "failed"}, {f"{_CK}::a": "passed"})
    assert o["verdict"] == "BLOCKED" and o["code"] == 3


def test_class_based_new_test_fail_to_pass_is_pass(monkeypatch):
    o = _verify_with(monkeypatch, {f"{_NK}.TestX::t": "passed", f"{_CK}::a": "passed"},
                     {f"{_NK}.TestX::t": "failed"}, {f"{_CK}::a": "passed"})
    assert o["verdict"] == "PASS", o


def test_class_based_preexisting_contract_failure_not_regression(monkeypatch):
    o = _verify_with(monkeypatch, {f"{_NK}::t": "passed", f"{_CK}.TestY::a": "failed", f"{_CK}::b": "passed"},
                     {f"{_NK}::t": "failed"}, {f"{_CK}.TestY::a": "failed", f"{_CK}::b": "passed"})
    assert o["verdict"] == "PASS", o
    assert o["contract"]["preexisting_failures"] == [f"{_CK}.TestY::a"]


def test_class_based_contract_regression_detected(monkeypatch):
    o = _verify_with(monkeypatch, {f"{_NK}::t": "passed", f"{_CK}.TestY::a": "failed"},
                     {f"{_NK}::t": "failed"}, {f"{_CK}.TestY::a": "passed"})
    assert o["verdict"] == "FAIL" and o["contract"]["regressions"] == [f"{_CK}.TestY::a"]


def test_missing_new_test_path_is_blocked(monkeypatch):
    o = _verify_with(monkeypatch, {}, {}, {}, new=".claude/scripts/tests/test_no_such_file_xyz.py")
    assert o["verdict"] == "BLOCKED" and o["code"] == 3
