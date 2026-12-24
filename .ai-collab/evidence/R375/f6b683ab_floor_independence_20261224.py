"""R375@f6b683ab 2단계(정적): 하한 파일 4개가 다른 시험과 상태를 공유하는지 AST 로 찾는다.

읽기 전용 · 시험 실행 0 · 출력 = 같은 이름 .json
찾는 꼴:
  env_direct   os.environ[...] = / os.environ.update / os.putenv (monkeypatch 아님)
  chdir        os.chdir (monkeypatch.chdir 아님)
  syspath      sys.path.insert/append
  repo_write   open(..., 'w'/'a') · write_text · write_bytes · shutil.copy/rmtree 의 대상 문자열에
               tmp_path/tmpdir/mkdtemp 가 아닌 저장소 상대 경로(.claude/ 등)가 들어간 경우
  global_mut   함수 안 global 선언
  real_state   '.claude/state' 문자열 리터럴 (실제 상태 폴더 참조 후보)
"""
import ast
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
TESTS = ROOT / ".claude" / "scripts" / "tests"
FILES = [
    "test_phase20_v10_safety.py",
    "test_r325_ai_collab.py",
    "test_gate_r375_b2.py",
    "test_52603ca4_decision_subject_20261223.py",
    "test_52603ca4_decision_unit_20261214.py",
    "test_52603ca4_work_unit_scope_20261222.py",
]


def _src(node, text):
    try:
        return ast.get_source_segment(text, node) or ""
    except Exception:
        return ""


def _uses_tmp(seg):
    s = seg.lower()
    return any(k in s for k in ("tmp_path", "tmpdir", "mkdtemp", "temporarydirectory", "tmp", "fake", "sandbox"))


def _leftmost(node):
    while True:
        if isinstance(node, ast.Call):
            node = node.func
        elif isinstance(node, ast.Attribute):
            node = node.value
        elif isinstance(node, ast.BinOp):
            node = node.left
        elif isinstance(node, ast.Subscript):
            node = node.value
        else:
            break
    return node.id if isinstance(node, ast.Name) else ""


def scan(path):
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    hits = []
    module_names = set()
    for st in tree.body:
        if isinstance(st, ast.Assign):
            for t in st.targets:
                if isinstance(t, ast.Name):
                    module_names.add(t.id)

    def add(kind, node, seg):
        hits.append({"kind": kind, "line": node.lineno, "src": seg[:140]})

    for node in ast.walk(tree):
        if isinstance(node, ast.Global):
            add("global_mut", node, "global " + ",".join(node.names))
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Subscript) and "os.environ" in _src(t.value, text):
                    add("env_direct", node, _src(node, text))
        if isinstance(node, ast.Call):
            fn = _src(node.func, text)
            seg = _src(node, text)
            if fn in ("os.environ.update", "os.putenv", "os.environ.setdefault", "os.environ.pop"):
                add("env_direct", node, seg)
            elif fn == "os.chdir":
                add("chdir", node, seg)
            elif fn in ("sys.path.insert", "sys.path.append"):
                add("syspath", node, seg)
            elif fn.endswith(("write_text", "write_bytes")):
                if _leftmost(node.func) in module_names:
                    add("repo_write", node, seg)
            elif fn in ("shutil.copy", "shutil.copy2", "shutil.rmtree", "shutil.copytree", "shutil.move"):
                # 대상(두 번째 인자 · rmtree 는 첫 번째)이 모듈 상수에서 시작하면 실제 저장소 쓰기
                tgt = node.args[0] if fn == "shutil.rmtree" else (node.args[1] if len(node.args) > 1 else None)
                if tgt is not None and _leftmost(tgt) in module_names:
                    add("repo_write", node, seg)
            elif fn == "open" and len(node.args) >= 2:
                mode = _src(node.args[1], text)
                if any(m in mode for m in ("w", "a")) and _leftmost(node.args[0]) in module_names:
                    add("repo_write", node, seg)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and ".claude/state" in node.value.replace("\\", "/"):
            add("real_state", node, node.value)
    return hits


def main():
    out = {}
    for name in FILES:
        p = TESTS / name
        if not p.is_file():
            out[name] = {"missing": True}
            continue
        hits = scan(p)
        kinds = {}
        for h in hits:
            kinds[h["kind"]] = kinds.get(h["kind"], 0) + 1
        out[name] = {"lines": len(p.read_text(encoding="utf-8").splitlines()), "counts": kinds, "hits": hits}
    dst = pathlib.Path(__file__).with_suffix(".json")
    dst.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for k, v in out.items():
        print(k, v.get("lines"), v.get("counts", v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
