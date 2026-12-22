"""2026-12-22 R375 — post-impl-verify.sh 가 docx·pptx·PNG 검증 도구를 `$(… || true)` 로 돌리고 FAIL/WARN 글자만 봤다.
도구가 죽으면(ImportError 등) 판정 글자가 없어 «All checks passed» rc 0 으로 끝났다 (B1 «검사 0건 = 통과 X»).
같은 결함이 hook-09-ocr-verify.sh 에도 있었다 (test_hook09_verifier_crash_not_pass_20261222).
격리: 임시 git 저장소 + 가짜 검증 도구 · 기존 test_r354_post_impl_scope 의 fixture 방식."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / "plugins" / "review_qa" / "hooks" / "post-impl-verify.sh"
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")
CRASH = 'raise ImportError("No module named docx")\n'


def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(cwd), check=True,
                   capture_output=True, text=True)


def _repo(tmp_path, tool, body, artifact):
    r = tmp_path / "w"
    (r / ".claude" / "scripts").mkdir(parents=True)
    (r / ".claude" / "scripts" / tool).write_text(body, encoding="utf-8")
    _git(tmp_path, "init", "-q", "w")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    p = r / artifact
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")                                   # 커밋 안 한 새 산출물 = 검사 대상
    return r


def _run(r):
    env = dict(os.environ, PROJECT_ROOT=str(r), PYTHONIOENCODING="utf-8")
    p = subprocess.run([BASH, str(HOOK)], cwd=str(r), env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    return p.returncode, p.stdout + p.stderr


@pytest.mark.parametrize("tool,artifact,label", [
    ("verify-docx-structure.py", "docs/a.docx", "docx structure"),
    ("verify-docx-pages.py", "docs/a.docx", "docx pages"),
    ("verify-ppt-overflow.py", "docs/a.pptx", "pptx overflow"),
    ("verify-image-whitespace.py", "docs/img/a.png", "PNG whitespace"),
])
def test_verifier_crash_is_failure_not_pass(tmp_path, tool, artifact, label):
    r = _repo(tmp_path, tool, CRASH, artifact)
    rc, out = _run(r)
    assert rc == 2, out
    assert f"[VERIFY FAIL] {label}" in out and "실행 실패" in out
    assert "All checks passed" not in out


def test_verifier_clean_pass_still_passes(tmp_path):
    """대조군: 도구가 정상 종료(rc 0)·판정 글자 없음 = 지금처럼 통과."""
    r = _repo(tmp_path, "verify-docx-structure.py", "pass\n", "docs/a.docx")
    rc, out = _run(r)
    assert rc == 0 and "실행 실패" not in out, out


def test_verifier_reported_fail_counts_once(tmp_path):
    """대조군: 도구가 FAIL 판정 + rc 1 = 기존 «[VERIFY FAIL] docx structure» 1건만 (실행 실패 중복 집계 없음)."""
    r = _repo(tmp_path, "verify-docx-structure.py", "print('FAIL: 빈 paragraph')\nraise SystemExit(1)\n", "docs/a.docx")
    rc, out = _run(r)
    assert rc == 2 and "실행 실패" not in out and out.count("[VERIFY FAIL]") == 1, out
