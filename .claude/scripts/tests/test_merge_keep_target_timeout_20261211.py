"""전파(merge-to-target)가 대상이 올려 둔 훅 제한을 kit 값으로 낮추지 않는다 (2026-12-11 바로잡기).

사고: 대상이 12-05 훅 취소 사고 뒤 SessionStart·SessionEnd 훅 7개를 20초로 올렸는데, kit 값 10초로 되돌아가 있었다.
"""
import importlib.util
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "merge-to-target.py"


@pytest.fixture(scope="module")
def mtt():
    spec = importlib.util.spec_from_file_location("mtt_timeout", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _settings(timeout):
    hook = {"type": "command", "command": 'bash "$CLAUDE_PROJECT_DIR/.claude/hooks/sample-hook.sh"'}
    if timeout is not None:
        hook["timeout"] = timeout
    return {"hooks": {"SessionStart": [{"hooks": [hook]}]}}


@pytest.mark.parametrize("kit,target,expected", [
    (10, 20, 20),     # 대상이 올린 값 유지 (고치기 전 10)
    (30, 10, 30),     # kit 이 올린 값은 따라간다
    (3, 5, 10),       # 하한 10초
    (3, 20, 20),      # kit 이 하한 미만이어도 대상 값 유지
    (10, None, 10),   # 대상에 값이 없으면 kit 값
])
def test_timeout_is_never_lowered(mtt, kit, target, expected):
    out = mtt.merge_settings(_settings(kit), _settings(target), [])
    assert out["hooks"]["SessionStart"][0]["hooks"][0]["timeout"] == expected
