#!/usr/bin/env python
"""R375 a3137f0e — 환경 의존성 기계적 전수 스캐너 (읽기 전용 · 소스 수정 없음).

대상: .claude/hooks/** · .claude/scripts/** (tests 제외) · plugins/*/hooks/** · plugins/*/scripts/**
  .py = ast · .sh/.ps1/.bat = 줄 단위 정규식
분류:
  exec_git · exec_svn · exec_shell(bash/sh/cmd/powershell/pwsh) · shell_true(subprocess shell=True)
  vcs_marker(.git/.svn 경로) · head_sha(rev-parse/HEAD/SHA) · env_project_dir(CLAUDE_PROJECT_DIR)
  py_version(sys.version*) · abs_path(사용자 홈·드라이브 절대경로 리터럴)
출력: a3137f0e_env_scan.json (같은 폴더) · stdout 요약
사용: python -X utf8 a3137f0e_env_scan.py [repo_root]
"""
import ast
import json
import os
import re
import sys
import warnings
from collections import defaultdict
from pathlib import Path

warnings.simplefilter("ignore")
HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE.parents[2]
EXTS = {".py", ".sh", ".ps1", ".bat", ".cmd"}

SHELLS = {"bash", "bash.exe", "sh", "cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe"}
VCS_MARK_RX = re.compile(r"(^|[/\\\s\"'$])\.(git|svn)([/\\\s\"']|$)")
HEAD_RX = re.compile(r"rev-parse|\bORIG_HEAD\b|\bFETCH_HEAD\b|\bHEAD\b|@\{u\}|merge-base|rev-list")
ABS_RX = re.compile(r"(?i)(^|[\s\"'=(])([a-z]:[\\/]|/c/users/|/home/[a-z0-9_]|/users/[a-z0-9_])")
HANGUL = re.compile(r"[\uac00-\ud7a3]")
MSG_LINE = re.compile(r"(?i)^\s*(echo\b|printf\b|@echo\b|write-host\b|write-output\b|_notice\b|_skip\b|log\s|log_line\b)")
SUBPROC_FUNCS = {"run", "call", "check_call", "check_output", "Popen", "system", "popen",
                 "create_subprocess_exec", "create_subprocess_shell", "startfile"}


def rel(p: Path) -> str:
    return p.relative_to(ROOT).as_posix()


def collect_files():
    out = []
    bases = [ROOT / ".claude" / "hooks", ROOT / ".claude" / "scripts"]
    for pl in sorted((ROOT / "plugins").glob("*")):
        if pl.is_dir():
            bases += [pl / "hooks", pl / "scripts"]
    for b in bases:
        if not b.is_dir():
            continue
        for dp, dns, fns in os.walk(b):
            dns[:] = [d for d in dns if d not in ("__pycache__", "tests", "node_modules", ".git")]
            for fn in fns:
                p = Path(dp) / fn
                if p.suffix.lower() in EXTS:
                    out.append(p)
    return sorted(set(out))


