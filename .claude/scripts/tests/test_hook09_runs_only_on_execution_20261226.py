"""12-26 결함 점검 영역1 #6: hook-09 가 명령 글자에 빌드 스크립트 이름만 있어도(grep·ls·cat·git add) 검사를 띄워
outputs/ppt* 보고서 전부를 다시 썼다 → 스크립트를 실제로 실행하는 명령일 때만. 옛 판 지정: H9_SRC."""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(os.environ.get("H9_SRC") or ROOT / ".claude" / "hooks" / "tool" / "hook_09_ocr_verify.py")
sys.path[:0] = [str(ROOT / ".claude" / "hooks" / "prompt"), str(ROOT / ".claude" / "hooks" / "tool")]
spec = importlib.util.spec_from_file_location("h9_exec", SRC)
h9 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h9)


class _Ctx:
    def __init__(self, cmd):
        self.raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}})


MENTION = ["grep -n render-slides.py docs/x.md", "ls outputs/build-a-ppt.py", "cat render-x.py | head",
           "git add .claude/scripts/build-a-doc.py", "echo python render-x.py",
           # 50차 D3: 해석기로 다른 것을 실행 (모듈·명령 문자열·표준입력·문법 검사·다른 스크립트 인자·히어독 본문)
           "python -m py_compile .claude/scripts/render-x.py", "py -m pyflakes build-a-doc.py",
           "python .claude/scripts/verify-render-coverage.py render-x.py",
           "python - <<'EOF'\nprint(open('render-x.py').read())\nEOF", "sh -c 'grep -n x render-x.py'",
           "bash -n build-a-ppt.py", "git show HEAD:render-x.py | python -c 1",
           # 51차 #6: 여러 줄 따옴표 안 글자 · node -e 코드 문자열
           'git commit -m "first\npython render-x.py done"', "node -e 'require(\"./render-x.js\")'"]
RUN = ["python -X utf8 .claude/scripts/render-slides.py", "py render-slides.py", "./render-slides.py",
       "cd x && python build-a-ppt.py --out y", "PYTHONUTF8=1 python render-x.py", "C:/Python/python.exe build-a-doc.py",
       "uv run render-x.py", "ls; python render-x.py", "(python render-x.py)",
       # 50차 D1·D2: HEAD 가 잡던 실행 형태 (감싸는 낱말·줄바꿈·큰따옴표)
       "cd x\npython render-x.py", 'bash -c "python render-x.py"', '"C:/x/python.exe" render-x.py', "& 'python' render-x.py",
       "echo a | xargs python render-x.py", "timeout 300 python render-x.py", "nohup python render-x.py &",
       "time python render-x.py", "env PYTHONUTF8=1 python render-x.py", "OUT=$(python render-x.py)",
       "if python render-x.py; then echo ok; fi", "for i in 1; do python render-x.py; done", "cmd //c python render-x.py",
       'powershell -Command "python render-x.py"', "C:\\Python\\python.exe render-x.py", "py -3 render-x.py",
       "python render-x.py > o.txt 2>&1", "python3.12 render-x.py",
       # 51차 #2~#5·#7: 묶인 -c · 실행 도구 run · sudo · 따옴표로 묶인 cmd 명령 · here-string 뒤 줄 · node 값 옵션
       'bash -lc "python render-x.py"', 'bash -ec "python render-x.py"', "uv run python render-x.py",
       "poetry run python render-x.py", "sudo python render-x.py", 'cmd //c "python render-x.py"',
       'cat <<< "x"\npython render-x.py', "node --require ts render-x.py",
       # 52차 #1~#6: nice·env 옵션 · sudo -u 값 · timeout -s 값 · bash -o 값 · uv run --with 값 · 따옴표 안 << · "$(…)"
       "nice -n 10 python render-x.py", "env -i python render-x.py", "sudo -u bob python render-x.py",
       "timeout -s KILL 60 python render-x.py", 'bash -o pipefail -c "python render-x.py"', "uv run --with rich python render-x.py",
       'echo "a <<EOF" && python render-x.py', 'X="$(python render-x.py)"']


@pytest.mark.parametrize("cmd", MENTION)
def test_mention_only_does_not_spawn(cmd):
    assert h9.run(_Ctx(cmd)) is None


@pytest.mark.parametrize("cmd", RUN)
def test_real_execution_spawns(cmd):
    assert type(h9.run(_Ctx(cmd))).__name__ == "Spawn"


class _CtxTool:
    def __init__(self, cmd, tool):
        d = {"tool_input": {"command": cmd}}
        if tool is not None:
            d["tool_name"] = tool
        self.raw = json.dumps(d)


@pytest.mark.parametrize("tool,want", [("PowerShell", None), ("Bash", "Spawn"), (None, "Spawn"), ("", "Spawn")])
def test_82_run_path_uses_tool_name_rule(tool, want):
    """79차 후보 «run() 경로 tool_name 시험 공백»: 같은 글자 start "notepad" x 라도 PowerShell 도구 = Start-Process(notepad 실행 · 빌드 아님),
    Bash·도구 이름 없음 = cmd 규칙(따옴표 첫 인자 = 창 제목 → 빌드 스크립트 실행)."""
    r = h9.run(_CtxTool('start "notepad" build-x-ppt.py', tool))
    assert (type(r).__name__ if r is not None else None) == want


def test_82_ps_mode_does_not_leak_between_calls():
    """PowerShell 판정 뒤 전역 모드가 원래대로 돌아와 다음 Bash 판정에 새지 않는다 (_executes_build finally 복원)."""
    assert h9.run(_CtxTool('start "notepad" build-x-ppt.py', "PowerShell")) is None
    assert type(h9.run(_CtxTool('start "notepad" build-x-ppt.py', "Bash"))).__name__ == "Spawn"
    assert h9._PS_MODE is False
