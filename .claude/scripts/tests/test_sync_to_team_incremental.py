"""R375 개선 20 (2026-12-01): sync-to-team Stop 훅 = 직전 동기화 커밋 이후 «커밋된» 바뀐 파일만 커밋 판 그대로 복사.

종전: HEAD 가 바뀔 때마다 kit 전체 robocopy + 전체 .bat 정규화 → Stop 비동기 p95 30.7초(제한 30초 · tool-dispatch.log 실측).
격리: 원본 저장소·팀 폴더 모두 tmp_path (실제 팀 폴더 미접촉).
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


def _kit(tmp_path):
    src, team = tmp_path / "kit", tmp_path / "kit_team"
    (src / ".claude" / "scripts").mkdir(parents=True)
    team.mkdir()
    shutil.copy2(SCRIPT, src / ".claude" / "scripts" / "sync-to-team.sh")
    _git(src, "init", "-q", "-b", "main")
    (src / ".claude" / "scripts" / "a.py").write_text("v1\n", encoding="utf-8")
    _git(src, "add", "-A")
    _git(src, "commit", "-q", "-m", "1")
    first = _git(src, "rev-parse", "HEAD")
    (src / ".claude" / "state").mkdir(parents=True)
    (src / ".claude" / "state" / "sync-to-team.last-head").write_text(first, encoding="utf-8")   # 직전 동기화 = 첫 커밋
    return src, team, first


def _run(src, team):
    env = {**os.environ, "SYNC_IF_CHANGED": "1"}
    return subprocess.run([BASH, str(src / ".claude" / "scripts" / "sync-to-team.sh"), str(team)], cwd=str(src), env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def test_incremental_copies_only_committed_changes_with_rules(tmp_path):
    src, team, first = _kit(tmp_path)
    (src / ".claude" / "scripts" / "a.py").write_text("v2 커밋\n", encoding="utf-8")
    (src / "plugins").mkdir()
    (src / "plugins" / "x.bat").write_bytes(b"@echo off\necho hi\n")                 # LF 로 커밋
    (src / "docs").mkdir()
    (src / "docs" / "note.md").write_text("범위 밖\n", encoding="utf-8")
    (src / ".claude" / "state" / "s.json").write_text("{}", encoding="utf-8")        # 제외 대상
    (src / "plugins" / "pic.png").write_bytes(b"\x89PNG")                               # 제외 대상
    _git(src, "add", "-A", "--", ".claude/scripts", "plugins", "docs")
    _git(src, "add", "-f", ".claude/state/s.json")
    _git(src, "commit", "-q", "-m", "2")
    (src / ".claude" / "scripts" / "a.py").write_text("작업 트리 중간 편집\n", encoding="utf-8")   # 미커밋 — 전파 X
    r = _run(src, team)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "증분 동기화" in r.stdout
    assert (team / ".claude" / "scripts" / "a.py").read_text(encoding="utf-8") == "v2 커밋\n"
    assert (team / "plugins" / "x.bat").read_bytes() == b"@echo off\r\necho hi\r\n"
    assert not (team / "docs").exists() and not (team / ".claude" / "state").exists()
    assert not (team / "plugins" / "pic.png").exists()
    assert not list(team.rglob("*.kitsync.tmp"))
    head = _git(src, "rev-parse", "HEAD")
    assert (src / ".claude" / "state" / "sync-to-team.last-head").read_text(encoding="utf-8") == head


def test_incremental_never_deletes_team_files(tmp_path):
    src, team, first = _kit(tmp_path)
    (team / "keep.txt").write_text("팀 고유", encoding="utf-8")
    _git(src, "rm", "-q", ".claude/scripts/a.py")
    (src / ".claude" / "scripts" / "b.py").write_text("새 파일\n", encoding="utf-8")
    _git(src, "add", "-A")
    _git(src, "commit", "-q", "-m", "삭제+추가")
    (team / ".claude" / "scripts").mkdir(parents=True)
    (team / ".claude" / "scripts" / "a.py").write_text("v1\n", encoding="utf-8")
    r = _run(src, team)
    assert r.returncode == 0 and "증분 동기화 1개" in r.stdout, r.stdout
    assert (team / "keep.txt").exists() and (team / ".claude" / "scripts" / "a.py").exists()   # additive 계약
    assert (team / ".claude" / "scripts" / "b.py").read_text(encoding="utf-8") == "새 파일\n"


def test_unknown_previous_commit_falls_back_to_full_sync(tmp_path):
    """직전 동기화 커밋을 판정할 수 없으면 증분으로 넘어가지 않음 (조용한 누락 X)."""
    src, team, first = _kit(tmp_path)
    (src / ".claude" / "state" / "sync-to-team.last-head").write_text("0" * 40, encoding="utf-8")
    (src / ".claude" / "scripts" / "a.py").write_text("v3\n", encoding="utf-8")
    _git(src, "add", "-A", "--", ".claude/scripts")
    _git(src, "commit", "-q", "-m", "3")
    r = _run(src, team)
    assert "증분 동기화" not in r.stdout
