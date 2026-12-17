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


def test_long_path_failure_names_the_cause():
    """12-17 실측(a56dc4a2): 깊은 대상 폴더에서 전파가 «지정된 경로를 찾을 수 없음» 으로만 멈춰 원인을 알 수 없었다."""
    import importlib.util as _u
    import os as _os
    from pathlib import Path as _P
    sp = _u.spec_from_file_location("mtt_long", _P(__file__).resolve().parents[1] / "merge-to-target.py")
    m = _u.module_from_spec(sp)
    sp.loader.exec_module(m)
    long_e = FileNotFoundError(2, "x", "C:/" + "a" * 260)
    assert ("260" in m._long_path_cause(long_e)) is (_os.name == "nt")
    assert m._long_path_cause(FileNotFoundError(2, "x", "C:/short")) == ""
    assert m._long_path_cause(ValueError("x")) == ""
