"""R375 aaa60d14 (12-20 검토 407b9507 반례 후보): _helper_importers 가 bare import 정규식 밖의 참조를 놓치는지.

계약: 바뀐 시험 모듈 이름(stem)을 한 줄 다중 import·패키지 경로·상대 import·동적 import 문자열로 가리키는 시험,
그리고 그런 시험을 다시 import 하는 시험(전이)까지 포함 · 이름을 전혀 언급하지 않는 시험은 포함하지 않음 · 불확실 = 포함(보수)."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402

CASES = {
    "multi": "import os, test_helper_x\n",
    "pkg": "from tests.test_helper_x import thing\n",
    "rel": "from . import test_helper_x\n",
    "dyn": "import importlib\nm = importlib.import_module('test_helper_x')\n",
    "spec": "import importlib.util\ns = importlib.util.spec_from_file_location('h', 'tests/test_helper_x.py')\n",
    "bare": "from test_helper_x import thing\n",
    "alias": "import test_helper_x as h\n",
}


def _repo(tmp_path, extra=None):
    t = tmp_path / "tests"
    t.mkdir()
    (t / "test_helper_x.py").write_text("thing = 1\n", encoding="utf-8")
    files = {f"tests/test_{k}.py": v for k, v in CASES.items()}
    files["tests/test_unrelated.py"] = "import os\nx = 'test_helper_xyz'\n"
    files.update(extra or {})
    for p, body in files.items():
        (tmp_path / p).write_text(body, encoding="utf-8")
    return ["tests/test_helper_x.py", *files]


@pytest.mark.parametrize("k", sorted(CASES))
def test_reference_forms_included(tmp_path, k):
    tests = _repo(tmp_path)
    why = {}
    iv._helper_importers(tmp_path, tests, ["tests/test_helper_x.py"], why)
    assert f"tests/test_{k}.py" in why, sorted(why)


def test_unrelated_prefix_name_not_included(tmp_path):
    tests = _repo(tmp_path)
    why = {}
    iv._helper_importers(tmp_path, tests, ["tests/test_helper_x.py"], why)
    assert "tests/test_unrelated.py" not in why


def test_transitive_importer_included(tmp_path):
    tests = _repo(tmp_path, {"tests/test_top.py": "from test_bare import thing\n"})
    why = {}
    iv._helper_importers(tmp_path, tests, ["tests/test_helper_x.py"], why)
    assert "tests/test_top.py" in why and "전이" in why["tests/test_top.py"]


def test_existing_entries_not_overwritten(tmp_path):
    tests = _repo(tmp_path)
    why = {"tests/test_bare.py": "변경된 시험"}
    iv._helper_importers(tmp_path, tests, ["tests/test_helper_x.py"], why)
    assert why["tests/test_bare.py"] == "변경된 시험"
