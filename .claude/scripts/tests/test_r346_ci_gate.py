"""R346 CI 가 실패를 숨기지 않는지 — 결함 주입: pytest 종료 코드 0·1·2·4·5 를 흉내 내 게이트 스크립트가 그대로 전파하는지.
워크플로우가 이 게이트를 쓰고 `|| echo`·`|| true` 로 pytest 결과를 덮지 않는지도 확인."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
GATE = ROOT / ".claude" / "scripts" / "ci-pytest-gate.sh"
BASH = shutil.which("bash")


@pytest.mark.skipif(not BASH, reason="bash 없음")
@pytest.mark.parametrize("code,word", [(0, "통과"), (1, "시험 실패"), (2, "실행 중단"), (4, "사용 오류"), (5, "0건")])
def test_exit_code_propagates(code, word, tmp_path):
    fake = tmp_path / "fake.py"
    fake.write_text(f"import sys\nsys.exit({code})\n", encoding="utf-8")
    py = Path(sys.executable).as_posix()
    env = {**os.environ, "PYTEST_CMD": f"{py} {fake.as_posix()}"}   # 공백 없는 경로 (따옴표를 넣으면 셸이 글자로 받음)
    r = subprocess.run([BASH, GATE.as_posix()], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    assert r.returncode == code and word in r.stdout, (r.returncode, r.stdout, r.stderr)


def test_workflow_uses_gate_and_does_not_mask_pytest():
    wf = (ROOT / ".github" / "workflows" / "test-matrix.yml").read_text(encoding="utf-8")
    assert "ci-pytest-gate.sh" in wf
    assert "No tests found" not in wf and "plugins/*/tests" not in wf
    for line in wf.splitlines():
        if "pytest" in line and "pip install" not in line and not line.lstrip().startswith("#"):   # 주석 속 옛 문구 인용 제외
            assert "|| true" not in line and "|| echo" not in line, line
    assert "validate-plugin-schema.py --strict || true" not in wf      # 스키마 검증은 필수
    # R346 후속 4: pytest -r 은 기본값(fE)을 대체 — '-rs' 만 주면 FAILED·ERROR 요약 줄이 사라져 실패 시험 주석이 0건이 된다
    import re
    for line in wf.splitlines():
        if "ci-pytest-gate.sh" in line and not line.lstrip().startswith("#"):
            for m in re.findall(r"\s-r([A-Za-z]+)", line):
                assert "f" in m and "E" in m, line


def test_init_schema_completes_db_that_only_has_schema_version(tmp_path, monkeypatch):
    """R346 후속: 새 clone 전체 시험에서 다른 모듈이 schema_version 만 먼저 만든 orca.db 를 init_schema 가 '초기화됨' 으로 보고
    tasks 를 만들지 않던 것 (Windows CI 필수 실패 4건 원인) — 임시 루트에서만 (운영 DB 미접촉)."""
    import importlib
    import sqlite3
    lib = ROOT / ".claude" / "scripts" / "lib"
    sys.path.insert(0, str(lib))
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(tmp_path))
    import state_db
    importlib.reload(state_db)
    db = state_db.get_db_path()
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE schema_version (version INTEGER PRIMARY KEY, applied_at INTEGER)")
        c.execute("INSERT INTO schema_version VALUES (1, 0)")
    state_db.init_schema()
    with sqlite3.connect(db) as c:
        have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"tasks", "workers", "metrics", "quota", "budget", "session"} <= have, have
    assert str(db).startswith(str(tmp_path))


@pytest.mark.skipif(not BASH, reason="bash 없음")
def test_failed_test_names_emitted_as_ci_annotations(tmp_path):
    """러너 전용 실패를 진단하려고 실패 시험 이름을 ::error:: 주석으로 낸다 (공개 API 로 보임) · 종료 코드는 그대로."""
    fake = tmp_path / "fake.py"
    # R346 후속 5: 러너 로그에 NUL 등 바이너리 바이트가 섞이면 grep 이 줄 대신 'Binary file … matches' 만 냄 (10331b98 Windows run 실측)
    fake.write_text("import sys\nsys.stdout.write('noise\\x00bin\\n')\nprint('FAILED tests/x.py::test_a - AssertionError')\n"
                    "print('ERROR tests/y.py')\nsys.exit(1)\n", encoding="utf-8")
    env = {**os.environ, "PYTEST_CMD": f"{Path(sys.executable).as_posix()} {fake.as_posix()}"}
    r = subprocess.run([BASH, GATE.as_posix()], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    assert r.returncode == 1
    assert "Binary file" not in r.stdout
    # R346 후속 6: 주석 10개 한도에 안 잘리게 실패 전체·러너 환경을 여러 줄 주석 1건으로 (한 줄 · %0A 줄바꿈)
    detail = [l for l in r.stdout.splitlines() if l.startswith("::notice title=pytest-detail 1::")]
    assert len(detail) == 1 and "[환경] bash=" in detail[0] and "%0AFAILED tests/x.py::test_a" in detail[0], r.stdout
    assert sum(l.startswith("::error title=pytest::") for l in r.stdout.splitlines()) <= 7
    assert "::error title=pytest::FAILED tests/x.py::test_a" in r.stdout and "::error title=pytest::ERROR tests/y.py" in r.stdout


@pytest.mark.skipif(not BASH, reason="bash 없음")
def test_coverage_shortfall_is_named_but_still_fails(tmp_path):
    """12-10 실측: 시험 실패 0 · 커버리지 기준 미달로 rc 1 인 것을 «시험 실패» 로 부르지 않음 · 판정(실패)은 그대로 · 실제 실패가 있으면 시험 실패."""
    cov = "FAIL Required test coverage of 80.0% not reached. Total coverage: 41.36%"
    for extra, want, no in (("", "커버리지 기준 미달", "시험 실패 (rc 1)"), ("FAILED tests/x.py::test_a - E", "시험 실패 (rc 1)", "기준 미달")):
        fake = tmp_path / "fake.py"
        fake.write_text(f"import sys@@print({extra!r})@@print({cov!r})@@sys.exit(1)@@".replace("@@", chr(10)), encoding="utf-8")
        env = {**os.environ, "PYTEST_CMD": f"{Path(sys.executable).as_posix()} {fake.as_posix()}", "PYTHONIOENCODING": "utf-8"}
        r = subprocess.run([BASH, GATE.as_posix()], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
        assert r.returncode == 1 and want in r.stdout and no not in r.stdout, r.stdout


@pytest.mark.skipif(not BASH, reason="bash 없음")
def test_detail_annotation_split_under_message_limit(tmp_path):
    """후속 7: 주석 메시지는 약 4KB 에서 잘림 → 3,500자 이하 조각 · 최대 8건 (실패가 많아도 앞부분은 남음)."""
    fake = tmp_path / "fake.py"
    fake.write_text("import sys\nfor i in range(300):\n    print(f'FAILED tests/t{i}.py::test_{i} - AssertionError ' + 'x' * 80)\n"
                    "    print('E   assert ' + 'y' * 120)\nsys.exit(1)\n", encoding="utf-8")
    env = {**os.environ, "PYTEST_CMD": f"{Path(sys.executable).as_posix()} {fake.as_posix()}"}
    r = subprocess.run([BASH, GATE.as_posix()], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    parts = [l for l in r.stdout.splitlines() if l.startswith("::notice title=pytest-detail ")]
    assert 2 <= len(parts) <= 8, len(parts)
    assert all(len(l.split("::", 2)[2]) <= 3700 for l in parts)
    assert "FAILED tests/t0.py::test_0" in parts[0] and r.returncode == 1


@pytest.mark.skipif(os.name != "nt", reason="Windows 실행기 탐색 로직 — Linux 에서 os.name 위장 시 pathlib WindowsPath 생성 불가 (3.11 은 실패 보고 단계에서 pytest 내부 오류 rc 3 로 전체 중단 · 2026-12-06 CI 원문)")
def test_bash_exe_skips_wsl_launcher_and_honors_override(tmp_path, monkeypatch):
    """R346 후속 8: GitHub Windows 러너 실측 — ["bash",…] 가 System32\bash.exe (WSL 실행기) 로 가 'wsl.exe --install' 안내만 출력.
    정본 bash_exe 는 Windows 폴더·WindowsApps 별칭 bash 를 건너뛰고 git.exe 위치의 Git Bash 를 고른다."""
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    import _common
    win = tmp_path / "Windows"; (win / "System32").mkdir(parents=True)
    wsl = win / "System32" / "bash.exe"; wsl.write_text("")
    git_root = tmp_path / "Git"; (git_root / "cmd").mkdir(parents=True); (git_root / "usr" / "bin").mkdir(parents=True)
    (git_root / "cmd" / "git.exe").write_text(""); gb = git_root / "usr" / "bin" / "bash.exe"; gb.write_text("")
    monkeypatch.setattr(_common, "_BASH_CACHE", [])
    monkeypatch.setattr(_common.os, "name", "nt")
    monkeypatch.setenv("SystemRoot", str(win)); monkeypatch.delenv("BASH_EXE", raising=False)
    for k in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: {"bash": str(wsl), "git": str(git_root / "cmd" / "git.exe")}.get(n))
    assert Path(_common.bash_exe()) == gb                       # WSL 실행기 건너뜀
    monkeypatch.setattr(_common, "_BASH_CACHE", [])
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: {"bash": str(wsl)}.get(n))
    assert _common.bash_exe() == "bash"                          # 대안 없으면 종전 동작 (조용히 WSL 을 고르지 않음)
    monkeypatch.setenv("BASH_EXE", "X:/custom/bash.exe")
    assert _common.bash_exe() == "X:/custom/bash.exe"            # 명시 지정 우선


@pytest.mark.skipif(os.name != "nt", reason="Windows 실행기 탐색 로직 — Linux 에서 os.name 위장 시 pathlib WindowsPath 생성 불가 (3.11 은 실패 보고 단계에서 pytest 내부 오류 rc 3 로 전체 중단 · 2026-12-06 CI 원문)")
def test_bash_exe_prefers_git_launcher_when_not_on_path(tmp_path, monkeypatch):
    """R354: PATH 에서 bash 를 못 찾아 git.exe 위치로 역산할 때(작업 스케줄러) usr\bin\bash.exe 를 고르면
    자기 폴더가 PATH 에 없어 dirname·grep 을 못 찾는다 (cleanup-pollution.sh 71회 실패) → Git\bin\bash.exe 런처 우선.
    PATH 에서 찾은 bash 는 그대로 (그 폴더가 이미 PATH 에 있음)."""
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    import _common
    git_root = tmp_path / "Git"
    for d in ("cmd", "bin", "usr/bin"):
        (git_root / d).mkdir(parents=True)
    (git_root / "cmd" / "git.exe").write_text("")
    launcher, inner = git_root / "bin" / "bash.exe", git_root / "usr" / "bin" / "bash.exe"
    launcher.write_text(""); inner.write_text("")
    monkeypatch.setattr(_common, "_BASH_CACHE", [])
    monkeypatch.setattr(_common.os, "name", "nt")
    monkeypatch.setenv("SystemRoot", str(tmp_path / "Windows")); monkeypatch.delenv("BASH_EXE", raising=False)
    for k in ("ProgramFiles", "ProgramW6432", "ProgramFiles(x86)", "LOCALAPPDATA"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: {"git": str(git_root / "cmd" / "git.exe")}.get(n))
    assert Path(_common.bash_exe()) == launcher                  # 역산 = 런처
    monkeypatch.setattr(_common, "_BASH_CACHE", [])
    monkeypatch.setattr(shutil, "which", lambda n, *a, **k: {"bash": str(inner), "git": str(git_root / "cmd" / "git.exe")}.get(n))
    assert Path(_common.bash_exe()) == inner                     # PATH 에서 찾은 것은 그대로


@pytest.mark.skipif(os.name != "nt" or not shutil.which("git"), reason="Windows + Git for Windows 전용 실측")
def test_bash_exe_runs_coreutils_with_scheduler_like_path():
    """실측: 작업 스케줄러처럼 PATH = 시스템 폴더 + git.exe 폴더만일 때 정본이 고른 bash 로 dirname 이 동작해야 한다."""
    sysroot = os.environ.get("SystemRoot", r"C:\Windows")
    env = {**os.environ, "PATH": os.pathsep.join([str(Path(sysroot) / "System32"), sysroot,
                                                     str(Path(shutil.which("git")).parent)])}
    env.pop("BASH_EXE", None)
    code = ("import sys,subprocess; sys.path.insert(0, sys.argv[1]); from _common import bash_exe; b = bash_exe(); "
            "r = subprocess.run([b, '-c', 'dirname /a/b'], capture_output=True, text=True); print(b); print(r.stdout.strip(), r.stderr.strip())")
    r = subprocess.run([sys.executable, "-c", code, str(ROOT / ".claude" / "hooks" / "prompt")], env=env,
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert "/a" in r.stdout.splitlines()[-1] and "command not found" not in r.stdout, r.stdout



def _gate(tmp_path, body: str, code: int = 0, extra_env=None):
    fake = tmp_path / "fake.py"
    fake.write_text(body + f"\nsys.exit({code})\n", encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTEST_CMD": f"{Path(sys.executable).as_posix()} {fake.as_posix()}",
           **(extra_env or {})}
    return subprocess.run([BASH, GATE.as_posix()], capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)


def _notice(out: str, title: str) -> list:
    return [l.split("::", 2)[2] for l in out.splitlines() if l.startswith(f"::notice title={title}::")]


@pytest.mark.skipif(not BASH, reason="bash 없음")
@pytest.mark.parametrize("code", [0, 1])
def test_skipped_notice_totals_truncation_ansi_crlf_and_redaction(tmp_path, code):
    """R371 C3 + dc884016: 건너뜀 공개 주석 1건 — 총수·출력수·절단 여부 · ANSI 색·CRLF 섞여도 인식 · 40줄 초과 절단 표시 ·
    사용자 홈·pytest-of-<사용자> 가림 · % 이스케이프 · 0건 명시 · 종료 코드 그대로 · notice 한도 10."""
    body = ("import sys\nfor i in range(60):\n"
            "    sys.stdout.write(f'\\x1b[33mSKIPPED [1] t{i}.py:9: 링크 권한 없음 C:\\\\Users\\\\alice\\\\x pytest-of-alice 100%\\x1b[0m\\r\\n')\n"
            + ("print('FAILED tests/x.py::test_a - AssertionError')\n" if code else ""))
    r = _gate(tmp_path, body, code)
    sk = _notice(r.stdout, "pytest-skipped")
    assert r.returncode == code and len(sk) == 1, r.stdout[-500:]
    assert sk[0].startswith("[건너뜀] 총 60줄 · 출력 40줄 · 절단 있음(앞 40줄만)") and "SKIPPED [1] t0.py:9:" in sk[0]
    assert "alice" not in sk[0] and "<user>" in sk[0] and "100%25" in sk[0] and "\x1b" not in sk[0] and len(sk[0]) <= 3520
    assert sum(l.startswith("::notice") for l in r.stdout.splitlines()) <= 10
    r2 = _gate(tmp_path, "import sys\nprint('3 passed')")
    assert _notice(r2.stdout, "pytest-skipped")[0].startswith("[건너뜀] 총 0줄 · 출력 0줄 · 절단 없음") and r2.returncode == 0


_JUNIT = """<?xml version="1.0"?><testsuites><testsuite>
<testcase classname="tests.test_r363_e2e_sim" name="test_i_reparse_point_kept" time="0.2"/>
<testcase classname="tests.test_a" name="test_skip" time="0.0"><skipped message="링크 권한 없음 C:\\Users\\alice\\t pytest-of-alice"/></testcase>
<testcase classname="tests.test_a" name="test_fail" time="0.1"><failure message="boom"/></testcase>
<testcase classname="tests.test_a" name="test_err" time="0.1"><error message="e"/></testcase>
<testcase classname="tests.test_a" name="test_param[1]" time="0.1"/><testcase classname="tests.test_a" name="test_param[2]" time="0.1"/>
</testsuite></testsuites>"""


@pytest.mark.skipif(not BASH, reason="bash 없음")
def test_tracked_tests_judged_from_junit_not_from_absence(tmp_path):
    """dc884016: 추적 시험 결과를 junit 에서 직접 — passed·skipped(사유·가림)·failed·error·매개변수 전부·미수집(선택 제외) ·
    결과 파일 없음 = 판정 불가 (SKIPPED 줄 부재로 PASS 판정 X)."""
    trk = tmp_path / "trk.txt"
    trk.write_text("# 주석\ntest_r363_e2e_sim.py::test_i_reparse_point_kept\ntest_a.py::test_skip\ntest_a.py::test_fail\n"
                   "test_a.py::test_err\ntest_a.py::test_param\ntest_a.py::test_deselected\n", encoding="utf-8")
    body = ("import sys\nj=[a.split('=',1)[1] for a in sys.argv if a.startswith('--junitxml=')]\n"
            f"open(j[0],'w',encoding='utf-8').write({_JUNIT!r}) if j else None\nprint('3 passed')")
    r = _gate(tmp_path, body, 0, {"CI_TRACKED_TESTS": trk.as_posix()})
    t = _notice(r.stdout, "pytest-tracked")
    assert len(t) == 1 and t[0].startswith("[추적] 대상 6건 · 결과 7줄"), r.stdout[-800:]
    m = t[0]
    assert "test_i_reparse_point_kept = passed (0.2s)" in m and "test_a.py::test_skip = skipped · 링크 권한 없음" in m
    assert "test_a.py::test_fail = failed" in m and "test_a.py::test_err = error" in m
    assert "test_a.py::test_param[1] = passed" in m and "test_a.py::test_param[2] = passed" in m
    assert "test_a.py::test_deselected = 미수집" in m and "alice" not in m
    r2 = _gate(tmp_path, "import sys\nprint('3 passed')", 0, {"CI_TRACKED_TESTS": trk.as_posix()})   # junit 안 만듦
    assert "결과 파일 없음·파싱 실패 — 판정 불가" in _notice(r2.stdout, "pytest-tracked")[0]


@pytest.mark.skipif(not BASH, reason="bash 없음")
def test_internal_error_lines_and_tail_in_detail_notice(tmp_path):
    """2026-12-06: Linux 3.11 rc 3(pytest 내부 오류)인데 원인 줄이 주석에 없었다 → INTERNALERROR> 줄과 실패 줄 없을 때 출력 끝 40줄을
    상세 주석에 · 사용자 홈 경로 가림 · 종료 코드 3 그대로."""
    body = ("import sys\nprint('collecting ...')\nprint('INTERNALERROR> Traceback (most recent call last):')\n"
            "print('INTERNALERROR>   File \"/home/alice/x/conftest.py\", line 9, in pytest_collectreport')\n"
            "print('INTERNALERROR> AttributeError: boom')")
    r = _gate(tmp_path, body, 3)
    d = " ".join(_notice(r.stdout, "pytest-detail 1"))
    assert r.returncode == 3 and "INTERNALERROR> AttributeError: boom" in d and "[출력 끝 40줄]" in d
    assert "alice" not in d and "/home/<user>" in d


@pytest.mark.skipif(not BASH, reason="bash 없음")
def test_summary_notice_counts_from_junit_and_never_pass_on_failure(tmp_path):
    """e9b5a5b8 P0: pytest-summary 주석 1건 = rc + junit 수집·통과·실패·오류·건너뜀 · rc≠0·실패 = «PASS 로 세지 않음» ·
    junit 없음 = 판정 불가 · notice 총 10건 이하."""
    junit = ('<?xml version="1.0"?><testsuite><testcase classname="tests.t" name="a"/><testcase classname="tests.t" name="b">'
             '<failure message="x"/></testcase><testcase classname="tests.t" name="c"><skipped message="s"/></testcase></testsuite>')
    body = ("import sys\nj=[a.split('=',1)[1] for a in sys.argv if a.startswith('--junitxml=')]\n"
            f"open(j[0],'w',encoding='utf-8').write({junit!r}) if j else None\nprint('FAILED tests/t.py::b')")
    r = _gate(tmp_path, body, 1)
    s = _notice(r.stdout, "pytest-summary")
    assert len(s) == 1 and s[0] == "rc=1 · 수집 3 · 통과 1 · 실패 1 · 오류 0 · 건너뜀 1 · 실패·미완(PASS 로 세지 않음)", r.stdout[-400:]
    assert sum(l.startswith("::notice") for l in r.stdout.splitlines()) <= 10
    r2 = _gate(tmp_path, "import sys\nprint('ok')", 0)
    assert "junit 없음·파싱 실패" in _notice(r2.stdout, "pytest-summary")[0]


def test_ci_summary_rows_separate_job_conclusion_from_pytest_step():
    """e9b5a5b8 P0: 작업 결론 success 여도 pytest 단계 rc≠0 이면 PASS 집계 제외 · 집계 주석 rc=0·통과만 포함 · 조회 실패 = 미확인."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("acr_cis", ROOT / ".claude" / "scripts" / "ai-collab-report.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    data = {
        "repos/o/r/actions/runs?head_sha=abc": {"workflow_runs": [{"id": 1, "name": "Test Matrix"}]},
        "repos/o/r/actions/runs/1/jobs": {"jobs": [{"id": 10, "name": "Win", "conclusion": "success"},
                                                    {"id": 11, "name": "Py311", "conclusion": "success"},
                                                    {"id": 12, "name": "Lint", "conclusion": "success"}]},
        "repos/o/r/check-runs/10/annotations": [{"title": "pytest-summary", "message": "rc=0 · 수집 9 · 통과 9 · 실패 0 · 오류 0 · 건너뜀 0 · 통과"}],
        "repos/o/r/check-runs/11/annotations": [{"title": "", "message": "[ci-pytest-gate] 시험 실패 (rc 1)"}],
        "repos/o/r/check-runs/12/annotations": [],
    }
    rows = {r["job"]: r for r in m.ci_summary_rows("abc", "o/r", fetch=data.get)}
    assert rows["Win"]["counted_pass"] and not rows["Py311"]["counted_pass"] and rows["Lint"]["counted_pass"]
    assert "rc 1" in rows["Py311"]["pytest"]
    assert m.ci_summary_rows("abc", "o/r", fetch=lambda p: None)[0]["conclusion"] == "미확인"


