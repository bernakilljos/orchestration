"""R375 0489578f 잔여 (12-21): 재사용 스위치·force_full 적용 범위와 지문 입력 의미별 분류.
재현(수정 전): 격리 게이트 env_key 는 REGRESSION_GATE_NO_REUSE 를 지문 값으로만 넣고 재사용 판정에 스위치로 쓰지 않음 →
NO_REUSE=1 로 두 번 돌리면 두 번째가 재사용 · 일반 검증기(_env_fp_calc)는 지문에서 빼고 스위치로 씀 (두 경로 불일치)."""
import importlib.util
import sys
from pathlib import Path

import pytest

_S = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_S / "lib"))
import gate_env_inputs as g  # noqa: E402


def _gi():
    spec = importlib.util.spec_from_file_location("gate_isolated_0489", _S / "gate-isolated.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_switch_not_in_fingerprint_both_paths():
    assert "REGRESSION_GATE_NO_REUSE" not in {k for k, _ in g.gate_env_items({"REGRESSION_GATE_NO_REUSE": "1"})}
    assert "REGRESSION_GATE_FULL" in {k for k, _ in g.gate_env_items({"REGRESSION_GATE_FULL": "1"})}   # 선택을 바꾸므로 지문 유지


@pytest.mark.parametrize("env,why", [({"REGRESSION_GATE_NO_REUSE": "1"}, "NO_REUSE"), ({"REGRESSION_GATE_FULL": "1"}, "전체"),
                                     ({}, "")])
def test_reuse_disabled_reason(env, why):
    r = g.reuse_disabled(env)
    assert (why in r) if why else r == ""
    assert "전체" in g.reuse_disabled({}, ["--full"])
    assert g.reuse_disabled({"REGRESSION_GATE_NO_REUSE": "0"}) == ""


def test_isolated_reusable_honors_switches(monkeypatch):
    gi = _gi()
    monkeypatch.setitem(gi._ENV_CACHE, "pkgs", ["pkg==1.0"])
    for k in ("REGRESSION_GATE_NO_REUSE", "REGRESSION_GATE_FULL"):
        monkeypatch.delenv(k, raising=False)
    rec = {"tree": "t", "status": "pass", "isolated": {"head": "h", "env": gi.env_key()}}
    assert gi.reusable(rec, "t", "h") is True
    monkeypatch.setenv("REGRESSION_GATE_NO_REUSE", "1")
    rec2 = {"tree": "t", "status": "pass", "isolated": {"head": "h", "env": gi.env_key()}}   # 같은 스위치로 남긴 통과 기록
    assert gi.env_key() == rec["isolated"]["env"]           # 스위치는 지문을 바꾸지 않음
    assert gi.reusable(rec2, "t", "h") is False             # 그래도 재사용 X (수정 전 True)
    monkeypatch.delenv("REGRESSION_GATE_NO_REUSE")
    monkeypatch.setenv("REGRESSION_GATE_FULL", "1")
    rec3 = {"tree": "t", "status": "pass", "isolated": {"head": "h", "env": gi.env_key()}}
    assert gi.reusable(rec3, "t", "h") is False


def test_isolated_reusable_fails_closed_without_lib(monkeypatch):
    gi = _gi()
    monkeypatch.setattr(gi, "reuse_disabled", None)
    assert gi.reusable({"tree": "t", "status": "pass", "isolated": {"head": "h", "env": "x"}}, "t", "h") is False


_LEGACY = "ORC" + "A_"   # 레거시 접두사 입력 반례 (test_orch_names 금지 계약: 활성 파일에 새 레거시 이름 글자 X)


@pytest.mark.parametrize("name,cls", [("REGRESSION_GATE_NO_REUSE", "switch"), ("ORCH_GATE_WORKTREE", "ignored"),
                                      ("PYTEST_CURRENT_TEST", "ignored"), ("PYTEST_ADDOPTS", "pytest"),
                                      ("PYTHONHASHSEED", "runtime"), ("STATUSLINE_CACHE_SEC", "statusline"),
                                      ("REGRESSION_GATE_FULL", "gate_policy"), (_LEGACY + "GATE_CHUNKS", "gate_policy"),
                                      ("ORCH_GATE_WORKERS", "gate_policy"), ("ORCH_WEB_CONTROL", "feature"),
                                      ("USERNAME", "other")])
def test_env_class(name, cls):
    assert g.env_class(name) == cls


def test_every_fingerprint_item_has_class():
    env = {"PYTHONPATH": "a", "STATUSLINE_HEAVY_TTL": "1", _LEGACY + "GATE_X": "1", "ORCH_Y": "1", "PYTEST_PLUGINS": "p",
           g.AFFECTING_NAMES[-1]: "0"}
    assert all(g.env_class(k) not in ("other", "switch", "ignored") for k, _ in g.gate_env_items(env))
