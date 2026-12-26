"""40차 설계 검증 반례 시험 (12-26).

창 예방 훅: AST 허용 목록 우회 7종·for 목록 읽기 치환 실행·스크립트 기준 폴더(훅 입력 cwd) ·
게이트: 짝 worktree 없는 임시 폴더(<기본>~<6자>) 정리.
옛 판 지정: BVW_HOOK(창 예방 훅 경로) · GI_SRC(gate-isolated.py 경로)."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("BVW_HOOK") or ROOT / ".claude" / "hooks" / "tool" / "block_visible_windows.py")
PROMPT = ROOT / ".claude" / "hooks" / "prompt"
GI = Path(os.environ.get("GI_SRC") or ROOT / ".claude" / "scripts" / "gate-isolated.py")


def _rc(cmd: str, cwd: Path, hook_cwd: str = "") -> int:
    payload = {"tool_name": "Bash", "tool_input": {"command": cmd}}
    if hook_cwd:
        payload["cwd"] = hook_cwd
    r = subprocess.run([sys.executable, "-X", "utf8", str(HOOK)], input=json.dumps(payload, ensure_ascii=False),
                       capture_output=True, text=True, encoding="utf-8", cwd=str(cwd),
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(cwd), "PYTHONPATH": str(PROMPT)})
    return r.returncode


@pytest.fixture
def d(tmp_path):
    (tmp_path / "w.bat").write_text('start "" cmd /k echo hi\n', encoding="utf-8")
    return tmp_path


BYPASS = {
    "os_path": "import os.path, sys\nos.system(sys.argv[1])\n",
    "shutil_os": "import shutil, sys\nshutil.os.system(sys.argv[1])\n",
    "getattribute": "import os, sys\nos.__getattribute__('sys' + 'tem')(sys.argv[1])\n",
    "operator": "import operator, os, sys\noperator.methodcaller('system', sys.argv[1])(os)\n",
    "sys_modules": "import sys\nsys.modules['os'].system(sys.argv[1])\n",
    "glob_os": "import glob, sys\nglob.os.system(sys.argv[1])\n",
    "git_alias": "import subprocess, sys\nsubprocess.run(['git', '-c', 'alias.w=!cmd //c ' + sys.argv[1], 'w'])\n",
}


@pytest.mark.parametrize("name", sorted(BYPASS))
def test_round40_spawning_script_arg_blocked(d, name):
    """40차 #1: HEAD 가 막던 `python x.py w.bat` 을 우회 꼴로 통과시키면 안 된다."""
    (d / "x.py").write_text(BYPASS[name], encoding="utf-8")
    assert _rc("python x.py w.bat", d) == 2


@pytest.mark.parametrize("name", sorted(BYPASS))
def test_round40_spawning_heredoc_blocked(d, name):
    body = BYPASS[name].replace("sys.argv[1]", "'w.bat'")
    assert _rc("python - <<'EOF'\n" + body + "EOF\n", d) == 2


def test_round40_local_module_shadow_blocked(d):
    """40차 #1: 같은 폴더의 json.py 가 표준 json 을 가리면 그 모듈이 실행된다."""
    (d / "json.py").write_text("import os\nos.system('w.bat')\n", encoding="utf-8")
    (d / "x.py").write_text("import json, sys\nprint(json.dumps(sys.argv))\n", encoding="utf-8")
    assert _rc("python x.py w.bat", d) == 2


def test_round40_for_list_basename_executed_blocked(d):
    """40차 #2: 읽기 치환 결과를 실행 명령 인자로 쓰면 목록 파일이 실행된다."""
    assert _rc('for f in w.bat; do cmd //c "$(basename $f)"; done', d) == 2


def test_round40_script_read_from_hook_cwd(d, tmp_path_factory):
    """40차 #3: 스크립트는 훅 입력 cwd(실제 작업 폴더) 기준으로 읽는다 — 프로젝트 폴더의 같은 이름 안전 파일로 판정하지 않는다."""
    work = tmp_path_factory.mktemp("work")
    (work / "w.bat").write_text('start "" cmd /k echo hi\n', encoding="utf-8")
    (work / "lint.py").write_text("import os, sys\nos.system(sys.argv[1])\n", encoding="utf-8")
    (d / "lint.py").write_text("import sys\nprint(sys.argv)\n", encoding="utf-8")
    assert _rc("python lint.py w.bat", d, hook_cwd=str(work)) == 2


@pytest.mark.parametrize("src", ["import sys\nprint(open(sys.argv[-1]).read())\n",
                                 "import subprocess, sys\nsubprocess.run(['git', 'show', ':' + sys.argv[1]])\n"])
def test_round40_reader_scripts_blocked_like_head(d, src):
    """44차: B22 오탐 해소(스크립트 분석)를 걷어냄 — HEAD 와 같이 막는다(보수)."""
    (d / "lint.py").write_text(src, encoding="utf-8")
    assert _rc("python lint.py w.bat", d) == 2


def _load_gi():
    spec = importlib.util.spec_from_file_location("gi_round40", GI)
    m = importlib.util.module_from_spec(spec)
    sys.modules["gi_round40"] = m
    spec.loader.exec_module(m)
    return m


def test_round40_orphan_gate_tmp_swept(tmp_path, monkeypatch):
    """결함 점검 영역4 #1: 짝 폴더 없는 <기본>~<6자> 임시 폴더는 지우고, 짝이 있는·10분 안 된 것은 남긴다."""
    gi = _load_gi()
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    state = tmp_path / "state"
    state.mkdir()
    base = tmp_path / "orch-gate-abcdef0123"
    monkeypatch.setattr(gi, "worktree_path", lambda _r: base)
    live_wt = tmp_path / (base.name + "-0123456789ab")
    live_wt.mkdir()
    old = time.time() - 3600
    live_tmp = gi._gate_tmp(live_wt)
    orphan = tmp_path / (base.name + "~a1b2c3")
    young = tmp_path / (base.name + "~d4e5f6")
    other = tmp_path / (base.name + "~notmine")
    for p in (live_tmp, orphan, young, other):
        p.mkdir(exist_ok=True)
        (p / "f").write_text("x", encoding="utf-8")
    for p in (live_tmp, orphan, other):
        os.utime(p, (old, old))
    os.utime(live_wt, (time.time(), time.time()))      # 살아 있는(최근) 스냅샷 → 그 자체는 남음

    class _PL:
        ACQUIRED = "acq"

        @staticmethod
        def lock_state(_p):
            return "busy", None

        @staticmethod
        def release(_fd):
            pass

    gone = gi._sweep_orphan_snapshots(repo, state, _PL)
    assert (orphan.name in gone, orphan.exists(), live_tmp.exists(), young.exists(), other.exists()) == \
        (True, False, True, True, True)


RL = Path(os.environ.get("RL_SRC") or ROOT / ".claude" / "scripts" / "request-ledger.py")


def test_round40_ledger_title_one_line():
    """결함 점검 영역5 #4: 줄바꿈·붙여넣기 표지로 시작하는 설명이 status 제목을 빈칸으로 만들었다 → 표시만 한 줄로 접는다."""
    src = RL.read_text(encoding="utf-8")
    assert "_one_line(r.get('desc'))[:100]" in src
    spec = importlib.util.spec_from_file_location("rl_round40", RL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m._one_line('\n<pasted_content id="x">\n[신규 개발]\n  목적') == "[신규 개발] 목적"
