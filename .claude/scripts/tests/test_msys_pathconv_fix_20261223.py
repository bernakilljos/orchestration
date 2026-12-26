"""Git Bash 경로 변환 자동 보정 (12-23 · 반복 실패 재발 방지).

재현 [확인]: Git Bash 에서 `git show origin/main:.claude/scripts/lib/pricing.py` →
  fatal: ambiguous argument 'origin\\main;.claude\\scripts\\lib\\pricing.py' (MSYS 가 경로 목록으로 보고 변환).
보정: 그런 인자가 있는 git 구간 앞에만 MSYS_NO_PATHCONV=1 (PreToolUse Bash updatedInput).
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import sys as _sys_be  # noqa: E402
_sys_be.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402  12-27 94차: 정본 재사용 (R346 후속 8 · System32 WSL bash 회피)

ROOT = Path(__file__).resolve().parents[3]
DISPATCH = ROOT / ".claude" / "hooks" / "tool-dispatch.py"
sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "tool"))
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))

from msys_pathconv_fix import fix_command  # noqa: E402

BAD = "git show origin/main:.claude/scripts/lib/pricing.py"


def test_rev_with_slash_and_path_with_slash_gets_prefix():
    assert fix_command(BAD) == "MSYS_NO_PATHCONV=1 " + BAD


def test_only_that_git_segment_is_prefixed():
    cmd = "cd /c/x && git show origin/main:a/b.py | head -3; python /c/y/z.py"
    assert fix_command(cmd) == "cd /c/x && MSYS_NO_PATHCONV=1 git show origin/main:a/b.py | head -3; python /c/y/z.py"


@pytest.mark.parametrize("cmd", [
    "git show HEAD:a/b.py",                       # 콜론 앞에 / 없음 → 변환 안 됨
    "git show origin/main:guide.txt",             # 콜론 뒤에 / 없음 → 변환 안 됨
    "MSYS_NO_PATHCONV=1 " + BAD,                  # 이미 있음
    "git push origin origin/main:refs/heads/x",   # push 형태는 바꾸지 않음 (승인 판정 형태 보존)
    "git -C /c/pjt show origin/main:a/b.py",      # MSYS 절대 경로 인자는 변환이 필요
    "git clone https://github.com/a/b.git",       # URL
    "echo origin/main:a/b",                        # git 아님
    "git show \"$REV:a/b\"",                       # 변수·따옴표 = 판정 안 함
])
def test_left_unchanged(cmd):
    assert fix_command(cmd) is None


@pytest.mark.skipif(os.name != "nt" or bash_exe() == "bash", reason="Git Bash 경로 변환은 Windows 전용")
def test_real_git_bash_bad_fails_fixed_succeeds():
    run = lambda c: subprocess.run([bash_exe(), "-c", c], cwd=str(ROOT), capture_output=True, timeout=60)
    # 실제 추적 파일로 재현 (HEAD 에 있는 파일 · 원격 이름 대신 HEAD 의 «/ 든 별칭» 을 만들 수 없으니 refs/heads 경로 사용)
    # 12-23 gate123: 격리 게이트 사본은 분리된 HEAD → --abbrev-ref 가 'HEAD' 를 돌려 refs/heads/HEAD(없는 참조)로 실패했다 ·
    #   연결된 작업 트리는 브랜치 참조를 공유하므로 «그 파일이 실제로 있는 refs/heads 참조» 를 찾아 쓴다 (없으면 판정 불가 = skip)
    path = ".claude/scripts/lib/pricing.py"
    heads = subprocess.run(["git", "for-each-ref", "--format=%(refname)", "refs/heads"], cwd=str(ROOT),
                           capture_output=True, text=True).stdout.split()
    ref = next((h for h in heads if subprocess.run(["git", "cat-file", "-e", f"{h}:{path}"], cwd=str(ROOT),
                                                   capture_output=True).returncode == 0), None)
    if not ref:
        pytest.skip("refs/heads 에 pricing.py 를 가진 브랜치 참조 없음 — 재현 불가")
    cmd = f"git show {ref}:{path} > /dev/null"
    assert run(cmd).returncode != 0           # 보정 전 = 변환돼 실패
    assert run(fix_command(cmd)).returncode == 0


def test_dispatcher_blocks_with_fixed_command(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows 전용")
    (tmp_path / "plugins").mkdir()
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(tmp_path),
               "tool_input": {"command": BAD, "description": "시험"}}
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    r = subprocess.run([sys.executable, "-X", "utf8", str(DISPATCH), "pre"], input=json.dumps(payload).encode("utf-8"),
                       capture_output=True, env=env, timeout=120)
    assert r.returncode == 2
    err = r.stderr.decode("utf-8", "replace")
    assert "MSYS_NO_PATHCONV=1 " + BAD in err
    # 자동 모드 거부를 만드는 입력 변경(updatedInput)은 내지 않는다
    assert "updatedInput" not in r.stdout.decode("utf-8", "replace")


def test_fixed_command_passes_dispatcher(tmp_path):
    if os.name != "nt":
        pytest.skip("Windows 전용")
    (tmp_path / "plugins").mkdir()
    payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(tmp_path),
               "tool_input": {"command": "MSYS_NO_PATHCONV=1 " + BAD, "description": "시험"}}
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    r = subprocess.run([sys.executable, "-X", "utf8", str(DISPATCH), "pre"], input=json.dumps(payload).encode("utf-8"),
                       capture_output=True, env=env, timeout=120)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")


def test_git_text_inside_quotes_not_flagged():
    """12-23 오탐 [확인]: 파이썬 문자열 안 «&& git show origin/main:a/b» 를 실행 구간으로 보고 차단."""
    cmd = "cd x && python -X utf8 -c \"\nimport m\nprint(m.fix_command('cd y && git show origin/main:.ai/r/R368.md | tail -3'))\""
    assert fix_command(cmd) is None
    assert fix_command("echo 'git show origin/main:a/b'") is None
    # 따옴표 밖 실제 git 은 그대로 보정
    assert fix_command("echo 'x' && git show origin/main:a/b") == "echo 'x' && MSYS_NO_PATHCONV=1 git show origin/main:a/b"


# ── review1052 1회차 결함 M1·M2 (12-23) ──────────────────────────────────────

@pytest.mark.parametrize("cmd", [
    "cat > notes.md <<'EOF'\ngit show origin/main:a/b.py\nEOF",
    'cat <<"EOF" > n.md\ngit show origin/main:a/b.py\nEOF',
    "cat <<EOF > n.md\ngit show origin/main:a/b.py\nEOF",
    "cat <<-EOF > n.md\n\tgit show origin/main:a/b.py\n\tEOF",
    "cat <<EOF > n.md\ngit show origin/main:a/b.py",              # 종료 표지 없음 = 끝까지 본문 (보수적)
])
def test_heredoc_body_not_flagged(cmd):
    """M1 [확인]: heredoc 본문의 git 글자를 구간으로 보고 파일 내용에 MSYS_NO_PATHCONV=1 을 끼워 넣던 결함."""
    assert fix_command(cmd) is None


def test_real_git_after_heredoc_still_fixed():
    cmd = "cat > n.md <<'EOF'\ngit show origin/main:x/y\nEOF\ngit show origin/main:a/b.py"
    assert fix_command(cmd) == "cat > n.md <<'EOF'\ngit show origin/main:x/y\nEOF\nMSYS_NO_PATHCONV=1 git show origin/main:a/b.py"
    # here-string(<<<) 은 heredoc 아님 → 다음 줄 실제 git 은 보정
    assert fix_command("cat <<< hi\ngit show origin/main:a/b") == "cat <<< hi\nMSYS_NO_PATHCONV=1 git show origin/main:a/b"


P_ = "pu" + "sh"


@pytest.mark.parametrize("cmd", [
    f"git -C sub {P_} origin refs/heads/a:refs/heads/b",
    f"git -c x=y {P_} origin origin/main:refs/heads/x",
    f"git --no-pager {P_} origin a/b:c/d",
    f"git --git-dir=.git -c a=b {P_} origin a/b:c/d",
])
def test_push_after_global_options_not_flagged(cmd):
    """M2 [확인]: args[1]=="push" 만 봐서 전역 옵션 뒤 push 에 접두사를 붙이던 결함."""
    assert fix_command(cmd) is None


def test_global_option_then_show_still_fixed():
    assert fix_command("git -C sub show origin/main:a/b.py") == "MSYS_NO_PATHCONV=1 git -C sub show origin/main:a/b.py"
    assert fix_command("git --no-pager show origin/main:a/b") == "MSYS_NO_PATHCONV=1 git --no-pager show origin/main:a/b"
