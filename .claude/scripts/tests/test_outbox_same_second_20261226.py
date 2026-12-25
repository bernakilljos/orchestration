"""outbox-write.sh 같은 초 두 번 실행이 서로 덮어쓰지 않는다 (12-26 R375 B14 · 설계 검증 범위 밖 후보).

예전 판은 파일 이름이 초 단위 시각뿐이라 같은 초의 두 기록(PostToolUseFailure 연속 등) 중 앞의 것이 사라졌다.
date 를 고정값으로 돌려주는 가짜 명령을 PATH 앞에 둬 같은 초를 확정한다. 임시 폴더에만 쓴다.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / "plugins" / "exec_session_guard" / "hooks" / "outbox-write.sh"


def test_same_second_runs_keep_both(tmp_path):
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash 없음")
    (tmp_path / "plugins").mkdir()
    fb = tmp_path / "fakebin"
    fb.mkdir()
    (fb / "date").write_text("#!/bin/sh\ncase \"$1\" in *%Y%m%d-%H%M%S*) echo 20991231-235959;; *) echo 2099-12-31T23:59:59;; esac\n",
                             encoding="utf-8", newline="\n")
    os.chmod(fb / "date", 0o755)
    env = {k: v for k, v in os.environ.items() if k != "SLACK_WEBHOOK_URL"}
    env.update(CLAUDE_PROJECT_DIR=str(tmp_path), PATH=str(fb) + os.pathsep + os.environ.get("PATH", ""))
    for _ in range(2):
        r = subprocess.run([bash, str(HOOK), "PostToolUseFailure"], capture_output=True, env=env, timeout=60,
                           stdin=subprocess.DEVNULL)
        assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    st = tmp_path / ".claude" / "state"
    assert len(list((st / "notion-outbox").glob("*.md"))) == 2
    assert len(list((st / "slack-outbox").glob("*.json"))) == 2
