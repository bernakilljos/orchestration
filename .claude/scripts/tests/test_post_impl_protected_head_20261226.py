"""12-26 결함 점검 영역5 #9: post-impl-verify 의 보호 파일 판정이 `git diff --name-only HEAD~1` 이라
직전 커밋이 .claude/settings.json 을 바꿨다는 이유만으로, 다음 커밋 전까지 모든 Write 뒤에 «Protected file modified» 가 났다.
판정 = 작업본(스테이징 포함) 변경만. 환경 변수 PIV_HOOK 으로 옛 판을 지정해 역검증한다."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("PIV_HOOK") or ROOT / "plugins" / "review_qa" / "hooks" / "post-impl-verify.sh")
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")
MSG = "Protected file modified: .claude/settings.json"


def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(cwd), check=True,
                   capture_output=True, text=True)


def _repo(tmp_path):
    r = tmp_path / "w"
    (r / ".claude").mkdir(parents=True)
    (r / ".claude" / "settings.json").write_text("{}\n", encoding="utf-8")
    _git(tmp_path, "init", "-q", "w")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    (r / ".claude" / "settings.json").write_text('{"a": 1}\n', encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "직전 커밋이 보호 파일 변경")
    return r


def _run(r):
    env = dict(os.environ, PROJECT_ROOT=str(r))
    for k in ("PYTHONIOENCODING", "PYTHONUTF8"):
        env.pop(k, None)
    p = subprocess.run([BASH, str(HOOK)], cwd=str(r), env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    return p.stdout + p.stderr


def test_committed_protected_change_is_not_reported(tmp_path):
    r = _repo(tmp_path)
    out = _run(r)
    assert MSG not in out, out


def test_uncommitted_protected_change_is_reported(tmp_path):
    r = _repo(tmp_path)
    (r / ".claude" / "settings.json").write_text('{"a": 2}\n', encoding="utf-8")
    out = _run(r)
    assert MSG in out, out


def test_staged_protected_change_is_reported(tmp_path):
    r = _repo(tmp_path)
    (r / ".claude" / "settings.json").write_text('{"a": 3}\n', encoding="utf-8")
    _git(r, "add", "-A")
    out = _run(r)
    assert MSG in out, out
