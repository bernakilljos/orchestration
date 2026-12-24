"""compact 로만 이어지는 세션에서도 정리가 하루 1번 돌게 — Stop 경로(auto-save-next-actions.sh) (12-24 영역 0 실측).

결함: SessionStart 정리 묶음 = startup|resume|clear (12-15 compact 제외 결정) → 12-22 13:29 뒤 정리 0회 ·
즉시 대상 .claude/.claude 잔존. 계약: 정리 표식이 24시간 안이면 건너뜀 · 없거나 지났으면 표식을 먼저 쓰고 정리 1개 ·
표식 쓰기 실패 = 안 띄움 · Stop 이 아닌 이벤트 = 안 띄움 · 설정 파일 정리 등록 수는 그대로.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
HOOK = KIT / ".claude" / "hooks" / "auto-save-next-actions.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")


@pytest.fixture
def proj(tmp_path):
    p = tmp_path / "proj"
    (p / "plugins").mkdir(parents=True)
    (p / ".claude" / "scripts").mkdir(parents=True)
    (p / ".claude" / "state").mkdir()
    (p / ".claude" / "scripts" / "auto-save-next-actions.py").write_text("", encoding="utf-8")
    (p / ".claude" / "scripts" / "own-cleanup.py").write_text("import sys; sys.stdin.read()\n", encoding="utf-8")
    (p / ".claude" / "scripts" / "cleanup-pollution.sh").write_text(
        'echo ran >> "$(dirname "$0")/../state/ran.txt"\n', encoding="utf-8")
    return p


def _count(p):
    f = p / ".claude" / "state" / "ran.txt"
    return f.read_text().count("ran") if f.exists() else 0


def _fire(p, event="Stop"):
    before = _count(p)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(p).replace("\\", "/")}
    subprocess.run([BASH, str(HOOK)], input=json.dumps({"hook_event_name": event, "session_id": "t"}),
                   env=env, text=True, timeout=60, check=True, capture_output=True)
    for _ in range(30):
        if _count(p) > before:
            break
        time.sleep(0.1)
    return _count(p)


def _stamp(p):
    return p / ".claude" / "state" / "cleanup-pollution.stamp"


def test_no_stamp_runs_once_and_writes_stamp(proj):
    assert _fire(proj) == 1 and _stamp(proj).exists()


def test_recent_stamp_skips(proj):
    _stamp(proj).write_text("")
    t = time.time() - 3600
    os.utime(_stamp(proj), (t, t))
    assert _fire(proj) == 0


def test_old_stamp_runs(proj):
    _stamp(proj).write_text("")
    t = time.time() - 25 * 3600
    os.utime(_stamp(proj), (t, t))
    assert _fire(proj) == 1


def test_second_stop_same_day_skips(proj):
    _fire(proj)
    time.sleep(0.3)
    assert _fire(proj) == 1


def test_stamp_unwritable_does_not_run(proj):
    _stamp(proj).mkdir()                     # 표식 자리가 폴더 = 쓰기 실패
    assert _fire(proj) == 0


def test_non_stop_event_does_not_run(proj):
    assert _fire(proj, event="SessionEnd") == 0


def test_cleanup_script_refreshes_stamp():
    src = (KIT / ".claude" / "scripts" / "cleanup-pollution.sh").read_text(encoding="utf-8")
    assert '.claude/state/cleanup-pollution.stamp"' in src


def test_settings_cleanup_registration_still_single():
    d = json.loads((KIT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    n = sum("cleanup-pollution.sh" in h.get("command", "")
            for gs in d["hooks"].values() for g in gs for h in g.get("hooks", []))
    assert n == 1
