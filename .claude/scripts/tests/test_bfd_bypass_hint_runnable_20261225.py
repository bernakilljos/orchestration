"""12-25 결함 전수 점검 0번 영역(디스크 쓰레기)에서 발견: 삭제 보호 훅의 우회 안내 «rm --force-delete ...» 를
그대로 따르면 rm 이 «unknown option -- force-delete» 로 거부해 명분 있는 삭제가 실행되지 않았다
(실측: hs_err_pid9288.log 삭제 시도 rc=1). 훅은 명령 글 어디든 --force-delete 가 있으면 통과시키므로
안내를 «명령 끝 주석 # --force-delete <명분>» 으로 바꾼다. 각 단언의 기대값은 하나."""
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import sys as _sys_be  # noqa: E402
_sys_be.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402  12-27 94차: 정본 재사용 (R346 후속 8 · System32 WSL bash 회피)

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
ROOT = HOOKS.parents[1].as_posix()
sys.path.insert(0, str(HOOKS / "prompt"))
import _common  # noqa: E402


def _load():
    spec = importlib.util.spec_from_file_location("bfd_hint_1225", HOOKS / "tool" / "block_file_deletion.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


BFD = _load()


@pytest.fixture(autouse=True)
def _project(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", ROOT)


def _res(cmd, tool="Bash"):
    payload = {"tool_name": tool, "tool_input": {"command": cmd}}
    return BFD.run(_common.Ctx(json.dumps(payload, ensure_ascii=False)))


@pytest.mark.parametrize("msg", [BFD.MSG_PLUGINS, BFD.MSG_SCRIPTS])
def test_hint_does_not_put_flag_in_rm_option_slot(msg):
    assert "rm --force-delete" not in msg


@pytest.mark.parametrize("msg", [BFD.MSG_PLUGINS, BFD.MSG_SCRIPTS])
def test_hint_names_comment_form(msg):
    assert "# --force-delete" in msg


def test_comment_form_passes_hook_bash():
    assert _res("rm .claude/scripts/x.log  # --force-delete JVM 충돌 로그 확인") is None


def test_comment_form_passes_hook_powershell():
    assert _res(r"Remove-Item .claude\scripts\x.log  # --force-delete 확인", tool="PowerShell") is None


def test_without_flag_still_blocked():
    assert _res("rm .claude/scripts/x.log").rc == 2


@pytest.mark.skipif(bash_exe() == "bash", reason="bash 없음")
def test_comment_form_really_deletes(tmp_path):
    f = tmp_path / "x.log"
    f.write_text("x", encoding="utf-8")
    r = subprocess.run([bash_exe(), "-c", f"rm '{f.as_posix()}'  # --force-delete 명분"],
                       capture_output=True, text=True, timeout=30)
    assert (r.returncode, f.exists()) == (0, False)
