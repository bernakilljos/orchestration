"""R375 aaa60d14 잔여 «정상 반환 오선택» (12-22): 다른 바뀐 파일의 시험 덕에 선택이 비지 않아도, 어떤 시험도 이름을 언급하지 않고
호출자도 없는 바뀐 파일이 섞이면 전체 회귀 (종전: 그 파일은 조용히 미검증 통과). 하네스 = test_aaa60d14_dynamic_import_literal 과 같은 방식."""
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
    r = tmp_path / "o"
    _w(r, "lib/foo_widget.py", "def f():\n    return 1\n")
    _w(r, "lib/lonely_orphan_tool.py", "def z():\n    return 3\n")          # 시험·호출자 0
    _w(r, "lib/called_helper_mod.py", "def h():\n    return 4\n")
    _w(r, "lib/caller_main_mod.py", "import called_helper_mod\n")            # 호출자 있음 (시험은 호출자를 언급)
    _w(r, "tests/test_widget.py", "import foo_widget\ndef test_a():\n    assert 1\n")
    _w(r, "tests/test_caller.py", "import caller_main_mod\ndef test_b():\n    assert 1\n")
    _w(r, ".ai-collab/evidence/R1/probe_script_x.py", "print(1)\n")
    init_repo(r, user=None)
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, capture_output=True)
    return r


@pytest.fixture(autouse=True)
def _clean_iv(monkeypatch):
    monkeypatch.delenv("ORCH_IMPACT_INDEX", raising=False)
    for c in ("_REF_FEATS", "_REF_STATS", "_COLLECT_CACHE"):
        getattr(iv, c, {}).clear()
    yield


@pytest.mark.parametrize("mode", ["1", "0"])
def test_orphan_mixed_with_covered_goes_full(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    out = iv.impact_selection(_repo(tmp_path), ["lib/foo_widget.py", "lib/lonely_orphan_tool.py"])
    assert out["full"] and "lonely_orphan_tool" in out["full"], out
    assert "tests/test_widget.py" in out["tests"]                  # 직접 참조 시험은 먼저 돌릴 목록에 유지


@pytest.mark.parametrize("mode", ["1", "0"])
def test_covered_or_called_or_evidence_not_full(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    r = _repo(tmp_path)
    out = iv.impact_selection(r, ["lib/foo_widget.py", "lib/called_helper_mod.py"])
    assert not out.get("full"), out                                 # 호출자를 거쳐 시험이 닿는 파일 = 고아 아님
    assert "tests/test_caller.py" in out["tests"]
    out2 = iv.impact_selection(r, ["lib/foo_widget.py", ".ai-collab/evidence/R1/probe_script_x.py"])
    assert not (out2.get("full") or "").startswith("시험·호출자 참조가 없는"), out2   # 증거 스크립트 제외