# ---------------------------------------------------------------- Python (ast)
class PyScan(ast.NodeVisitor):
    def __init__(self, path: Path, src: str, tree: ast.AST):
        self.path, self.src, self.tree = path, src, tree
        self.points = []
        self.stack = []          # 함수/클래스 노드
        self.try_stack = []      # (try 노드, 처리 예외 이름들)
        self.parents = {}
        self.docstrings = set()
        self.module_assign = {}
        for node in ast.walk(tree):
            for ch in ast.iter_child_nodes(node):
                self.parents[ch] = node
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                b = getattr(node, "body", [])
                if b and isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], "value", None), ast.Constant) \
                        and isinstance(b[0].value.value, str):
                    self.docstrings.add(id(b[0].value))
        self.mod_which = "shutil.which" in src or "which(" in src
        # 같은 모듈 래퍼 함수의 실패 처리 여부 (try 또는 returncode 사용)
        self.wrapper_ok = {}
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                ok = any(isinstance(n, ast.Try) for n in ast.walk(node)) or \
                    any(isinstance(n, ast.Attribute) and n.attr == "returncode" for n in ast.walk(node))
                self.wrapper_ok[node.name] = self.wrapper_ok.get(node.name, False) or ok
        # 단순 대입 이름 → 리터럴 (모듈 전체 · 함수 안 포함 · 마지막 대입 우선)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                v = self._lit(node.value, depth=0)
                if v:
                    self.module_assign[node.targets[0].id] = v

    # 리터럴 해석
    def _lit(self, n, depth=1):
        if n is None or depth > 3:
            return None
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            return n.value
        if isinstance(n, ast.JoinedStr):
            for v in n.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    return v.value
                return None
        if isinstance(n, ast.BoolOp):
            for v in n.values:
                r = self._lit(v, depth + 1)
                if r:
                    return r
        if isinstance(n, ast.Call):
            fn = self._fname(n.func)
            if fn.endswith("which") and n.args:
                return self._lit(n.args[0], depth + 1)
            if fn in ("os.environ.get", "os.getenv", "environ.get") and len(n.args) >= 2:
                return self._lit(n.args[1], depth + 1)
            if fn.endswith("str") and n.args:
                return self._lit(n.args[0], depth + 1)
        if isinstance(n, ast.Name) and depth > 0:
            return self.module_assign.get(n.id) if isinstance(self.module_assign.get(n.id), str) else None
        if isinstance(n, ast.Subscript) and depth > 0:
            return None
        return None

    @staticmethod
    def _fname(f):
        parts = []
        while isinstance(f, ast.Attribute):
            parts.append(f.attr)
            f = f.value
        if isinstance(f, ast.Name):
            parts.append(f.id)
        return ".".join(reversed(parts))

    def _func(self):
        names = [getattr(s, "name", "?") for s in self.stack]
        return ".".join(names) if names else "<module>"

    def _func_node(self):
        for s in reversed(self.stack):
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                return s
        return None

    def _handling(self, node, cls):
        fnode = self._func_node()
        scope = fnode if fnode is not None else self.tree
        seg_names = set()
        attrs = set()
        calls = set()
        for n in ast.walk(scope):
            if isinstance(n, ast.Attribute):
                attrs.add(n.attr)
            elif isinstance(n, ast.Call):
                calls.add(self._fname(n.func))
            elif isinstance(n, ast.Name):
                seg_names.add(n.id)
        h = {}
        # 가장 가까운 try (같은 함수 안)
        tr = None
        for t, exc in reversed(self.try_stack):
            if fnode is None or self._inside(t, fnode):
                tr = (t, exc)
                break
        h["try"] = bool(tr)
        h["try_catches"] = tr[1] if tr else []
        h["returncode"] = "returncode" in attrs or "LASTEXITCODE" in seg_names
        h["check_true"] = any(isinstance(k, ast.keyword) and k.arg == "check" and isinstance(k.value, ast.Constant)
                              and k.value.value is True for k in self._call_keywords(node))
        h["which_in_func"] = any(c.endswith("which") for c in calls)
        h["which_in_module"] = self.mod_which
        h["exists_check"] = bool({"exists", "is_dir", "isdir", "is_file", "isfile"} & (attrs | {c.split(".")[-1] for c in calls}))
        h["suppress"] = any("suppress" in c for c in calls)
        if cls == "env_project_dir":
            h["env_default"] = self._env_default(node)
        if cls in ("exec_git", "exec_svn", "exec_shell", "shell_true"):
            ok = h["try"] or h["returncode"] or h["which_in_func"] or h["suppress"]
            if h["check_true"] and not h["try"]:
                ok = False
        elif cls == "vcs_marker":
            ok = h["try"] or h["exists_check"] or h["suppress"]
        elif cls == "head_sha":
            ok = h["try"] or h["returncode"] or h["suppress"]
        elif cls == "env_project_dir":
            ok = h["env_default"] in ("default", "or-fallback") or h["try"]
        elif cls == "py_version":
            ok = True
        else:  # abs_path
            ok = h["try"] or h["exists_check"]
        # 인자로 들어간 래퍼 함수가 실패를 처리하면 처리됨 (예: _git(root, "rev-parse"))
        wrap = None
        q = self.parents.get(node)
        for _ in range(4):
            if q is None:
                break
            if isinstance(q, ast.Call):
                leaf = self._fname(q.func).split(".")[-1]
                if leaf in self.wrapper_ok and (fnode is None or leaf != fnode.name):
                    wrap = leaf
                break
            q = self.parents.get(q)
        h["via_wrapper"] = wrap
        h["wrapper_handles"] = bool(wrap and self.wrapper_ok.get(wrap))
        if not ok and h["wrapper_handles"] and cls in ("exec_git", "exec_svn", "exec_shell", "head_sha", "vcs_marker"):
            ok = True
        h["handled"] = bool(ok)
        h["status"] = "handled" if ok else "none"
        return h

    def _call_keywords(self, node):
        p = node
        for _ in range(4):
            if isinstance(p, ast.Call):
                return p.keywords
            p = self.parents.get(p)
            if p is None:
                break
        return []

    def _env_default(self, node):
        p = self.parents.get(node)
        if isinstance(p, ast.Call):
            fn = self._fname(p.func)
            if fn.endswith("get") or fn.endswith("getenv"):
                q = self.parents.get(p)
                if isinstance(q, ast.BoolOp):
                    return "or-fallback"
                if len(p.args) >= 2 or p.keywords:
                    return "default"
                return "get-no-default"
            return "other-call"
        if isinstance(p, ast.Subscript):
            return "subscript-no-default"
        if isinstance(p, ast.Compare):
            return "membership-check"
        return "literal-other"

    @staticmethod
    def _inside(inner, outer):
        return outer.lineno <= inner.lineno <= getattr(outer, "end_lineno", 10 ** 9)

    def add(self, node, cls, detail):
        self.points.append({
            "file": rel(self.path), "line": node.lineno, "func": self._func(), "class": cls,
            "detail": detail[:160], "lang": "py", "handling": self._handling(node, cls),
        })

    # visitors
    def visit_FunctionDef(self, node):
        self.stack.append(node)
        self.generic_visit(node)
        self.stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef
    visit_ClassDef = visit_FunctionDef

    def visit_Try(self, node):
        exc = []
        for h in node.handlers:
            exc.append(ast.unparse(h.type) if h.type is not None else "<bare>")
        self.try_stack.append((node, exc))
        for s in node.body:
            self.visit(s)
        self.try_stack.pop()
        for s in node.handlers + node.orelse + node.finalbody:
            self.visit(s)

    visit_TryStar = visit_Try

    def visit_Call(self, node):
        fn = self._fname(node.func)
        last = fn.split(".")[-1]
        is_sub = last in SUBPROC_FUNCS and (fn.startswith(("subprocess", "os", "sp.", "asyncio"))
                                            or fn in ("run", "Popen", "check_output", "call", "check_call"))
        if is_sub:
            for k in node.keywords:
                if k.arg == "shell" and isinstance(k.value, ast.Constant) and k.value.value is True:
                    self.add(node, "shell_true", f"{fn}(shell=True)")
            if node.args:
                a0 = node.args[0]
                if not isinstance(a0, (ast.List, ast.Tuple)):
                    s = self._lit(a0)
                    if s:
                        tok = s.strip().split()[0].strip("\"'").lower() if s.strip() else ""
                        base = os.path.basename(tok.replace("\\", "/"))
                        if base in ("git", "git.exe"):
                            self.add(node, "exec_git", f"{fn}({s[:80]!r})")
                        elif base in ("svn", "svn.exe", "svnadmin"):
                            self.add(node, "exec_svn", f"{fn}({s[:80]!r})")
                        elif base in SHELLS:
                            self.add(node, "exec_shell", f"{fn}({s[:80]!r})")
        if fn in ("sys.version_info.__ge__",):
            pass
        self.generic_visit(node)

    def _seq_head(self, node):
        if node.elts:
            e0 = node.elts[0]
            if isinstance(e0, ast.Starred):
                return None
            return self._lit(e0)
        return None

    def visit_List(self, node):
        s = self._seq_head(node)
        par = self.parents.get(node)
        if isinstance(par, (ast.Compare, ast.comprehension, ast.For, ast.Set)) or len(node.elts) < 2:
            s = None   # 멤버십 비교·반복 대상·1원소 = 실행 인자가 아님
        if s:
            base = os.path.basename(s.replace("\\", "/")).lower()
            rest = " ".join(ast.unparse(e)[:30] for e in node.elts[1:4])
            if base in ("git", "git.exe"):
                self.add(node, "exec_git", f"[git {rest}]")
            elif base in ("svn", "svn.exe", "svnadmin"):
                self.add(node, "exec_svn", f"[svn {rest}]")
            elif base in SHELLS:
                self.add(node, "exec_shell", f"[{base} {rest}]")
        self.generic_visit(node)

    visit_Tuple = visit_List

    def visit_Attribute(self, node):
        fn = self._fname(node)
        if fn in ("sys.version_info", "sys.version", "platform.python_version", "sys.hexversion"):
            p = self.parents.get(node)
            if not (isinstance(p, ast.Attribute) and self._fname(p) in ("sys.version_info", "sys.version")):
                self.add(node, "py_version", fn)
        self.generic_visit(node)

    def visit_Constant(self, node):
        v = node.value
        if isinstance(v, str) and id(node) not in self.docstrings:
            msg = bool(HANGUL.search(v)) or len(v) > 100   # 사람용 안내 문구 = 실행 의존 아님 (abs_path 만 예외)
            if ABS_RX.search(v) and len(v) < 300 and "://" not in v:
                self.add(node, "abs_path", v[:80])
            if msg or re.search(r"\\[bsdwS]|\(\?[:!=<]|\[\^", v):   # 안내 문구·정규식 패턴 = 실행 의존 아님
                return
            if v == "CLAUDE_PROJECT_DIR" or "CLAUDE_PROJECT_DIR" in v:
                self.add(node, "env_project_dir", v[:80])
            if VCS_MARK_RX.search(v) or v in (".git", ".svn"):
                self.add(node, "vcs_marker", v[:80])
            if HEAD_RX.search(v) and len(v) < 200:
                self.add(node, "head_sha", v[:80])

    def visit_Assign(self, node):
        for t in node.targets:
            if isinstance(t, ast.Name) and re.fullmatch(r"(head|commit|base|cur|current)_?sha\d*", t.id, re.I):
                self.add(node, "head_sha", f"assign {t.id}")
        self.generic_visit(node)


