#!/usr/bin/env python3
"""verify-fresh-clone — "git pull 만 받은 새 PC 에서도 동작하나" 정적 검사.

2026-10-02 사고: 쓰는 코드만 있고 그릇(DDL·상태파일 생성기)이 없어서, 수동으로 쌓인
다른 PC 에서만 동작했다. 아래 2가지를 kit 전체에서 전수 검사한다.

  1. INSERT/UPDATE 하는 모든 테이블에 CREATE TABLE IF NOT EXISTS 가 kit 안에 있는가
  2. .claude/state/*.json 을 읽는 파일마다, 그 파일을 쓰는 생성기가 hook(settings.json)
     에서 (직접 또는 1단계 호출로) 실행되는가

결과: 위반 0 = exit 0 · 위반 있음 = exit 1 + 목록. 분모(검사 대상 수)를 항상 출력.
"""
from __future__ import annotations

import ast
import functools
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCAN_DIRS = [ROOT / ".claude" / "scripts", ROOT / ".claude" / "hooks", ROOT / "plugins"]
EXTS = {".py", ".sh"}

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass  # noqa: BLE001


def _walk(root: Path, skip=frozenset()):
    """파일만 차례로 (os.walk · 건너뛸 폴더는 내려가지 않음).
    2026-12-13: Path.rglob 은 훑는 사이 사라진 폴더(예: state/process-outbox.lock 잠금 폴더)에서 FileNotFoundError 를 내
    (Python 3.11 실측) 검사 전체가 FAIL 로 끝났다 — os.walk 는 그런 폴더를 조용히 건너뛴다."""
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in skip]
        for f in fn:
            yield Path(dp) / f


def files():
    for d in SCAN_DIRS:
        for p in _walk(d):
            # 2026-11-09: tests/ 는 임시 DB 를 쓰거나 위험 명령 문자열("UPDATE logs SET")을 데이터로 담는다 — 쓰는 곳·컬럼 검사 대상 아님
            #   (그 안의 DDL 은 아래 저장소 전체 DDL 수집에서 그대로 모인다)
            if p.suffix in EXTS and "__pycache__" not in p.parts and "tests" not in p.parts and p.name != Path(__file__).name:
                yield p


YES, NO, UNKNOWN = "yes", "no", "unknown"
_RANK = {NO: 0, UNKNOWN: 1, YES: 2}
_MOVE_FUNCS = {("os", "replace"), ("os", "rename"), ("shutil", "move"), ("shutil", "copy"), ("shutil", "copy2"),
               ("shutil", "copyfile")}
_PATH_FUNCS = {("os.path", "join"), ("os.path", "abspath"), ("os.path", "normpath"), ("os.path", "realpath"),
               ("os.path", "expanduser"), ("os", "fspath"), ("pathlib", "Path"), (None, "Path"), (None, "PurePath"),
               (None, "str")}
_PATH_METHODS = {"joinpath", "resolve", "absolute", "expanduser"}
_DERIVED_DEPTH = 4


def _best(*vals: str) -> str:
    return max(vals, key=_RANK.__getitem__) if vals else NO


def _names_file(value, fname: str) -> bool:
    """문자열 값이 그 파일(이름)을 가리키나 — 88차: 부분 문자열(`fname in 값`)은 `old-band-lines.json`·`band-lines.json.tmp`·
    다른 접두사도 YES 였다 → 구분자 정규화 뒤 **마지막 경로 조각이 정확히 같을 때만** (`%s/x.json` 서식 문자열 포함)."""
    if not isinstance(value, str):
        return False
    v = value.replace("\\", "/").rstrip("/")
    head, _, last = v.rpartition("/")
    if last != fname:
        return False
    # 폴더 부분이 비었거나 서식 자리표시뿐(f"{d}/x" 의 "/x" · "%s/x") = 폴더는 변수가 정함 → 그 파일 조각
    if re.fullmatch(r"(?:%[a-z]|\{[^}]*\})*", head):
        return True
    # 폴더가 적혀 있으면 상태 파일 위치(.claude/state/<이름>)와 같아야 — 같은 이름 다른 폴더(logs/x.json 등)는 다른 파일
    return head == "state" or head.endswith("/state")


