"""12-26 결함 점검 영역0: hook-08-ai-handoff.sh auto 가 응답마다 같은 task 줄을 덧붙여 7,762줄이 한 줄 반복이었다 →
가장 최근 task 의 이름·수정 시각이 바뀔 때만 기록. 환경 변수 HOOK08 로 옛 판 지정 (역검증)."""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("HOOK08") or ROOT / "plugins" / "exec_orch" / "hooks" / "hook-08-ai-handoff.sh")
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash 없음")


def _run(proj: Path):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj))
    subprocess.run([BASH, str(HOOK), "auto", proj.as_posix()], env=env, capture_output=True, timeout=60)


def test_same_task_logged_once_changed_task_logged_again(tmp_path):
    (tmp_path / "plugins").mkdir()
    t = tmp_path / ".claude" / "tasks"
    t.mkdir(parents=True)
    task = t / "task-a.md"
    task.write_text("a", encoding="utf-8")
    log = t / "handoff-log.md"
    for _ in range(3):
        _run(tmp_path)
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1
    time.sleep(1.1)
    task.write_text("b", encoding="utf-8")
    _run(tmp_path)
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2