def test_ci_summary_partial_lookup_failure_is_unknown_not_absent_or_pass():
    """R375 12-10 실측: 조회 한도(403)로 중간 단계만 실패 — 작업 목록 실패 = «실행 없음» 아님 · 주석 실패 = PASS 로 세지 않음."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("acr_cis2", ROOT / ".claude" / "scripts" / "ai-collab-report.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    runs = {"workflow_runs": [{"id": 1, "name": "Test"}]}
    r = m.ci_summary_rows("abc", "o/r", fetch=lambda p: runs if "head_sha" in p else None)
    assert [x["conclusion"] for x in r] == ["미확인"] and not r[0]["counted_pass"] and "조회 실패" in r[0]["job"]
    jobs = {"jobs": [{"id": 2, "name": "win", "conclusion": "success"}]}
    get = lambda anns: lambda p: runs if "head_sha" in p else jobs if p.endswith("/jobs") else anns
    r = m.ci_summary_rows("abc", "o/r", fetch=get(None))
    assert r[0]["conclusion"] == "success" and "미확인" in r[0]["pytest"] and not r[0]["counted_pass"]
    assert m.ci_summary_rows("abc", "o/r", fetch=get([]))[0]["counted_pass"]                       # 주석이 실제로 없는 작업(lint 등) = 종전대로
    assert m.ci_summary_rows("abc", "o/r", fetch=lambda p: {"workflow_runs": []})[0]["job"] == "(실행 없음)"


def test_nodeid_list_has_names_and_results_only_and_compares(tmp_path):
    """R375 e238dbbd·16f4499c (12-10): 환경 사이 시험을 이름 단위로 대조할 목록 — 오류 원문·경로 없음 · 미수집과 결과 차이 구분."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ctt_n", ROOT / ".claude" / "scripts" / "ci_tracked_tests.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    x = tmp_path / "j.xml"
    x.write_text('<testsuite><testcase classname="a.test_x" name="t1"/><testcase classname="a.test_x" name="t2[/home/kim/p]">'
                 '<failure message="SECRET-VALUE">SECRET-VALUE</failure></testcase>'
                 '<testcase classname="a.test_x" name="t3"><skipped message="Windows"/></testcase></testsuite>', encoding="utf-8")
    out = tmp_path / "n.tsv"
    assert m.main(["x", "--nodeids", str(x), str(out)]) == 0
    rows = out.read_text(encoding="utf-8").splitlines()
    assert rows == ["failed\ttest_x::t2[/home/<user>/p]", "passed\ttest_x::t1", "skipped\ttest_x::t3"]
    r = m.compare(rows, ["passed\ttest_x::t1", "passed\ttest_x::t3", "passed\ttest_x::t4"])
    assert r["only_a"] == ["test_x::t2[/home/<user>/p]"] and r["only_b"] == ["test_x::t4"] and r["diff"] == [("test_x::t3", "skipped", "passed")]
    assert m.main(["x", "--nodeids", str(tmp_path / "none.xml"), str(tmp_path / "no.tsv")]) == 0 and not (tmp_path / "no.tsv").exists()
    import yaml
    jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "test-matrix.yml").read_text(encoding="utf-8"))["jobs"]
    for j in ("test", "test-windows"):
        steps = jobs[j]["steps"]
        assert any((s.get("env") or {}).get("CI_NODEIDS_OUT") == "ci-nodeids.tsv" for s in steps)
        assert any(str(s.get("uses", "")).startswith("actions/upload-artifact") and s.get("if") == "always()" for s in steps)