def _const_mentions(node, fname: str) -> bool:
    """식 안의 문자열 상수(f-string 조각 포함) 중 그 파일을 가리키는 것이 있나 (_names_file 정확 비교)."""
    return any(isinstance(n, ast.Constant) and _names_file(n.value, fname) for n in ast.walk(node))


def _dotted(node) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return base + "." + node.attr if base else None
    return None


class _PyIndex:
    """파일 하나의 AST 색인 — 파일명과 무관한 부분(구문 트리·죽은 코드·함수 범위·할당·쓰기 호출)을 한 번만 만든다."""

    def __init__(self, text: str):
        self.tree = ast.parse(text)
        self.dead: set[int] = set()   # if False: 아래 (실행되지 않는 코드)
        self.scope: dict[int, ast.AST] = {}
        self.funcs: dict[str, ast.AST] = {}
        self.assigns: dict[tuple[int, str], list[tuple[int, ast.AST]]] = {}   # (범위, 이름) → [(줄, 값)]
        self.strings: list[str] = []
        calls: list[ast.Call] = []
        # 한 번의 순회로 범위·죽은 코드·함수·할당·호출·문자열 상수를 모은다 (파일당 트리 1회)
        stack = [(self.tree, self.tree, False)]
        while stack:
            node, scope, dead = stack.pop()
            for ch in ast.iter_child_nodes(node):
                self.scope[id(ch)] = scope
                ch_dead = dead
                if dead:
                    self.dead.add(id(ch))
                if isinstance(ch, ast.Constant) and isinstance(ch.value, str) and not dead:
                    self.strings.append(ch.value)
                elif isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)) and not dead:
                    self.funcs[ch.name] = ch
                elif isinstance(ch, ast.Call) and not dead:
                    calls.append(ch)
                elif isinstance(ch, (ast.Assign, ast.AnnAssign, ast.AugAssign)) and not dead:
                    if isinstance(ch, ast.Assign):
                        pairs = [(t, ch.value) for t in ch.targets]
                    elif isinstance(ch, ast.AnnAssign):
                        pairs = [(ch.target, ch.value)] if ch.value is not None else []
                    else:
                        pairs = [(ch.target, ch)]           # x += … = 파생값 (원래 경로 아님)
                    for t, v in pairs:
                        if isinstance(t, ast.Name):
                            self.assigns.setdefault((id(scope), t.id), []).append((t.lineno, v))
                inner = ch if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)) else scope
                if isinstance(ch, ast.If) and isinstance(ch.test, ast.Constant) and not ch.test.value and not dead:
                    # if False: 본문만 죽은 코드 (else 는 실행됨)
                    self.scope[id(ch.test)] = scope
                    for b in ch.body:
                        self.scope[id(b)] = scope
                        self.dead.add(id(b))
                        stack.append((b, inner, True))
                    for b in ch.orelse:
                        self.scope[id(b)] = scope
                        stack.append((b, inner, False))
                    continue
                stack.append((ch, inner, ch_dead))
        self.writes = [w for n in calls for w in [self._write_target(n)] if w]
        # 같은 파일 함수 호출 · 함수별 묶음 (매개변수 사슬 계산을 함수 수 × 전체 트리 순회 없이)
        self.local_calls = [n for n in calls if isinstance(n.func, ast.Name) and n.func.id in self.funcs]
        self.writes_in: dict[int, list] = {}
        for w in self.writes:
            self.writes_in.setdefault(id(self.scope.get(id(w[0]), self.tree)), []).append(w)
        self.calls_in: dict[int, list] = {}
        for n in self.local_calls:
            self.calls_in.setdefault(id(self.scope.get(id(n), self.tree)), []).append(n)
        self._param_cache: dict[str, set[int]] | None = None

    @staticmethod
    def _write_target(n: ast.Call):
        """쓰기 호출이면 (호출, 대상 식, 모드 식 또는 None, open 여부) — 원본 쪽 인자·읽기는 제외."""
        f = n.func
        kw_mode = next((k.value for k in n.keywords if k.arg == "mode"), None)
        if isinstance(f, ast.Name) and f.id == "open" and n.args:
            return (n, n.args[0], n.args[1] if len(n.args) > 1 else kw_mode, True)
        if isinstance(f, ast.Attribute):
            owner = _dotted(f.value)
            if (owner, f.attr) in _MOVE_FUNCS and len(n.args) >= 2:
                return (n, n.args[1], None, False)                  # 목적지만
            if f.attr in ("write_text", "write_bytes"):
                return (n, f.value, None, False)
            if f.attr == "open" and owner not in ("os", "io", "codecs", "gzip", "tarfile", "zipfile"):
                return (n, f.value, n.args[0] if n.args else kw_mode, True)   # Path(...).open("w")
            if f.attr in ("replace", "rename") and len(n.args) == 1 and owner not in ("os", "shutil"):
                return (n, n.args[0], None, False)                  # Path(tmp).replace(대상) · str.replace 는 인자 2개
        return None

    def resolve(self, name: str, line: int, scope, fname: str, depth: int) -> str:
        """이름의 값 — 같은 범위(없으면 모듈)에서 그 줄 이전 마지막 할당 (재할당 반영)."""
        for sc in (scope, self.tree):
            # 함수 안에서 모듈 이름을 읽으면 함수가 불릴 때(모듈 로드 뒤)의 값 = 모듈의 마지막 할당 (정의가 파일 뒤쪽이어도)
            prev = [v for ln, v in self.assigns.get((id(sc), name), []) if ln <= line or (sc is self.tree and scope is not self.tree)]
            if prev:
                return self.refers(prev[-1], line, sc, fname, depth + 1)
            if sc is self.tree:
                break
        return UNKNOWN   # 매개변수·import·미할당

    def refers(self, expr, line: int, scope, fname: str, depth: int = 0) -> str:
        """식이 fname 경로 자체를 가리키나 (yes) · 정적으로 못 정함 (unknown) · 아님 (no)."""
        if expr is None or depth > _DERIVED_DEPTH:
            return UNKNOWN if expr is not None else NO
        if isinstance(expr, ast.Constant):
            return YES if _names_file(expr.value, fname) else NO
        if isinstance(expr, ast.Name):
            return self.resolve(expr.id, line, scope, fname, depth)
        if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):     # Path / "x.json"
            if isinstance(expr.right, ast.Constant) and isinstance(expr.right.value, str):
                return YES if _names_file(expr.right.value, fname) else NO   # 마지막 조각이 상수면 그것이 파일을 정한다
            return _best(self.refers(expr.left, line, scope, fname, depth), self.refers(expr.right, line, scope, fname, depth))
        if isinstance(expr, (ast.BinOp, ast.JoinedStr)):   # 문자열 더하기·% 서식·f-string
            # 88차: 파일을 정하는 것은 **끝 조각** — `d + "/x.json"` · f"{d}/x.json" · "%s/x.json" % d 만 그 파일 ·
            #   `"x.json" + ".tmp"` · f"{p}.tmp"(p=x.json) 처럼 뒤에 붙으면 다른 파일(임시) · 끝 조각이 변수면 미확인
            tail = None
            if isinstance(expr, ast.JoinedStr) and expr.values:
                tail = expr.values[-1]
            elif isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Add):
                tail = expr.right
            elif isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Mod):
                tail = expr.left                            # 서식 문자열 자체가 경로 모양
            if isinstance(tail, ast.Constant) and _names_file(tail.value, fname):
                return YES
            if _const_mentions(expr, fname):
                return UNKNOWN                              # 이름은 있으나 끝 조각이 아님 = 정적으로 못 정함
            parts = [self.refers(n, line, scope, fname, depth) for n in ast.walk(expr) if isinstance(n, ast.Name)]
            return NO if YES in parts else (UNKNOWN if UNKNOWN in parts else NO)   # 대상 경로 + 접미사 = 다른 파일(임시)
        if isinstance(expr, ast.Call):
            f = expr.func
            key = (_dotted(f.value), f.attr) if isinstance(f, ast.Attribute) else (None, getattr(f, "id", None))
            args = list(expr.args) + [k.value for k in expr.keywords]
            if key in _PATH_FUNCS:
                if expr.args and isinstance(expr.args[-1], ast.Constant) and isinstance(expr.args[-1].value, str):
                    return YES if _names_file(expr.args[-1].value, fname) else NO   # os.path.join(…, "x.json") 마지막 조각
                return _best(*[self.refers(a, line, scope, fname, depth) for a in args]) if args else NO
            if isinstance(f, ast.Attribute) and f.attr in _PATH_METHODS:
                return _best(self.refers(f.value, line, scope, fname, depth),
                             *[self.refers(a, line, scope, fname, depth) for a in args])
            return YES if _const_mentions(expr, fname) else UNKNOWN   # project_path(ctx, …, "x.json") 같은 경로 조립 함수
        if isinstance(expr, (ast.Attribute, ast.Subscript)):
            return UNKNOWN
        return NO

    def written_params(self) -> dict[str, set[int]]:
        """같은 파일 함수 중 '받은 인자를 그대로 쓰기 대상으로 쓰는' 매개변수 위치 (함수 호출 사슬을 고정점까지)."""
        if self._param_cache is not None:
            return self._param_cache
        out: dict[str, set[int]] = {}
        params = {nm: [a.arg for a in fn.args.args] for nm, fn in self.funcs.items()}

        def param_index(fn, expr) -> int | None:
            if isinstance(expr, ast.Name) and expr.id in params[fn.name] and \
                    not self.assigns.get((id(fn), expr.id)):
                return params[fn.name].index(expr.id)
            return None

        changed = True
        while changed:
            changed = False
            for nm, fn in self.funcs.items():
                got = out.setdefault(nm, set())
                for call, target, mode, is_open in self.writes_in.get(id(fn), []):
                    if _mode_writes(mode, is_open) != NO:
                        i = param_index(fn, target)
                        if i is not None and i not in got:
                            got.add(i)
                            changed = True
                for n in self.calls_in.get(id(fn), []):
                    if n.func.id in out:
                        for j in out[n.func.id]:
                            if j < len(n.args):
                                i = param_index(fn, n.args[j])
                                if i is not None and i not in got:
                                    got.add(i)
                                    changed = True
        self._param_cache = out
        return out


