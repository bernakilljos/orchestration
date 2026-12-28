"""R375#4 — «python 없는 PC» 흉내용 도구 폴더 (_nopython). Linux 처럼 cat 과 python3 가 한 폴더에 있는 조건을 임시 폴더로 만든다."""
import os

from tests._nopython import tools_without_python


def _mk(d, names):
    d.mkdir()
    for n in names:
        (d / n).write_text("x", encoding="utf-8")
    return d


def test_python_names_are_removed_and_tools_kept(tmp_path):
    d = _mk(tmp_path / "bin", ["cat", "grep", "python", "python3", "python3.14", "py", "python.exe", "pyflakes", "pytest"])
    assert sorted(os.listdir(tools_without_python(d))) == ["cat", "grep", "pyflakes", "pytest"]


def test_folder_without_python_is_used_as_is(tmp_path):
    d = _mk(tmp_path / "bin", ["cat", "grep"])
    assert tools_without_python(d) == d


def test_original_folder_is_not_changed(tmp_path):
    d = _mk(tmp_path / "bin", ["cat", "python3"])
    tools_without_python(d)
    assert sorted(os.listdir(d)) == ["cat", "python3"]
