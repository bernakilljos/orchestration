"""12-25 승인 관문 오탐: 값 인자 없는 읽기 «git config core.hooksPath» 가 «core.hooksPath 변경» 으로 승인 요청(appr-c0372071c3ad).

원인: approval-gate.py:127 은 --get 만 읽기로 보고, 값 없이 이름만 주는 git 의 기본 읽기 꼴을 변경으로 셈.
계약: 값 인자를 주거나(설정) --unset·--replace-all·--add 류(제거·변경) = 승인 대상 그대로 · 값 없는 이름 조회·--get*·리다이렉션만 있는 조회 = 통과.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("ag_hookspath_probe", ROOT / ".claude" / "scripts" / "approval-gate.py")
AG = importlib.util.module_from_spec(spec)
sys.modules["ag_hookspath_probe"] = AG
spec.loader.exec_module(AG)

_K = "core." + "hooksPath"


@pytest.mark.parametrize("tail", [
    "",
    " 2>/dev/null",
    "; ls .git/hooks",
])
def test_reading_hookspath_passes(tail):
    cmd = "git config " + _K + tail
    assert AG.detect_risk(cmd) is None, cmd


@pytest.mark.parametrize("cmd", [
    "git config --get-all " + _K,
    "git config --show-origin --get " + _K,
    "git config get " + _K,
    "git config --list",
])
def test_get_forms_pass(cmd):
    assert AG.detect_risk(cmd) is None, cmd


@pytest.mark.parametrize("cmd", [
    "git config " + _K + " /dev/null",
    "git config --global " + _K + " x",
    "git config --local " + _K + " ''",
    "git config --unset " + _K,
    "git config --unset-all " + _K,
    "git config --replace-all " + _K + " y",
    "git config " + _K + " --unset",
    "git -c " + _K + "=/nowhere pull",
    "git config unset " + _K,                 # git 2.46+ 하위 명령 꼴 (같은 날 설계 검증 반례)
    "git config unset --all " + _K,
    "git config set " + _K + " x",
    "git config " + _K + " -- /x",
])
def test_changing_hookspath_still_needs_approval(cmd):
    r = AG.detect_risk(cmd)
    assert r is not None and r["category"] == "system", (cmd, r)