def py_version_floor(tree_src: str):
    """문법상 통과하는 최소 feature_version (3.8~3.14 중) — None = 3.14 로도 실패."""
    for minor in range(8, 15):
        try:
            ast.parse(tree_src, feature_version=(3, minor))
            return f"3.{minor}"
        except SyntaxError:
            continue
        except Exception:
            return None
    return None


RUNTIME_39 = re.compile(r"\.is_relative_to\(|\.removeprefix\(|\.removesuffix\(|\bzoneinfo\b|\.with_stem\(")
RUNTIME_310 = re.compile(r"\bos\.path\.isjunction\b|\bzip\([^)]*strict=")
RUNTIME_311 = re.compile(r"\btomllib\b|\bExceptionGroup\b|datetime\.UTC\b")
RUNTIME_312 = re.compile(r"\bonexc=|\.walk\(\)|isjunction\(")


def s_parent_of(tree, node):
    for n in ast.walk(tree):
        for ch in ast.iter_child_nodes(n):
            if ch is node:
                return n
    return None


def scan_py(p: Path):
    src = p.read_text(encoding="utf-8", errors="replace")
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [], {"parse_error": f"{type(e).__name__}: {e}"}, src
    s = PyScan(p, src, tree)
    s.visit(tree)
    pep604 = []
    if "from __future__ import annotations" not in src:
        for n in ast.walk(tree):
            anns = []
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                anns = [a.annotation for a in n.args.args + n.args.kwonlyargs if a.annotation is not None] + ([n.returns] if n.returns else [])
            elif isinstance(n, ast.AnnAssign) and not isinstance(s_parent_of(tree, n), (ast.FunctionDef, ast.AsyncFunctionDef)):
                anns = [n.annotation]
            for a in anns:
                if any(isinstance(x, ast.BinOp) and isinstance(x.op, ast.BitOr) for x in ast.walk(a)):
                    pep604.append(getattr(a, "lineno", 0))
    meta = {"grammar_floor": py_version_floor(src), "pep604_runtime_annotation_lines": sorted(set(pep604))[:20],
            "runtime_needs": sorted({k for k, rx in (("3.9", RUNTIME_39), ("3.10", RUNTIME_310), ("3.11", RUNTIME_311),
                                                       ("3.12", RUNTIME_312)) if rx.search(src)} | ({"3.10"} if pep604 else set()))}
    return s.points, meta, src


