"""한글이 섞인 위험 명령이 차단 훅을 통과하던 것 (2026-12-11).

훅 입력은 UTF-8 인데 일부러 cp949 로 읽어, 차단문을 만들다 인코딩 오류(종료 코드 1 = 막지 않음)로 끝났다.
명령은 실행하지 않는다 — 훅에 입력만 넣는다.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
BAD = "r" + "m -r" + "f /"


def _dispatch(command, project):
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(project), "session_id": "t-utf8",
               "tool_input": {"command": command, "description": "한글 설명"}}
    code = ("import json,sys;sys.path[:0]=sys.argv[1:3];import block_dangerous_bash as b,log_bash_command as l;"
            "B=sys.stdin.buffer.read()\n"
            "class C: raw=B.decode('utf-8','replace'); raw_bytes=B\n"
            "l.run(C); r=b.run(C); print(json.dumps(None if r is None else [getattr(r,'rc',None),getattr(r,'out',None) or getattr(r,'stdout','')]))")
    hooks = ROOT / ".claude" / "hooks"
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(hooks / "prompt"), str(hooks / "tool")],
                       input=json.dumps(payload, ensure_ascii=False).encode("utf-8"), capture_output=True,
                       env={**env, "CLAUDE_PROJECT_DIR": str(project)}, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")[-800:]
    return json.loads(r.stdout.decode("utf-8"))


@pytest.mark.parametrize("tail", ["", " # cleanup", " # 정리", " && echo 완료", " # 임시 폴더 비우기 — 끝"])
def test_dangerous_command_is_denied_with_korean(tail, tmp_path):
    rc, out = _dispatch(BAD + tail, tmp_path)
    assert rc == 0
    assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_harmless_korean_passes_and_log_is_readable(tmp_path):
    assert _dispatch("echo 게이트를 숨김으로 시작", tmp_path) is None
    log = (tmp_path / ".claude" / "logs" / "bash_commands.log").read_text(encoding="utf-8")
    assert "echo 게이트를 숨김으로 시작" in log and "한글 설명" in log
