"""197f1da1② #5 — ai-collab-report.py cmd_report 본문 갱신 경로도 closure-submitted 호출 (12-23 분리: ai-collab-report.py 변경과 같은 묶음으로 게이트 · 원래 test_197f1da1_closure_signal_20261222.py 의 시험 그대로)."""
import os
from pathlib import Path


def _acr_path():
    return Path(os.environ.get("ORCH_TEST_ACR_SRC") or Path(__file__).resolve().parents[1] / "ai-collab-report.py")


def test_5_body_update_path_calls_closure_signal():
    """#5: cmd_report 의 «본문 갱신 기록» 분기(return 전)에서도 closure-submitted 호출 — 공용 함수 경유."""
    import ast
    tree = ast.parse(_acr_path().read_text(encoding="utf-8"))
    fns = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    rep = fns["cmd_report"]

    def _calls(nodes):
        return {c.func.id for n in nodes for c in ast.walk(n) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)}
    hits = 0
    for node in ast.walk(rep):
        body = getattr(node, "body", None)
        if not isinstance(body, list):
            continue
        for i, stt in enumerate(body):
            if isinstance(stt, ast.Return) and any("본문 갱신 기록" in ast.unparse(b) for b in body[:i]):
                hits += 1
                called = _calls(body[:i])
                assert any(name in fns and "closure-submitted" in ast.unparse(fns[name]) for name in called), \
                    "본문 갱신 경로가 closure-submitted 를 부르지 않고 return"
    assert hits >= 1
    assert "closure-submitted" in ast.unparse(fns["_closure_signal"])
    assert "_closure_signal" in _calls([rep])