def _mode_writes(mode, is_open: bool) -> str:
    if not is_open:
        return YES
    if mode is None:
        return NO                                           # 기본 읽기 모드
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return YES if set(mode.value) & set("wax+") else NO
    return UNKNOWN                                          # 모드가 동적


@functools.lru_cache(maxsize=None)
def _py_index(text: str):
    try:
        return _PyIndex(text)
    except (SyntaxError, ValueError, RecursionError):
        return None


def _py_write_status(text: str, fname: str) -> str:
    """Python 소스가 fname 을 실제로 쓰는가 — AST 판정 (2026-12-04 85차 검토).

    yes = 쓰기 호출(open 쓰기 모드 · write_text/write_bytes · os.replace/rename · shutil.move/copy 의 목적지 ·
          Path.replace/rename 의 목적지 · 그런 일을 하는 같은 파일 함수에 경로를 넘김)의 대상이 fname 경로임이 확실
          (상수 · Path / 상수 · os.path.join · 같은 범위에서 호출 직전 마지막 할당을 따라감 · 여러 줄 호출 포함)
    unknown = 확실한 쓰기는 없지만 대상 경로가 매개변수·속성·조립 함수라 정적으로 못 정하는 쓰기 호출이 있음
    no = 그 밖 (문자열 안의 호출 글자 · 주석 · `if False:` 아래 · 다른 값으로 재할당된 이름 · 원본 쪽 인자 ·
         대상 경로에 접미사를 붙인 임시 파일 · 이름 언급만)
    """
    if fname not in text:
        return NO
    ix = _py_index(text)
    if ix is None:
        return UNKNOWN                                      # 구문 오류 = 판정 불가
    if not any(fname in s for s in ix.strings):
        return NO
    unknown = False
    for call, target, mode, is_open in ix.writes:
        m = _mode_writes(mode, is_open)
        if m == NO:
            continue
        r = ix.refers(target, call.lineno, ix.scope.get(id(call), ix.tree), fname)
        if r == YES and m == YES:
            return YES
        unknown |= r != NO
    wp = ix.written_params()
    for n in ix.local_calls:
        if wp.get(n.func.id):
            for j in wp[n.func.id]:
                if j < len(n.args):
                    r = ix.refers(n.args[j], n.lineno, ix.scope.get(id(n), ix.tree), fname)
                    if r == YES:
                        return YES
                    unknown |= r == UNKNOWN
    return UNKNOWN if unknown else NO


