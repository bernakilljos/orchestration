"""설계 검증 33차 #8: hook-00-init 이 전파 대상에도 키트의 «대상 확정 4갈래»(키트 경로 포함)를 주입했다 →
대상에서는 한 줄 «작업 대상 = 이 프로젝트 하나» · 키트 저장소는 종전 그대로. 환경 변수 H00_PATH 로 옛 판 지정 (역검증)."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
H00 = Path(os.environ.get("H00_PATH") or ROOT / "plugins" / "exec_orch" / "hooks" / "hook-00-init.sh")
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="bash 없음")


def _out(proj: Path) -> str:
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj), HOOK00_USE_INIT_BAT="0")
    r = subprocess.run([BASH, str(H00)], cwd=str(proj), env=env, stdin=subprocess.DEVNULL, capture_output=True,
                       timeout=120)
    return r.stdout.decode("utf-8", "replace")


def test_target_gets_one_line_not_kit_four_way(tmp_path):
    (tmp_path / "plugins").mkdir()
    shutil.copytree(ROOT / ".claude" / "scripts" / "lib", tmp_path / ".claude" / "scripts" / "lib",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (tmp_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".claude" / "state" / "kit-merge-manifest.json").write_text(json.dumps({}), encoding="utf-8")
    out = _out(tmp_path)
    assert "4갈래 후보" not in out and "[대상] 작업 대상 = 이 프로젝트 하나" in out, out[-800:]


def test_kit_keeps_four_way():
    assert "4갈래 후보" in _out(ROOT)
