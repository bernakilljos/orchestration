"""12-25 결함 점검: 게이트가 정상으로 끝나도 전용 임시 폴더(<기본>~<해시6>)가 남아 16개 약 2.7GB 쌓임.
원인 = _drop_worktree 의 shutil.rmtree(ignore_errors=True) 가 시험이 만든 읽기 전용 파일(.git/objects · svn db/format)에서
Windows 가 삭제를 거부해도 조용히 넘어감 → 읽기 전용을 풀고 다시 지운다."""
import importlib.util
import os
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("gate_iso_ro", ROOT / ".claude" / "scripts" / "gate-isolated.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)


def _ro_tree(base: Path) -> Path:
    f = base / "p0001" / "test_x0" / ".git" / "objects" / "ab" / "cdef"
    f.parent.mkdir(parents=True)
    f.write_text("x", encoding="utf-8")
    os.chmod(f, stat.S_IREAD)
    return f


def test_gate_tmp_with_readonly_files_is_removed(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    wt = tmp_path / "orch-gate-abc-0123456789ab"            # 만들지 않은 worktree (등록 없음)
    t = gi._gate_tmp(wt)
    _ro_tree(t)
    old = Path(str(wt) + ".tmp")
    _ro_tree(old)
    gi._drop_worktree(repo, wt)
    assert not t.exists()
    assert not old.exists()


def test_other_folder_next_to_gate_tmp_is_kept(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    wt = tmp_path / "orch-gate-abc-0123456789ab"
    keep = tmp_path / "orch-gate-abc~zzzzzz"                 # 다른 게이트의 임시 폴더 (해시 다름)
    f = _ro_tree(keep)
    gi._drop_worktree(repo, wt)
    assert f.exists()
