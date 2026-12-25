"""12-25 검토자 «전파 대상의 게이트 가볍게» (B12).
1) 키트 판정: .claude-plugin + plugins/exec_orch 는 전파 대상에도 복사된다 (IFRS·ICMAI 실측) →
   install-git-hooks.sh 기준(setup/modules 있음 + kit-merge-manifest.json 없음)을 공용 함수 paths.is_kit_repo 로.
2) 시험 틀: 루트에 tests/ 가 없어도 하위 폴더에 대상 자신의 test_*.py 가 하나라도 있으면 설치하지 않는다
   (가상환경·node_modules·.claude·plugins 안은 대상 시험이 아님 — ICMAI 하위 test_*.py 2,535개가 전부 .venv)."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import paths  # noqa: E402
import independent_verifier as iv  # noqa: E402

_spec = importlib.util.spec_from_file_location("mtt_light", ROOT / ".claude" / "scripts" / "merge-to-target.py")
mtt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mtt)


def _w(p: Path, text: str = "x\n") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def _target(tmp: Path, manifest: bool = True) -> Path:
    """전파받은 대상 모양: 키트 표식 두 개는 있고 setup/modules 는 없음."""
    t = tmp / "tgt"
    _w(t / ".claude-plugin" / "plugin.json", "{}")
    _w(t / "plugins" / "exec_orch" / "plugin.json", "{}")
    if manifest:
        _w(t / ".claude" / "state" / "kit-merge-manifest.json", "{}")
    return t


# ── 1 키트 판정 ──
def test_real_kit_is_kit():
    assert paths.is_kit_repo(ROOT) is True


def test_propagated_target_is_not_kit(tmp_path):
    assert paths.is_kit_repo(_target(tmp_path)) is False


def test_target_before_first_merge_is_not_kit(tmp_path):
    """매니페스트가 아직 없어도(첫 전파 전) setup/modules 가 없으면 키트 아님."""
    assert paths.is_kit_repo(_target(tmp_path, manifest=False)) is False


def test_kit_copy_with_manifest_is_not_kit(tmp_path):
    """setup/modules 가 있어도 전파 기록이 있으면 대상 (install-git-hooks.sh 와 같은 기준)."""
    t = _target(tmp_path)
    (t / "setup" / "modules").mkdir(parents=True)
    assert paths.is_kit_repo(t) is False


def test_configured_dirs_target_excludes_kit_tests(tmp_path, monkeypatch):
    t = _target(tmp_path)
    files = [".claude/scripts/tests/test_kit.py", "plugins/exec_orch/tests/test_p.py", "backend/tests/test_lotto.py"]
    for f in files:
        _w(t / f)
    assert iv._configured_test_dirs(t, files) == ["backend/tests"]


# ── 2 시험 틀 설치 조건 ──
def _template_rows(t: Path) -> list:
    rep = []
    mtt._target_test_template(t, False, rep)
    return rep


def test_template_skipped_when_subfolder_has_tests(tmp_path):
    t = _target(tmp_path)
    _w(t / "backend" / "tests" / "test_lotto.py")
    assert _template_rows(t) == []


@pytest.mark.parametrize("junk", [".venv/Lib/site-packages/pkg/tests/test_x.py", "node_modules/a/test_y.py",
                                  ".claude/scripts/tests/test_kit.py", "plugins/exec_orch/tests/test_p.py",
                                  "venv/lib/test_z.py"])
def test_template_still_offered_when_only_foreign_tests(tmp_path, junk):
    t = _target(tmp_path)
    _w(t / junk)
    assert len(_template_rows(t)) == len(mtt.TARGET_TEST_TEMPLATE)
