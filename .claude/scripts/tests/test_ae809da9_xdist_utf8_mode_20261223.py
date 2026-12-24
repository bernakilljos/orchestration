"""R375 ae809da9 (12-23): xdist 일꾼이 주 프로세스의 UTF-8 모드를 물려받는가.

실측 결함: `python -X utf8 -m pytest -n 2` 의 일꾼은 execnet 이 `-X utf8` 없이 띄워 PC 기본 인코딩(한국어 Windows = cp949)으로 돈다
  → 같은 명령인데 일꾼 0 은 통과, 일꾼 2 는 실패 (test_vcs_size_limits 3건: 자식의 UTF-8 한글 출력을 text=True 로 읽다 디코딩 실패).
보완: conftest.pytest_xdist_setupnodes 가 주 프로세스가 UTF-8 모드일 때만 일꾼 python 에 `-X utf8` 을 붙인다 (환경 변수는 그대로).

역검증: 환경 변수 AE809_CONFTEST_PATH 에 고치기 전 conftest.py 경로를 주면 그 판으로 같은 시험을 돌린다 (옛 판 fail → 새 판 pass)."""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

CONFTEST = Path(os.environ.get("AE809_CONFTEST_PATH") or Path(__file__).with_name("conftest.py")).resolve()
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

# 자식에서 conftest 를 따로 불러 훅만 부른다 (이 프로세스의 conftest·환경을 건드리지 않음)
_CHILD = textwrap.dedent('''
    import importlib.util, json, subprocess, sys
    import execnet
    from execnet.gateway_io import popen_args
    spec = importlib.util.spec_from_file_location("_ae80_conf", sys.argv[1])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    if len(sys.argv) > 3:
        sys.executable = sys.argv[3]
    specs = [execnet.XSpec(s) for s in json.loads(sys.argv[2])]
    hook = getattr(mod, "pytest_xdist_setupnodes", None)
    if hook is not None:
        hook(config=None, specs=specs)
    out = []
    for s in specs:
        row = {"python": s.python, "env": dict(s.env)}
        if s.popen:
            row["args"] = popen_args(s)[:-3]          # 뒤 3개(-u -c 부트스트랩) 제외 = 실제로 뜨는 python 과 그 선택지
        out.append(row)
    print(json.dumps({"main_utf8": sys.flags.utf8_mode, "specs": out}))
''')


def _hook(specs, utf8=True, fake_exe=None):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}
    cmd = [sys.executable, *(["-X", "utf8"] if utf8 else []), "-c", _CHILD, str(CONFTEST), json.dumps(specs)]
    if fake_exe:
        cmd.append(fake_exe)
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=120,
                       creationflags=NW)
    assert r.returncode == 0, r.stderr[-800:]
    return json.loads(r.stdout.strip().splitlines()[-1])


def _mode_of(args):
    """그 선택지로 실제 python 을 띄워 UTF-8 모드 값을 읽는다."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}
    r = subprocess.run([*args, "-c", "import sys; print(sys.flags.utf8_mode)"], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, timeout=60, creationflags=NW)
    assert r.returncode == 0, r.stderr[-500:]
    return int(r.stdout.strip())


def test_worker_python_gets_utf8_mode_when_main_has_it():
    d = _hook(["popen", "popen"])
    assert d["main_utf8"] == 1
    for s in d["specs"]:
        assert _mode_of(s["args"]) == 1, s          # 실제로 띄워 확인
        assert s["env"] == {}, s                    # 환경 변수로 넘기지 않음 (시험이 띄우는 자식 인코딩은 일꾼 0 실행과 같게)


def test_worker_untouched_when_main_is_not_utf8_mode():
    d = _hook(["popen"], utf8=False)
    assert d["main_utf8"] == 0
    assert d["specs"][0]["python"] is None and d["specs"][0]["env"] == {}


def test_user_chosen_python_and_remote_specs_are_kept():
    d = _hook(["popen//python=custompy", "ssh=host//python=py3", "popen"])
    assert d["specs"][0]["python"] == "custompy"
    assert d["specs"][1]["python"] == "py3"
    assert _mode_of(d["specs"][2]["args"]) == 1     # 바꿀 수 있는 것만 바뀜 (훅이 없으면 여기서 실패)


def test_executable_path_with_spaces_stays_one_argument():
    fake = r"C:\Program Files\Py thon\python.exe" if os.name == "nt" else "/opt/my py/bin/python3"
    d = _hook(["popen"], fake_exe=fake)
    args = d["specs"][0]["args"]
    assert args[1:] == ["-X", "utf8"], args
    assert args[0].replace("\\", "/") == fake.replace("\\", "/"), args


def test_real_xdist_workers_run_in_utf8_mode_and_decode_child_output(tmp_path):
    """실제 `-n 2` 실행 — 일꾼의 UTF-8 모드 · 환경 변수 미주입 · 자식 UTF-8 한글 출력을 text=True 로 읽기 (실패했던 형태)."""
    pytest.importorskip("xdist")
    (tmp_path / "ae80_conf_shim.py").write_text(textwrap.dedent('''
        import importlib.util, os
        _s = importlib.util.spec_from_file_location("_ae80_conf_e2e", os.environ["AE80_E2E_CONFTEST"])
        _m = importlib.util.module_from_spec(_s)
        _s.loader.exec_module(_m)
        if hasattr(_m, "pytest_xdist_setupnodes"):
            pytest_xdist_setupnodes = _m.pytest_xdist_setupnodes
    '''), encoding="utf-8")
    body = textwrap.dedent('''
        import os, subprocess, sys
        import pytest

        @pytest.mark.parametrize("i", range(4))
        def test_mode(i):
            assert os.environ.get("PYTEST_XDIST_WORKER"), "일꾼에서 돌지 않음"
            assert sys.flags.utf8_mode == 1
            assert "PYTHONUTF8" not in os.environ

        @pytest.mark.parametrize("i", range(4))
        def test_child_korean_output(i):
            code = "import sys; sys.stdout.buffer.write('한도 초과 — 차단'.encode('utf-8'))"
            r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
            assert r.stdout == "한도 초과 — 차단"
    ''')
    (tmp_path / "test_ae80_worker_mode.py").write_text(body, encoding="utf-8")
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONUTF8", "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "CLAUDE_CODE_SESSION_ID")}
    env.update({"AE80_E2E_CONFTEST": str(CONFTEST), "PYTHONPATH": str(tmp_path) + os.pathsep + env.get("PYTHONPATH", "")})
    r = subprocess.run([sys.executable, "-X", "utf8", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "ae80_conf_shim",
                        "-n", "2", "--rootdir", str(tmp_path), "-c", str(tmp_path / "pytest.ini"), str(tmp_path)],
                       cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                       timeout=300, creationflags=NW)
    assert r.returncode == 0 and "8 passed" in r.stdout, r.stdout[-1500:] + r.stderr[-500:]