# ---------------------------------------------------------------- shell 계열 (줄 정규식)
SH_RX = {
    "exec_git": re.compile(r"(^|[\s;&|(`{]|\$\()\"?git(\.exe)?\"?\s+(-C\s+\S+\s+)?[a-z][a-z-]+"),
    "exec_svn": re.compile(r"(^|[\s;&|(`{]|\$\()\"?svn(admin)?(\.exe)?\"?\s+[a-z][a-z-]+"),
    "exec_shell": re.compile(r"(?i)(^|[\s;&|(`{\"]|\$\()(bash|sh|cmd(\.exe)?|powershell(\.exe)?|pwsh)\s+(-c\b|/c\b|//c\b|-command|-file|-noprofile|-executionpolicy|-nologo|\"|\$|[\w./-]+\.(sh|ps1|bat|cmd))"),
    "vcs_marker": VCS_MARK_RX,
    "head_sha": HEAD_RX,
    "env_project_dir": re.compile(r"CLAUDE_PROJECT_DIR"),
    "py_version": re.compile(r"sys\.version|python3?(\.exe)?\s+(-V|--version)|PSVersionTable"),
    "abs_path": re.compile(r"(?i)(^|[\s\"'=(])([c-z]:[\\/]|/c/users/|/home/[a-z0-9_]|/users/[a-z0-9_])"),
}
COMMENT = {"sh": re.compile(r"^\s*#"), "ps1": re.compile(r"^\s*#"), "bat": re.compile(r"(?i)^\s*(rem\b|::|@?rem\b)")}
FUNC_RX = {"sh": re.compile(r"^\s*(function\s+)?([A-Za-z_][\w-]*)\s*\(\)\s*\{?|^\s*function\s+([A-Za-z_][\w-]*)"),
           "ps1": re.compile(r"(?i)^\s*function\s+([\w-]+)"),
           "bat": re.compile(r"^\s*:([A-Za-z_][\w-]*)")}


