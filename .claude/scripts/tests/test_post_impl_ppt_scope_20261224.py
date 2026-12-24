"""post-impl-verify.sh 의 PPT 잘림 검사 범위 (12-24 결함 점검 영역 1 후보 · 실측: kit outputs/ppt* 5폴더 보고서가 한꺼번에 다시 쓰임).

종전: 바뀐 pptx 가 1개여도 verify-ppt-overflow.py 를 --dir 없이 → outputs/ppt* 전부(바뀐 파일과 무관한 폴더까지) 검사·보고서 덮어쓰기.
지금: 바뀐 pptx 가 outputs/<ppt…>/ 아래면 그 폴더만 --dir · 같은 폴더 여러 pptx = 1회 · 그 밖 경로 = 종전 그대로(기존 계약).
격리: 임시 git 저장소 + 인자를 기록하는 가짜 검사기 (test_post_impl_verifier_crash_20261222 방식 재사용).
"""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / "plugins" / "review_qa" / "hooks" / "post-impl-verify.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")
REC = "import sys, pathlib\np = pathlib.Path(__file__).with_name('argv.log')\np.open('a', encoding='utf-8').write(' '.join(sys.argv[1:]) + '\\n')\n"


def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(cwd), check=True,
                   capture_output=True, text=True)


def _repo(tmp_path, artifacts):
    r = tmp_path / "w"
    (r / ".claude" / "scripts").mkdir(parents=True)
    (r / ".claude" / "scripts" / "verify-ppt-overflow.py").write_text(REC, encoding="utf-8")
    _git(tmp_path, "init", "-q", "w")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    for a in artifacts:
        p = r / a
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    return r


def _calls(r):
    env = dict(os.environ, PROJECT_ROOT=str(r), PYTHONIOENCODING="utf-8")
    subprocess.run([BASH, str(HOOK)], cwd=str(r), env=env, capture_output=True, text=True, encoding="utf-8",
                   errors="replace", timeout=120)
    log = r / ".claude" / "scripts" / "argv.log"
    return [ln.strip() for ln in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []


def test_changed_pptx_under_outputs_checks_only_that_folder(tmp_path):
    r = _repo(tmp_path, ["outputs/ppt-a/deck.pptx"])
    assert _calls(r) == ["--dir outputs/ppt-a"]


def test_same_folder_two_pptx_checked_once(tmp_path):
    r = _repo(tmp_path, ["outputs/ppt-a/a.pptx", "outputs/ppt-a/sub/b.pptx", "outputs/ppt-b/c.pptx"])
    assert sorted(_calls(r)) == ["--dir outputs/ppt-a", "--dir outputs/ppt-b"]


def test_pptx_outside_outputs_keeps_old_behavior(tmp_path):
    r = _repo(tmp_path, ["docs/a.pptx"])
    assert _calls(r) == [""]
