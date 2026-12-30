"""정리 2b 절: .claude/ 아래 하위 폴더에 생긴 상태줄 진단 사본 폴더도 정리 (12-25 영역 0 실측).

결함: 2b 절이 `.claude/*` 아래를 통째로 빼고, 허용 파일 이름에 last-statusline*.txt 가 없어
.claude/scripts/.claude(12-04)·.claude/scripts/tests/.claude(12-21) 가 남음.
계약: 진단 사본만 든 중첩 .claude 는 지움 · 다른 파일이 섞이면 남김 · worktrees·backups 안은 대상 아님 · 진짜 .claude/state 그대로.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
import os
SRC = Path(os.environ.get("CLEANUP_SRC") or KIT / ".claude" / "scripts" / "cleanup-pollution.sh")
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="bash 없음")


def _stray(base: Path, extra: str | None = None) -> Path:
    d = base / ".claude" / "state"
    d.mkdir(parents=True)
    (d / "last-statusline.txt").write_text("x", encoding="utf-8")
    (d / "last-statusline-cols.txt").write_text("x", encoding="utf-8")
    if extra:
        (d / extra).write_text("keep", encoding="utf-8")
    return base / ".claude"


@pytest.fixture
def kit(tmp_path):
    k = tmp_path / "kit"
    (k / ".claude" / "scripts").mkdir(parents=True)
    (k / ".claude" / "state").mkdir()
    (k / ".claude" / "logs").mkdir()
    (k / "plugins").mkdir()
    shutil.copy(SRC, k / ".claude" / "scripts" / "cleanup-pollution.sh")
    (k / ".claude" / "state" / "keep.json").write_text("{}", encoding="utf-8")
    return k


def _run(k: Path):
    r = subprocess.run([BASH, str(k / ".claude" / "scripts" / "cleanup-pollution.sh")], cwd=str(k),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    return r


def test_statusline_copy_under_scripts_removed(kit):
    a = _stray(kit / ".claude" / "scripts")
    b = _stray(kit / ".claude" / "scripts" / "tests")
    _run(kit)
    assert not a.exists() and not b.exists()
    assert (kit / ".claude" / "state" / "keep.json").exists()


def test_mixed_folder_kept(kit):
    a = _stray(kit / ".claude" / "scripts", extra="human-note.md")
    _run(kit)
    assert (a / "state" / "human-note.md").exists()


def test_worktrees_and_backups_untouched(kit):
    w = _stray(kit / ".claude" / "worktrees" / "agent-x")
    bk = _stray(kit / ".claude" / "backups" / "old")
    _run(kit)
    assert w.exists() and bk.exists()


def test_vendor_clone_is_not_reported_as_stray(kit):
    """12-31: 플러그인 안내(vendor_voltagent README)대로 받은 저장소 사본의 .claude 를 매번 «남김» 으로 기록하던 것."""
    c = _stray(kit / ".claude" / "state" / "voltagent-clone")
    other = _stray(kit / ".claude" / "state" / "voltagent-clone" / "sub", extra="agent.md")
    _run(kit)
    log = "".join(p.read_text(encoding="utf-8", errors="replace") for p in (kit / ".claude" / "logs").rglob("*") if p.is_file())
    assert c.exists() and other.exists() and "voltagent-clone" not in log


def test_gate_residue_under_wrong_root_removed(kit):
    """12-25: kit 루트 --help/.claude (게이트 표식·잠금·재사용 로그만) = 지움 · 같은 이름에 다른 파일 섞이면 남김."""
    bad = kit / "--help" / ".claude"
    (bad / "state").mkdir(parents=True)
    (bad / "logs").mkdir()
    (bad / "state" / "gate-isolated.lock").write_text("", encoding="utf-8")
    (bad / "state" / "gate-isolated.running.json").write_text("{}", encoding="utf-8")
    (bad / "logs" / "gate-reuse.log").write_text("{}", encoding="utf-8")
    mixed = kit / "-x" / ".claude"
    (mixed / "state").mkdir(parents=True)
    (mixed / "state" / "gate-isolated.lock").write_text("", encoding="utf-8")
    (mixed / "state" / "note.md").write_text("keep", encoding="utf-8")
    _run(kit)
    assert not bad.exists()
    assert (mixed / "state" / "note.md").exists()


def test_round39_powershell_cache_at_root_removed(kit):
    """12-26 결함 점검 영역 0: 루트에서 PowerShell 이 쓴 모듈 분석 캐시(Microsoft/Windows/PowerShell/ModuleAnalysisCache)만 든
    Microsoft/ 는 지운다 · 다른 파일이 섞이면 남긴다."""
    c = kit / "Microsoft" / "Windows" / "PowerShell"
    c.mkdir(parents=True)
    (c / "ModuleAnalysisCache").write_bytes(b"x" * 64)
    _run(kit)
    assert not (kit / "Microsoft").exists()
    c.mkdir(parents=True)
    (c / "ModuleAnalysisCache").write_bytes(b"x")
    (kit / "Microsoft" / "app.cs").write_text("// 프로젝트 파일", encoding="utf-8")
    _run(kit)
    assert (kit / "Microsoft" / "app.cs").exists()
