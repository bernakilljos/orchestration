"""R375@4a1c8d29: 상태 DB 이름을 바꿔도 훅의 보호·승인 소비 확인이 새 이름을 따라간다 (이름은 orch_names.PHYSICAL 한 곳)."""
import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / ".claude" / "scripts" / "lib"), str(ROOT / ".claude" / "hooks" / "tool"), str(ROOT / ".claude" / "hooks" / "prompt")]
import approval_gate_detect  # noqa: E402
from _common import bash_exe  # noqa: E402  (System32 의 WSL bash 를 피한다)
import orch_names  # noqa: E402
import protect_critical_files  # noqa: E402


@pytest.mark.parametrize("key", ["current", "target"])
def test_state_db_is_protected_under_both_names(key):
    f = "C:/x/.claude/state/" + orch_names.PHYSICAL["state_db"][key]
    assert protect_critical_files.run(SimpleNamespace(raw=json.dumps({"tool_input": {"file_path": f}}))) is not None


def test_consumed_approval_is_found_after_rename(tmp_path, monkeypatch):
    """이름을 바꾼 뒤 «DB 없음 = 행 없음» 으로 보면 승인 실행 결과가 기록되지 않는다."""
    monkeypatch.setitem(orch_names.PHYSICAL, "state_db", {"current": "renamed.db", "target": "renamed.db"})
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(tmp_path))
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    with sqlite3.connect(tmp_path / ".claude" / "state" / "renamed.db") as c:
        c.execute("CREATE TABLE tasks(task_file, approval_state, risk_detail)")
        c.execute("INSERT INTO tasks VALUES(?, ?, ?)", ("<approval-gate>", "consumed", '{"id": "appr-abc"}'))
    assert approval_gate_detect._maybe_consumed("appr-abc") is True


