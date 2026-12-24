"""12-24 임시 검토자 «설계 100개 점검» 4번: 삭제 보호(block_file_deletion)가 rm -f 는 막는데
-f 없는 rm · 따옴표 경로 · ./ 경로 · unlink · cd 뒤 상대 경로는 통과시켜 kit 핵심 파일이 지워지던 구멍.
명령 하나하나(;·&&·||·| 로 나뉜 각 명령)를 따로 판정한다. 판정 결과는 각 사례마다 하나(차단 2 / 통과 None)."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parents[2] / "hooks"
ROOT = HOOKS.parents[1].as_posix()            # 판정 기준 = 훅이 보는 프로젝트 폴더 (CLAUDE_PROJECT_DIR)
sys.path.insert(0, str(HOOKS / "prompt"))
import _common  # noqa: E402


def _load():
    spec = importlib.util.spec_from_file_location("bfd_1224", HOOKS / "tool" / "block_file_deletion.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


BFD = _load()


@pytest.fixture(autouse=True)
def _project(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", ROOT)
    monkeypatch.delenv("UNSET_VAR_1224", raising=False)


def _rc(cmd, tool="Bash", cwd=None):
    payload = {"tool_name": tool, "tool_input": {"command": cmd}}
    if cwd:
        payload["cwd"] = cwd
    res = BFD.run(_common.Ctx(json.dumps(payload, ensure_ascii=False)))
    return None if res is None else res.rc


BLOCK = [
    "rm .claude/scripts/foo.py",                                   # -f 없는 rm
    'rm ".claude/scripts/a b.py"',                                 # 따옴표 경로 (예전엔 첫 따옴표에서 명령이 잘림)
    "rm './plugins/x/y.md'",                                       # 작은따옴표 + ./
    "rm ./plugins/x/y.md",                                         # ./ 경로
    "unlink .claude/scripts/lib/x.py",                             # unlink
    "cd .claude/scripts && rm lib/x.py",                           # cd 뒤 상대 경로
    "cd " + ROOT + "/.claude/scripts/tests; rm test_x.py",
    "R=" + ROOT + "; rm $R/.claude/scripts/x.py",                 # 같은 명령 안 변수 대입
    "rm " + ROOT + "/plugins/a/b.md",                              # 절대 경로
    "cat <<'EOF' > a.txt\nhello\nEOF\nrm plugins/y.md",          # heredoc 뒤 실제 명령
    'rm "$UNSET_VAR_1224/.claude/scripts/x.py"',                    # 값 모르는 변수 = 판정 불가 → 막음
    "echo ok && rm -v plugins/a.md",                               # 연결된 두 번째 명령
    'bash -c "rm plugins/a.md"',                                   # 12-24 검토자: 셸에 넘긴 명령 글
    "sh -c 'cd .claude/scripts && rm x.py'",
    "ls plugins/*.md | xargs rm",                                  # xargs 로 넘긴 삭제
    "bash <<'EOF'\nrm plugins/a.md\nEOF",                        # 셸이 받는 heredoc 본문 = 명령
    "cat <<'EOF' | bash\nrm .claude/scripts/x.py\nEOF",
    'rm "plugins/a.md',                                            # 따옴표 안 닫힘 = 못 읽음 + 삭제 + 보호 경로 → 차단
    "rm -f plugins/x/y.md",                                        # 기존 차단 유지
]

PASS = [
    "rm C:/Users/someone/scratch/a.txt",                           # 보호 밖
    "mv .claude/scripts/lib/a.py C:/Users/someone/scratch/",       # 이동 = 삭제 아님
    'echo "rm .claude/scripts/x.py"',                              # 글 속 언급 (명령 이름이 echo)
    "git rm --cached .claude/scripts/x.py",                        # git 에서 복구 가능 · 이번 범위 밖
    "rm --force-delete .claude/scripts/x.py",                      # 명시 우회 (기존 계약)
    "grep -n rm .claude/scripts/x.py",                             # rm 은 인자
    'S=C:/Users/someone/scratch/rev; mkdir -p "$S/x"; unlink "$S/.claude/scripts/a.py"',   # 임시 사본(같은 구조)
    "unlink C:/Users/someone/other/.claude/scripts/x.py",          # 다른 폴더의 같은 이름 구조
    "python - <<'EOF'\nimport os\nprint('unlink plugins/x.md')\nEOF",  # heredoc 본문 = 다른 프로그램 입력
    "cat > note.md <<'EOF'\nrm -rf plugins/ 는 하지 말 것\nEOF",  # 파일로 가는 heredoc 글자
    "rm -f /tmp/x && ls plugins/",                                 # 삭제 대상은 /tmp · plugins 는 ls
    'echo "rm -rf 금지" > memo.txt',                               # 메모 글자
]


@pytest.mark.parametrize("cmd", BLOCK)
def test_protected_delete_forms_are_blocked(cmd):
    assert _rc(cmd) == 2


@pytest.mark.parametrize("cmd", PASS)
def test_non_delete_or_outside_paths_pass(cmd):
    assert _rc(cmd) is None


def test_relative_rm_uses_hook_cwd():
    """세션 작업 폴더(훅 입력 cwd)가 보호 폴더 안이면 상대 경로 rm 도 차단 · 밖이면 통과."""
    assert _rc("rm x.py", cwd=ROOT + "/.claude/scripts/lib") == 2
    assert _rc("rm x.py", cwd="C:/Users/someone/scratch") is None


def test_powershell_existing_contract_kept():
    assert _rc(r"Remove-Item .claude\scripts\x.py", tool="PowerShell") == 2
    assert _rc(r"Remove-Item C:\Users\someone\scratch\x.txt", tool="PowerShell") is None
