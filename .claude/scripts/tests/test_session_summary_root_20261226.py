"""save-session-summary.sh — CLAUDE_PROJECT_DIR 없이 다른 cwd 에서 불려도 저장소 루트의 lib·DB 를 쓴다 (12-26 E3).

옛 판: python 부분이 os.environ.get('CLAUDE_PROJECT_DIR', '.') 라 cwd 기준 → conversation_logger import 실패 (조용히 통과).
환경 변수 SESSION_SUMMARY_HOOK 로 시험할 판을 바꿀 수 있다 (역검증용).
"""
import os
import shutil
import subprocess
from pathlib import Path
import sys as _sys_be  # noqa: E402
_sys_be.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402  12-27 94차: 정본 재사용 (R346 후속 8 · System32 WSL bash 회피)

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("SESSION_SUMMARY_HOOK") or ROOT / ".claude" / "hooks" / "save-session-summary.sh")


@pytest.mark.skipif(bash_exe() == "bash", reason="bash 없음")
def test_summary_uses_script_root_without_project_dir_env(tmp_path):
    root = tmp_path / "root"
    (root / ".claude" / "hooks").mkdir(parents=True)
    lib = root / ".claude" / "scripts" / "lib"
    lib.mkdir(parents=True)
    (root / ".claude" / "state").mkdir(parents=True)
    shutil.copyfile(HOOK, root / ".claude" / "hooks" / "save-session-summary.sh")
    mark = root / "called.txt"
    (lib / "conversation_logger.py").write_text(
        "import os\n"
        "def get_session_id():\n"
        f"    open(r'{mark}', 'w').write(os.environ.get('CLAUDE_PROJECT_DIR', ''))\n"
        "    return 'stub0000aaaa'\n"
        "def save_session_summary(s, k, x):\n"
        "    return True\n",
        encoding="utf-8",
    )
    (root / ".claude" / "scripts" / "sync-assistant-from-jsonl.py").write_text("", encoding="utf-8")
    (root / ".claude" / "scripts" / "save_solution.py").write_text("", encoding="utf-8")
    other = tmp_path / "elsewhere"
    other.mkdir()
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    r = subprocess.run(
        [bash_exe(), str(root / ".claude" / "hooks" / "save-session-summary.sh")],
        input="{}", cwd=str(other), env=env, capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0
    log = (root / ".claude" / "logs" / "conversation-save.log").read_text(encoding="utf-8", errors="replace")
    assert mark.exists(), "요약 저장 모듈을 못 불러옴: " + log[-500:]
    assert not (other / ".claude").exists(), "다른 cwd 에 .claude 를 만들면 안 됨"
