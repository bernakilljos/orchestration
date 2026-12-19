"""R375 01f4a79d: install.sh 의 .claude 복사가 대상 고유 런타임 자산(state·DB·WAL·로그·캐시·백업·worktrees)을 kit 것으로
덮지 않는다 (install.bat:165 robocopy /XD·/XF 와 같은 기준) · 복사 실패 = 설치 실패(rc 1).
실제 install.sh 의 «kit-copy» 블록을 그대로 떼어 격리 폴더에서 bash 로 실행 (전역 설정·claude 실행 단계는 건드리지 않음)."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None or shutil.which("tar") is None, reason="bash/tar 없음")


def _block():
    s = (ROOT / "install.sh").read_bytes().decode("utf-8").replace("\r\n", "\n")
    a = s.index("# >>> kit-copy")
    b = s.index("# <<< kit-copy")
    return s[a:b]


def _run(tmp_path, src, dst):
    script = tmp_path / "copy.sh"
    script.write_text("set -e\nSCRIPT_DIR=\"$1\"\nTARGET=\"$2\"\n" + _block() + "echo COPIED\n", encoding="utf-8", newline="\n")
    return subprocess.run([BASH, str(script), src.as_posix(), dst.as_posix()], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60)


def _w(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def test_runtime_assets_not_copied_and_target_own_preserved(tmp_path):
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    c = kit / ".claude"
    _w(c / "scripts" / "a.py", "kit")
    _w(c / "rules" / "r.md", "kit")
    for rel in ["state/orca.db", "state/request-ledger.json", "context-cache/s.md", "logs/x.log",
                "backups/b.txt", "worktrees/w/f", "other.db", "other.db-wal", "q-shm", "j-wal"]:
        _w(c / rel, "KIT-RUNTIME")
    _w(tgt / ".claude" / "state" / "orca.db", "TARGET-OWN")
    _w(tgt / ".claude" / "context-cache" / "s.md", "TARGET-OWN")
    r = _run(tmp_path, kit, tgt)
    assert r.returncode == 0 and "COPIED" in r.stdout, r.stdout + r.stderr
    t = tgt / ".claude"
    assert (t / "scripts" / "a.py").read_text(encoding="utf-8") == "kit"
    assert (t / "rules" / "r.md").exists()
    assert (t / "state" / "orca.db").read_text(encoding="utf-8") == "TARGET-OWN"
    assert (t / "context-cache" / "s.md").read_text(encoding="utf-8") == "TARGET-OWN"
    for rel in ["state/request-ledger.json", "logs/x.log", "backups/b.txt", "worktrees/w/f",
                "other.db", "other.db-wal", "q-shm", "j-wal"]:
        assert not (t / rel).exists(), rel


def test_copy_failure_fails_install(tmp_path):
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    _w(kit / ".claude" / "scripts" / "a.py", "kit")
    tgt.mkdir()
    (tgt / ".claude").write_text("파일이 폴더 자리를 차지", encoding="utf-8")   # mkdir·압축 풀기 실패
    r = _run(tmp_path, kit, tgt)
    assert r.returncode != 0 and "COPIED" not in r.stdout, r.stdout + r.stderr


def test_target_claude_md_preserved(tmp_path):
    """CLAUDE.md = 대상 고유본 — 이미 있으면 kit 것으로 덮지 않는다 (merge-to-target «고쳤으면 보존» 과 같은 방향)."""
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    _w(kit / ".claude" / "scripts" / "a.py", "kit")
    _w(kit / "CLAUDE.md", "KIT-CLAUDE")
    _w(tgt / "CLAUDE.md", "TARGET-CLAUDE")
    r = _run(tmp_path, kit, tgt)
    assert r.returncode == 0 and "COPIED" in r.stdout, r.stdout + r.stderr
    assert (tgt / "CLAUDE.md").read_text(encoding="utf-8") == "TARGET-CLAUDE"
    assert "[KEEP] CLAUDE.md" in r.stdout


def test_missing_claude_md_copied(tmp_path):
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    _w(kit / ".claude" / "scripts" / "a.py", "kit")
    _w(kit / "CLAUDE.md", "KIT-CLAUDE")
    r = _run(tmp_path, kit, tgt)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tgt / "CLAUDE.md").read_text(encoding="utf-8") == "KIT-CLAUDE"
