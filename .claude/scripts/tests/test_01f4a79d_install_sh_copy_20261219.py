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


# ── 12-19 부분 판정 보완: setup/modules/01-core.bat 도 같은 규칙 (종전 copy /Y 로 대상 CLAUDE.md 덮음) ──
_CORE = ROOT / "setup" / "modules" / "01-core.bat"


def _core_claude_md(tmp_path, target_has: bool):
    import sys as _sys
    if _sys.platform != "win32":
        pytest.skip("Windows 전용 배치")
    s = _CORE.read_bytes().decode("utf-8").replace("\r\n", "\n")
    blk = s[s.index("rem >>> claude-md"):s.index("rem <<< claude-md")]
    kit, dst = tmp_path / "kit", tmp_path / "dst"
    kit.mkdir(); dst.mkdir()
    (kit / "CLAUDE.md").write_text("KIT-VERSION", encoding="utf-8")
    if target_has:
        (dst / "CLAUDE.md").write_bytes(b"TARGET-OWN\r\n\xea\xb3\xa0\xec\x9c\xa0")
    bat = tmp_path / "core-claude.bat"
    bat.write_bytes(("@echo off\nsetlocal enabledelayedexpansion\n"
                     f'set "SCRIPT_DIR={kit}\\"\nset "TARGET={dst}"\n{blk}\necho DONE\nexit /b 0\n').replace("\n", "\r\n").encode("utf-8"))
    r = subprocess.run(f'cmd /d /c call "{bat}"', capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout.decode("utf-8", "replace"), dst / "CLAUDE.md"


def test_core_bat_preserves_target_claude_md(tmp_path):
    rc, out, f = _core_claude_md(tmp_path, target_has=True)
    assert rc == 0 and "[KEEP] CLAUDE.md" in out and f.read_bytes() == b"TARGET-OWN\r\n\xea\xb3\xa0\xec\x9c\xa0", out


def test_core_bat_copies_missing_claude_md_without_keep_line(tmp_path):
    rc, out, f = _core_claude_md(tmp_path, target_has=False)
    assert rc == 0 and f.read_text(encoding="utf-8") == "KIT-VERSION" and "[KEEP]" not in out and "DONE" in out, out


def test_core_bat_has_no_unconditional_overwrite():
    s = _CORE.read_text(encoding="utf-8", errors="replace")
    assert not [ln for ln in s.splitlines() if "CLAUDE.md" in ln and "copy /Y" in ln and "if not exist" not in ln
                and not ln.startswith(" ")], "조건 없는 CLAUDE.md 덮어쓰기 남음"


# ── 12-26 R1149 항목 4: 새 대상에는 대상 전용 짧은 템플릿 (setup/templates/target-CLAUDE.md) ──
def test_install_sh_new_target_gets_target_template(tmp_path):
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    _w(kit / ".claude" / "scripts" / "a.py", "kit")
    _w(kit / "CLAUDE.md", "KIT-CLAUDE")
    _w(kit / "setup" / "templates" / "target-CLAUDE.md", "TARGET-TEMPLATE")
    r = _run(tmp_path, kit, tgt)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tgt / "CLAUDE.md").read_text(encoding="utf-8") == "TARGET-TEMPLATE"


def test_core_bat_new_target_gets_target_template(tmp_path):
    import sys as _sys
    if _sys.platform != "win32":
        pytest.skip("Windows 전용 배치")
    s = _CORE.read_bytes().decode("utf-8").replace("\r\n", "\n")
    blk = s[s.index("rem >>> claude-md"):s.index("rem <<< claude-md")]
    kit, dst = tmp_path / "kit", tmp_path / "dst"
    (kit / "setup" / "templates").mkdir(parents=True); dst.mkdir()
    (kit / "CLAUDE.md").write_text("KIT-VERSION", encoding="utf-8")
    (kit / "setup" / "templates" / "target-CLAUDE.md").write_text("TARGET-TEMPLATE", encoding="utf-8")
    bat = tmp_path / "core-claude.bat"
    bat.write_bytes(("@echo off\nsetlocal enabledelayedexpansion\n"
                     f'set "SCRIPT_DIR={kit}\\"\nset "TARGET={dst}"\n{blk}\necho DONE\nexit /b 0\n').replace("\n", "\r\n").encode("utf-8"))
    r = subprocess.run(f'cmd /d /c call "{bat}"', capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    assert r.returncode == 0 and (dst / "CLAUDE.md").read_text(encoding="utf-8") == "TARGET-TEMPLATE", r.stdout.decode("utf-8", "replace")
