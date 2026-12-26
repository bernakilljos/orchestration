"""12-26 결함 점검 N3: outbox-write.sh 도 3일 지난 대기 파일을 archive/ 로 옮긴다 (1시간에 한 번).
예전 판은 SessionStart(process-outbox)에서만 옮겨, 며칠 이어진 세션에서 대기 5,274개가 쌓였다. 임시 폴더에만 쓴다."""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("OUTBOX_WRITE_HOOK") or ROOT / "plugins" / "exec_session_guard" / "hooks" / "outbox-write.sh")


def _run(tmp_path):
    env = {k: v for k, v in os.environ.items() if k != "SLACK_WEBHOOK_URL"}
    env["CLAUDE_PROJECT_DIR"] = str(tmp_path)
    r = subprocess.run([shutil.which("bash"), str(HOOK), "PostToolUseFailure"], capture_output=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr[-500:]


def test_old_queue_files_archived_new_kept_once_per_hour(tmp_path):
    if not shutil.which("bash"):
        pytest.skip("bash 없음")
    (tmp_path / "plugins").mkdir()
    nd = tmp_path / ".claude" / "state" / "notion-outbox"
    nd.mkdir(parents=True)
    old = nd / "20261201-000000-1.md"
    old.write_text("x", encoding="utf-8")
    t = time.time() - 5 * 86400
    os.utime(old, (t, t))
    _run(tmp_path)
    assert (nd / "archive" / old.name).is_file() and not old.exists()
    fresh = [p for p in nd.glob("*.md")]
    assert len(fresh) == 1                                  # 이번 기록은 남음
    old2 = nd / "20261201-000000-2.md"
    old2.write_text("x", encoding="utf-8")
    os.utime(old2, (t, t))
    _run(tmp_path)                                          # 1시간 안 두 번째 = 옮기지 않음 (매 실패마다 find 비용 X)
    assert old2.exists()
