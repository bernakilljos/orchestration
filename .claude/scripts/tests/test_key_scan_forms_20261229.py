"""12-29 결함 점검 영역 8: 비밀값 훅이 GitHub 새 형식 토큰·개인키 같은 꼴을 못 잡았다. 값은 실행 중에 이어 붙인 가짜."""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = ROOT / ".claude" / "hooks" / "secret-scan.sh"
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402

FORMS = {
    "github_pat": "github" + "_pat_" + "A1b2" * 15, "gho": "gh" + "o_" + "a1B2" * 9, "ghs": "gh" + "s_" + "a1B2" * 9, "ghp": "gh" + "p_" + "a1B2" * 9,
    "sk-proj": "sk" + "-proj-" + "aB3_" * 12, "sk-ant": "sk" + "-ant-" + "aB3_" * 12, "ASIA": "AS" + "IA" + "Q7" * 8, "AKIA": "AK" + "IA" + "Q7" * 8,
    "xapp": "xa" + "pp-1-" + "A1b2" * 6, "npm": "np" + "m_" + "a1B2" * 9, "hf": "h" + "f_" + "a1" * 17, "pem": "-----BEGIN RSA " + "PRIVATE KEY-----",
    "aws_aligned": "aws_secret" + "_access_key          = " + "aB3/" * 10,
    "asia_pct": "k%0A" + "AS" + "IA" + "A1B2" * 4,
    "pgp": "-----BEGIN PGP " + "PRIVATE KEY BLOCK-----",
    "svcacct": "sk" + "-svcacct-" + "aB3_" * 12, "stripe": "sk" + "_live_" + "a1B2" * 6, "slack_one": "xo" + "xb-" + "123456789012-" + "aB3d" * 6, "google_oauth": "GOC" + "SPX-" + "aB3_" * 7,
    "slack_hook": "https://hooks." + "slack.com/services/" + "T0A1B2C3/B0A1B2C3/" + "a1B2" * 6, "aws_secret": "aws_secret" + "_access_key = " + "aB3/" * 10, "aws_env": "AWS_SECRET" + "_ACCESS_KEY=" + "aB3/" * 10, "stripe_nl": "k=a" + chr(92) + "n" + "sk" + "_live_" + "a1B2" * 6, "stripe_pct": "k%3D" + "sk" + "_live_" + "a1B2" * 6, "stripe_ansi": chr(27) + "[32m" + "sk" + "_live_" + "a1B2" * 6,
    "sk_admin": "sk" + "-admin-" + "aB3_" * 12, "whsec": "wh" + "sec_" + "aB3d" * 9, "rk": "rk" + "_live_" + "a1B2" * 6, "aws_json": '"Secret' + 'AccessKey": "' + "aB3/" * 10 + '"',
}
PLAIN = ["asia-northeast3", "npm_config_cache", "gho_short", "-----BEGIN PUBLIC KEY-----", "github_pat_ 는 토큰 앞머리",
         "task_test_regressionSuiteResults01", "disk_live_monitoringServiceImpl", "desk-admin-settings-page-layout-component-refactor-plan",
         "xoxb-your-slack-bot-token-goes-here", "EURASIANECONOMICCOMMUNITY", "ASIAPACIFICREGIONSUMMARY", "SecretAccessKey = getSecretAccessKeyFromEnvironmentVariable()"]


def _scan(repo, text):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    g = lambda *a: subprocess.run(["git", *a], cwd=repo, env=env, check=True, capture_output=True)
    (repo / "a.md").write_text(text + "\n", encoding="utf-8")
    g("init", "-q")
    g("add", "a.md")
    env["CLAUDE_PROJECT_DIR"] = repo.as_posix()
    r = subprocess.run([bash_exe(), HOOK.as_posix()], cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
                       input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": repo.as_posix()}))
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.mark.parametrize("name", FORMS)
def test_token_form_is_denied_without_echo(tmp_path, name):
    out = _scan(tmp_path, "x " + FORMS[name] + " y")
    assert json.loads(out)["hookSpecificOutput"]["permissionDecision"] == "deny" and FORMS[name] not in out


def test_ordinary_text_passes(tmp_path):
    assert _scan(tmp_path, "\n".join(PLAIN)).strip() == ""


def test_plugin_fallback_covers_the_same_forms():
    src = (ROOT / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh").read_text(encoding="utf-8")
    rx = re.compile(re.search(r'grep -qE "([^"]+)"', src)[1])
    assert [n for n, v in FORMS.items() if not rx.search(v)] == [] and [p for p in PLAIN if rx.search(p)] == []


def _plugin_scan(repo, staged, worktree):
    """gitleaks 가 없는 PC 의 자체 검사를 실제로 실행 — (종료 코드, 로그). worktree = 스테이징한 뒤 작업 폴더에서만 바꾼 내용."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(CLAUDE_PROJECT_DIR=repo.as_posix(), SEC_TOOLS_NO_INSTALL="1")
    g = lambda *a: subprocess.run(["git", "-c", "core.autocrlf=false", *a], cwd=repo, env=env, check=True, capture_output=True)
    (repo / "plugins").mkdir()
    g("init", "-q")
    for n, t in staged.items():
        (repo / n).write_bytes(t.encode())
    g("add", "-A")
    for n, t in worktree.items():
        (repo / n).write_bytes(t.encode())
    hook = ROOT / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh"
    r = subprocess.run([bash_exe(), hook.as_posix()], cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120,
                       input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}, "cwd": repo.as_posix()}))
    log = repo / ".claude" / "logs" / "sec-scan.log"
    return r.returncode, log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""


@pytest.mark.parametrize("staged,worktree,want", [
    ({"a.txt": "abc", "b.txt": "x\n"}, {"b.txt": FORMS["stripe"] + "\n"}, 2),                  # 앞 파일이 줄바꿈 없이 끝남
    ({"a.txt": "x\n", "b.txt": "x\n"}, {"a.txt": FORMS["ASIA"], "b.txt": "ZZ\n"}, 2),          # 비밀값 파일이 줄바꿈 없이 끝나고 뒤에 대문자
    ({"a.txt": "abc"}, {"a.txt": FORMS["stripe"] + "\n"}, 2),                                  # 같은 파일의 스테이징 내용과 작업 폴더 내용 사이
    ({"a=b.txt": "abc", "-n.txt": "x", "한글 이름.txt": "y"}, {"-n.txt": "z"}, 0)],
    ids=["prev-no-newline", "next-uppercase", "staged-then-worktree", "odd-names-clean"])
def test_plugin_batch_keeps_file_boundaries(tmp_path, staged, worktree, want):
    """12-30 설계 검증: 여러 파일을 이어 붙여 훑으면서 파일 경계가 사라져 놓치던 것."""
    rc, log = _plugin_scan(tmp_path, staged, worktree)
    assert rc == want, log


def test_plugin_batch_names_only_the_file_with_the_secret(tmp_path):
    files = {f"f{i:02}.txt": "print(1)\n" for i in range(20)}
    rc, log = _plugin_scan(tmp_path, {**files, "f17.txt": FORMS["AKIA"] + "\n"}, {})
    assert rc == 2 and [x for x in log.splitlines() if "secret detected" in x][0].endswith("f17.txt") and log.count("secret detected") == 1
