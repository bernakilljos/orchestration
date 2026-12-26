"""12-26 결함 점검 영역2 N2: 창 예방 훅이 start 만 따옴표를 지운 글로 보고 cmd /k·cmd //c start·Start-Process 는 원래 줄로 봐서
설명 인자(manual-add "…(Start-Process 숨김)…")에 막혔고(24시간 4회), for 목록 낱말(install.bat:486)을 실행 대상으로 읽었다."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

# 65차: BVW_SRC 로 옛 판을 지정해 역검증 (실제 파일 교체 금지)
HOOK = Path(os.environ.get("BVW_SRC") or Path(__file__).resolve().parents[2] / "hooks" / "tool" / "block_visible_windows.py")


def _rc(cmd: str, cwd: Path) -> int:
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}, ensure_ascii=False)
    r = subprocess.run([sys.executable, "-X", "utf8", str(HOOK)], input=raw, capture_output=True, text=True,
                       encoding="utf-8", cwd=str(cwd), env={**os.environ, "CLAUDE_PROJECT_DIR": str(cwd),
                                                            "PYTHONPATH": str(HOOK.parents[1] / "prompt")})
    return r.returncode


@pytest.mark.parametrize("cmd", ['python x.py manual-add "설명 (Start-Process 숨김) 메모"', 'echo "cmd /k 설명"',
                                 'git commit -m "cmd //c start x 문구"',
                                 'for f in install.bat:486; do p=${f%%:*}; sed -n 1p "$p"; done'])
def test_mentions_and_for_list_pass(tmp_path, cmd):
    (tmp_path / "install.bat").write_text('start "" cmd /k echo hi\n', encoding="utf-8")
    assert _rc(cmd, tmp_path) == 0


@pytest.mark.parametrize("cmd", ["Start-Process x.exe", 'bash -c "Start-Process x"', 'powershell -Command "Start-Process notepad"',
                                 'cmd //c "start x.exe"', "cmd /k echo", "for f in a; do cmd /k echo; done"])
def test_real_window_commands_still_blocked(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 2


@pytest.mark.parametrize("cmd", ['powershell -Command "Start-Process x -WindowStyle Hidden"',
                                 "MSYS_NO_PATHCONV=1 cmd //c 'start \"\" /b x.exe'"])
def test_hidden_forms_pass(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 0


@pytest.mark.parametrize("cmd", ['for f in install.bat; do cmd //c "$f"; done', "for f in install.bat; do $f; done",
                                 'for f in install.bat; do bash -c "${f}"; done'])
def test_for_list_file_actually_executed_still_checked(tmp_path, cmd):
    """결함 점검 영역3 S4: 목록 낱말을 통째로 지워, 본문이 그 변수를 실행하는 경우 목록 bat 안을 검사하지 않았다."""
    (tmp_path / "install.bat").write_text('start "" cmd /k echo hi\n', encoding="utf-8")
    assert _rc(cmd, tmp_path) == 2


def test_double_failure_in_fail_closed_path_blocks(monkeypatch):
    """결함 점검 영역3 S2: 검사 오류 뒤 막는 쪽 처리에서 입력 읽기가 다시 실패하면 통과(None)했다."""
    import importlib.util
    monkeypatch.syspath_prepend(str(HOOK.parents[1] / "prompt"))
    spec = importlib.util.spec_from_file_location("bvw_s2", HOOK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(m, "_run_inner", boom)
    monkeypatch.setattr(m, "bash_read", boom)

    class Ctx:
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "cmd /k echo"}})
    r = m.run(Ctx())
    assert r is not None and r.rc == 2, r

    class Plain:
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls -la"}})
    assert m.run(Plain()) is None


# 17차 설계 검증: 해석기 꼴을 좁혀 HEAD 가 막던 실제 창 명령 10개가 통과하던 되돌림 · 읽기 명령·for 목록 안 명령 치환(HEAD 에도 있던 놓침)
@pytest.mark.parametrize("cmd", ['powershell "Start-Process notepad"', 'powershell -NoProfile "Start-Process notepad"',
                                 'powershell -Comm "Start-Process notepad"', 'bash -lc "cmd /k echo"', 'sh -ec "Start-Process x"',
                                 'python -c "import os; os.system(\'cmd /k echo\')"',
                                 'node -e "require(\'child_process\').spawn(\'cmd /k echo\')"',
                                 'python x.py "$(cmd /k x)"', 'python x.py "`cmd /k x`"',
                                 'python x.py "$(powershell Start-Process notepad)"', 'echo "$(cmd /k x)"',
                                 'for f in $(./evil.bat); do echo $f; done', 'for f in `./evil.bat`; do echo $f; done'])
def test_interpreter_variants_and_substitution_blocked(tmp_path, cmd):
    (tmp_path / "evil.bat").write_text('start "" cmd /k echo hi\n', encoding="utf-8")
    assert _rc(cmd, tmp_path) == 2


@pytest.mark.parametrize("cmd", ['for f in evil.bat; do echo $f; done', 'for f in evil.bat ok.bat; do wc -l $f; done',
                                 'python -X utf8 a.py manual-add "cmd /k 와 Start-Process 설명"',
                                 "git commit -m 'start `cmd /k` 설명'"])
def test_reader_body_and_script_args_pass(tmp_path, cmd):
    (tmp_path / "evil.bat").write_text('start "" cmd /k echo hi\n', encoding="utf-8")
    (tmp_path / "ok.bat").write_text("echo hi\n", encoding="utf-8")
    assert _rc(cmd, tmp_path) == 0


# 12-26 설계 검증 18차 B1·B3: 해석기 글 안 start 앞 따옴표·백틱 · cmd.exe /k·대문자가 사전 거르기에서 빠짐 → 차단
@pytest.mark.parametrize("cmd", ["python -c \"import os;os.system('start cmd')\"",
                                 "node -e \"require('child_process').exec('start x.exe')\"",
                                 "py -c \"import os;os.system('start cmd')\"", 'echo "`start x.exe`"',
                                 "cmd.exe /k x", 'bash -c "cmd.exe /k"', "CMD /K x"])
def test_round18_window_forms_blocked(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 2


# 18차 B2: 해석기 뒤 위치 인자(스크립트)·python -m 모듈이 먼저면 따옴표는 그 인자 → 설명 글로 보고 통과
@pytest.mark.parametrize("cmd", ['python -m pytest -k "start cmd"', 'python -m pytest -k "cmd /k"',
                                 'sh ./configure "start x.exe 설명"', 'python -X utf8 -m pytest -k "start cmd"',
                                 'python -X utf8 tool.py "start cmd 설명"'])
def test_round18_script_args_pass(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 0


# 19차 #1: 넓힌 start 경계가 파일 안 줄에도 적용돼 설명 글을 막았다 · #2 위치 인자가 또 다른 해석기 · #4 cmd 와 /k 사이 다른 스위치
@pytest.mark.parametrize("fname,body,cmd", [("x.ps1", 'Write-Host "start python server"\n', "powershell -File x.ps1"),
                                            ("e.bat", 'echo "start cmd here"\n', "cmd //c e.bat")])
def test_round19_file_description_text_pass(tmp_path, fname, body, cmd):
    (tmp_path / fname).write_text(body, encoding="utf-8")
    assert _rc(cmd, tmp_path) == 0


@pytest.mark.parametrize("cmd", ['wsl cmd.exe /c "start x.exe"', "cmd  /k echo", "cmd /d /k echo", "CMD /Q /K echo"])
def test_round19_forms_blocked(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 2


# 60차(같은 오탐 3회째): 큰따옴표 설명 인자 안에 $( ) 가 하나 있으면 설명 글 전체를 명령으로 봐서 막았다 → 치환 안쪽만 본다
@pytest.mark.parametrize("cmd", [
    'python x.py manual-add "12-26 $(date +%H:%M) cmd //c start 꼴 판정 · Start-Process 별칭"',
    'python x.py note "`date` 뒤 start x.exe 설명"',
])
def test_60_description_arg_with_substitution_passes(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 0


@pytest.mark.parametrize("cmd", [
    'echo "$(cmd //c start x.exe)"',
    'python x.py note "$(powershell Start-Process notepad)"',
])
def test_60_substitution_body_still_checked(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 2


# 61차 D1: 치환 안 괄호 겹침·안쪽 따옴표에서 잘린 문자열은 다 뽑지 못해 놓쳤다 (HEAD 는 막음) → 내용 전체를 코드로
@pytest.mark.parametrize("cmd", ['echo "$(cmd /k "x")"', 'python x.py "$( (cmd /k x) )"', 'echo "$(cd /tmp && (cmd /k x))"'])
def test_61_nested_or_split_substitution_still_blocked(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 2


# 65차 회귀: 주석 «#» 안의 «)» 는 치환을 닫지 않아 뒤쪽 cmd /k 가 실제로 실행되는데 일찍 닫힌 것으로 보고 놓쳤다 (HEAD 는 막음)
@pytest.mark.parametrize("cmd", ['python x.py note "$(echo a # )\ncmd /k x)"', 'echo "$(true # ) start x.exe\ncmd /k y)"',
                                 # 67차 D1: ${x:-)} 안의 «)» 도 치환을 닫지 않음 (HEAD 는 막음)
                                 'python x.py note "$(echo ${x:-)}; cmd /k y)"', 'python x.py note "$(echo ${x//)/}; cmd /k y)"',])
def test_65_comment_paren_in_substitution_still_blocked(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 2


# 79차 결함 점검: 큰따옴표 안 \" 에서 문자열을 끝내 설명 인자 뒤 글자를 명령으로 봤다 (manual-add 가 1회 막힘)
@pytest.mark.parametrize("cmd", ['python x.py manual-add "memo cmd /c \\"start \\"A B\\" python X\\" done"',
                                 'echo "a \\"b\\" start notepad.exe c"'])
def test_79_escaped_quote_in_description_passes(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 0


@pytest.mark.parametrize("cmd", ['echo "a\\"" ; start notepad.exe', 'echo "a \\\\" ; start notepad.exe', 'bash -c "start \\"x\\" notepad.exe"'])
def test_79_escaped_quote_real_window_still_blocked(tmp_path, cmd):
    assert _rc(cmd, tmp_path) == 2


def test_81_tmp_script_checked_even_without_cygpath(tmp_path):
    """81차 설계 검증 D6: cygpath 를 못 쓰면 /tmp/x.bat 경로를 못 풀어 스크립트 안 검사를 건너뛰었다(판정 불가 = 통과)
    → Git Bash 의 /tmp = TEMP 폴더로 풀어 본다."""
    import tempfile
    d = Path(tempfile.mkdtemp(prefix="bvw81_", dir=tempfile.gettempdir()))
    try:
        (d / "x.bat").write_text('start "" cmd /k echo hi\n', encoding="utf-8")
        raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": "cmd //c /tmp/%s/x.bat" % d.name}}, ensure_ascii=False)
        env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
        env.update({"PATH": str(Path(sys.executable).parent), "CLAUDE_PROJECT_DIR": str(tmp_path),
                    "PYTHONPATH": str(HOOK.parents[1] / "prompt")})
        r = subprocess.run([sys.executable, "-X", "utf8", str(HOOK)], input=raw, capture_output=True, text=True,
                           encoding="utf-8", cwd=str(tmp_path), env=env)
        assert r.returncode == 2
    finally:
        (d / "x.bat").unlink()
        d.rmdir()
