"""12-26 설계 검증 56차 D1~D3 반례 (정식).
D1 hook-09 셸이 JSON 안 \\" 에서 명령을 잘라 PowerShell 따옴표 경로 빌드 검증을 건너뜀
D2 merge-to-target _kit_paths 규칙 파일 하나를 못 읽으면 알림 없이 넘어감 (R4)
D3 own-cleanup 거부 목록에 System32 세션 도구(tar·curl·certutil·findstr) 빠짐 → 설정으로 OS 구성 요소 취급"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
H9_SH = Path(os.environ.get("H9_SH_PATH") or KIT / ".claude" / "hooks" / "hook-09-ocr-verify.sh")
OC_SRC = Path(os.environ.get("OC_SRC") or KIT / ".claude" / "scripts" / "own-cleanup.py")
MTT_SRC = Path(os.environ.get("MTT_SRC") or KIT / ".claude" / "scripts" / "merge-to-target.py")
BASH = shutil.which("bash")


def _load(path, name):
    s = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(s)
    s.loader.exec_module(m)
    return m


# ── D1 ──
def _fake_root(tmp):
    (tmp / ".claude" / "hooks").mkdir(parents=True)
    (tmp / ".claude" / "scripts").mkdir(parents=True)
    shutil.copy(H9_SH, tmp / ".claude" / "hooks" / "hook-09-ocr-verify.sh")
    stub = "print('[!]\\n  - slide-1')\n"
    for n in ("verify-ppt-overflow.py", "verify-render-coverage.py"):
        (tmp / ".claude" / "scripts" / n).write_text(stub, encoding="utf-8")


@pytest.mark.skipif(not BASH, reason="bash 없음")
@pytest.mark.parametrize("tool,cmd", [
    ("Bash", "python scripts/build-a-ppt.py"),
    ("PowerShell", r'python "C:\work\scripts\build-a-ppt.py"'),
    ("PowerShell", r'& "C:\Python313\python.exe" .\scripts\build-a-ppt.py'),
    ("Bash", 'python "scripts/build-a-ppt.py"'),
    # 57차 결함 5: 판정기는 소문자로 보고 띄우는데 셸이 대소문자 구분 → 검증 0건 · 숫자 든 이름 누락
    ("PowerShell", r"python .\scripts\build-Deck-ppt.py"),
    ("Bash", "python scripts/build-q4-ppt.py"),
    ("Bash", "python scripts/BUILD-Q4-PPT.PY"),        # 59차 D10: 앞 단계 필터도 대소문자 무관
])
def test_d1_shell_runs_verify_for_quoted_commands(tmp_path, tool, cmd):
    _fake_root(tmp_path)
    raw = json.dumps({"tool_name": tool, "tool_input": {"command": cmd}})
    p = subprocess.run([BASH, str(tmp_path / ".claude" / "hooks" / "hook-09-ocr-verify.sh")], input=raw.encode(),
                       capture_output=True, cwd=str(tmp_path), timeout=60)
    assert "hook-09 OCR Verify" in p.stdout.decode("utf-8", "replace")


@pytest.mark.skipif(not BASH, reason="bash 없음")
def test_d1_non_build_command_still_skips(tmp_path):
    _fake_root(tmp_path)
    raw = json.dumps({"tool_name": "PowerShell", "tool_input": {"command": 'echo "build-a-ppt.py"; dir'}})
    p = subprocess.run([BASH, str(tmp_path / ".claude" / "hooks" / "hook-09-ocr-verify.sh")], input=raw.encode(),
                       capture_output=True, cwd=str(tmp_path), timeout=60)
    # 57차 결함 7: rc 만 보면 아무것도 잡지 못함 · 실제 건너뜀은 판정기(셸을 띄우지 않음)가 보장한다
    sys.path[:0] = [str(KIT / ".claude" / "hooks" / "prompt"), str(KIT / ".claude" / "hooks" / "tool")]
    m = _load(Path(os.environ.get("H9_SRC") or KIT / ".claude" / "hooks" / "tool" / "hook_09_ocr_verify.py"), "h9py57b")
    assert (p.returncode, m._executes_build('echo "build-a-ppt.py"; dir')) == (0, False)


# ── D2 ──
def test_d2_rule_read_error_is_reported(capsys):
    m = _load(MTT_SRC, "mtt_dv56")

    class S:
        def paths(self, tree):
            return [".claude/rules/a.md", ".claude/rules/b.md"] if tree == ".claude/rules" else []

        def get(self, rel):
            if rel.endswith("b.md"):
                raise OSError("읽기 실패")
            return b""

    out = m._kit_paths(S())
    assert (".claude/rules/b.md" in out, "b.md" in capsys.readouterr().out) == (False, True)


# ── D3 ──
SYS = os.environ.get("SystemRoot") or os.environ.get("windir")


class _P:
    def __init__(s, i):
        s.info = i

    def is_running(s):
        return True


@pytest.mark.skipif(not SYS, reason="SystemRoot 없음")
@pytest.mark.parametrize("name", ["tar", "curl", "certutil", "findstr"])
def test_d3_session_tool_cannot_be_added_as_os_component(tmp_path, monkeypatch, name):
    psutil = pytest.importorskip("psutil")
    exe = os.path.join(SYS, "System32", name + ".exe")
    if not os.path.isfile(exe):
        pytest.skip("이 PC 에 없음")
    monkeypatch.setenv("OWN_CLEANUP_OS_UI", name)
    me = psutil.Process().username()
    monkeypatch.setattr(psutil, "process_iter", lambda attrs, ad_value=None: [_P({
        "pid": 7, "name": name, "cmdline": ad_value, "cwd": ad_value, "username": me,
        "create_time": time.time() + 9, "exe": exe})])
    m = _load(OC_SRC, "oc_dv56")
    m._PROCS = None
    assert "확인 불가" in (m._users_of(tmp_path, "") or "")


def test_57_python_judge_accepts_digit_names():
    sys.path[:0] = [str(KIT / ".claude" / "hooks" / "prompt"), str(KIT / ".claude" / "hooks" / "tool")]
    m = _load(Path(os.environ.get("H9_SRC") or KIT / ".claude" / "hooks" / "tool" / "hook_09_ocr_verify.py"), "h9py57")
    assert bool(m._BUILD.search("build-q4-ppt.py"))


@pytest.mark.parametrize("cmd,want", [
    ("Start-Process python -ArgumentList 'build-a-ppt.py' -Wait -WindowStyle Hidden", True),
    ("Start-Process -FilePath python -ArgumentList '-X','utf8','build-a-ppt.py' -NoNewWindow", True),
    ("saps py build-a-ppt.py", True),
    ("Invoke-Expression 'python build-a-ppt.py'", True),
    ("iex 'python build-a-ppt.py'", True),
    # 실행이 아닌 것 · 스크립트가 아닌 프로그램
    ("Start-Process notepad build-a-ppt.py", False),
    ("Start-Process python -ArgumentList '-m','build_a_ppt'", False),
    ("Write-Output 'Start-Process python build-a-ppt.py'", False),
])
def test_57_powershell_launch_forms(cmd, want):
    """57차 결함 5: 창 금지 규칙이 권하는 숨김 실행 형태·식 실행으로 빌드하면 판정기가 빌드로 못 봐 검증이 안 돌았다."""
    sys.path[:0] = [str(KIT / ".claude" / "hooks" / "prompt"), str(KIT / ".claude" / "hooks" / "tool")]
    m = _load(Path(os.environ.get("H9_SRC") or KIT / ".claude" / "hooks" / "tool" / "hook_09_ocr_verify.py"), "h9py57ps")
    assert m._executes_build(cmd) is want


def test_59_d10_judge_prefilter_case_insensitive():
    """59차 D10: 판정기 앞 단계 필터("build-" not in inp)가 대소문자를 구분해 BUILD-Q4-PPT.PY 를 놓쳤다."""
    import types
    sys.path[:0] = [str(KIT / ".claude" / "hooks" / "prompt"), str(KIT / ".claude" / "hooks" / "tool")]
    m = _load(Path(os.environ.get("H9_SRC") or KIT / ".claude" / "hooks" / "tool" / "hook_09_ocr_verify.py"), "h9py59")
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "python scripts/BUILD-Q4-PPT.PY"}})
    assert m.run(types.SimpleNamespace(raw=raw)) is not None


@pytest.mark.parametrize("cmd,want", [
    ("MSYS_NO_PATHCONV=1 cmd //c 'start \"\" /b python scripts/build-q4-ppt.py'", True),
    ("start -WindowStyle Hidden python scripts/build-a-ppt.py", True),
    ("start \"\" /b notepad", False),
])
def test_60_d5_start_forms(cmd, want):
    """60차 D5: cmd 의 start "" /b … 와 PowerShell 별칭 start -WindowStyle … 를 빌드로 못 봤다."""
    sys.path[:0] = [str(KIT / ".claude" / "hooks" / "prompt"), str(KIT / ".claude" / "hooks" / "tool")]
    m = _load(Path(os.environ.get("H9_SRC") or KIT / ".claude" / "hooks" / "tool" / "hook_09_ocr_verify.py"), "h9py60")
    assert m._executes_build(cmd) is want


@pytest.mark.parametrize("cmd,want", [
    ("MSYS_NO_PATHCONV=1 cmd //c 'start \"\" /b python -X utf8 scripts/build-q4-ppt.py'", True),
    ("start \"빌드\" /b python scripts/build-q4-ppt.py", True),
    ("start \"\" /b python -m build_a_ppt", False),
])
def test_61_d5_start_with_interpreter_options_and_title(cmd, want):
    """61차 D5: 뒤 명령 인자의 «-X» 를 PowerShell 별칭으로 오판 · 제목 있는 start 를 놓쳤다."""
    sys.path[:0] = [str(KIT / ".claude" / "hooks" / "prompt"), str(KIT / ".claude" / "hooks" / "tool")]
    m = _load(Path(os.environ.get("H9_SRC") or KIT / ".claude" / "hooks" / "tool" / "hook_09_ocr_verify.py"), "h9py61")
    assert m._executes_build(cmd) is want



@pytest.mark.parametrize("cmd,want", [
    ('start "빌드" python scripts/build-q4-ppt.py', True),
    ("MSYS_NO_PATHCONV=1 cmd //c 'start \"빌드\" python scripts/build-q4-ppt.py'", True),
    ('start "제목" powershell -File scripts/build-q4-ppt.ps1', False),
    ("start notepad scripts/build-q4-ppt.py", False),
    ("start python scripts/build-q4-ppt.py", True),
    ("start notepad python scripts/build-q4-ppt.py", False),        # 65차 5b: 메모장 실행 (notepad 는 제목 아님)
    ("start notepad.exe python scripts/build-q4-ppt.py", False),
    # 71차 D2: 따옴표 친 ASCII 한 낱말 제목 (cmd 의 start 는 따옴표 친 첫 인자가 늘 제목)
    ('start "build" python scripts/build-q4-ppt.py', True), ('start "Q4" python scripts/build-q4-ppt.py', True),
    ('start "PPT-build" python scripts/build-q4-ppt.py', True), ('start "Q4" ./scripts/build-q4-ppt.py', True),
    # 75차 #3: cmd 스위치 뒤 start
    ('cmd /c start "build" python scripts/build-q4-ppt.py', True), ('cmd.exe /c start "Q4" python scripts/build-q4-ppt.py', True),
    ('cmd /c start "x" notepad scripts/build-q4-ppt.py', False),
    ('cmd /d /c start "build" python scripts/build-q4-ppt.py', True), ('cmd /v:on /c start "Q4" python scripts/build-q4-ppt.py', True),   # 76차 D5
    # 77차 R3-a: cmd 뒤 공백 든 제목 · 따옴표로 묶은 cmd 명령은 계속 다시 나눔
    ('cmd /c start "Build PPT" python scripts/build-q4-ppt.py', True), ('cmd //c start "Build PPT" /b python scripts/build-q4-ppt.py', True),
    ('cmd /d /c start "My Build" /min python scripts/build-q4-ppt.py', True), ('cmd /c start "Build PPT" notepad scripts/build-q4-ppt.py', False),
    ('cmd /c "python scripts/build-q4-ppt.py"', True),
    # 80차 R2-a·b: 공백 든 프로그램 경로 · 작은따옴표 제목 (bash 가 큰따옴표로 바꿔 cmd 에 넘김)
    ('cmd /c start "" "C:/Program Files/Python/python.exe" scripts/build-q4-ppt.py', True),
    ('cmd /c start "Build PPT" "C:/Program Files/Python/python.exe" scripts/build-q4-ppt.py', True),
    ("cmd /c start 'A B' python scripts/build-q4-ppt.py", True), ("cmd /c start 'A B' notepad scripts/build-q4-ppt.py", False),
])
def test_62_d5_start_title_without_switch(cmd, want, monkeypatch):
    monkeypatch.setenv("PATH", "")   # 69차 R8: PATH 에 따라 결과가 바뀌면 안 됨 (system32 없는 PATH)
    """62차 D5: shlex 가 따옴표를 지워 스위치 없는 창 제목(start "빌드" python …)을 프로그램으로 봐 빌드 실행을 놓쳤다."""
    sys.path[:0] = [str(KIT / ".claude" / "hooks" / "prompt"), str(KIT / ".claude" / "hooks" / "tool")]
    m = _load(Path(os.environ.get("H9_SRC") or KIT / ".claude" / "hooks" / "tool" / "hook_09_ocr_verify.py"), "h9py62")
    assert m._executes_build(cmd) is want


@pytest.mark.parametrize("cmd,ps,want", [
    ('start "notepad" scripts/build-q4-ppt.py', True, False),     # PowerShell: notepad 실행 (빌드 아님)
    ('start "python" scripts/build-q4-ppt.py', True, True),       # PowerShell: python 실행
    ('start "build" python scripts/build-q4-ppt.py', False, True),  # cmd(Bash 도구): "build" 는 창 제목
    ('start "notepad" scripts/build-q4-ppt.py', False, True),   # cmd: "notepad" 는 창 제목 · .py 가 연결 프로그램으로 실행됨
    # 79차 R3-a·b: 도구 종류 규칙은 안쪽 해석기에서 바뀐다 (PowerShell 도구 안 cmd = cmd 규칙 · Bash 도구 안 powershell = PS 규칙)
    ('cmd /c start "build" python scripts/build-q4-ppt.py', True, True), ('cmd /c start "notepad" scripts/build-q4-ppt.py', True, True),
    ("powershell -c 'start \"notepad\" scripts/build-q4-ppt.py'", False, False),
    ("powershell -Command 'start \"python\" scripts/build-q4-ppt.py'", False, True),
])
def test_75_powershell_start_quoted_first_arg_is_program(cmd, ps, want, monkeypatch):
    """75차 후보: PowerShell 도구의 start(Start-Process)는 따옴표 친 첫 인자가 프로그램인데 cmd 처럼 창 제목으로 봤다 (H9_SRC 로 옛 판 역검증)."""
    monkeypatch.setenv("PATH", "")
    sys.path[:0] = [str(KIT / ".claude" / "hooks" / "prompt"), str(KIT / ".claude" / "hooks" / "tool")]
    m = _load(Path(os.environ.get("H9_SRC") or KIT / ".claude" / "hooks" / "tool" / "hook_09_ocr_verify.py"), "h9py75")
    try:
        got = m._executes_build(cmd, ps=ps)
    except TypeError:            # 옛 판: ps 인자 없음 = 도구 종류를 모름
        got = m._executes_build(cmd)
    assert got is want
