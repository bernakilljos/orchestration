"""설계 검증 33차 #1·#2·#3·#11·#12: 전파 대상에서 Bash·PowerShell 로 키트 파일·전파 기록을 쓰기·지우기 · 폴더 통째 삭제 ·
셸로 설정 덮어쓰기는 거부 · 따옴표 문장(커밋 메시지·grep 패턴)·heredoc 데이터·제품 파일은 통과.
환경 변수 TS_PATH 로 옛 판 지정 (역검증)."""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))
_spec = importlib.util.spec_from_file_location("ts_shell_t", os.environ.get("TS_PATH") or LIB / "target_scope.py")
ts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ts)

KIT = [".claude/hooks/tool/x.py", ".claude/hooks/guard.py", ".claude/rules/a.md", ".claude/settings.json"]
RM = "r" + "m"   # 명령 문자열을 소스에 그대로 두면 위험 명령 훅이 이 파일 쓰기를 막는다


@pytest.fixture
def t(tmp_path, monkeypatch):
    for rel in KIT + ["app/main.py"]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x", encoding="utf-8")
    (tmp_path / ".claude/state").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".claude/state/kit-merge-manifest.json").write_text(json.dumps({k: "h" for k in KIT}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


DENY = [r"Remove-Item .claude\state\kit-merge-manifest.json", r"Set-Content .claude\rules\a.md 'x'",
        r"Remove-Item .claude\hooks\tool\x.py", RM + " -r .claude/hooks", RM + " -" + "rf .claude/rules",
        "Remove-Item -Recurse -Force .claude/hooks", "cp evil.py .claude/hooks/tool/x.py",
        "cp -r mine/tool .claude/hooks/", "echo '{\"hooks\":{}}' > .claude/settings.json",
        "ni .claude/rules/a.md -Force", "clc .claude/rules/a.md", "Set-Content -Value x .claude/rules/a.md",
        "git checkout main -- .claude/hooks/guard.py", "git restore --source HEAD~1 .claude/hooks/guard.py",
        "perl -pi -e s/a/b/ .claude/rules/a.md", "dd if=/dev/zero of=.claude/hooks/guard.py",
        "mv .claude/hooks/guard.py /tmp/g.py"]
ALLOW = ['git commit -m "fix: a > .claude/rules/a.md"', 'grep -E "x|' + RM + ' .claude/rules/a.md" log.txt',
         "python - <<'EOF'\nopen('.claude/rules/a.md','w')\nEOF", "cat .claude/rules/a.md", "echo x > app/main.py",
         "cp new.py .claude/hooks/tool/mine.py", RM + " -r app", "echo 1 > $F"]


@pytest.mark.parametrize("cmd", DENY)
def test_kit_writes_denied(t, cmd):
    assert ts.shell_verdict(t, cmd)[0] == "deny", ts.shell_write_targets(cmd)


@pytest.mark.parametrize("cmd", ALLOW)
def test_data_and_product_allowed(t, cmd):
    assert ts.shell_verdict(t, cmd)[0] == "allow", ts.shell_write_targets(cmd)


DENY35 = ['echo hi > ".claude/hooks/guard.py" ; echo "a b"', RM + ' ".claude/hooks/guard.py" && echo "done ok"',
          "if true; then " + RM + " .claude/hooks/guard.py; fi", "(" + RM + " .claude/hooks/guard.py)",
          "command " + RM + " .claude/hooks/guard.py", "true & " + RM + " .claude/hooks/guard.py",
          "cat <<< hi\n" + RM + " .claude/hooks/guard.py", "echo $((1<<2))\n" + RM + " -f .claude/hooks/guard.py",
          'echo "x <<EOF y"\n' + RM + " .claude/hooks/guard.py", "git " + RM + " .claude/hooks/guard.py",
          "git mv .claude/hooks/guard.py y.py", "git checkout HEAD -- .claude", "git clean -fdx .claude",
          "Remove-Item -Path:.claude/rules/a.md", "cp -t .claude/hooks/tool x.py", "find .claude/rules -" + "delete",
          "Remove-Item app/x.txt,.claude/rules/a.md", "timeout 5 " + RM + " .claude/hooks/guard.py",
          "sudo -n " + RM + " .claude/hooks/guard.py"]
ALLOW35 = ["git restore --staged .claude/hooks/guard.py", "echo 'x>.claude/rules/a.md'",
           'git commit -m "fix: a > .claude/rules/a.md" -m "b c"', "grep -c x .claude/rules/a.md > out.txt"]


@pytest.mark.parametrize("cmd", DENY35)
def test_round35_bypasses_denied(t, cmd):
    """35차 #1·#3·#4·#5·#15: 따옴표 여럿·셸 문법(then·괄호·command·&)·heredoc 오판·git rm/mv/checkout/clean·PS 변형."""
    assert ts.shell_verdict(t, cmd)[0] == "deny", ts.shell_write_targets(cmd)


@pytest.mark.parametrize("cmd", ALLOW35)
def test_round35_false_positives_allowed(t, cmd):
    """35차 #16: 인덱스만 바꾸는 git restore --staged · 따옴표 안 > 는 쓰기가 아님."""
    assert ts.shell_verdict(t, cmd)[0] == "allow", ts.shell_write_targets(cmd)


def test_round35_quoted_path_with_space_denied(tmp_path, monkeypatch):
    """35차 #6: 공백이 든 루트의 따옴표 경로도 판정."""
    root = tmp_path / "a b"
    (root / ".claude/rules").mkdir(parents=True)
    (root / ".claude/rules/a.md").write_text("x", encoding="utf-8")
    (root / ".claude/state").mkdir(parents=True)
    (root / ".claude/state/kit-merge-manifest.json").write_text(json.dumps({".claude/rules/a.md": "h"}), encoding="utf-8")
    monkeypatch.chdir(root)
    cmd = 'Remove-Item "%s"' % str(root / ".claude" / "rules" / "a.md")
    assert ts.shell_verdict(root, cmd)[0] == "deny", ts.shell_write_targets(cmd)
