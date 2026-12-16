"""T7 회귀: VCS 네 환경과 일곱 실제 소비자 경로를 격리 실행한다."""
import importlib.util
import shutil
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RUNNER = ROOT / ".ai-collab" / "evidence" / "R375" / "a56dc4a2_vcs_consumer_matrix_20261217.py"


def _runner():
    spec = importlib.util.spec_from_file_location("a56dc4a2_matrix_runner", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_vcs_four_environment_seven_consumer_matrix():
    report = _runner().run()
    rows = report["rows"]
    assert set(rows) == {"git", "svn", "both", "none"}
    if shutil.which("svn") and shutil.which("svnadmin"):
        assert report["pass"] is True
        assert all(row["pass"] is True and len(row["consumers"]) == 7 for row in rows.values())
    else:
        for kind in ("svn", "both"):
            assert rows[kind]["result"] == "UNKNOWN"
            assert "svn" in rows[kind]["reason"]
        assert rows["git"]["pass"] is True and rows["none"]["pass"] is True
        assert report["pass"] is False
