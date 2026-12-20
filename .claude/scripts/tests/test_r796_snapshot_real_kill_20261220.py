"""R796(Q06 Durable Execution) 공백 1: session-snapshot-save 저장 중 실제 프로세스 강제 종료 복구.

기존 test_durable_residual_20261218::test_3 은 예외 주입(OSError) 이라 except 정리 코드가 실행된다.
실제 강제 종료(os._exit)는 정리 코드가 돌지 않으므로 따로 확인한다.
  1) 정본 교체(os.replace) 직전 죽음 → 이전 스냅샷 그대로 · 남은 임시 파일은 «.md» 가 아니라 재개 주입·백업 정리 대상 밖
  2) 다음 실행이 정상 저장 · 백업 7개 상한 정리가 남은 임시 파일을 백업으로 오인해 지우거나 세지 않음
  3) 남은 임시 파일은 cleanup-pollution 3절(3일+ *.tmp · context-cache 는 제외 경로 아님)이 맡음 — 규칙 존재 확인
"""
import os
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
SCRIPT = SCRIPTS / "session-snapshot-save.py"

_CHILD = (
    "import importlib.util, os, sys\n"
    "from pathlib import Path\n"
    "spec = importlib.util.spec_from_file_location('snap', sys.argv[1])\n"
    "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
    "m.CACHE = Path(sys.argv[2]); m.SNAPSHOT = m.CACHE / 'session-snapshot.md'\n"
    "m._run = lambda cmd: '(시험)'\n"
    "if sys.argv[3] == 'die':\n"
    "    real = os.replace\n"
    "    def die(a, b):\n"
    "        if str(b) == str(m.SNAPSHOT):\n"
    "            os._exit(9)\n"
    "        return real(a, b)\n"
    "    m.os.replace = die\n"
    "m.main()\n"
)


def _child(cache: Path, mode: str):
    return subprocess.run([sys.executable, "-X", "utf8", "-c", _CHILD, str(SCRIPT), str(cache), mode],
                          capture_output=True, text=True, timeout=120)


def test_killed_before_replace_keeps_previous_snapshot_and_next_run_recovers(tmp_path):
    cache = tmp_path / "context-cache"
    cache.mkdir()
    r0 = _child(cache, "ok")
    assert r0.returncode == 0, r0.stderr
    snap = cache / "session-snapshot.md"
    before = snap.read_bytes()
    assert before.startswith("# 세션 스냅샷".encode("utf-8"))

    r = _child(cache, "die")
    assert r.returncode == 9, r.stderr                                   # 실제 강제 종료 (정리 코드 실행 X)
    assert snap.read_bytes() == before                                    # 이전 스냅샷 그대로
    orphans = list(cache.glob("session-snapshot.md.*.tmp"))
    assert len(orphans) == 1 and orphans[0].stat().st_size > 0            # 죽은 프로세스의 임시 파일이 남음
    assert not any(p.suffix == ".md" for p in orphans)                    # 재개 주입·백업 glob(*.md) 대상 아님

    r2 = _child(cache, "ok")
    assert r2.returncode == 0, r2.stderr
    assert snap.read_bytes().startswith("# 세션 스냅샷".encode("utf-8"))
    assert orphans[0].exists()                                            # 백업 정리가 임시 파일을 지우지 않음


def test_backup_prune_ignores_orphan_tmp(tmp_path):
    cache = tmp_path / "context-cache"
    cache.mkdir()
    for i in range(9):
        (cache / f"session-snapshot-20260101_00000{i}.md").write_text("old", encoding="utf-8")
    orphan = cache / "session-snapshot.md.99999.tmp"
    orphan.write_text("반쪽", encoding="utf-8")
    r = _child(cache, "ok")
    assert r.returncode == 0, r.stderr
    backups = sorted(cache.glob("session-snapshot-*.md"))
    assert len(backups) == 7                                              # 상한 7 · 임시 파일은 세지 않음
    assert orphan.exists()


def test_orphan_tmp_has_cleanup_owner():
    """남은 임시 파일 정리 주체: cleanup-pollution.sh 3절 — *.tmp · 3일+ · context-cache 는 제외 경로에 없음."""
    src = (SCRIPTS / "cleanup-pollution.sh").read_text(encoding="utf-8")
    sec = src[src.index("# 3. 3일+ 임시 파일"):]
    sec = sec[: sec.index("done") + 4]
    assert '-name "*.tmp"' in sec and "DAYS=3" in sec
    assert "context-cache" not in sec                                     # 제외 목록에 없음 → 정리 대상
