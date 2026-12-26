"""12-26 결함 점검 영역3 #8: merge-to-target._kit_paths 가 예외 하나를 통째로 삼켜 그 뒤 트리를 전부 빼고 말없이 돌려줬다
→ 다시 들어온 경로가 kit-merge-removed 에 남아 DRIFT 가 대상이 지운 키트 파일을 숨김 · 트리마다 따로 잡고 경고 1줄.
환경 변수 MTT_SRC 로 옛 판 지정 (역검증)."""
import importlib.util
import os
from pathlib import Path

import pytest

_P = Path(os.environ.get("MTT_SRC") or Path(__file__).resolve().parents[1] / "merge-to-target.py")


@pytest.fixture
def m():
    s = importlib.util.spec_from_file_location("mtt_kit_paths", _P)
    mod = importlib.util.module_from_spec(s)
    s.loader.exec_module(mod)
    return mod


class _Snap:
    def __init__(self, bad, good):
        self.bad, self.good = bad, good

    def paths(self, tree):
        if tree == self.bad:
            raise RuntimeError("목록 읽기 실패")
        return [self.good + "/x.py"] if tree == self.good else []

    def get(self, rel):
        return b""


def _trees(m):
    names = [t if isinstance(t, str) else t[0] for t in m.TREES]
    assert len(names) >= 2
    return names


def test_later_tree_kept_and_warned_when_earlier_tree_fails(m, capsys, monkeypatch):
    names = _trees(m)
    monkeypatch.setattr(m, "TREES", names)
    out = m._kit_paths(_Snap(names[0], names[-1]))
    assert out == {names[-1] + "/x.py"} and "읽기 실패" in capsys.readouterr().out


def test_one_rule_error_drops_only_that_file(m, monkeypatch):
    class S:
        def paths(self, tree):
            return [".claude/rules/a.md", ".claude/rules/b.md", ".claude/rules/c.md"] if tree == ".claude/rules" else []

        def get(self, rel):
            return b""

    def scope(rel, data):
        if rel.endswith("b.md"):
            raise ValueError("깨진 머리말")
        return False
    monkeypatch.setattr(m, "_is_kit_scope", scope)
    assert m._kit_paths(S()) == {".claude/rules/a.md", ".claude/rules/c.md"}