def scan_shell(p: Path):
    lang = {".sh": "sh", ".ps1": "ps1", ".bat": "bat", ".cmd": "bat"}[p.suffix.lower()]
    src = p.read_text(encoding="utf-8", errors="replace")
    lines = src.splitlines()
    pts = []
    func = "<top>"
    func_start = 0
    try_depth = 0
    brace = 0
    try_brace = []
    which_file = {
        "git": bool(re.search(r"command -v git|which git|Get-Command git|where git|type -p git", src)),
        "svn": bool(re.search(r"command -v svn|which svn|Get-Command svn|where svn", src)),
    }
    set_e = bool(re.search(r"^\s*set -e", src, re.M))
    # 파일 앞부분의 형상관리 표식 가드 ([ -d .../.git ] || exit 0 등) = 그 파일의 git 실행은 git 작업본에서만
    vcs_guard = bool(re.search(r"\[\s*-[de]\s+[^\]]*\.git\"?\s*\]\s*\|\|\s*exit|git rev-parse[^\n]*\|\|\s*exit",
                               "\n".join(lines[:25])))
    heredoc_end = None
    heredoc_skip = False
    for i, ln in enumerate(lines, 1):
        m = FUNC_RX[lang].match(ln)
        if m:
            func = next(g for g in m.groups()[::-1] if g) if any(m.groups()) else func
            func_start = i
        if lang == "ps1":
            if re.match(r"(?i)^\s*try\s*\{?", ln):
                try_brace.append(brace)
            brace += ln.count("{") - ln.count("}")
            while try_brace and brace <= try_brace[-1] and "}" in ln and not re.search(r"(?i)\btry\b", ln):
                try_brace.pop()
        if heredoc_end is not None:
            if ln.strip() == heredoc_end:
                heredoc_end = None
                continue
            if heredoc_skip:
                continue   # cat/tee/리다이렉트 heredoc 본문 = 이 스크립트가 실행하지 않음 (생성 파일·프롬프트 문구)
        elif lang == "sh":
            hm = re.search(r"<<-?\s*['\"]?([A-Za-z_][\w]*)['\"]?", ln)
            if hm and "<<<" not in ln:
                heredoc_end = hm.group(1)
                head = ln[:hm.start()]
                # python/node/bash 등에 넘기는 heredoc 은 실행 코드 → 스캔 유지
                heredoc_skip = not re.search(r"(?i)python|\bpy\b|\$PY|\$\{?PYTHON|node\b|\bbash\b|\bsh\b|sqlite3|powershell", head)
        if COMMENT[lang].match(ln):
            continue
        is_msg = bool(MSG_LINE.match(ln))
        code = ln
        if lang == "sh":  # 줄 끝 주석 제거 (따옴표 밖 # 근사)
            code = re.sub(r"\s#(?![^\"']*[\"'][^\"']*$).*$", "", ln)
        nxt = "\n".join(lines[i:i + 3])
        # 한글이 든 따옴표 문자열 = 사람용 안내 문구 → 실행 판정에서 제외 (abs_path 는 원문 유지)
        code_x = re.sub(r"\"[^\"]*[\uac00-\ud7a3][^\"]*\"|'[^']*[\uac00-\ud7a3][^']*'", '""', code)
        for cls, rx in SH_RX.items():
            if not rx.search(code if cls == "abs_path" else code_x):
                continue
            if is_msg and cls != "abs_path":
                continue
            if cls == "exec_shell" and lang == "sh" and re.match(r"^\s*#!", ln):
                continue
            if cls == "exec_git" and re.search(r"\bgit (hub|ignore|attributes)", code):
                continue
            hd = {}
            hd["or_fallback"] = "||" in code
            hd["in_condition"] = bool(re.match(r"(?i)^\s*(if|elif|while|until|\[\[?|if\s+not|if\s+errorlevel)\b", code)) \
                or bool(re.search(r"(?i)\bif\s+(!|not\s+)?", code))
            hd["errorlevel_next"] = bool(re.search(r"(?i)errorlevel|\$\?|\$LASTEXITCODE", code + "\n" + nxt))
            hd["try"] = bool(try_brace) if lang == "ps1" else False
            hd["erroraction"] = bool(re.search(r"(?i)-ErrorAction\s+(SilentlyContinue|Ignore|Stop)", code))
            hd["stderr_null_only"] = bool(re.search(r"2>\s*(/dev/null|\$null|nul)", code)) and not hd["or_fallback"]
            hd["which_in_file"] = which_file["svn" if cls == "exec_svn" else "git"]
            hd["set_e"] = set_e
            hd["file_vcs_guard"] = vcs_guard
            if cls in ("exec_git", "exec_svn", "exec_shell", "head_sha"):
                ok = hd["or_fallback"] or hd["in_condition"] or hd["errorlevel_next"] or hd["try"] or hd["erroraction"] \
                    or (vcs_guard and cls in ("exec_git", "head_sha"))
            elif cls == "vcs_marker":
                ok = hd["in_condition"] or bool(re.search(r"\[\s*-[def]\s|Test-Path|exist\b", code, re.I)) or hd["or_fallback"]
            elif cls == "env_project_dir":
                ok = bool(re.search(r"\$\{CLAUDE_PROJECT_DIR:-|\$\{CLAUDE_PROJECT_DIR-|CLAUDE_PROJECT_DIR:=|\$env:CLAUDE_PROJECT_DIR\s*-or|if not defined CLAUDE_PROJECT_DIR|%CLAUDE_PROJECT_DIR%", code)) \
                    or hd["in_condition"] or hd["or_fallback"]
            elif cls == "py_version":
                ok = True
            else:
                ok = hd["in_condition"] or hd["or_fallback"]
            hd["handled"] = bool(ok)
            hd["status"] = "handled" if ok else ("silent" if (hd["stderr_null_only"] and lang == "sh" and not set_e) else "none")
            pts.append({"file": rel(p), "line": i, "func": func, "class": cls, "detail": code.strip()[:160],
                        "lang": lang, "handling": hd})
    return pts, {}, src


# ---------------------------------------------------------------- 호출자 매핑

