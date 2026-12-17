import json
import subprocess
import sys


SCRIPT = ".ai-collab/evidence/R375/996f622c_spawn_ast_map_20261215.py"


def test_spawn_map_follows_two_wrapper_levels_and_classifies_os_branch(tmp_path):
    source = tmp_path / "plugins" / "sample.py"
    source.parent.mkdir()
    source.write_text(
        "import os\n"
        "import subprocess\n"
        "def leaf():\n"
        "    subprocess.run(['worker'])\n"
        "def middle():\n"
        "    leaf()\n"
        "def outer():\n"
        "    middle()\n"
        "def parent():\n"
        "    subprocess.run(['outer'], creationflags=0x08000000)\n"
        "    outer()\n"
        "def choose():\n"
        "    if os.name == 'nt':\n"
        "        return outer()\n"
        "    return None\n",
        encoding="utf-8",
    )

    result = subprocess.run(
        [sys.executable, "-X", "utf8", SCRIPT, str(tmp_path)],
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    report = json.loads(result.stdout)

    assert any(
        row["chain"] == [
            "plugins/sample.py:outer",
            "plugins/sample.py:middle",
            "plugins/sample.py:leaf",
        ]
        and row["depth"] == 2
        for row in report["wrapper_chains"]
    )
    assert report["version_branch_count"] == 1
    assert report["version_branches"][0]["categories"] == ["os_name"]
    assert any(
        row["unspecified_spawn"] == "plugins/sample.py:leaf"
        and "plugins/sample.py:parent" in row["chain"]
        and row["parent_has_nonempty_spawn_flags"]
        for row in report["unspecified_spawn_parent_chains"]
    )
