"""게이트 요약은 시험 결과 줄이어야 한다 — 종료 때 나온 stderr 조각을 집지 않는다 (2026-12-11)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402

RESULT = "5 failed, 5933 passed, 35 skipped in 2480.12s (0:41:20)"
NOISE = "\nFutureWarning: x\n  if isinstance(o, logging.FileHandler):\n"


@pytest.mark.parametrize("line", [RESULT, "=" * 70 + " " + RESULT + " " + "=" * 70])
def test_result_line_wins_over_stderr_tail(line):
    assert iv.pytest_summary_line("FAILED tests/a.py::t\n" + line + NOISE) == RESULT


@pytest.mark.parametrize("line", ["1 passed in 0.01s", "no tests ran in 0.02s", "2 passed, 1 warning in 3.4s", "1 error in 0.10s"])
def test_other_result_shapes(line):
    assert iv.pytest_summary_line(line + NOISE) == line


def test_execution_error_keeps_last_line():
    assert iv.pytest_summary_line("Traceback\nImportError: no module") == "ImportError: no module"
    assert iv.pytest_summary_line("") == ""


def test_real_pytest_run_with_noisy_exit(tmp_path):
    f = tmp_path / "test_noisy.py"
    f.write_text("import atexit, sys\natexit.register(lambda: sys.__stderr__.write(chr(10) + 'tail noise'))\n"
                 "def test_ok():\n    pass\n", encoding="utf-8")
    fails, summary, rc = iv._pytest_failures(tmp_path, [str(f)], 60)
    assert rc == 0 and not fails
    assert summary.startswith("1 passed in ")