def _ref_text(r, src):
    """참조 판정용 본문 — 실행 코드만 (py: docstring·200자 넘는 안내 문자열 제외 · 셸: 주석·echo/printf 줄 제외)."""
    if r.endswith(".py"):
        try:
            tree = ast.parse(src)
        except SyntaxError:
            return src
        docs = set()
        for n in ast.walk(tree):
            if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                b = getattr(n, "body", [])
                if b and isinstance(b[0], ast.Expr) and isinstance(getattr(b[0], "value", None), ast.Constant):
                    docs.add(id(b[0].value))
        parts = []
        for n in ast.walk(tree):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs and len(n.value) <= 200:
                parts.append(n.value)
        return "\n".join(parts)
    keep = []
    for ln in src.splitlines():
        if re.match(r"(?i)^\s*(#|rem\b|::|echo\b|printf\b|@echo\b|write-host\b)", ln):
            continue
        keep.append(ln)
    return "\n".join(keep)

def load_callers(files, srcs):
    direct = defaultdict(set)   # rel file → {event label}
    settings = ROOT / ".claude" / "settings.json"
    sj = json.loads(settings.read_text(encoding="utf-8"))
    path_rx = re.compile(r"((?:\.claude|plugins)/[\w./-]+?\.(?:sh|py|ps1|bat))")
    for ev, arr in (sj.get("hooks") or {}).items():
        for m in arr:
            mt = m.get("matcher") or ""
            for h in m.get("hooks", []):
                cmd = h.get("command", "")
                for f in path_rx.findall(cmd):
                    direct[f].add(f"{ev}({mt})" if mt else ev)
    # tool-dispatch 표
    td = ROOT / ".claude" / "hooks" / "tool-dispatch.py"
    tree = ast.parse(td.read_text(encoding="utf-8"))
    ev_of = {"PRE": "PreToolUse", "POST": "PostToolUse", "SUB": "SubagentStart/Stop", "STOP_ASYNC": "Stop(async)",
             "STOP_SYNC": "Stop(sync)"}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id in ev_of:
            name = node.targets[0].id
            for el in getattr(node.value, "elts", []):
                vals = [getattr(e, "value", None) for e in el.elts]
                if name.startswith("STOP"):
                    direct[vals[2]].add(f"{ev_of[name]} via tool-dispatch")
                else:
                    direct[f".claude/hooks/tool/{vals[1]}.py"].add(f"{ev_of[name]}({vals[2]}) via tool-dispatch")
    pdp = ROOT / ".claude" / "hooks" / "prompt-dispatch.py"
    tree = ast.parse(pdp.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.List, ast.Tuple)):
            for el in node.elts:
                if isinstance(el, ast.Tuple) and len(el.elts) == 2 and all(isinstance(e, ast.Constant) for e in el.elts):
                    mod = el.elts[1].value
                    f = f".claude/hooks/prompt/{mod}.py"
                    if (ROOT / f).is_file():
                        direct[f].add("UserPromptSubmit via prompt-dispatch")
    # 디스패처 공용 모듈
    for f in (".claude/hooks/prompt/_common.py",):
        direct[f].add("UserPromptSubmit/PreToolUse/PostToolUse (공용 모듈)")
    # 참조 그래프 (basename 문자열·import)
    relfiles = [rel(p) for p in files]
    by_base = defaultdict(list)
    by_stem = defaultdict(list)
    for r in relfiles:
        by_base[os.path.basename(r)].append(r)
        if r.endswith(".py"):
            by_stem[Path(r).stem].append(r)
    edges = defaultdict(set)    # caller → callee
    for p in files:
        r = rel(p)
        src = srcs.get(r, "")
        ref_text = _ref_text(r, src)
        for base, targets in by_base.items():
            if len(base) < 6 or base == os.path.basename(r):
                continue
            if base in ref_text:
                for t in targets:
                    if t != r:
                        edges[r].add(t)
        if r.endswith(".py"):
            try:
                tr = ast.parse(src)
            except SyntaxError:
                continue
            mods = set()
            for n in ast.walk(tr):
                if isinstance(n, ast.Import):
                    for a in n.names:
                        mods.add(a.name.split(".")[-1])
                elif isinstance(n, ast.ImportFrom):
                    if n.module:
                        mods.add(n.module.split(".")[-1])
                    for a in n.names:
                        mods.add(a.name)
                elif isinstance(n, ast.Call) and PyScan._fname(n.func).endswith("import_module") and n.args \
                        and isinstance(n.args[0], ast.Constant):
                    mods.add(str(n.args[0].value).split(".")[-1])
            for m in mods:
                cands = [c for c in by_stem.get(m, []) if c != r]
                if len(cands) > 1:
                    same = [c for c in cands if os.path.dirname(c) == os.path.dirname(r)]
                    lib = [c for c in cands if "/lib/" in c]
                    cands = same or lib or cands
                for c in cands:
                    edges[r].add(c)
    # 전파 (고정점)
    events = {f: {e: f"직접({e})" for e in evs} for f, evs in direct.items()}
    changed = True
    rounds = 0
    while changed and rounds < 12:
        changed = False
        rounds += 1
        for caller, callees in edges.items():
            if caller not in events:
                continue
            for c in callees:
                tgt = events.setdefault(c, {})
                for e in events[caller]:
                    if e not in tgt:
                        tgt[e] = f"경유 {caller}"
                        changed = True
    return events, direct, edges


