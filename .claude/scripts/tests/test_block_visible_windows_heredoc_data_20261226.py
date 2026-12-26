"""12-26 결함 점검 영역2 #6: 창 예방 훅이 `python - <<'EOF'` 본문(stdin 데이터) 안의 파일 이름(open('w.bat'))을 실행 대상으로 보고
그 bat 안의 창 여는 줄로 막았다. 셸이 아닌 해석기의 heredoc 본문은 데이터 · bash·sh·cmd heredoc 본문은 실행되므로 계속 검사.
환경 변수 BVW_HOOK 으로 옛 판 지정 (역검증)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(os.environ.get("BVW_HOOK") or Path(__file__).resolve().parents[2] / "hooks" / "tool" / "block_visible_windows.py")
PROMPT = Path(__file__).resolve().parents[2] / "hooks" / "prompt"


def _rc(cmd: str, cwd: Path) -> int:
    raw = json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}, ensure_ascii=False)
    r = subprocess.run([sys.executable, "-X", "utf8", str(HOOK)], input=raw, capture_output=True, text=True,
                       encoding="utf-8", cwd=str(cwd), env={**os.environ, "CLAUDE_PROJECT_DIR": str(cwd), "PYTHONPATH": str(PROMPT)})
    return r.returncode


@pytest.fixture
def d(tmp_path):
    (tmp_path / "w.bat").write_text('start "" cmd /k echo hi\n', encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("cmd", ["python - <<'EOF'\nprint(open('w.bat').read())\nEOF",
                                 "python -X utf8 - <<'EOF'\nimport shutil; shutil.copy('w.bat', 'w.bak')\nEOF"])
def test_heredoc_data_mentioning_bat_blocked_like_head(d, cmd):
    # 44차: 데이터 완화를 걷어냄(HEAD 와 같이 막힘) — 우회 12종이 이 완화를 타고 실행됐다 · 오탐은 남김(보수)
    assert _rc(cmd, d) == 2


def test_reader_heredoc_passes_like_head(d):
    """cat 은 HEAD 도 읽기 명령으로 본다 (본문은 stdin 데이터)."""
    assert _rc("cat <<'EOF' > note.txt\nw.bat 을 읽는다\nEOF", d) == 0


@pytest.mark.parametrize("cmd", ["bash <<'EOF'\n./w.bat\nEOF", "sh <<EOF\ncmd //c w.bat\nEOF", "./w.bat"])
def test_shell_heredoc_or_direct_run_still_blocked(d, cmd):
    assert _rc(cmd, d) == 2


@pytest.mark.parametrize("cmd", ['for f in w.bat; do printf "%s %s\\n" $f "$(grep -c start $f)"; done',
                                 'for f in w.bat; do echo "$f $(wc -l < $f)"; done'])
def test_for_list_used_only_by_reader_substitution_blocked_like_head(d, cmd):
    # 44차: 데이터 완화를 걷어냄(HEAD 와 같이 막힘) — 우회 12종이 이 완화를 타고 실행됐다 · 오탐은 남김(보수)
    assert _rc(cmd, d) == 2


@pytest.mark.parametrize("cmd", ['for f in w.bat; do x=$(cat $f); cmd //c "$f"; done',
                                 'for f in w.bat; do echo "$(cmd //c $f)"; done'])
def test_for_list_really_executed_still_blocked(d, cmd):
    assert _rc(cmd, d) == 2


@pytest.mark.parametrize("cmd", ["python -X utf8 lint.py w.bat", "python lint.py --check w.bat"])
def test_script_file_as_data_argument_blocked_like_head(d, cmd):
    """12-26 오탐 4회: python 이 아무것도 띄우지 않는 스크립트를 실행할 때 뒤 인자의 bat·sh 는 데이터 · bash -n 은 문법 검사만.
    39차: 스크립트 파일이 없거나 python 이 아니면(node 등) 내용을 확정 못 해 HEAD 와 같이 검사한다 → 읽기만 하는 lint.py 를 둔다."""
    (d / "w.sh").write_text('cmd //c start x\n', encoding="utf-8")
    (d / "lint.py").write_text("import sys\nprint(open(sys.argv[-1]).read())\n", encoding="utf-8")
    # 44차: 데이터 완화를 걷어냄(HEAD 와 같이 막힘) — 우회 12종이 이 완화를 타고 실행됐다 · 오탐은 남김(보수)
    assert _rc(cmd, d) == 2


def test_bash_n_alone_passes(d):
    """유일한 예외: 명령 전체가 bash -n <파일 1개> (문법 검사 = 실행 안 함)."""
    (d / "w.sh").write_text('cmd //c start x\n', encoding="utf-8")
    assert _rc("bash -n w.sh", d) == 0


@pytest.mark.parametrize("files,cmd", [
    ({"run.py": "from subprocess import run\nimport sys\nrun(['cmd','/c',sys.argv[1]])\n"}, "python run.py w.bat"),
    ({"run.py": "import subprocess as sp, sys\nsp.call(['cmd','/c',sys.argv[1]])\n"}, "python run.py w.bat"),
    ({"run.py": "import ctypes,sys\nctypes.windll.shell32.ShellExecuteW(None,'open',sys.argv[1],None,None,1)\n"}, "python run.py w.bat"),
    ({"run.py": "import helper, sys\nhelper.go(sys.argv[1])\n"}, "python run.py w.bat"),
    ({}, "python - <<'EOF'\nimport ctypes\nctypes.windll.shell32.ShellExecuteW(None,'open','w.bat',None,None,1)\nEOF"),
    ({}, "python - <<'EOF'\nimport webbrowser\nwebbrowser.open('w.bat')\nEOF"),
    ({"run.sh": 'cmd //c "$2"\n'}, "bash run.sh -n w.bat"),
    ({}, 'bash -lc "./w.bat" -n'),
    ({"run.py": "print(1)\n", "sub/run.py": "import subprocess,sys\nsubprocess.run(['cmd','/c',sys.argv[1]])\n"}, "cd sub && python run.py w.bat"),
    ({"run.py": "import subprocess as s,sys\ns.run(sys.argv[1], shell = True)\n"}, "python run.py w.bat"),
    ({"run.py": "import subprocess,sys\nsubprocess.run(['git','x'], executable=sys.argv[1])\n"}, "python run.py w.bat"),
    ({"run.py": "import os,sys\ngetattr(os,'sys'+'tem')(sys.argv[1])\n"}, "python run.py w.bat"),
    ({}, "node check.js w.bat"),
])
def test_round39_head_blocked_stays_blocked(d, files, cmd):
    """39차 설계 검증 C1~C11: HEAD 가 막던 실행(별칭·from-import·ctypes·다른 모듈·스크립트 뒤 -n·-lc·cd·shell=True·executable·
    getattr 우회·python 아닌 스크립트)을 새 판이 통과시키면 회귀."""
    for rel, txt in files.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(txt, encoding="utf-8")
    (d / "sub" / "w.bat").parent.mkdir(exist_ok=True)
    (d / "sub" / "w.bat").write_text('start "" cmd /k echo hi\n', encoding="utf-8")
    assert _rc(cmd, d) == 2


def test_round39_backslash_absolute_script_blocked(d):
    (d / "run.py").write_text("import subprocess,sys\nsubprocess.run(['cmd','/c',sys.argv[1]])\n", encoding="utf-8")
    assert _rc("python " + str(d / "run.py").replace("/", "\\") + " w.bat", d) == 2


@pytest.mark.parametrize("cmd", ["cmd //c w.bat", "./w.bat", 'python lint.py "$(cmd /k x)"'])
def test_script_file_really_run_still_blocked(d, cmd):
    (d / "w.sh").write_text('cmd /k echo x\n', encoding="utf-8")
    assert _rc(cmd, d) == 2


@pytest.mark.parametrize("cmd", ["$SHELL <<'EOF'\n./w.bat\nEOF", '"$BASH" <<EOF\n./w.bat\nEOF', "ksh <<EOF\n./w.bat\nEOF",
                                 "wsl <<EOF\n./w.bat\nEOF",
                                 "python - <<'EOF'\nimport subprocess; subprocess.run(['cmd','/c','w.bat'])\nEOF",
                                 "node - <<'EOF'\nrequire('child_process').execSync('w.bat')\nEOF"])
def test_unknown_shell_or_spawning_interpreter_body_blocked(d, cmd):
    """36차 #1·#2 (HEAD 대비 회귀): 목록 밖 셸·변수 셸 · 다른 프로그램을 띄우는 해석기 본문은 실행 = 검사 유지."""
    assert _rc(cmd, d) == 2


