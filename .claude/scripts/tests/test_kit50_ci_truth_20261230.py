"""12-30 «키트 결함 50건» 43·44번 — PR 자동 검사가 실패를 성공으로 덮지 않는가."""
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WF = ROOT / ".github" / "workflows" / "auto-review.yml"
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402


def _steps():
    return yaml.safe_load(WF.read_text(encoding="utf-8"))["jobs"]["smoke-test"]["steps"]


def test_no_step_hides_failure():
    runs = [s for s in _steps() if "run" in s]
    assert len(runs) >= 3
    assert not [s["run"] for s in runs if "verify-image-fit" in s["run"]]      # 저장소에 없는 폴더를 가리켜 늘 0건을 검사하고 초록이었다
    assert [s["run"] for s in runs if "|| true" in s["run"] or "|| :" in s["run"] or s.get("continue-on-error")] == []


def test_windows_only_package_has_platform_marker():
    from packaging.requirements import Requirement
    import shlex
    pkgs = shlex.split(next(s["run"] for s in _steps() if s.get("name") == "Install deps"))[2:]
    win = [Requirement(p) for p in pkgs if p.startswith("pywin32")]
    assert len(win) == 1 and win[0].marker.evaluate({"sys_platform": "win32"}) and not win[0].marker.evaluate({"sys_platform": "linux"})
    assert "psutil" in pkgs


def test_smoke_failure_reaches_exit_code(tmp_path):
    """실패를 넣으면 종료 코드로 나온다 — python 을 가짜로 바꿔 한 도구만 실패시킴 (실제 도구는 실행하지 않음)."""
    d = tmp_path / ".claude" / "scripts"
    d.mkdir(parents=True)
    (d / "smoke-test.sh").write_bytes((ROOT / ".claude" / "scripts" / "smoke-test.sh").read_bytes())
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "python").write_bytes(b'#!/bin/bash\ncase "$*" in *"$BREAK"*) echo "boom-reason"; exit 3;; esac\nexit 0\n')
    os.chmod(fake / "python", 0o755)

    def run(brk):
        cmd = f'export PATH="$(cd "{fake.as_posix()}" && pwd):$PATH"; bash "{(d / "smoke-test.sh").as_posix()}"'
        return subprocess.run([bash_exe(), "-c", cmd], env={**os.environ, "BREAK": brk}, capture_output=True, text=True, encoding="utf-8", timeout=60)
    good, bad = run("없는도구"), run("cost-dashboard")
    assert good.returncode == 0 and "FAIL=0" in good.stdout, good.stdout + good.stderr
    assert bad.returncode == 1 and "[X] cost-dashboard" in bad.stdout and "boom-reason" in bad.stdout


def test_style_checks_fail_when_the_check_itself_breaks():
    """mypy 가 .py 없는 폴더를 받아 종료 코드 2 로 아무것도 검사하지 않았는데 «|| true» 가 가렸다 — 지적(1)만 넘기고 2 이상은 실패."""
    jobs = yaml.safe_load((WF.parent / "test-matrix.yml").read_text(encoding="utf-8"))["jobs"]
    lines = [ln.strip() for j in jobs.values() for s in j["steps"] for ln in str(s.get("run", "")).splitlines()
             if ln.strip().startswith(("ruff ", "mypy ", "isort ")) and "--select E9" not in ln]
    assert len(lines) == 6
    for ln in lines:
        tool, _, rest = ln.partition(" ")
        paths = [p for p in rest.split("||")[0].split() if p.startswith((".claude", "plugins"))]
        assert paths and all(next((ROOT / p).rglob("*.py"), None) for p in paths), ln
        got = [subprocess.run([bash_exe(), "-ec", f"{tool}() {{ return {rc}; }}; {ln}"], timeout=60).returncode for rc in (0, 1, 2)]
        assert got[:2] == [0, 0] and got[2] != 0, (ln, got)


