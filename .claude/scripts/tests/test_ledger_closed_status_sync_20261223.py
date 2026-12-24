"""원장 «닫힘» 상태 집합을 다시 정의한 소비자가 정본과 같은지 (12-23 · 12월 Fable 호출 계약 검증 5·7).

종전 [확인]: own-cleanup 열림 = pending·implemented 만 (원장 기준 열림 251 vs 8) · compact-policy 닫힘 = completed·cancelled·superseded
(원장에 없는 값 2 · deferred 등 3 누락 · 열림 365 vs 251). 정본 = request-ledger.GATE_PASS_STATUS.
"""
import ast
import importlib.util
from pathlib import Path

S = Path(__file__).resolve().parents[1]


def _sot():
    spec = importlib.util.spec_from_file_location("rl_closed_sync", S / "request-ledger.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return set(m.GATE_PASS_STATUS)


def _const(path: Path, name: str):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return set(ast.literal_eval(node.value))
    raise AssertionError(f"{path.name}: {name} 없음")


def test_own_cleanup_closed_matches_ledger():
    assert _const(S / "own-cleanup.py", "_LEDGER_CLOSED") == _sot()


def test_compact_policy_closed_matches_ledger():
    assert _const(S / "compact-policy.py", "done") == _sot()
