"""R375 aaa60d14 반례 «삭제·이동» (12-22 실측): 시험이 import 하던 소스를 지우면 그 시험이 선택돼야 하고(실행 시 import 실패로 드러남),
이름을 바꾸면 새 이름을 검증하는 시험이 없으므로 전체 회귀여야 한다. 색인(1)·기존(0) 판정이 같아야 한다.
현재 동작 고정용 시험 (코드 변경 없음 · 실측 출력 = .ai-collab/evidence/R375/aaa60d14_delete_move_20261222.md)."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import independent_verifier as iv  # noqa: E402
from tests._gitkit import init_repo  # noqa: E402


def _w(root, rel, txt):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(txt, encoding="utf-8")


def _repo(tmp_path):
    r = tmp_path / "dm"
    _w(r, "lib/foo_widget.py", "def f():\n    return 1\n")
    _w(r, "lib/bar_other.py", "def g():\n    return 2\n")
    _w(r, "tests/test_widget.py", "import foo_widget\ndef test_a():\n    assert 1\n")
    _w(r, "tests/test_other.py", "import bar_other\ndef test_b():\n    assert 1\n")
    init_repo(r, user=None)
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, capture_output=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"],
                   cwd=r, check=True, capture_output=True)
    return r


@pytest.fixture(autouse=True)
def _clean_iv(monkeypatch):
    monkeypatch.delenv("ORCH_IMPACT_INDEX", raising=False)
    for c in ("_REF_FEATS", "_REF_STATS", "_COLLECT_CACHE"):
        getattr(iv, c, {}).clear()
    yield


@pytest.mark.parametrize("mode", ["1", "0"])
def test_deleted_source_selects_its_importer(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    r = _repo(tmp_path)
    subprocess.run(["git", "rm", "-q", "lib/foo_widget.py"], cwd=r, check=True, capture_output=True)
    out = iv.impact_selection(r, ["lib/foo_widget.py"])
    assert "tests/test_widget.py" in out["tests"] and not out.get("full"), out      # 전체 실행으로 넘어가면 선택이 깨진 것


@pytest.mark.parametrize("mode", ["1", "0"])
def test_renamed_source_goes_full(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    r = _repo(tmp_path)
    subprocess.run(["git", "mv", "lib/foo_widget.py", "lib/foo_gadget.py"], cwd=r, check=True, capture_output=True)
    out = iv.impact_selection(r, ["lib/foo_widget.py", "lib/foo_gadget.py"])
    assert out.get("full") and "foo_gadget" in out["full"], out
    assert "tests/test_widget.py" in out["tests"]