def classify_cadence(evset):
    keys = " ".join(evset)
    out = []
    if "PreToolUse" in keys or "PostToolUse" in keys:
        out.append("매 도구 호출")
    if "UserPromptSubmit" in keys:
        out.append("매 프롬프트")
    if "SessionStart" in keys or "SessionEnd" in keys:
        out.append("매 세션")
    if "Stop" in keys:
        out.append("매 응답 종료")
    if "Subagent" in keys or "Compact" in keys or "FileChanged" in keys or "Failure" in keys:
        out.append("이벤트")
    return out


# ---------------------------------------------------------------- 시험 매핑
def build_test_index():
    idx = []
    for td in (ROOT / ".claude" / "scripts" / "tests", ROOT / "tests"):
        if not td.is_dir():
            continue
        for p in td.rglob("test_*.py"):
            try:
                src = p.read_text(encoding="utf-8", errors="replace")
                tree = ast.parse(src)
            except Exception:
                continue
            fns = []
            for n in ast.walk(tree):
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test"):
                    seg = "\n".join(src.splitlines()[n.lineno - 1:getattr(n, "end_lineno", n.lineno)])
                    fns.append((n.name, seg))
            idx.append((rel(p), src, fns))
    return idx


def find_tests(idx, file_rel, func):
    base = os.path.basename(file_rel)
    stem = Path(file_rel).stem
    keys = {base, stem, stem.replace("-", "_"), stem.replace("_", "-")}
    leaf = func.split(".")[-1] if func not in ("<module>", "<top>") else None
    hits = []
    for tf, src, fns in idx:
        if not any(k in src for k in keys if len(k) >= 4):
            continue
        if leaf and len(leaf) >= 4:
            fn_hits = [n for n, seg in fns if re.search(r"\b" + re.escape(leaf) + r"\b", seg)]
            if fn_hits:
                hits.append(f"{tf}::{fn_hits[0]}")
                continue
        hits.append(f"{tf}::(파일 참조 · {fns[0][0] if fns else '시험 함수 없음'})")
    fn_level = [h for h in hits if "(파일 참조" not in h]
    return (fn_level + [h for h in hits if "(파일 참조" in h])[:3]


# ---------------------------------------------------------------- 환경별 예상 동작 (규칙 기반 · 추정)
def expect(cls, handled, lang):
    if cls == "exec_git":
        if handled:
            return {"git없음": "예외·rc 처리 경로로 빠짐 [추정]", "SVN만": "rc=128 처리 경로 [추정]", "둘다": "정상", "없음": "예외·rc 처리 경로 [추정]"}
        return {"git없음": "git 실행 실패(rc=128 또는 FileNotFoundError) 미처리 → 예외 전파 또는 빈 출력을 정상값으로 사용 [추정]",
                "SVN만": "rc=128 'not a git repository' 미처리 → 빈 결과를 정상으로 사용 [추정]", "둘다": "정상 [추정]",
                "없음": "git없음과 같음 [추정]"}
    if cls == "exec_svn":
        return {"git없음": "svn 도구 없으면 실패" + ("(처리됨)" if handled else " 미처리"), "SVN만": "svn 도구 있으면 정상",
                "둘다": "정상", "없음": "svn 실패" + ("(처리됨)" if handled else " 미처리") + " [추정]"}
    if cls == "head_sha":
        return {k: ("HEAD 없음 처리됨 [추정]" if handled else "HEAD/SHA 조회 실패 미처리 → 빈 SHA·예외 [추정]") if k != "둘다" else "정상"
                for k in ("git없음", "SVN만", "둘다", "없음")}
    if cls == "vcs_marker":
        return {"git없음": "표식 없음 → 분기", "SVN만": ".svn 분기 여부는 코드 의존", "둘다": "둘 중 우선순위 코드 의존", "없음": "표식 없음 분기"} if handled else \
            {k: "표식 경로 직접 사용(존재 확인 없음) → 열기 실패 가능 [추정]" for k in ("git없음", "SVN만", "둘다", "없음")}
    if cls == "env_project_dir":
        v = "형상관리 무관 · env 없으면 " + ("대체 경로" if handled else "None/KeyError·빈 문자열 [추정]")
        return {k: v for k in ("git없음", "SVN만", "둘다", "없음")}
    if cls in ("exec_shell", "shell_true"):
        v = "형상관리 무관 · bash/cmd/powershell 부재 시 " + ("처리됨" if handled else "미처리 실패 [추정]")
        return {k: v for k in ("git없음", "SVN만", "둘다", "없음")}
    if cls == "abs_path":
        return {k: "형상관리 무관 · 다른 머신에서 경로 불일치 [추정]" for k in ("git없음", "SVN만", "둘다", "없음")}
    return {k: "형상관리 무관" for k in ("git없음", "SVN만", "둘다", "없음")}


