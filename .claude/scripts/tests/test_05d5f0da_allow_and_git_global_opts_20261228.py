"""R375 05d5f0da (402f0735 검토 4항):
  ① 안내용 훅 detect_asset_creation 이 permissionDecision=allow 까지 내 «포괄 allow 금지» 와 어긋남 → 안내만
  ② `git -C <폴더> reset --hard` 가 승인 없이 통과 (전역 옵션이 끼면 git 위험 규칙이 끊김) → 같은 종류 전체를 같은 승인 대상으로
실제 훅(tool-dispatch.py pre)을 격리 프로젝트에서 실행한다 — 운영 저장소·승인 DB 는 건드리지 않는다.
역검증: AG_SRC=<옛 approval-gate.py> 이면 ② 단위 시험이 실패한다."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("ag_05d5", os.environ.get("AG_SRC") or str(ROOT / ".claude" / "scripts" / "approval-gate.py"))
ag = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ag)


@pytest.mark.parametrize("cmd", [
    "git -C repo reset --hard", 'git -C "my repo" reset --hard HEAD~1', "git -c core.x=1 reset --hard", "git --no-pager -C repo reset --hard",
    "git --git-dir=a/.git --work-tree=a reset --hard", "git.exe -C repo reset --hard", "cd x && git -C ../y reset --hard",
    "git reset -q --hard", "git reset HEAD~1 --hard", "git -C repo checkout -- .", "git -C repo restore .", "git -C repo stash drop",
    "git -C repo stash clear", "git -C repo branch -D topic", "git -C repo push --force"])
def test_git_global_options_do_not_hide_data_loss(cmd):
    r = ag.detect_risk(cmd)
    assert r is not None and r["category"] in ("data_loss", "irreversible"), cmd


@pytest.mark.parametrize("cmd", [
    "git -C repo status", "git -C repo log -1", "git -C repo reset --soft HEAD~1", "git -C repo reset HEAD a.txt", "git -C repo branch --show-current",
    "git -C repo restore --staged a.txt", "git -C repo checkout main", "git reset a.txt", "git log --grep reset; ls --hard"])
def test_safe_git_commands_still_pass(cmd):
    assert ag.detect_risk(cmd) is None, cmd


@pytest.mark.timing
@pytest.mark.parametrize("unit", [" -c", " -c=x", " --a", ' -C "ab"', ' -C "a b"', " -c 'x'", " -C a", " --git-dir", "  "])
def test_repeated_options_stay_fast(unit):
    """전역 옵션 정규식이 겹치는 해석으로 지수 시간이 되면 승인 훅이 멈춘다 — 반복 3,000회도 5초 안."""
    t0 = time.perf_counter()
    ag._GIT_GLOBAL_OPTS.sub("git ", "git" + unit * 3000 + " ;")
    assert time.perf_counter() - t0 < 5.0


def _dispatch(tmp_path, tool, tin):
    k = tmp_path / "kit"
    if not k.exists():
        ig = shutil.ignore_patterns("__pycache__", "tests", "worktrees")
        shutil.copytree(ROOT / ".claude" / "hooks", k / ".claude" / "hooks", ignore=ig)
        shutil.copytree(ROOT / ".claude" / "scripts", k / ".claude" / "scripts", ignore=ig)
        shutil.copytree(ROOT / ".claude" / "config", k / ".claude" / "config")
        (k / "plugins").mkdir()
        (k / ".claude" / "state").mkdir()
        (k / ".claude" / "logs").mkdir()
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(k), "ORCHESTRATION_ROOT": str(k), "PYTHONUTF8": "1",
           "TOOL_DISPATCH_SPAWN_MIN_SEC": "50"}      # 안내 훅(bash)은 3초를 넘기면 결과를 버린다 — 게이트 부하에서 느려진 것을 «안내 없음» 으로 읽지 않게 (12-29)
    p = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tin, "cwd": str(k), "session_id": "t-05d5", "tool_use_id": "tu"}
    return subprocess.run([sys.executable, "-X", "utf8", str(k / ".claude" / "hooks" / "tool-dispatch.py"), "pre"], input=json.dumps(p),
                          capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(k), timeout=120), k


@pytest.mark.skipif(not shutil.which("bash"), reason="bash 없음")
def test_asset_notice_gives_guidance_without_allow(tmp_path):
    k = tmp_path / "kit"
    r, k = _dispatch(tmp_path, "Write", {"file_path": str(k / ".claude" / "hooks" / "brand_new_thing.py").replace("\\", "/"), "content": "x = 1\n"})
    assert (r.returncode, "permissionDecision" in r.stdout, "자산 감지" in r.stdout) == (0, False, True), (r.stdout, r.stderr[-400:])


def test_dispatch_blocks_git_dash_c_hard_reset(tmp_path):
    r, _k = _dispatch(tmp_path, "Bash", {"command": "git -C repo reset --hard"})
    assert (r.returncode, "data_loss" in r.stderr, "판정을 내지 못함" in r.stderr) == (2, True, False), (r.stdout, r.stderr[-400:])      # 검사가 고장 나 막힌 것은 통과가 아니다


# ── 12-28 설계 검증 결함 1·3·11: 여러 줄 명령(기존에 막던 꼴의 회귀)·이스케이프 공백·긴 입력 ──
@pytest.mark.parametrize("cmd", [
    "git reset \\\n  --hard", "git reset \\\r\n  --hard", "git reset\n  --hard", "git reset `\n  --hard", "git reset -q \\\n --hard",
    "git -C repo reset \\\n --hard", "git \\\n -C repo \\\n reset --hard", "git -C my\\ repo reset --hard", "git -C C:\\repo\\ reset --hard",
    "git -C repo push \\\n --force", "git -C repo clean \\\n -fd"])
def test_line_continuation_and_escaped_space_do_not_hide_data_loss(cmd):
    r = ag.detect_risk(cmd)
    assert r is not None and r["category"] in ("data_loss", "irreversible"), cmd


@pytest.mark.parametrize("cmd", ["git reset a.txt\nls --hard", "git status \\\n --short", "git -C my\\ repo status", "git reset --soft HEAD~1\necho done"])
def test_separate_lines_are_not_joined(cmd):
    assert ag.detect_risk(cmd) is None, cmd


def test_too_many_global_options_are_not_passed():
    """옵션 반복 상한을 넘겨 뒤의 위험 낱말을 숨기는 꼴 = 판정 불가 → 승인 대상."""
    assert ag.detect_risk("git" + " -c a=b" * 500 + " reset --hard") is not None


@pytest.mark.timing
@pytest.mark.parametrize("unit", ["git reset ", "git -c ", "git --git-dir ", "git -C a "])
def test_repeated_git_words_stay_fast(unit):
    s = unit * 4000
    t0 = time.perf_counter()
    for rx in (ag._GIT_RESET_HARD, ag._GIT_GLOBAL_OPTS, ag._GIT_GLOBAL_OPTS_ESC, ag._GIT_TOO_MANY_OPTS):
        re.compile(rx).search(s) if isinstance(rx, str) else rx.sub("git ", s)
    assert time.perf_counter() - t0 < 2.0


def test_dispatch_blocks_multiline_hard_reset(tmp_path):
    r, _k = _dispatch(tmp_path, "Bash", {"command": "git -C repo reset \\\n --hard"})
    assert (r.returncode, "data_loss" in r.stderr, "판정을 내지 못함" in r.stderr) == (2, True, False), (r.stdout, r.stderr[-400:])      # 검사가 고장 나 막힌 것은 통과가 아니다