def test_syntax_errors_and_smoke_failures_are_not_hidden(tmp_path):
    """ruff 는 문법 오류도 지적과 같은 1 로 끝나 «1 은 통과» 줄이 초록으로 만들었다 — 문법만 보는 필수 단계 · 간이 시험 실패도 그대로 드러난다."""
    text = (WF.parent / "test-matrix.yml").read_text(encoding="utf-8")
    runs = [str(s.get("run", "")) for j in yaml.safe_load(text)["jobs"].values() for s in j["steps"]]
    assert [r for r in runs if "smoke-test.sh" in r] == ["bash .claude/scripts/smoke-test.sh"]
    gate = [r for r in runs if "--select E9" in r]
    assert len(gate) == 1 and "||" not in gate[0]
    flags = [w for w in gate[0].split()[1:] if not w.startswith((".claude", "plugins"))]

    def rc(body):
        f = tmp_path / "x.py"
        f.write_text(body, encoding="utf-8")
        return subprocess.run([sys.executable, "-m", "ruff", *flags, str(f)], capture_output=True, timeout=60).returncode
    pytest.importorskip("ruff")
    assert rc("def (:\n") == 1 and rc("import os\n") == 0      # 안 쓰는 import 같은 지적은 막지 않는다


def test_hook_only_change_starts_the_syntax_check():
    on = yaml.safe_load((WF.parent / "test-matrix.yml").read_text(encoding="utf-8"))[True]
    assert all(".claude/hooks/**/*.py" in on[k]["paths"] for k in ("push", "pull_request"))


def test_image_check_uses_the_path_it_is_given(tmp_path):
    """받은 경로를 쓰지 않고 정해진 폴더만 봐서, 무엇을 주든 «[SKIP] 없음» 으로 0 이었다."""
    Image = pytest.importorskip("PIL.Image")
    tool = str(ROOT / ".claude" / "scripts" / "verify-image-fit.py")

    def rc(p, **kind):
        env = {**{k: v for k, v in os.environ.items() if k != "FIT_TARGET"}, **kind}
        return subprocess.run([sys.executable, "-X", "utf8", tool, str(p)], env=env, capture_output=True, timeout=60).returncode
    (tmp_path / "빈폴더").mkdir()
    Image.new("RGB", (1000, 690)).save(tmp_path / "good.png")
    assert rc(tmp_path / "good.png") == 0 and rc(tmp_path) == 0
    Image.new("RGB", (1000, 2000)).save(tmp_path / "bad.png")
    assert rc(tmp_path / "bad.png", FIT_TARGET="docx-landscape") == 2 and rc(tmp_path, FIT_TARGET="docx-landscape") == 2
    assert rc(tmp_path / "bad.png") == 1      # 어디에 넣을 그림인지 모르면 화면 캡처·아이콘을 «실패» 라고 하지 않는다 (통과도 아님)
    assert rc(tmp_path / "없음") == 1 and rc(tmp_path / "빈폴더") == 1


def test_smoke_image_check_has_something_to_check(tmp_path):
    """간이 시험이 저장소에 없는 폴더를 검사시켜 «대상 없음» 을 정상으로 셌다."""
    pytest.importorskip("PIL.Image")
    pytest.importorskip("numpy")
    text = (ROOT / ".claude" / "scripts" / "smoke-test.sh").read_text(encoding="utf-8")
    lines = [ln for ln in text.splitlines() if "whitespace" in ln or ln.startswith("SMOKE_PNG")]
    body = 'run_test() { shift; "$@"; }\n' + "\n".join(lines)
    r = subprocess.run([bash_exe(), "-c", body], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60,
                       env={**os.environ, "PYTHONUTF8": "1", "TMPDIR": tmp_path.as_posix()})
    assert r.returncode == 0 and "1/1" in r.stdout, (r.stdout, r.stderr)


def test_ci_coverage_counts_code_run_in_child_processes(tmp_path):
    """12-31: pytest-cov 7 은 하위 프로세스를 재지 않아 스크립트 시험이 0줄로 잡혔다 → 실제 설정의 [tool.coverage.run] 으로 재 본다."""
    import json
    import tomllib
    pytest.importorskip("pytest_cov")
    run = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["coverage"]["run"]
    (tmp_path / "pyproject.toml").write_text(f"[tool.coverage.run]\npatch = {json.dumps(run.get('patch', []))}\n", encoding="utf-8")
    (tmp_path / "child.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    (tmp_path / "test_run.py").write_text("import subprocess, sys\n\n\ndef test_run():\n"
                                          "    subprocess.run([sys.executable, 'child.py'], check=True)\n", encoding="utf-8")
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--cov=.", "--cov-report=json:c.json", "test_run.py"],
                       cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    files = json.loads((tmp_path / "c.json").read_text(encoding="utf-8"))["files"]
    assert files["child.py"]["summary"]["covered_lines"] == 2, r.stdout[-800:]