def test_experience_hook_opens_the_renamed_db(tmp_path, monkeypatch):
    """과거 해결 안내도 바뀐 이름의 DB 를 읽는다 (옛 이름을 열면 «경험 없음» 으로 조용히 빈다)."""
    import importlib.util
    monkeypatch.setitem(orch_names.PHYSICAL, "state_db", {"current": "renamed.db", "target": "renamed.db"})
    spec = importlib.util.spec_from_file_location("inject_experience_renamed", ROOT / ".claude/hooks/prompt/inject_experience.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.DB.name == "renamed.db"


@pytest.mark.parametrize("rel, var", [
    (".claude/hooks/session-start-recap.sh", "PROJECT_DIR"), (".claude/hooks/session-stop-snapshot.sh", "PROJECT_DIR"),
    (".claude/hooks/hook-09-ocr-verify.sh", "PROJECT_ROOT"), ("plugins/design_ppt/hooks/hook-09-ocr-verify.sh", "PROJECT_ROOT"),
    (".claude/scripts/cleanup-on-demand.sh", None)])
def test_shell_hook_reads_renamed_db(tmp_path, rel, var):
    """스크립트에서 이름을 정하는 줄만 실제 bash 로 돌린다 — orch_names.py 의 이름을 바꾸면 결과도 바뀌어야 한다."""
    lib = tmp_path / ".claude" / "scripts" / "lib"
    lib.mkdir(parents=True)
    src = (ROOT / ".claude/scripts/lib/orch_names.py").read_text(encoding="utf-8")
    now = orch_names.PHYSICAL["state_db"]["current"]
    (lib / "orch_names.py").write_text(src.replace(f'"current": "{now}"', '"current": "renamed.db"'), encoding="utf-8")
    text = (ROOT / rel).read_text(encoding="utf-8")
    if var:
        lines = re.findall(r"^_DB_NAME=.*$|^(?:ALARM_)?DB=.*$", text, re.M)
        code = f'{var}=.\n' + "\n".join(lines) + '\necho "${ALARM_DB:-$DB}"'
        want = ["./.claude/state/renamed.db"]
    else:
        code = re.search(r"^_DB_NAMES=.*?^\)$", text, re.M | re.S).group(0) + '\nprintf "%s\\n" "${PROTECTED[@]}" | grep "[.]db$"'
        want = [".claude/state/renamed.db", ".claude/state/" + orch_names.PHYSICAL["state_db"]["target"]]
    out = subprocess.run([bash_exe(), "-c", code], cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert out.stdout.split() == want, out.stderr


@pytest.mark.parametrize("rel", [".claude/hooks/lookup-history.sh", ".claude/hooks/save-session-summary.sh"])
def test_inline_python_hook_uses_the_shared_path(rel):
    text = (ROOT / rel).read_text(encoding="utf-8")
    assert "state_db_path(root)" in text and "'orca.db'" not in text


@pytest.mark.parametrize("rel", [".claude/hooks/auto-install-deps.sh", "plugins/exec_orch/hooks/auto-install-deps.sh"])
def test_direct_mcp_registration_is_kept_under_both_names(tmp_path, rel):
    """바뀐 폴더 이름이나 ORCH_MCP_DIR 로 등록된 MCP 를 «정의와 다름» 으로 보고 지우지 않는다. 이름은 orch_names.py 에서 읽는다."""
    text = (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")
    code = re.search(r"^  _MCP_DIRS=.*?^  }$", text, re.M | re.S).group(0)
    lib = tmp_path / ".claude/scripts/lib"
    lib.mkdir(parents=True)
    src = (ROOT / ".claude/scripts/lib/orch_names.py").read_text(encoding="utf-8")
    now, new = (orch_names.PHYSICAL["mcp_dir"][k] for k in ("current", "target"))
    (lib / "orch_names.py").write_text(src.replace(f'"target": "{new}"', '"target": "later-mcp"'), encoding="utf-8")
    paths = [f"C:/a/{now}/s.js", "C:/a/later-mcp/s.js", "D:/x/my own/s.js", "C:/a/other-mcp/s.js"]
    sh = "PROJECT_DIR=.\nORCH_MCP_DIR='D:\\x\\my own'\n" + code + "".join(f'\ndirect_mcp "{p}" && echo y || echo n' for p in paths)
    r = subprocess.run([bash_exe()], input=sh, cwd=tmp_path, capture_output=True, text=True, timeout=30)      # -c 로 넘기면 Windows 명령줄이 역슬래시를 줄인다
    assert r.stdout.split() == ["y", "y", "y", "n"], r.stderr


@pytest.mark.parametrize("rel", [".claude/hooks/auto-install-deps.sh", "plugins/exec_orch/hooks/auto-install-deps.sh"])
def test_direct_mcp_without_the_name_file_and_with_the_old_variable(tmp_path, rel):
    """orch_names.py 가 없는 곳에서도 두 이름을 인정하고, 옛 접두사 변수는 새 변수가 없을 때만 읽는다 (빈 값도 있는 것 · orch_names.env_get 과 같은 순서)."""
    text = (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")
    code = re.search(r"^  _MCP_DIRS=.*?^  }$", text, re.M | re.S).group(0)
    paths = ["C:/a/orca-mcp/s.js", "C:/a/orch-mcp/s.js", "D:/old/s.js", "D:/new/s.js"]
    ask = "".join(f'\ndirect_mcp "{p}" && echo y || echo n' for p in paths)
    old = orch_names.legacy_env_name("MCP_DIR") + "=D:/old\n"
    lib = tmp_path / ".claude/scripts/lib"
    for named, head, want in [(False, "unset ORCH_MCP_DIR; ", "yynn"), (True, "unset ORCH_MCP_DIR; ", "yyyn"),
                              (True, "ORCH_MCP_DIR=D:/new; ", "yyny"), (True, "ORCH_MCP_DIR=; ", "yynn")]:
        if named and not lib.exists():
            lib.mkdir(parents=True)
            (lib / "orch_names.py").write_bytes((ROOT / ".claude/scripts/lib/orch_names.py").read_bytes())
        r = subprocess.run([bash_exe()], input="PROJECT_DIR=.\n" + head + old + code + ask, cwd=tmp_path, capture_output=True, text=True, timeout=30)
        assert "".join(r.stdout.split()) == want, r.stderr


def test_axes_survey_reads_the_renamed_db(monkeypatch):
    """audit-15-axes.py 는 불러오면 전체 조사가 돌아 DB 경로를 정하는 줄만 실행한다."""
    monkeypatch.setitem(orch_names.PHYSICAL, "state_db", {"current": "renamed.db", "target": "renamed.db"})
    line = re.search(r"^dbf = .*$", (ROOT / ".claude/scripts/audit-15-axes.py").read_text(encoding="utf-8"), re.M).group(0)
    env = {"R": Path("."), "orch_names": orch_names}
    exec(line, env)
    assert env["dbf"].name == "renamed.db"


@pytest.mark.parametrize("name, got", [("kit-stats.py", lambda m: m.DB.name), ("verify-after-edit-logger.py", lambda m: m.DB_PATH.name),
                                       ("hourglass-audit.py", lambda m: m.check_codex_verify()["reason"].split()[0])])
def test_scripts_follow_the_renamed_db(tmp_path, monkeypatch, name, got):
    """이름을 바꾸면 통계·점검·기록 스크립트도 새 이름을 본다."""
    import importlib.util
    monkeypatch.setitem(orch_names.PHYSICAL, "state_db", {"current": "renamed.db", "target": "renamed.db"})
    monkeypatch.delenv("ORCHESTRATION_ROOT", raising=False)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("renamed_" + name.split("-")[0], ROOT / ".claude/scripts" / name)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert got(m) == "renamed.db"
