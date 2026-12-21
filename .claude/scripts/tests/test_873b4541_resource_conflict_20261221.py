"""R375@873b4541 — DAG wave 의 자원 read/write 충돌 판정.

종전 _conflict_free 는 쓰기 범위 문자열이 똑같을 때만 충돌로 봐서
'src/*'·'src/a.py', 'docs/'·'docs/x.md' 를 같은 wave 로 병렬 실행했고 읽기 자원은 보지 않았다.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))

import agent_registry as ar  # noqa: E402
from agent_sdk import TaskInput  # noqa: E402


def _w(tid, *paths):
    return {"id": tid, "needs": ["edit"], "allow_paths": list(paths)}


def _r(tid, *paths):
    return {"id": tid, "needs": ["read"], "read_paths": list(paths)}


def _batch(*tasks):
    by = {t["id"]: t for t in tasks}
    return ar._conflict_free([t["id"] for t in tasks], by)


def test_glob_write_overlaps_file_write():
    assert _batch(_w("a", "src/*"), _w("b", "src/a.py")) == ["a"]


def test_dir_prefix_write_overlaps_file_write():
    assert _batch(_w("a", "docs/"), _w("b", "docs/x.md")) == ["a"]


def test_windows_separator_and_dot_prefix_overlap():
    assert _batch(_w("a", ".\\src\\a.py"), _w("b", "src/a.py")) == ["a"]


def test_two_globs_with_shared_prefix_overlap():
    assert _batch(_w("a", "src/*.py"), _w("b", "src/sub/*")) == ["a"]


def test_read_conflicts_with_overlapping_write_both_orders():
    assert _batch(_w("w", "src/a.py"), _r("r", "src/a.py")) == ["w"]
    assert _batch(_r("r", "src/"), _w("w", "src/a.py")) == ["r"]


def test_readers_share_and_disjoint_writers_run_together():
    assert _batch(_r("r1", "src/a.py"), _r("r2", "src/*"), _w("w", "docs/x.md")) == ["r1", "r2", "w"]


def test_disjoint_writes_still_parallel():
    assert _batch(_w("a", "src/a.py"), _w("b", "src/b.py"), _w("c", "docs/")) == ["a", "b", "c"]


def test_unscoped_edit_still_exclusive():
    assert _batch(_w("a"), _w("b", "x.py")) == ["a"]
    assert _batch(_w("b", "x.py"), {"id": "a", "needs": ["edit"]}) == ["b"]


def test_no_read_paths_keeps_legacy_behavior():
    assert _batch({"id": "q", "needs": ["read"]}, _w("w", "src/a.py")) == ["q", "w"]


def test_sdk_task_carries_read_paths():
    d = TaskInput(id="t", needs=["read"], read_paths=["src/"]).to_dict()
    assert d["read_paths"] == ["src/"]
