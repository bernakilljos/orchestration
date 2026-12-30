"""12-29 결함 점검 영역 7: 일꾼 배치가 부르는 .claude/hooks/post-impl-verify.sh 가 낡은 본문이었다 → 원본을 부르는 껍데기."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WRAP = ROOT / ".claude" / "hooks" / "post-impl-verify.sh"
REAL = ROOT / "plugins" / "review_qa" / "hooks" / "post-impl-verify.sh"
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402


def _run(script, repo):
    """입력 통로를 열어 둔 채(보내는 것 없음) 부른다 — 원본이 입력을 기다리면 시간 초과로 드러난다."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    p = subprocess.Popen([bash_exe(), script.as_posix()], cwd=repo, env={**env, "PROJECT_ROOT": repo.as_posix()}, stdin=subprocess.PIPE,
                         stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        p.wait(60)
        return p.returncode, p.stderr.read().decode("utf-8", "replace")
    finally:
        p.kill()
        p.stdin.close()
        p.stderr.close()


def _kit(tmp_path):
    k = tmp_path / "kit"
    for f in (WRAP, REAL):
        d = k / f.relative_to(ROOT)
        d.parent.mkdir(parents=True)
        shutil.copyfile(f, d)
    work = tmp_path / "work"
    work.mkdir()
    return k / WRAP.relative_to(ROOT), k / REAL.relative_to(ROOT), work


def test_folder_without_git_is_not_reported_as_passed(tmp_path):
    wrap, _real, work = _kit(tmp_path)
    rc, err = _run(wrap, work)
    assert "All checks passed" not in err and "검사 안 함" in err, (rc, err)      # 옛 본문은 검사 0건인데 통과라고 했다


def test_missing_original_is_a_failure(tmp_path):
    wrap, real, work = _kit(tmp_path)
    real.unlink()
    rc, err = _run(wrap, work)
    assert rc == 2 and "통과 아님" in err


def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=cwd, check=True, capture_output=True)


def _changed_repo(work, names):
    _git(work, "init", "-q")
    for n in names:
        f = work / n
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("A = 1\n", encoding="utf-8")
    _git(work, "add", "-A", "-f")
    _git(work, "commit", "-q", "-m", "base")
    for n in names:
        (work / n).write_text("A = 2\n", encoding="utf-8")


def test_worker_change_to_protected_file_in_a_subfolder_fails(tmp_path):
    wrap, _real, work = _kit(tmp_path)
    _changed_repo(work, ["backend/config.py", "앱/.env"])
    rc, err = _run(wrap, work)
    assert rc == 2 and "modified: config.py" in err and "modified: .env" in err, (rc, err)


def test_similar_names_are_not_protected(tmp_path):
    wrap, _real, work = _kit(tmp_path)
    _changed_repo(work, ["lib/statusline_config.py", "app/.env.example", "app/xenv"])
    rc, err = _run(wrap, work)
    assert rc == 0 and "Protected file modified" not in err, (rc, err)


def test_direct_call_still_checks_only_the_root_name(tmp_path):
    _wrap, real, work = _kit(tmp_path)
    _changed_repo(work, ["lib/config.py"])
    p = subprocess.run([bash_exe(), real.as_posix()], cwd=work, stdin=subprocess.DEVNULL, capture_output=True, timeout=60,
                       env={**{k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "PIV_"))}, "PROJECT_ROOT": work.as_posix()})
    assert b"Protected file modified" not in p.stderr, p.stderr
