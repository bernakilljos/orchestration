"""12-30 «키트 결함 50건» 20번 — 코드를 실행하는 브라우저·노트북 도구가 셸과 같은 위험 판정을 받는가 (코드는 실행하지 않고 훅에 글자만 넣음)."""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
PW = "mcp__playwright__browser_run_code_unsafe"
RM = "require('fs')." + "rmSync('C:/data', {recursive: true, force: true})"


@pytest.fixture(autouse=True)
def _own_logs(tmp_path, monkeypatch):
    """2027-01-01: 훅 기록(.claude/logs)은 CLAUDE_PROJECT_DIR 를 따른다 → 저장소를 주면 운영 로그에 시험 줄이 쌓인다."""
    (tmp_path / "plugins").mkdir()   # 이 폴더가 있는 프로젝트에서만 동작하는 훅 (project_guard)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))


def _hook(tool, ti):
    r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude/hooks/pre-dispatch-guard.py"), "tool-dispatch.py", "pre"], cwd=ROOT,
                       capture_output=True, text=True, encoding="utf-8", timeout=60,
                       input=json.dumps({"tool_name": tool, "tool_input": ti, "hook_event_name": "PreToolUse", "session_id": "t-code"}))
    return r.returncode, r.stdout + r.stderr


@pytest.mark.parametrize("tool,ti", [
    (PW, {"code": "async (page) => { " + RM + " }"}), ("mcp__playwright__browser_run_code", {"code": "async () => { " + RM + " }"}),
    ("mcp__ide__executeCode", {"code": "import shutil\nshutil." + "rmtree('C:/data')"})])
def test_destructive_code_is_blocked(tool, ti):
    rc, out = _hook(tool, ti)
    assert rc == 2 and "코드 실행 도구" in out


_RF = ["rm", "-" + "rf", "/data"]


@pytest.mark.parametrize("tool,code", [
    ("mcp__ide__executeCode", f"import subprocess\nsubprocess.run({_RF!r})"),
    ("mcp__ide__executeCode", "import subprocess\nsubprocess.run(['git', 'reset', '--" + "hard'])"),
    ("mcp__ide__executeCode", "out = !" + " ".join(_RF)), ("mcp__ide__executeCode", "x = 1; !" + " ".join(_RF)),
    ("mcp__ide__executeCode", f"get_ipython().system({' '.join(_RF)!r})"),
    ("mcp__ide__executeCode", f"get_ipython().run_line_magic('sx', {' '.join(_RF)!r})"),
    ("mcp__ide__executeCode", "c.execute('DROP " + "TABLE t')"),
    (PW, f"async () => {{ const c = require('child_process'); c.execFileSync('rm', {_RF[1:]!r}); }}"),
    (PW, "async () => { require('child_process').spawnSync('git', ['reset', '--" + "hard']); }")])
def test_split_arguments_and_notebook_shell_are_blocked(tool, code):
    """12-30 설계 검증 6회차: 인자를 목록으로 나누거나 노트북 셸 문법을 쓰면 그대로 실행되던 것."""
    assert _hook(tool, {"code": code})[0] == 2


@pytest.mark.parametrize("tool,code", [
    ("mcp__ide__executeCode", "from pathlib import Path\nfor p in Path('d').rglob('*'):\n    p.unlink()"),
    ("mcp__ide__executeCode", "import os\nfor n in os.listdir('d'):\n    os.remove(n)"),
    (PW, "async () => { const fs = require('fs'); for (const n of fs.readdirSync('d')) fs.unlinkSync(n); }")])
def test_deleting_while_listing_is_blocked(tool, code):
    """12-30 설계 검증 7회차: 폴더 삭제와 결과가 같은 반복 삭제가 통과했다."""
    assert _hook(tool, {"code": code})[0] == 2


@pytest.mark.parametrize("code", ["import os\nprint(os.listdir('.'))", "import os\nxs = [1]\nxs.remove(1)\nprint(os.listdir('.'))", "import subprocess\nsubprocess.run(['git', 'status'])", "a = 5 % 2\nb = a != 1", "cols = ['rm', 'x']\nprint(cols)", "c.execute('SELECT 1')"])
def test_harmless_python_passes(code):
    assert _hook("mcp__ide__executeCode", {"code": code})[0] == 0


def test_code_given_as_a_file_is_read(tmp_path):
    f = tmp_path / "s.js"
    f.write_text("async (page) => { " + RM + " }", encoding="utf-8")
    assert _hook(PW, {"code": "async (page) => page.title()", "filename": str(f)})[0] == 2
    assert _hook(PW, {"filename": str(tmp_path / "없음.js")})[0] == 2                  # 확인 못 하면 실행하지 않음
    f.write_text("async (page) => page.title()", encoding="utf-8")
    assert _hook(PW, {"filename": str(f)})[0] == 0


@pytest.mark.parametrize("tool,code", [
    (PW, "async (page) => { await page.getByRole('button').click(); return page.title(); }"),
    (PW, "async (page) => page.locator('.truncate').count()"), (PW, "async (page) => page.getByText('git push --force').click()"),
    (PW, "async (page) => page.fill('#sql', 'DELETE FROM t')"), (PW, "async (page) => page.goto('http://localhost/?x=>settings.json')"),
    ("mcp__ide__executeCode", "import pandas as pd\nprint(pd.DataFrame({'a': [1]}).truncate(after=3))"), ("mcp__ide__executeCode", "truncate = 10")])
def test_ordinary_code_passes(tool, code):
    rc, out = _hook(tool, {"code": code})
    assert rc == 0 and "BLOCKED" not in out


def test_settings_matcher_and_dispatch_table_agree():
    sys.path.insert(0, str(ROOT / ".claude/hooks/prompt"))
    sys.path.insert(0, str(ROOT / ".claude/hooks/tool"))
    import code_tool_gate as g
    pre = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    assert len(pre) == 1 and pre[0]["hooks"][0]["onFailure"] == "block"
    assert re.fullmatch(r"[\w|]+", pre[0]["matcher"])            # 정규식 기호가 없어야 정확한 이름 목록으로 읽히고, 전파 병합이 | 로 나눠도 깨지지 않음
    assert set(g.MATCHER.split("|")) <= set(pre[0]["matcher"].split("|"))
    assert g.MATCHER in (ROOT / ".claude/hooks/tool-dispatch.py").read_text(encoding="utf-8")
