"""R375 996f622c «간접호출_버전_자식상속_원문범위매핑» (2026-12-15) — 12-13 근사치(180+·20+)를 AST 정확 집계로 대체.

파이썬: subprocess.run/Popen/call/check_call/check_output · os.system/startfile/popen 호출마다
  파일:줄·함수 · 창 플래그 인자(creationflags/startupinfo 식) · 자식 상속 관련 인자(close_fds·start_new_session·
  DETACHED/NEW_PROCESS_GROUP·stdin/stdout) · shell=True · 같은 함수/모듈의 버전·OS 분기(os.name·sys.platform·
  sys.version_info·platform.) · 원문 범위 분류(경로 기준).
간접 호출: spawn 을 직접 하는 함수(wrapper) 를 다른 함수가 부르는 지점 — 모듈 안 이름 호출 + `from X import f`/`X.f` 1단계.
셸 스크립트(.bat/.cmd/.ps1/.sh): start(/b·/min 여부)·Start-Process(-WindowStyle Hidden·-NoNewWindow)·cmd /k·schtasks /create.
읽기 전용 · 경로 저장소 상대.  사용: python -X utf8 996f622c_spawn_ast_map_20261215.py > 결과.json
"""
import ast
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else HERE.parents[2]
DIRS = [".claude/hooks", ".claude/scripts", "plugins", "setup"]
SKIP = ("/tests/", "/test_", "/test-", "/backups/", "/node_modules/", "/_archive/", "/archive/")
SPAWN = {("subprocess", f) for f in ("run", "Popen", "call", "check_call", "check_output", "getoutput", "getstatusoutput")} | \
        {("os", f) for f in ("system", "startfile", "popen", "spawnl", "spawnv", "execv", "execvp")}
VER_RX = re.compile(r"os\.name|sys\.platform|sys\.version_info|platform\.(system|release|version)|IS_WIN|_WIN\b")

SCOPES = [  # 원문 범위: 창 방지/wrapper/Hook/launcher/스케줄러/전파/캡처/MCP/statusline/Windows shell
    ("statusline", re.compile(r"statusline")),
    ("mcp", re.compile(r"mcp")),
    ("capture", re.compile(r"screenshot|capture|playwright|render-|verify-image|smoke-test")),
    ("propagation", re.compile(r"merge-to-target|install-to|sync-|propagat|deploy|install")),
    ("scheduler", re.compile(r"schtask|scheduler|watchdog|cron|daily-|orca-10min|loop")),
    ("launcher", re.compile(r"-auto|launch|claude-terminal|worker|broker|runner|dispatch")),
    ("window_guard", re.compile(r"_common\.py|visible-window|win_spawn|consoleless|cli_sentinel")),
    ("hook", re.compile(r"^\.claude/hooks/|/hooks/")),
]


def scope_of(rel):
    for name, rx in SCOPES:
        if rx.search(rel):
            return name
    return "script"


def files(exts):
    out = []
    for d in DIRS:
        b = ROOT / d
        if b.exists():
            for p in b.rglob("*"):
                r = "/" + p.relative_to(ROOT).as_posix()
                if p.is_file() and p.suffix.lower() in exts and not any(s in r for s in SKIP):
                    out.append(p)
    return sorted(out)


def dotted(n):
    parts = []
    while isinstance(n, ast.Attribute):
        parts.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        parts.append(n.id)
    return ".".join(reversed(parts))


