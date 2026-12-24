"""ai-collab-report 의 state 저장 명령은 모두 @_locked (12-23 · 12월 Fable 호출 계약 검증 3).

종전 [확인 · AST]: _save_state 를 부르는 cmd_* 16개 중 cmd_ack 만 장식자 없음 — 357줄 주석 «상태를 바꾸는 명령은 모두 @_locked» 위반.
이 시험은 같은 유형 전체(앞으로 추가될 cmd_* 포함)를 대조한다.
"""
import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "ai-collab-report.py"


def _calls_save(fn: ast.FunctionDef) -> bool:
    return any(isinstance(n, ast.Call) and getattr(n.func, "id", None) == "_save_state" for n in ast.walk(fn))


def test_every_cmd_that_saves_state_is_locked():
    tree = ast.parse(SRC.read_text(encoding="utf-8"))
    bad = []
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name.startswith("cmd_") and _calls_save(fn):
            if not any(getattr(d, "id", None) == "_locked" for d in fn.decorator_list):
                bad.append(f"{fn.name}:{fn.lineno}")
    assert not bad, bad