ALT = {
    "exec_git": "lib/vcs_capability.detect() 로 kind 판정 후 git 일 때만 실행 · shutil.which('git') · rc 검사",
    "exec_svn": "vcs_capability.detect() · svn 미설치 시 none 처리",
    "head_sha": "vcs_capability.detect().kind=='git' 확인 후 · 실패 시 SHA=None 명시(미측정)",
    "vcs_marker": "vcs_capability.detect() 정본 1곳으로 통일",
    "env_project_dir": "os.environ.get('CLAUDE_PROJECT_DIR') or Path(__file__).parents[N]",
    "exec_shell": "shutil.which('bash') 확인 · 없으면 건너뜀 기록",
    "shell_true": "인자 리스트 + shell=False · which 확인",
    "abs_path": "%USERPROFILE%·tempfile·환경 변수 동적 탐색",
    "py_version": "(해당 없음)",
}
ASSUME = {
    "exec_git": "git 도구가 PATH 에 있고 대상이 git 저장소", "exec_svn": "svn 도구·SVN 작업본",
    "head_sha": "git 저장소에 HEAD 커밋 존재", "vcs_marker": ".git/.svn 표식 위치·형태(폴더/파일)",
    "env_project_dir": "Claude Code 가 CLAUDE_PROJECT_DIR 를 넣어 줌", "exec_shell": "bash/cmd/powershell 실행 가능",
    "shell_true": "OS 셸 해석 규칙", "abs_path": "특정 머신 경로", "py_version": "Python 버전 분기",
}


def main():
    files = collect_files()
    points, meta, srcs, errors = [], {}, {}, []
    for p in files:
        try:
            if p.suffix == ".py":
                pts, m, src = scan_py(p)
            else:
                pts, m, src = scan_shell(p)
        except Exception as e:  # 스캔 실패도 기록 (조용히 건너뛰지 않음)
            errors.append({"file": rel(p), "error": f"{type(e).__name__}: {e}"})
            continue
        srcs[rel(p)] = src
        if m:
            meta[rel(p)] = m
        points.extend(pts)
    # 같은 파일·줄·분류 중복 제거
    seen, uniq = set(), []
    for pt in points:
        k = (pt["file"], pt["line"], pt["class"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(pt)
    points = uniq
    events, direct, edges = load_callers(files, srcs)
    tidx = build_test_index()
    tcache = {}
    for pt in points:
        ev = events.get(pt["file"], {})
        pt["callers"] = sorted(ev.keys()) if ev else ["호출자 미확인"]
        pt["caller_route"] = {e: ev[e] for e in sorted(ev)} if ev else {}
        pt["cadence"] = classify_cadence(ev.keys())
        pt["hook_path"] = bool(ev)
        pt["target"] = "오케스트레이션 자체+대상 프로젝트(install 배포)" if pt["file"].startswith((".claude/", "plugins/")) else "?"
        pt["assumption"] = ASSUME.get(pt["class"], "")
        pt["alt_path"] = ALT.get(pt["class"], "")
        pt["expected"] = expect(pt["class"], pt["handling"]["handled"], pt["lang"])
        key = (pt["file"], pt["func"])
        if key not in tcache:
            tcache[key] = find_tests(tidx, pt["file"], pt["func"])
        pt["tests"] = tcache[key] or ["없음"]
    by_cls = defaultdict(int)
    by_cls_unh = defaultdict(int)
    for pt in points:
        by_cls[pt["class"]] += 1
        if not pt["handling"]["handled"]:
            by_cls_unh[pt["class"]] += 1
    hook_unh = [pt for pt in points if pt["hook_path"] and not pt["handling"]["handled"]]
    floors = defaultdict(list)
    for f, m in meta.items():
        if m.get("grammar_floor"):
            floors[m["grammar_floor"]].append(f)
    rt = defaultdict(list)
    for f, m in meta.items():
        for v in m.get("runtime_needs", []):
            rt[v].append(f)
    summary = {
        "repo_root_name": ROOT.name,
        "files_scanned": len(files),
        "files_by_ext": {e: sum(1 for p in files if p.suffix.lower() == e) for e in sorted(EXTS)},
        "files_with_points": len({pt["file"] for pt in points}),
        "total_points": len(points),
        "by_class": dict(sorted(by_cls.items())),
        "unhandled_total": sum(by_cls_unh.values()),
        "unhandled_by_class": dict(sorted(by_cls_unh.items())),
        "hook_path_points": sum(1 for pt in points if pt["hook_path"]),
        "hook_path_unhandled": len(hook_unh),
        "hook_path_unhandled_by_class": dict(sorted(
            {c: sum(1 for pt in hook_unh if pt["class"] == c) for c in {pt["class"] for pt in hook_unh}}.items())),
        "hook_files_mapped": len(events),
        "direct_entry_files": len(direct),
        "scan_errors": errors,
        "py_grammar_floor_counts": {k: len(v) for k, v in sorted(floors.items())},
        "py_grammar_floor_ge_3_10_files": sorted(f for k, v in floors.items() if k not in ("3.8", "3.9") for f in v),
        "py_runtime_api_counts": {k: len(v) for k, v in sorted(rt.items())},
        "py_runtime_api_files": {k: sorted(v) for k, v in sorted(rt.items())},
    }
    out = {"summary": summary, "points": points,
           "edges": {k: sorted(v) for k, v in sorted(edges.items())},
           "file_events": {k: v for k, v in sorted(events.items())}}
    (HERE / "a3137f0e_env_scan.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2)[:6000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