_HEREDOC_RE = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n(.*?)\n\s*\1\s*$", re.S | re.M)


def _sh_write_status(text: str, fname: str) -> str:
    """셸 스크립트: fname 경로(직접 또는 그 경로를 담은 변수)로 리다이렉션(>·>>)·tee·mv/cp 목적지 = yes ·
    스크립트 안 python 히어독 본문은 Python AST 판정 · 이름만 다루면(다른 프로그램에 인자로 넘김 등) unknown."""
    if fname not in text:
        return NO
    for m in _HEREDOC_RE.finditer(text):
        if fname in m.group(2) and _py_write_status(m.group(2), fname) == YES:
            return YES
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not any(fname in ln for ln in lines):
        return NO                                           # 주석에만 나옴
    vars_ = {m.group(1) for ln in lines for m in [re.match(r"(\w+)=[\"']?[^\n]*" + re.escape(fname) + r"[\"'}]*\s*(?:#.*)?$", ln)] if m}
    pats = [re.escape(fname)] + [r"\$\{?" + v + r"\}?" for v in vars_]
    for ln in lines:
        for p in pats:
            tail = r"[^\s\"'|;&]*" + p + r"[\"']?(?=$|[\s;&|)])"
            if re.search(r"(?<![0-9&<])>>?\s*[\"']?" + tail, ln) or re.search(r"\btee\b(?:\s+-a)?\s+[\"']?" + tail, ln) \
                    or re.search(r"\b(?:mv|cp)\b(?:\s+-\w+)*\s+\S+\s+[\"']?" + tail, ln):
                return YES
    return UNKNOWN


