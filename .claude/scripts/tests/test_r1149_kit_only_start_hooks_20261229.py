"""R1149 항목 5: 키트에서만 필요한 시작 훅 11개는 전파 대상에서 돌지 않는다. 안전 훅과 대상이 만든 훅은 그대로다."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIST = json.loads((KIT / ".claude/scripts/kit-only-hooks.json").read_text(encoding="utf-8"))
SETTINGS = json.loads((KIT / ".claude/settings.json").read_text(encoding="utf-8"))


@pytest.fixture()
def mtt(monkeypatch):
    spec = importlib.util.spec_from_file_location("mtt_kit_only", KIT / ".claude/scripts/merge-to-target.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "_kit_json", lambda rel: json.loads((KIT / rel).read_text(encoding="utf-8-sig")) if (KIT / rel).is_file() else {})
    return m


def _cmds(s, ev="SessionStart"):
    return [h["command"] for m in s["hooks"].get(ev) or [] for h in m["hooks"]]


def _only(cmds):
    return [c for c in cmds if any(n in c for n in LIST["SessionStart"])]


def test_every_listed_name_is_a_registered_start_hook_of_the_kit():
    cmds = _cmds(SETTINGS)
    assert [n for n in LIST["SessionStart"] if sum(n in c for c in cmds) != 1] == [] and set(LIST) == {"_설명", "SessionStart"}


def test_new_target_gets_only_the_needed_start_hooks(mtt):
    out = mtt.merge_settings(SETTINGS, {}, [])
    assert (_only(_cmds(out)), len(_cmds(SETTINGS)) - len(_cmds(out))) == ([], len(LIST["SessionStart"]))
    for ev in SETTINGS["hooks"]:
        if ev != "SessionStart":
            assert _cmds(out, ev) == _cmds(SETTINGS, ev)      # 막는 훅은 하나도 빠지지 않는다


def test_existing_target_loses_them_once_and_keeps_its_own(mtt):
    tgt = copy.deepcopy(SETTINGS)
    own = [f'bash "$CLAUDE_PROJECT_DIR/{d}/check-workers.sh"' for d in ("tools", ".claude/mine", "plugins/mine/hooks")]      # 대상이 만든 같은 이름의 훅
    tgt["hooks"]["SessionStart"].append({"hooks": [{"type": "command", "command": c} for c in own]})
    report = []
    out = mtt.merge_settings(SETTINGS, tgt, report)
    assert (_only(_cmds(out)), f"settings.hooks 키트 전용 제외 {len(LIST['SessionStart'])}" in report) == (own, True)
    again = []
    assert mtt.merge_settings(SETTINGS, out, again) == out and "settings.hooks 키트 전용 제외 0" in again


def test_without_the_list_everything_is_merged_as_before(mtt, monkeypatch):
    monkeypatch.setattr(mtt, "_kit_json", lambda rel: {})
    assert len(_cmds(mtt.merge_settings(SETTINGS, {}, []))) == len(_cmds(SETTINGS))
