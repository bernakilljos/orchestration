"""설계 검증 33차 #4: 설치가 .claude 를 통째로 복사해 키트 전용 규칙(scope: kit)도 대상에 들어갔다 →
target_scope.prune_kit_rules 가 «키트에서 scope: kit 이고 키트 판과 바이트가 같은» 사본만 지운다 · install.sh 가 복사 뒤 부른다.
환경 변수 TS_PATH 로 옛 판 지정 (역검증)."""
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))
_spec = importlib.util.spec_from_file_location("ts_prune", os.environ.get("TS_PATH") or LIB / "target_scope.py")
ts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ts)

KIT_ONLY = b"---\nscope: kit\n---\n# kit only\n"
COMMON = b"# common\n"


def _kit(tmp: Path) -> Path:
    k = tmp / "kit"
    (k / ".claude" / "rules").mkdir(parents=True)
    (k / ".claude" / "rules" / "kit-only.md").write_bytes(KIT_ONLY)
    (k / ".claude" / "rules" / "edited.md").write_bytes(KIT_ONLY)
    (k / ".claude" / "rules" / "common.md").write_bytes(COMMON)
    return k


def test_prune_removes_only_identical_kit_only_copies(tmp_path):
    k, t = _kit(tmp_path), tmp_path / "tgt"
    shutil.copytree(k / ".claude", t / ".claude")
    (t / ".claude" / "rules" / "edited.md").write_bytes(KIT_ONLY + b"- target edit\n")
    (t / ".claude" / "rules" / "own.md").write_bytes(b"---\nscope: kit\n---\n# target own\n")
    assert ts.prune_kit_rules(k, t) == ["kit-only.md"]
    assert sorted(p.name for p in (t / ".claude" / "rules").glob("*.md")) == ["common.md", "edited.md", "own.md"]


def test_prune_never_touches_kit_itself(tmp_path):
    k = _kit(tmp_path)
    assert ts.prune_kit_rules(k, k) == []
    assert (k / ".claude" / "rules" / "kit-only.md").exists()


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("tar") is None, reason="bash/tar 없음")
def test_install_sh_copy_block_prunes_kit_only_rules(tmp_path):
    k, t = _kit(tmp_path), tmp_path / "tgt"
    shutil.copytree(LIB, k / ".claude" / "scripts" / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    s = (ROOT / "install.sh").read_bytes().decode("utf-8").replace("\r\n", "\n")
    blk = s[s.index("# >>> kit-copy"):s.index("# <<< kit-copy")]
    sh = tmp_path / "copy.sh"
    sh.write_text("set -e\nSCRIPT_DIR=\"$1\"\nTARGET=\"$2\"\n" + blk + "echo COPIED\n", encoding="utf-8", newline="\n")
    r = subprocess.run([shutil.which("bash"), str(sh), k.as_posix(), t.as_posix()], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (t / ".claude" / "rules" / "common.md").exists() and not (t / ".claude" / "rules" / "kit-only.md").exists()