def test_compare_treats_ci_workspace_path_as_same_but_not_other_paths():
    """e238dbbd: 저장소 위치 표기만 다른 매개변수는 같은 시험 · 실제로 다른 이름·경로는 그대로 차이."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ctt_cmp", Path(__file__).resolve().parents[1] / "ci_tracked_tests.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    bs = chr(92) * 2
    lin = ["passed	m::t[echo-/home/<user>/work/repo/repo]", "passed	m::t[/home/<user>/work/repo/other]", "passed	m::u"]
    win = [f"passed	m::t[echo-D:{bs}a{bs}repo{bs}repo]", f"passed	m::t[D:{bs}x{bs}repo{bs}repo]", "skipped	m::u"]
    r = m.compare(lin, win)
    assert len(r["only_a"]) == 1 and len(r["only_b"]) == 1 and "other" in r["only_a"][0]
    assert r["diff"] == [("m::u", "passed", "skipped")]


def test_ae809da9_collectreport_pops_tmp_kit_modules_and_caches_resolve(tmp_path, monkeypatch):
    """R346 후속 계약 + 12-19 ae809da9: 임시 폴더의 .claude 사본에서 온 모듈은 수집 보고마다 sys.modules 에서 빠지고
    kit 안 모듈은 남는다 · 같은 파일 경로는 resolve 를 한 번만 (수집 시간 대부분이 이 훅의 반복 resolve 였다)."""
    import types
    import tempfile as _tf
    import importlib.util
    _sp = importlib.util.spec_from_file_location("_cf_ae809", Path(__file__).with_name("conftest.py"))
    cf = importlib.util.module_from_spec(_sp)
    _sp.loader.exec_module(cf)
    fake_dir = Path(_tf.mkdtemp(dir=str(tmp_path))) / ".claude" / "scripts"
    fake_dir.mkdir(parents=True)
    tmp_mod = types.ModuleType("_ae809_tmp_copy")
    tmp_mod.__file__ = str(fake_dir / "state_db.py")
    kit_mod = types.ModuleType("_ae809_kit")
    kit_mod.__file__ = str(ROOT / ".claude" / "scripts" / "lib" / "state_db.py")
    monkeypatch.setitem(sys.modules, tmp_mod.__name__, tmp_mod)
    monkeypatch.setitem(sys.modules, kit_mod.__name__, kit_mod)
    monkeypatch.setattr(cf.tempfile, "gettempdir", lambda: str(tmp_path))
    calls = []
    real = Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, *a, **k: (calls.append(str(self)), real(self, *a, **k))[1])
    monkeypatch.setattr(cf, "_RESOLVED", {}, raising=False)
    monkeypatch.setattr(cf, "_VERDICT", {}, raising=False)
    cf.pytest_collectreport(None)
    assert tmp_mod.__name__ not in sys.modules and kit_mod.__name__ in sys.modules
    first = calls.count(kit_mod.__file__)
    cf.pytest_collectreport(None)
    assert first == 1 and calls.count(kit_mod.__file__) == 1