class V(ast.NodeVisitor):
    def __init__(self, src, rel):
        self.src, self.rel = src, rel
        self.stack, self.calls, self.spawns, self.aliases = [], [], [], {}
        self.functions = []
        self.version_branches = []

    def visit_Import(self, n):
        for a in n.names:
            self.aliases[a.asname or a.name] = a.name

    def visit_ImportFrom(self, n):
        for a in n.names:
            self.aliases[a.asname or a.name] = f"{n.module}.{a.name}" if n.module else a.name

    def _fn(self, n):
        self.functions.append(n.name)
        self.stack.append(n)
        self.generic_visit(n)
        self.stack.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = _fn

    def visit_Call(self, n):
        d = dotted(n.func)
        head, _, tail = d.rpartition(".")
        head = self.aliases.get(head, head)
        if not head and d in self.aliases:          # from subprocess import run
            head, _, tail = self.aliases[d].rpartition(".")
        fn = self.stack[-1] if self.stack else None
        fname = fn.name if fn else "<module>"
        if (head, tail) in SPAWN:
            kw = {k.arg: ast.get_source_segment(self.src, k.value) or "?" for k in n.keywords if k.arg}
            body = ast.get_source_segment(self.src, fn) if fn else self.src
            flag = kw.get("creationflags")
            self.spawns.append({
                "file": self.rel, "line": n.lineno, "func": fname, "api": f"{head}.{tail}", "scope": scope_of(self.rel),
                "creationflags": flag, "startupinfo": kw.get("startupinfo"),
                "flag_kind": ("none" if flag is None and "startupinfo" not in kw and "**" not in (ast.get_source_segment(self.src, n) or "")
                              else "kwargs_spread" if flag is None and "startupinfo" not in kw
                              else "dynamic_helper" if flag and re.search(r"creationflags\(|_cf\(|_nowin|NO_WINDOW_FLAGS|_flags\(", flag)
                              else "constant" if flag else "startupinfo_only"),
                "shell_true": kw.get("shell") == "True",
                "inherit": {k: kw[k] for k in ("close_fds", "start_new_session", "stdin", "stdout", "stderr", "env") if k in kw},
                "detached": bool(flag and re.search(r"DETACHED|NEW_PROCESS_GROUP|BREAKAWAY", flag)),
                "version_guard": bool(VER_RX.search(body or "")),
                "timeout": "timeout" in kw,
            })
        elif d and fn is not None:
            self.calls.append((fname, d, self.aliases.get(d.split(".")[0], d.split(".")[0]), n.lineno))
        self.generic_visit(n)

    def visit_If(self, n):
        self._version_branch(n.test, n.body, n.orelse)
        self.generic_visit(n)

    def visit_IfExp(self, n):
        self._version_branch(n.test, [n.body], [n.orelse])
        self.generic_visit(n)

    def _version_branch(self, test, body, otherwise):
        test_src = ast.get_source_segment(self.src, test) or ast.unparse(test)
        if not VER_RX.search(test_src):
            return
        categories = []
        for label, rx in (
            ("os_name", re.compile(r"\bos\.name\b")),
            ("sys_platform", re.compile(r"\bsys\.platform\b")),
            ("python_version", re.compile(r"\bsys\.version_info\b")),
            ("platform_release", re.compile(r"\bplatform\.(?:system|release|version)\b")),
            ("windows_flag", re.compile(r"\b(?:IS_WIN|_WIN)\b")),
        ):
            if rx.search(test_src):
                categories.append(label)

        def body_kinds(nodes):
            subtree = [x for node in nodes for x in ast.walk(node)]
            calls = [x for x in subtree if isinstance(x, ast.Call)]
            names = [dotted(x.func).lower() for x in calls]
            kinds = []
            if any(any((head, tail) in SPAWN for head, tail in [name.rsplit(".", 1)]) for name in names if "." in name):
                kinds.append("process_creation")
            rendered = " ".join((ast.get_source_segment(self.src, x) or "") for x in nodes).lower()
            if any(token in rendered for token in ("tasklist", "taskkill", "createprocess", "creationflags", "startupinfo")):
                kinds.append("process_management_or_flags")
            if any(token in rendered for token in ("path", "directory", "os.sep", "platform")):
                kinds.append("path_or_platform_behavior")
            if not kinds:
                kinds.append("other_behavior")
            return kinds

        self.version_branches.append({
            "file": self.rel, "line": test.lineno, "condition": test_src,
            "categories": categories, "then_content": body_kinds(body),
            "else_content": body_kinds(otherwise) if otherwise else [],
        })


