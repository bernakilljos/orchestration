"""12-30 «키트 결함 50건» 28번 — 원격 배포가 감시를 정확히 하나만 켜는가. 배포 스크립트의 감시 부분만 떼어 가짜 tmux·pgrep·nohup 으로 실행."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402

SRC = (ROOT / "plugins" / "exec_remote" / "scripts" / "deploy-kit.sh").read_text(encoding="utf-8").replace("\r\n", "\n")
START = SRC[SRC.index("watchdog_running() {"):SRC.index("# 4) .env")]
TMUX = SRC[SRC.index("# 6) tmux"):]
TMUX = TMUX[:TMUX.index("\nfi\n") + 4]


def _run(tmp_path, tmux, running, session):
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    (tmp_path / ".claude" / "scripts" / "watchdog.py").write_text("", encoding="utf-8")
    fake = [f"pgrep() {{ return {0 if running else 1}; }}", 'nohup() { echo "START nohup $*" >> calls.txt; }',
            'command() { if [ "$2" = tmux ]; then return %d; fi; builtin command "$@"; }' % (0 if tmux else 1),
            'tmux() { case "$1" in has-session) [ "$3" = worker ] && return %d; return 0;; *) echo "START tmux $*" >> calls.txt;; esac; }' % (0 if session else 1)]
    script = "set -e\nPROJECT_ROOT=$PWD\n: > calls.txt\n" + "\n".join(fake) + "\n" + START + "\n" + TMUX + "\nwait\n"
    r = subprocess.run([bash_exe(), "-c", script], cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=60, env=dict(os.environ))
    assert r.returncode == 0, r.stderr
    log = (tmp_path / ".claude" / "state" / "watchdog.log")
    calls = (tmp_path / "calls.txt").read_text(encoding="utf-8")
    assert log.exists() or "nohup" not in calls
    return [x for x in calls.splitlines() if "watchdog.py" in x]


@pytest.mark.parametrize("tmux,running,session,want", [
    (True, False, False, "new-session"), (True, False, True, "new-window"), (True, True, True, None), (True, True, False, None),
    (False, False, False, "nohup"), (False, True, False, None)])
def test_exactly_one_watchdog(tmp_path, tmux, running, session, want):
    got = _run(tmp_path, tmux, running, session)
    assert len(got) == (1 if want else 0) and (not want or want in got[0]), got
