"""R375 595db1d2 (12-27 사용자 결정 c6d41867 4항): 새 대상 전파 끝부분에서 강제 종료된 뒤 복구하면
이번 전파가 만든 빈 tests 폴더만 지우고(기존 폴더 보존) · 다시 전파하면 pytest.ini·tests/test_example.py 가 설치된다.
종전: 복구가 파일만 지우고 빈 tests/ 를 남겨 «tests/ 있음 = 시험 틀 넣지 않음» 판정에 막혀 재전파가 틀을 영영 설치하지 않았다.
격리·픽스처 = test_595db1d2_txn_kill_points_20261227 와 같음 (종료 지점 = _txn_done 직후 · 옛 판에서도 같은 지점)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r375_parallel_propagation_20261214 import _commit, _run, _targets, kit  # noqa: E402,F401
from test_595db1d2_txn_kill_points_20261227 import K6, _child  # noqa: E402

TPL_INI = "[pytest]\ntestpaths = tests\n"
TPL_EX = "def test_example():\n    assert True\n"


def _new_target_with_template(kit, tmp_path, monkeypatch):
    m, k, a = kit
    b = _commit(k, {"setup/templates/target-tests/pytest.ini": TPL_INI,
                    "setup/templates/target-tests/tests/test_example.py": TPL_EX}, "틀")
    (t,) = _targets(tmp_path, ["python"])
    monkeypatch.setenv("KIT_MERGE_PIN_SHA", b)
    return m, k, t


def test_kill_after_template_then_recover_removes_only_created_tests_dir_and_reinstalls(kit, tmp_path, monkeypatch):
    m, k, t = _new_target_with_template(kit, tmp_path, monkeypatch)
    assert not (t / "tests").exists() and not (t / "pytest.ini").exists()
    _child(K6, k, t, tmp_path, "tests/test_example.py")
    assert (t / "tests" / "test_example.py").is_file()          # 죽기 직전 틀까지 썼음
    m._txn_recover(t)
    assert (not (t / "pytest.ini").exists(), not (t / "tests").exists()) == (True, True)
    assert _run(m, monkeypatch, str(t), "--apply") == 0
    assert ((t / "pytest.ini").read_text(encoding="utf-8"), (t / "tests" / "test_example.py").read_text(encoding="utf-8")) == (TPL_INI, TPL_EX)


def test_created_dirs_recorded_and_only_empty_created_ones_removed(kit, tmp_path, monkeypatch):
    """이번 실행이 만든 폴더만 기록(이미 있던 폴더는 기록 안 함) · 되돌릴 때 빈 것만 깊은 것부터 지움 · 사람 파일이 든 폴더 보존."""
    m, _k, _a = kit
    root = tmp_path / "tgt"
    (root / "old").mkdir(parents=True)
    monkeypatch.setattr(m, "_TXN", {})
    monkeypatch.setattr(m, "_TXN_DIR", None)
    m._TXN_MKDIRS.clear()
    for d in (root / "old", root / "new" / "deep", root / "busy"):
        m._txn_mkdir(d, root)
    (root / "busy" / "user.txt").write_bytes(b"user")
    assert sorted(pathlib_rel(x, root) for x in m._TXN_MKDIRS) == ["busy", "new", "new/deep"]
    m._txn_rmdirs(m._TXN_MKDIRS, root)
    assert ((root / "old").is_dir(), (root / "new").exists(), (root / "busy" / "user.txt").is_file(), root.is_dir()) == (True, False, True, True)


def pathlib_rel(x, root):
    return Path(x).relative_to(root).as_posix()
