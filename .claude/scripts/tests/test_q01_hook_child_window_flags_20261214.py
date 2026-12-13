"""R791 Q01: 훅(.claude/hooks/**.py · 디스패처가 실제로 부르는 것)의 외부 프로그램 subprocess 호출은 창 숨김 플래그를 넘긴다.
실측(12-14): 기존 R376/R377 재검증 문서가 «외부 프로그램(git·bash) 호출은 모두 헬퍼 사용» 이라 했으나
inject_compact_reminder(git) · approval_gate_detect(git 3) · block_visible_windows(cygpath) · session_write_guard(git) 6곳이 플래그 없음.
콘솔 있는 부모에서는 물려받아 창이 안 뜨지만 콘솔 없는 부모(R376 경로)에서는 git/cygpath 가 새 콘솔 창을 만들 수 있다.
판정 = AST: subprocess.run/Popen/call/check_output/check_call 호출에 creationflags 키워드 또는 **kw(그 kw 에 creationflags) 가 있어야 함."""
import ast
from pathlib import Path

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
CALLS = {"run", "Popen", "call", "check_output", "check_call"}


def _kw_dicts_with_flags(tree) -> set:
    """`kw = dict(..., creationflags=...)` 또는 `kw["creationflags"] = …` 가 있는 이름."""
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Call) and getattr(n.value.func, "id", "") == "dict":
            if any(k.arg == "creationflags" for k in n.value.keywords):
                names |= {t.id for t in n.targets if isinstance(t, ast.Name)}
        if isinstance(n, ast.Assign):
            vals = [n.value.body, n.value.orelse] if isinstance(n.value, ast.IfExp) else [n.value]   # kw = {...} if nt else {}
            if any(isinstance(v, ast.Dict) and any(isinstance(k, ast.Constant) and k.value == "creationflags" for k in v.keys)
                   for v in vals):
                names |= {t.id for t in n.targets if isinstance(t, ast.Name)}
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) and t.slice.value == "creationflags":
                    if isinstance(t.value, ast.Name):
                        names.add(t.value.id)
    return names


def _violations(path: Path) -> list:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    ok_kw = _kw_dicts_with_flags(tree)
    out = []
    for n in ast.walk(tree):
        if not (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in CALLS
                and getattr(n.func.value, "id", "") == "subprocess"):
            continue
        if any(k.arg == "creationflags" for k in n.keywords):
            continue
        if any(k.arg is None and isinstance(k.value, ast.Name) and k.value.id in ok_kw for k in n.keywords):
            continue
        out.append(f"{path.relative_to(HOOKS).as_posix()}:{n.lineno}")
    return out


FIXED = ["prompt/inject_compact_reminder.py", "tool/approval_gate_detect.py", "tool/block_visible_windows.py",
         "tool/session_write_guard.py", "tool/log_subagent.py"]
# 잔여: hooks/post_write_pycheck.py (루트 · 디스패처 미등록 옛 사본 — 등록본은 tool/post_write_pycheck.py 로 헬퍼 사용) · 이번 범위 밖


def test_fixed_hooks_pass_window_flags():
    bad = [v for f in FIXED for v in _violations(HOOKS / f)]
    assert bad == [], bad


def test_scanner_detects_missing_flag(tmp_path):
    """역검증 — 플래그 없는 호출은 잡고, kw 경유·직접 지정은 통과."""
    f = tmp_path / "x.py"
    f.write_text("import subprocess\nsubprocess.run(['git'])\nkw = dict(creationflags=0)\nsubprocess.run(['git'], **kw)\n"
                 "subprocess.run(['git'], creationflags=1)\n", encoding="utf-8")
    global HOOKS
    old, HOOKS = HOOKS, tmp_path
    try:
        assert _violations(f) == ["x.py:2"]
    finally:
        HOOKS = old


def test_all_hooks_inventory_reported():
    """전체 훅 미적용 목록 (정보 · 실패 아님): 이번 수정 범위 밖 잔여를 숨기지 않고 남김."""
    rest = []
    for f in sorted(HOOKS.rglob("*.py")):
        try:
            rest += _violations(f)
        except SyntaxError:
            rest.append(f"{f.relative_to(HOOKS).as_posix()}: 구문 해석 불가")
    print("잔여 후보", len(rest), rest[:40])