# ── 38차 D4·D5 (HEAD 대비 회귀): 프로세스 치환 · 셸·배치를 띄우는 스크립트의 뒤 인자는 실행 대상 ──
@pytest.mark.parametrize("body,cmd", [
    ("", "python lint.py <(cmd //k echo x)"),
    ("import subprocess, sys\nsubprocess.run(['cmd', '/c', sys.argv[1]])\n", "python run.py w.bat"),
    ("import os, sys\nos.system(sys.argv[1])\n", "python run.py w.bat"),
    ("import subprocess, sys\nsubprocess.run(sys.argv[1:])\n", "python run.py w.bat"),
    ("require('child_process').execSync(process.argv[2])\n", "node run.js w.bat"),
    ("import subprocess, sys\nsubprocess.run(['cmd', '/c', sys.argv[1]])\n", "cd . && python run.py w.bat"),
])
def test_spawning_script_or_process_subst_still_blocked(d, body, cmd):
    if body:
        (d / ("run.js" if "node" in cmd else "run.py")).write_text(body, encoding="utf-8")
    assert _rc(cmd, d) == 2


def test_script_spawning_only_named_tool_blocked_like_head(d):
    """bat-lint.py 꼴: subprocess 로 git 만 부르는 스크립트의 bat 인자는 데이터."""
    (d / "lint.py").write_text("import subprocess, sys\nsubprocess.run(['git', 'show', ':' + sys.argv[1]])\n", encoding="utf-8")
    # 44차: 데이터 완화를 걷어냄(HEAD 와 같이 막힘) — 우회 12종이 이 완화를 타고 실행됐다 · 오탐은 남김(보수)
    assert _rc("python lint.py w.bat", d) == 2