SH = {
    "start_visible": re.compile(r"(?i)(^|[\s&|(])start\s+(?!.*(/b\b|/min\b|//b\b))"),
    "start_hidden": re.compile(r"(?i)(^|[\s&|(])start\s+.*(/b\b|/min\b|//b\b)"),
    "cmd_k": re.compile(r"(?i)\bcmd(\.exe)?\s+/k\b"),
    "start_process_hidden": re.compile(r"(?i)Start-Process\b.*(-WindowStyle\s+Hidden|-NoNewWindow)"),
    "start_process_visible": re.compile(r"(?i)Start-Process\b(?!.*(-WindowStyle\s+Hidden|-NoNewWindow))"),
    "schtasks_create": re.compile(r"(?i)\bschtasks(\.exe)?\s+/create\b"),
    "ps_hidden": re.compile(r"(?i)powershell(\.exe)?\s.*-WindowStyle\s+Hidden"),
}
COMMENT = re.compile(r"(?i)^\s*(#|rem\b|::|@rem\b)")
ECHO = re.compile(r"(?i)^\s*@?(echo|write-host|printf)\b")


def main():
    spawns, wrappers, calls, version_branches, functions = [], defaultdict(set), [], [], []
    for p in files({".py"}):
        rel = p.relative_to(ROOT).as_posix()
        src = p.read_text(encoding="utf-8", errors="replace")
        try:
            t = ast.parse(src)
        except SyntaxError:
            continue
        v = V(src, rel)
        v.visit(t)
        spawns += v.spawns
        version_branches += v.version_branches
        functions += [(rel, name) for name in v.functions]
        for s in v.spawns:
            if s["func"] != "<module>":
                wrappers[(rel, s["func"])].add(s["flag_kind"])
        calls += [(rel,) + c for c in v.calls]
    # 간접 호출: wrapper 이름을 다른 함수가 부르는 지점 (같은 모듈 · 또는 모듈 이름으로 import 한 것)
    by_name = defaultdict(list)
    for (rel, fn), kinds in wrappers.items():
        by_name[fn].append((rel, kinds))
    indirect = []
    edges = []
    by_function_name = defaultdict(list)
    for rel, fn in functions:
        by_function_name[fn].append(rel)
    for rel, caller, d, root, line in calls:
        name = d.rsplit(".", 1)[-1]
        for target_rel in by_function_name.get(name, []):
            mod = Path(target_rel).stem.replace("-", "_")
            same = target_rel == rel and "." not in d
            imported = mod in root or mod in d
            if (same or imported) and not (target_rel == rel and caller == name):
                edges.append(((rel, caller), (target_rel, name), line))
        for wrel, kinds in by_name.get(name, []):
            mod = Path(wrel).stem.replace("-", "_")
            same = wrel == rel and "." not in d
            imported = mod in root or mod in d
            if (same or imported) and not (wrel == rel and caller == name):
                source = (rel, caller)
                target = (wrel, name)
                indirect.append({"file": rel, "line": line, "caller": caller, "wrapper": f"{wrel}:{name}",
                                 "wrapper_flags": sorted(kinds), "scope": scope_of(rel)})

    # 고정점으로 직접 생성 함수와 간접 wrapper 호출 함수를 모두 찾고, 2단계 이상 체인을 보존한다.
    direct = {(rel, fn): sorted(kinds) for (rel, fn), kinds in wrappers.items()}
    reachable = set(direct)
    changed = True
    while changed:
        changed = False
    for caller, target, _ in edges:
            if target in reachable and caller not in reachable:
                reachable.add(caller)
                changed = True
    graph = defaultdict(list)
    for caller, target, line in edges:
        if target in reachable:
            graph[caller].append((target, line))

    def spawn_paths(start, path, seen, limit=8):
        if len(path) >= limit:
            return []
        found = []
        for target, line in graph.get(start, []):
            if target in seen:
                continue
            next_path = path + [target]
            if target in direct:
                found.append((next_path, line))
            else:
                found.extend(spawn_paths(target, next_path, seen | {target}, limit))
        return found

    wrapper_chains = []
    for start in sorted(reachable - set(direct)):
        for path, line in spawn_paths(start, [start], {start}):
            if len(path) >= 3:
                wrapper_chains.append({
                    "chain": [f"{rel}:{fn}" for rel, fn in path],
                    "depth": len(path) - 1,
                    "call_line": line,
                    "terminal_flags": direct[path[-1]],
                })

    # 창 플래그가 없는 직접 spawn까지 이어지는 부모 함수 경로를 후보 증거로 별도 보존한다.
    reverse = defaultdict(list)
    for caller, target, line in edges:
        reverse[target].append((caller, line))
    spawn_flags = defaultdict(list)
    spawn_sites = defaultdict(list)
    for s in spawns:
        if s["func"] != "<module>":
            spawn_flags[(s["file"], s["func"])].append(s["flag_kind"])
            spawn_sites[(s["file"], s["func"])].append(s["line"])
    unspecified_spawn_parent_chains = []
    for child, kinds in sorted(direct.items()):
        if "none" not in kinds:
            continue
        frontier = [(child, [child], {child})]
        while frontier:
            node, path, seen = frontier.pop(0)
            for parent, line in reverse.get(node, []):
                if parent in seen:
                    continue
                parent_flags = spawn_flags.get(parent, [])
                next_path = [parent] + path
                unspecified_spawn_parent_chains.append({
                    "chain": [f"{rel}:{fn}" for rel, fn in next_path],
                    "line": line,
                    "unspecified_spawn": f"{child[0]}:{child[1]}",
                    "unspecified_spawn_lines": spawn_sites.get(child, []),
                    "parent_spawn_flags": sorted(parent_flags),
                    "parent_has_nonempty_spawn_flags": bool(parent_flags and any(x != "none" for x in parent_flags)),
                })
                frontier.append((parent, next_path, seen | {parent}))
    sh = []
    for p in files({".bat", ".cmd", ".ps1", ".sh"}):
        rel = p.relative_to(ROOT).as_posix()
        for i, ln in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if COMMENT.match(ln) or ECHO.match(ln):
                continue
            for k, rx in SH.items():
                if rx.search(ln) and not (k.startswith("start_") and p.suffix == ".ps1" and "Start-Process" not in ln and k in ("start_visible", "start_hidden")):
                    sh.append({"file": rel, "line": i, "kind": k, "scope": scope_of(rel), "code": ln.strip()[:140]})
    out = {
        "py_files": len(files({".py"})), "spawn_sites": len(spawns),
        "by_api": dict(Counter(s["api"] for s in spawns)),
        "by_flag_kind": dict(Counter(s["flag_kind"] for s in spawns)),
        "by_scope_flag": {f"{a}|{b}": n for (a, b), n in sorted(Counter((s["scope"], s["flag_kind"]) for s in spawns).items())},
        "shell_true": [f"{s['file']}:{s['line']}" for s in spawns if s["shell_true"]],
        "detached": [f"{s['file']}:{s['line']}" for s in spawns if s["detached"]],
        "start_new_session": [f"{s['file']}:{s['line']}" for s in spawns if "start_new_session" in s["inherit"]],
        "version_guarded": sum(s["version_guard"] for s in spawns),
        "no_timeout_run": sum(1 for s in spawns if not s["timeout"] and s["api"] in ("subprocess.run", "subprocess.check_output", "subprocess.call")),
        "wrappers": len(wrappers), "indirect_calls": len(indirect),
        "indirect_by_wrapper_flag": dict(Counter("|".join(x["wrapper_flags"]) for x in indirect)),
        "wrapper_reachable_fixed_point": len(reachable),
        "wrapper_chains_depth_2_plus": len(wrapper_chains),
        "wrapper_chains": wrapper_chains,
        "version_branch_count": len(version_branches),
        "version_branch_categories": dict(Counter(c for b in version_branches for c in b["categories"])),
        "version_branch_content": dict(Counter(c for b in version_branches for c in b["then_content"] + b["else_content"])),
        "version_branches": version_branches,
        "unspecified_spawn_parent_chain_count": len(unspecified_spawn_parent_chains),
        "unspecified_spawn_parent_chains": unspecified_spawn_parent_chains,
        "shell_by_kind": dict(Counter(x["kind"] for x in sh)),
        "spawns": spawns, "indirect": indirect, "shell": sh,
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
