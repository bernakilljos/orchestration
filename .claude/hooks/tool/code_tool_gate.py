"""서버 쪽에서 코드를 실행하는 MCP 도구(브라우저 자동화 스크립트·노트북 코드)도 셸 명령과 같은 위험 판정을 받게 한다.

12-30 결함 50건 20번: PreToolUse 검사가 셸 도구만 봐서, 셸에서는 막히는 폴더 삭제 코드가 browser_run_code_unsafe·executeCode 로는 그대로 실행됐다.
판정은 approval-gate.detect_risk 하나를 그대로 쓴다(새 규칙 없음). 승인은 셸 명령에만 있으므로 여기서는 막고, 필요하면 셸 도구로 실행해 승인받게 안내한다.

화면 안에서만 도는 코드(browser_evaluate 등)와, 파일·프로세스에 닿는 수단이 코드에 없는 경우는 보지 않는다 — 셸 규칙을 화면 글자에 대면
«.truncate» 선택자나 'git push' 라는 글자까지 막는다. 화면 조작(클릭·입력·전송)의 승인은 Q11(R801) 몫이다.
"""
from __future__ import annotations

import re
from pathlib import Path

from _common import Result, load_script, project_guard, tool_input, tool_name

MATCHER = "mcp__playwright__browser_run_code|mcp__playwright__browser_run_code_unsafe|mcp__ide__executeCode"
# 파일·프로세스·환경에 닿는 수단 (이것이 없으면 디스크나 저장소를 바꿀 수 없다)
_JS_REACH = re.compile(r"\brequire\s*\(|\bimport\s*\(|\bimport\s+[\w*{]|child_process|\bprocess\s*[.\[]|\bconstructor\b")
_PY_REACH = re.compile(r"(?:^|[=;:])\s*[!%]|\bget_ipython\b|\.execute(?:many|script)?\s*\(|\b(?:subprocess|shutil|os|pathlib|sqlite3|ctypes|importlib|pty|socket|requests|urllib)\b|\b(?:open|exec|eval|__import__)\s*\(", re.M)
# 인자를 목록으로 나눠 준 명령 — ['rm', '-rf', 'x'] 와 ('rm', ['-rf', 'x']) 를 한 줄로 이어 본다 (판정 규칙은 한 줄 명령만 안다)
_ARG_JOIN = re.compile(r"""(['"`])\s*,\s*\[?\s*(['"`])""")
# 목록을 훑으며 하나씩 지우는 코드 — 결과는 폴더 삭제와 같은데 셸 판정은 삭제 함수 이름만 본다
_LIST = re.compile(r"\b(?:rglob|glob|iglob|iterdir|listdir|scandir|walk|readdir|readdirSync|opendir)\s*\(")
_DELETE = re.compile(r"\b(?:unlink|unlinkSync|rmdir|rmdirSync|removedirs)\s*\(|\bos\.remove\s*\(")
_MAX_FILE = 1_000_000


def _code(ti: dict):
    """실행될 코드 · filename 을 주면 도구는 code 를 무시하고 그 파일을 실행한다 → 파일 내용을 본다."""
    name = ti.get("filename")
    if isinstance(name, str) and name.strip():
        p = Path(name)
        if p.stat().st_size > _MAX_FILE:
            raise ValueError("파일이 너무 큼")
        return p.read_text(encoding="utf-8", errors="replace")
    return "\n".join(v for v in (ti.get("code"), ti.get("function")) if isinstance(v, str))


def run(ctx):
    name = tool_name(ctx)
    if name not in MATCHER.split("|") or not project_guard(ctx):
        return None
    py = name.endswith("executeCode")
    try:
        code = _code(tool_input(ctx))
        if not (_PY_REACH if py else _JS_REACH).search(code):
            return None
        gate = load_script("approval-gate")
        hit = gate.detect_risk(f'{"python -c" if py else "node -e"} "{code}"') or gate.detect_risk(code) or gate.detect_risk(_ARG_JOIN.sub(" ", code))
        if not hit and _LIST.search(code) and _DELETE.search(code):
            hit = {"category": "data_loss", "description": "목록을 훑으며 지우기 — 여러 파일 삭제"}
    except Exception as e:  # noqa: BLE001 — 판정하지 못한 코드는 실행하지 않는다
        return Result(2, "", f"BLOCKED(코드 실행 도구): 실행할 코드를 확인하지 못함({type(e).__name__}) — 실행하지 않음\n")
    if not hit:
        return None
    return Result(2, "", f"BLOCKED(코드 실행 도구): {name} 안의 코드 — {hit.get('category')} · {hit.get('description') or hit.get('detail') or ''}\n"
                         "  → 꼭 필요하면 같은 일을 셸 도구로 실행해 승인을 받는다 (이 도구에는 승인 절차가 없음).\n")
