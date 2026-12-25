"""12-25 영역 2: sync-to-team Stop 훅 472회 연속 TIMEOUT · 팀 폴더 하루+ 미동기.

원인 실측: 동기화 표식이 44d506a5(31커밋 전)에 멈춤 → 증분 383파일 복사 141초 > 훅 제한 30초 → 잘림 → 표식은
성공 때만 갱신(trap EXIT) → 매 응답 같은 일을 처음부터 다시 하다 또 잘림 (영구 반복).
계약: 훅 실행(SYNC_IF_CHANGED=1)은 예산(SYNC_BUDGET_SEC) 안에서 최소 1개는 복사하고, 넘으면 진행(직전 표식·목표 커밋·처리 수)을
저장하고 정상 종료(표식 불변) · 다음 실행은 같은 목표 커밋까지 이어서 · 끝나면 표식 = 그 목표 · 그다음 실행이 새 커밋 몫.
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "sync-to-team.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash 없음")


def _git(cwd, *a):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", *a],
                          cwd=str(cwd), check=True, capture_output=True, text=True).stdout.strip()


def _kit(tmp_path, nfiles=3):
    src, team = tmp_path / "kit", tmp_path / "kit_team"
    (src / ".claude" / "scripts").mkdir(parents=True)
    team.mkdir()
    shutil.copy2(SCRIPT, src / ".claude" / "scripts" / "sync-to-team.sh")
    _git(src, "init", "-q", "-b", "main")
    _git(src, "add", "-A")
    _git(src, "commit", "-q", "-m", "0")
    first = _git(src, "rev-parse", "HEAD")
    (src / ".claude" / "state").mkdir(parents=True)
    (src / ".claude" / "state" / "sync-to-team.last-head").write_text(first, encoding="utf-8")
    for i in range(nfiles):
        (src / ".claude" / "scripts" / f"f{i}.py").write_text(f"v{i}\n", encoding="utf-8")
    _git(src, "add", "-A", "--", ".claude/scripts")
    _git(src, "commit", "-q", "-m", "1")
    return src, team, first


def _run(src, team, budget="0"):
    env = {**os.environ, "SYNC_IF_CHANGED": "1", "SYNC_BUDGET_SEC": budget}
    return subprocess.run([BASH, str(src / ".claude" / "scripts" / "sync-to-team.sh"), str(team)], cwd=str(src), env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def _stamp(src):
    return (src / ".claude" / "state" / "sync-to-team.last-head").read_text(encoding="utf-8").strip()


def _copied(team):
    return sorted(p.name for p in (team / ".claude" / "scripts").glob("f*.py")) if (team / ".claude" / "scripts").exists() else []


def test_budget_exhausted_saves_progress_and_resumes(tmp_path):
    src, team, first = _kit(tmp_path, nfiles=4)      # 바뀐 파일 = sync-to-team.sh + f0..f3 = 5
    target = _git(src, "rev-parse", "HEAD")
    seen = []
    for _ in range(10):
        r = _run(src, team)
        assert r.returncode == 0, r.stdout + r.stderr
        seen.append(len(_copied(team)))
        if _stamp(src) == target:
            break
        assert _stamp(src) == first                   # 중간에는 표식 불변
    assert _stamp(src) == target
    assert _copied(team) == ["f0.py", "f1.py", "f2.py", "f3.py"]
    assert len(seen) >= 3                             # 예산 0 = 실행마다 최소 1개씩 진행 (한 번에 다 하지 않음)
    assert not (src / ".claude" / "state" / "sync-to-team.last-head.partial").exists()


def test_new_commit_mid_resume_finishes_old_target_then_new(tmp_path):
    src, team, first = _kit(tmp_path, nfiles=3)
    t1 = _git(src, "rev-parse", "HEAD")
    assert _run(src, team).returncode == 0           # 1개만 복사 · 진행 저장
    assert _stamp(src) == first
    (src / ".claude" / "scripts" / "g.py").write_text("new\n", encoding="utf-8")
    _git(src, "add", "-A", "--", ".claude/scripts")
    _git(src, "commit", "-q", "-m", "2")
    t2 = _git(src, "rev-parse", "HEAD")
    for _ in range(10):
        _run(src, team, budget="600")
        if _stamp(src) == t2:
            break
    assert _stamp(src) == t2
    assert (team / ".claude" / "scripts" / "g.py").exists()
    assert _copied(team) == ["f0.py", "f1.py", "f2.py"]
    assert t1 != t2


def test_no_budget_env_direct_run_copies_all_at_once(tmp_path):
    src, team, first = _kit(tmp_path, nfiles=4)
    env = {**os.environ, "SYNC_IF_CHANGED": "1"}
    env.pop("SYNC_BUDGET_SEC", None)
    r = subprocess.run([BASH, str(src / ".claude" / "scripts" / "sync-to-team.sh"), str(team)], cwd=str(src), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0
    assert _copied(team) == ["f0.py", "f1.py", "f2.py", "f3.py"]   # 기본 예산(20초) 안 = 한 번에
    assert _stamp(src) == _git(src, "rev-parse", "HEAD")
