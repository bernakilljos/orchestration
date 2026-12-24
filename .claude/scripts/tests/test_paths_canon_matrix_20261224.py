"""lib/paths 정본 행렬 시험 (뿌리 2 첫 항목 · 사용자 12-24 ⑤): 같은 파일을 여러 모양으로 넣어도 같은 결과."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import paths as P  # noqa: E402

win = pytest.mark.skipif(os.name != "nt", reason="Windows 경로 모양")


@win
def test_same_file_all_shapes_equal(tmp_path):
    f = tmp_path / "Sub" / "File.txt"
    f.parent.mkdir()
    f.write_text("x")
    s = str(f)
    shapes = [s, s.replace("\\", "/"), s[0].lower() + s[1:], s.upper(), "\\\\?\\" + s, P.to_bash(s), s + "\\"]
    want = P.canon(s)
    assert {P.canon(x) for x in shapes} == {want}
    assert all(P.is_under(x, tmp_path) for x in shapes)


@win
def test_bash_roundtrip():
    assert P.from_bash("/c/a/b") == "C:\\a\\b"
    assert P.from_bash("/c") == "C:\\"
    assert P.to_bash("C:\\a\\b") == "/c/a/b"
    assert P.to_bash("\\\\?\\D:\\x") == "/d/x"
    assert P.from_bash("/cc/a") == "/cc/a"           # 드라이브 아님
    assert P.from_bash("/tmp/x") == "/tmp/x"


@win
def test_long_300_char_path(tmp_path):
    deep = tmp_path.joinpath(*(["d" * 40] * 7), "f.txt")
    s = str(deep)
    assert len(s) > 300
    assert P.canon(s) == P.canon(P.to_bash(s)) == P.canon("\\\\?\\" + s)
    assert P.is_under(s, tmp_path)
    assert P.long_ok(s) is (True if P.long_paths_enabled() else False)


def test_is_under_rejects_escape(tmp_path):
    (tmp_path / "a").mkdir()
    assert not P.is_under(tmp_path / "a" / ".." / ".." / "x", tmp_path)
    assert not P.is_under(str(tmp_path) + "evil", tmp_path)     # 접두 문자열만 같은 형제 폴더
    assert P.is_under(tmp_path, tmp_path)


@win
def test_other_drive_not_under(tmp_path):
    other = "Z:\\x" if not str(tmp_path).upper().startswith("Z") else "Y:\\x"
    assert P.is_under(other, tmp_path) is False


def test_project_root_env(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    assert P.same(P.project_root(), tmp_path)
    assert P.same(P.state_dir(), tmp_path / ".claude" / "state")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")
    monkeypatch.delenv("ORCHESTRATION_ROOT", raising=False)
    assert (P.project_root() / ".claude" / "scripts" / "lib" / "paths.py").is_file()
