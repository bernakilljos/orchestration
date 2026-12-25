"""lib/paths 밖 직접 경로 처리 금지 (뿌리 2 첫 항목 ④ · AST).

검사: os.path.normcase · os.path.realpath 호출 · Git Bash 드라이브 변환 정규식 문자열(^/([a-zA-Z]) 류) · C:\\Users\\<계정> 하드코딩.
이전(migration)이 끝날 때까지는 «늘지 않음» 래칫: 아래 BASELINE 보다 많아지거나 새 파일에 생기면 실패.
이전할 때마다 BASELINE 을 줄인다 (목표 = 빈 dict). 줄었는데 BASELINE 을 안 줄이면 그것도 실패 → 래칫이 느슨해지지 않음.
"""
import ast
import re
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ALLOWED = {".claude/scripts/lib/paths.py"}
_BASH_RX = re.compile(r"\^/\(?\[a-zA-Z\]")
_HOME_RX = re.compile(r"[Cc]:[\\/]+Users[\\/]+(?!<|%|\{|\$|x\b|u\b|you\b|user\b|username\b|example\b|public\b|default\b)[A-Za-z0-9_.-]{2,}")

# 12-24 사용처 목록 (git grep · 시험 폴더 제외) — 이전하면 줄인다
BASELINE = {
    ".claude/scripts/merge-to-target.py": 31,   # 12-25 설계 검증 P1·P3: 전파 목록 읽기·쓰기를 paths 로 (33 → 31)
    ".claude/hooks/tool/approval_gate_detect.py": 29,   # 12-26 설계 검증 12차 F7: 드라이브 변환 4곳을 _bash_drive 1곳으로 (31→29)
    ".claude/scripts/mcp-direct-launch.py": 10,
    ".claude/scripts/own-cleanup.py": 10,
    ".claude/scripts/statusline_context.py": 6,
    ".claude/hooks/tool/session_write_guard.py": 5,
    ".claude/hooks/prompt/_common.py": 4,
    ".claude/scripts/gate-isolated.py": 3,
    ".claude/scripts/lib/state_db.py": 3,
    ".claude/hooks/pre-dispatch-guard.py": 2,
    ".claude/hooks/tool/propagate_rule_change.py": 2,
    ".claude/scripts/lib/agent_registry.py": 2,
    ".claude/scripts/lib/claude_env.py": 2,
    ".claude/scripts/lib/hook_load_ack.py": 2,
    ".claude/scripts/lib/independent_verifier.py": 2,
    ".claude/scripts/web-control.py": 2,
    ".claude/hooks/prompt/ledger_auto_register.py": 1,
    ".claude/hooks/tool/block_dangerous_bash.py": 1,
    ".claude/hooks/tool/ensure_ps1_bom.py": 1,
    ".claude/hooks/tool/msys_pathconv_fix.py": 1,
    ".claude/hooks/tool/post_edit_bg.py": 1,
    ".claude/hooks/tool/post_edit_checks.py": 1,
    ".claude/scripts/approval-gate.py": 1,
    ".claude/scripts/health-check.py": 1,
    ".claude/scripts/lib/ops_metrics.py": 1,
}


def _files():
    out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard", "*.py"],
                         capture_output=True, text=True, encoding="utf-8").stdout.splitlines()
    for f in out:
        if "/tests/" in f or f.startswith(".ai-collab/") or f in ALLOWED or f.startswith(".claude/.claude/"):
            continue
        if f.startswith((".claude/", "plugins/", "setup/")):
            yield f


def violations(src: str) -> list:
    """한 파일 소스 → [(줄, 종류)] (주석·문서 문자열 밖 실제 코드만)."""
    tree = ast.parse(src)
    docs = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body:
            b = n.body[0]
            if isinstance(b, ast.Expr) and isinstance(b.value, ast.Constant) and isinstance(b.value.value, str):
                docs.add(id(b.value))
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr in ("normcase", "realpath"):
            v = n.value
            if isinstance(v, ast.Attribute) and v.attr == "path" and isinstance(v.value, ast.Name) and v.value.id == "os":
                out.append((n.lineno, n.attr))
        elif isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs:
            if _BASH_RX.search(n.value):
                out.append((n.lineno, "bash_drive_regex"))
            if _HOME_RX.search(n.value):
                out.append((n.lineno, "hardcoded_home"))
    return out


def _scan():
    got = Counter()
    for f in _files():
        try:
            src = (ROOT / f).read_text(encoding="utf-8")
            got[f] = len(violations(src))
        except (SyntaxError, UnicodeDecodeError, OSError):
            continue
    return {f: c for f, c in got.items() if c}


def test_no_new_direct_path_handling():
    got = _scan()
    grew = {f: (c, BASELINE.get(f, 0)) for f, c in got.items() if c > BASELINE.get(f, 0)}
    assert not grew, f"lib/paths.py 를 쓰지 않은 직접 경로 처리 증가 (현재, 기준): {grew}"


def test_baseline_tightened_after_migration():
    got = _scan()
    loose = {f: (got.get(f, 0), b) for f, b in BASELINE.items() if got.get(f, 0) < b}
    assert not loose, f"이전으로 줄었으니 BASELINE 을 낮출 것 (현재, 기준): {loose}"


def test_detector_catches_and_ignores():
    bad = 'import os, re\nos.path.normcase("x")\nos.path.realpath("y")\nre.sub(r"^/([a-zA-Z])/", "", s)\np = "C:\\\\Users\\\\kimdev\\\\x"\n'
    kinds = sorted(k for _l, k in violations(bad))
    assert kinds == ["bash_drive_regex", "hardcoded_home", "normcase", "realpath"]
    ok = '"""os.path.normcase 설명 · ^/([a-zA-Z]) 예시 · C:\\\\Users\\\\kimdev"""\nimport paths\npaths.canon("x")\nq = "C:\\\\Users\\\\<username>"\n'
    assert violations(ok) == []