def _write_status(text: str, fname: str, suffix: str = ".py") -> str:
    return _py_write_status(text, fname) if suffix == ".py" else _sh_write_status(text, fname)


def _writes_itself(text: str, fname: str) -> bool:
    """text 가 fname 을 쓰는 것이 확실한가 (Python AST 판정 · 2026-12-04 85차)."""
    return _py_write_status(text, fname) == YES


def main() -> int:
    texts = {p: p.read_text(encoding="utf-8", errors="replace") for p in files()}
    all_text = "\n".join(texts.values())

    # 1) 테이블 DDL
    created = set(re.findall(r"CREATE (?:VIRTUAL )?TABLE IF NOT EXISTS\s+(\w+)", all_text))  # FTS5 등 VIRTUAL 포함
    # 2026-10-17: 대상 프로젝트의 앱 표(coupons 등)는 DDL 이 storage/·web/ 에 있다 — 그것도 git 에 있어 새 PC 에 따라온다.
    #   검사 폴더 밖이라 'DDL 없음' 으로 잘못 잡았다. 저장소 전체의 .py·.sql 에서 DDL 을 모은다(쓰는 곳 검사 범위는 그대로).
    skip = {".git", "node_modules", ".next", ".venv", "venv", "__pycache__", "archive"}
    for p in _walk(ROOT, skip):
        if p.suffix in (".py", ".sql") and not (skip & set(p.relative_to(ROOT).parts)) and p not in texts:
            try:
                created |= set(re.findall(r"CREATE (?:VIRTUAL )?TABLE IF NOT EXISTS\s+(\w+)",
                                          p.read_text(encoding="utf-8", errors="replace"), re.I))
            except OSError:
                pass
    written: dict[str, set[str]] = {}
    for p, t in texts.items():
        # 2026-11-09: 시험 파일은 임시 DB 를 쓰거나 위험 명령 문자열("UPDATE logs SET")을 데이터로 담는다 — 새 PC 에 필요한 DDL 이 아니다 (files() 에서 제외)
        for tbl in re.findall(r"(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|UPDATE)\s+(\w+)\s*(?:\(|SET)", t):
            written.setdefault(tbl, set()).add(str(p.relative_to(ROOT)))
    no_ddl = {t: w for t, w in written.items() if t not in created}

    # 1-b) 쓰는 컬럼이 DDL(또는 ALTER ADD COLUMN)에 있는가 — 2026-10-02 session_summary.updated_at 누락 사고
    ddl_cols: dict[str, set[str]] = {}
    # 2026-10-30: 파이썬 인접 문자열로 나눈 DDL("...," 줄바꿈 "...)") 과 `;` 없이 끝나는 DDL 도 읽는다
    #   (agent_dag_runs.goal_id 를 'DDL 에 없음' 으로 잘못 잡았다).
    ddl_text = re.sub(r"""["']\s*\n\s*["']""", "", all_text)
    for m in re.finditer(r"""CREATE TABLE IF NOT EXISTS\s+(\w+)\s*\((.*?)\)\s*[;"']""", ddl_text, re.S):
        body = re.sub(r"--[^\n]*", "", m.group(2))   # SQL 주석 제거 (오탐 방지)
        cols = {c.strip().split()[0] for c in body.split(",") if c.strip()}
        ddl_cols.setdefault(m.group(1), set()).update(cols)
    alter_cols = set(re.findall(r"ADD COLUMN\s+(\w+)", all_text)) | set(re.findall(r"""\("(\w+)",\s*"(?:TIMESTAMP|INTEGER|TEXT)""", all_text))
    # (테이블, 컬럼, 타입) 3-튜플 형식 ALTER 목록도 인식 (session-history-db.py 실측 · 2026-10-12)
    alter_cols |= set(re.findall(r"""\("\w+",\s*"(\w+)",\s*"(?:TIMESTAMP|INTEGER|TEXT|REAL)"\)""", all_text))
    bad_cols: list[str] = []
    for p, t in texts.items():
        for m in re.finditer(r"INSERT(?:\s+OR\s+\w+)?\s+INTO\s+(\w+)\s*\(([^)]*)\)(.{0,800}?)(?:\"\"\"|\"\s*,|\)\s*$)", t, re.S):
            tbl = m.group(1)
            if tbl not in ddl_cols:
                continue
            # 파이썬 문자열 이어붙이기("a, " "b") 의 따옴표·공백 제거
            cols = {re.sub(r"[\s\"']", "", c) for c in m.group(2).split(",")} - {""}
            tail = m.group(3)
            if "DO UPDATE SET" in tail:
                cols |= set(re.findall(r"(\w+)\s*=", tail.split("DO UPDATE SET", 1)[1]))
            for c in sorted(cols - ddl_cols[tbl] - alter_cols - {"excluded"}):
                bad_cols.append(f"{tbl}.{c} ({p.relative_to(ROOT)})")

    # 2) state 파일 생성기 → hook 연결
    # hooks 섹션의 command 만 (statusLine 은 생성기가 아니라 소비자라 제외)
    sj = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8-sig"))
    cmds = [h.get("command", "") for evs in (sj.get("hooks") or {}).values()
            for m in evs or [] for h in m.get("hooks", [])]
    hooked = {Path(m).name for c in cmds for m in re.findall(r"[\w./-]+\.(?:sh|py)", c)}
    # hook 스크립트가 **실행하는** 스크립트까지 1단계 확장 (주석 언급은 제외)
    run_re = re.compile(r"^(?!\s*#).*?(?:bash|python3?|sh|\$PY)\b[^\n]*?([\w.-]+\.(?:sh|py))", re.M)
    reach = set(hooked)
    # VAR=".../x.py" 로 경로를 담고 "$VAR" 로 실행하는 형식 (detect-artifact-staleness.sh 의 "$PY_BIN" "$REPORT")
    var_re = re.compile(r"""^\s*(\w+)=["'][^"'\n]*?([\w.-]+\.(?:sh|py))["']""", re.M)
    # R371: Stop 훅 18개가 tool-dispatch.py 아래로 한 단계 내려가(fadbd05b) 생성기가 2단계가 됐다 → 실행 경로를 끝까지(고정점) 따라간다
    # 2026-12-04 85차: statusLine 명령도 매 렌더 실행되므로 그 실행 사슬을 hook 과 같이 끝까지 따라간다
    #   (statusline-wrapper.sh → statusline.sh → statusline_context.py 가 context-limit.json·band-lines.json 을 쓴다 ·
    #    종전엔 이름 언급만 있는 다른 파일을 생성기로 쳐서 PASS 였다)
    sl = (sj.get("statusLine") or {}).get("command", "")
    sl_names = {Path(m).name for m in re.findall(r"[\w./-]+\.(?:sh|py)", sl)}
    reach |= sl_names
    frontier = set(hooked) | sl_names
    while frontier:
        nxt = set()
        for p, t in texts.items():
            if p.name not in frontier:
                continue
            found = set(run_re.findall(t))
            # python -c '…import 모듈…' 로 같은 폴더 모듈을 실행하는 형식 (statusline-wrapper.sh → statusline_context._cli)
            for body in re.findall(r"""^(?!\s*#).*?-c\s+'([^']*)'|^(?!\s*#).*?-c\s+"([^"]*)\"""", t, re.M):
                src = body[0] or body[1]
                found |= {m + ".py" for m in re.findall(r"\b(?:from|import)\s+(\w+)", src)}
            for var, script in var_re.findall(t):
                # 인터프리터 바로 뒤 인자로 쓰일 때만 실행으로 본다 ([ -f "$VAR" ] 같은 존재 검사는 제외)
                if re.search(r'^(?!\s*#).*(?:\bbash|\bsh|python3?|\$\{?PY\w*\}?)"?\s+"\$\{?' + var + r'\}?"', t, re.M):
                    found.add(script)
            nxt |= found - reach
            reach |= found
        frontier = nxt
    # 2026-10-12 — prompt-dispatch.py 처럼 hook 이 모듈을 import 해 in-process 로 돌리면 실행 줄이 없다.
    #   hook 인 .py 안에 이름(stem)이 나오는 같은 트리의 .py 모듈도 실행 경로로 본다 (1단계 + 그 모듈의 실행 줄).
    mods = set()
    for p, t in texts.items():
        if p.name in hooked and p.suffix == ".py":
            for q in texts:
                if q.suffix == ".py" and q != p and q.parent.parent == p.parent and any(s in t for s in (q.stem, q.stem.replace("_", "-"))):
                    mods.add(q)
            # 2026-12-14 R375 791c: hook 이 sys.path 에 scripts/lib 를 넣고 `import x`·`from x import` 로 부르는 lib 모듈도 실행 경로
            #   (tool-dispatch.py → failure_circuit · 종전 규칙은 형제 폴더 모듈만 봐서 failure-circuit.json 을 '생성기 없음' FAIL 로 잡았다)
            imported = set(re.findall(r"^\s*(?:import\s+(\w+)|from\s+(\w+)\s+import)", t, re.M))
            names = {a or b for a, b in imported}
            for q in texts:
                if q.suffix == ".py" and q.parent.name == "lib" and q.stem in names:
                    mods.add(q)
    for q in mods:
        reach.add(q.name)
        reach |= {m for m in run_re.findall(texts[q])}
        # load_script("이름") — 확장자 없이 스크립트를 in-process 로 불러오는 형식 (prompt/_common.py)
        reach |= {m + ".py" for m in re.findall(r"""load_script\(\s*["']([\w.-]+)["']""", texts[q])}
    # statusLine 명령의 실행 사슬은 위 고정점 반복(frontier)에서 이미 따라감 (2026-12-04 85차 · 종전 '확장 안 함' 폐지)
    state_reads: dict[str, set[str]] = {}
    for p, t in texts.items():
        for f in re.findall(r"""["']\.claude["'],\s*["']state["'],\s*["']([\w.-]+\.json)["']""", t):
            state_reads.setdefault(f, set()).add(p.name)
    orphan_state, unknown_state = {}, {}
    for f, readers in state_reads.items():
        # 생성기 = 그 파일명을 다루는 '읽는 쪽이 아닌' 파일. 읽는 쪽만 있으면 자기 캐시
        # (statusline 이 쓰고 읽는 rate-limits 등) → 읽는 쪽이 실행 경로에 있으면 정상.
        # 2026-10-17: 읽는 스크립트가 같은 파일을 스스로 쓰면(손으로 돌리는 도구의 진행 상태·결과) 새 PC 에서도
        #   첫 실행이 만든다 — hook 이 없어도 된다. 읽기만 하고 쓰지 않는 쪽만 결함으로 본다.
        # 2026-10-23: 다른 파일이 이름만 언급(다른 경로 표기로 읽기만)해도 이 판정을 건너뛰던 오탐 수정
        #   (release-manifest.json — drift-detect.py 가 쓰고 integrated-audit.py 는 존재 여부만 읽음).
        # 2026-12-04 85차: 생성기 = 실제로 쓰는 것이 확실한 파일만 (이름 언급만 = 생성기 아님 · PASS 근거 X).
        #   확실(yes) 생성기가 실행 경로에 있으면 정상 · 미확인(unknown · 대상 경로가 매개변수·셸 인자라 정적으로 못 정함)만
        #   실행 경로에 있으면 UNKNOWN (PASS 아님) · 그 밖 = FAIL.
        status = {p.name: _write_status(t, f, p.suffix) for p, t in texts.items() if f in t}
        if all(status.get(p.name) == YES for p in texts if p.name in readers):
            continue
        sure = {n for n, s in status.items() if s == YES}
        maybe = {n for n, s in status.items() if s == UNKNOWN}
        mention = {n for n, s in status.items() if s == NO} - set(readers)
        if sure & reach:
            continue
        if maybe & reach:
            unknown_state[f] = (sorted(readers), sorted(maybe & reach))
            continue
        orphan_state[f] = (sorted(readers), sorted(sure), sorted(maybe), sorted(mention))

    print(f"[verify-fresh-clone] 검사 파일 {len(texts)} · 쓰는 테이블 {len(written)} · state 읽기 {len(state_reads)}")
    bad = 0
    for t, w in sorted(no_ddl.items()):
        bad += 1
        print(f"  [FAIL] 테이블 {t}: DDL 없음 (쓰는 곳 {', '.join(sorted(w))[:160]})")
    for bc in sorted(set(bad_cols)):
        bad += 1
        print(f"  [FAIL] 컬럼 {bc}: DDL·ALTER 에 없음")
    for f, (r, sure, maybe, mention) in sorted(orphan_state.items()):
        bad += 1
        print(f"  [FAIL] state/{f}: 읽는 곳 {r} · 확실한 생성기 {sure or '없음'} · 미확인 {maybe or '없음'} · "
              f"이름 언급만 {mention or '없음'} — hook 미연결")
    for f, (r, maybe) in sorted(unknown_state.items()):
        print(f"  [UNKNOWN] state/{f}: 읽는 곳 {r} · 실행 경로의 생성기 후보 {maybe} — 쓰기 대상 경로를 정적으로 확정 못 함")
    verdict = "FAIL" if bad else ("UNKNOWN" if unknown_state else "PASS")
    print(f"[verify-fresh-clone] {verdict} 위반 {bad} · 미확인 {len(unknown_state)}")
    return 1 if bad else (2 if unknown_state else 0)


if __name__ == "__main__":
    sys.exit(main())
