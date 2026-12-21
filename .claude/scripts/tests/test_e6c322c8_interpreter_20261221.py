"""R375 e6c322c8 (의존성·실행): 하위 프로세스가 PATH 의 아무 `python` 이 아니라 지금 실행 중인 같은 interpreter 를 쓰는지.

12-21 실측: adaptive-audit·audit-15-axes·final-verification·golden-test·integrated-audit 5파일 33곳이
["python", ...] 로 자식을 띄움 → 스케줄러·venv·Windows Store 별칭 환경에서 다른 interpreter(패키지 없음)로 실행될 수 있음.
정적 검사(AST) = 실행 목록 첫 원소가 리터럴 "python"/"python3" 인 곳 0건 (비교식 안의 목록은 실행이 아니므로 제외).
"""
import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / ".claude" / "scripts"
FIXED = ("adaptive-audit.py", "audit-15-axes.py", "final-verification.py", "golden-test.py", "integrated-audit.py")


def _literal_python_lists(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    parents = {}
    for node in ast.walk(tree):
        for ch in ast.iter_child_nodes(node):
            parents[ch] = node
    hits = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.List) and node.elts and isinstance(node.elts[0], ast.Constant)
                and node.elts[0].value in ("python", "python3")
                and not isinstance(parents.get(node), ast.Compare)):
            hits.append(node.lineno)
    return hits


def test_no_bare_python_exec_lists_in_scripts():
    bad = {}
    for p in SCRIPTS.rglob("*.py"):
        if "tests" in p.relative_to(SCRIPTS).parts or "__pycache__" in p.parts:
            continue
        try:
            hits = _literal_python_lists(p)
        except SyntaxError:
            continue
        if hits:
            bad[str(p.relative_to(ROOT))] = hits
    assert bad == {}, bad


def test_detector_catches_bare_python_and_ignores_compare(tmp_path):
    f = tmp_path / "x.py"
    f.write_text('import subprocess\nsubprocess.run(["python", "-V"])\nok = t == ["python", "-X"]\n'
                 'J = [("a", ["python3", "x.py"])]\n', encoding="utf-8")
    assert _literal_python_lists(f) == [2, 4]


def test_fixed_scripts_spawn_same_interpreter():
    # 고친 5파일의 실행 목록이 실제로 sys.executable 로 해석되는지 (모듈 import 없이 AST 로 첫 원소 확인)
    for name in FIXED:
        tree = ast.parse((SCRIPTS / name).read_text(encoding="utf-8"))
        firsts = [n.elts[0] for n in ast.walk(tree) if isinstance(n, ast.List) and n.elts
                  and isinstance(n.elts[0], ast.Attribute) and n.elts[0].attr == "executable"]
        assert firsts, name
    out = subprocess.run([sys.executable, "-c", "import sys;print(sys.executable)"],
                         capture_output=True, text=True, timeout=30).stdout.strip()
    assert Path(out).resolve() == Path(sys.executable).resolve()
