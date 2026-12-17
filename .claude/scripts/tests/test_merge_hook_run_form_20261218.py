"""전파 병합: 실행 방식(백그라운드·출력 버리기)만 바뀐 같은 훅을 두 번 등록하지 않는다 (2026-12-18).

실측: IFRS·ICMAI 의 SessionStart 에 cleanup-pollution 이 동기·백그라운드로 두 번 등록돼 있었고, 동기 쪽은 10초 제한에 걸렸다.
"""
import importlib.util
import json
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
BASE = 'bash "$CLAUDE_PROJECT_DIR/.claude/scripts/cleanup-sample.sh"'
BG = f"nohup {BASE} >/dev/null 2>&1 &"


@pytest.fixture(scope="module")
def mtt():
    spec = importlib.util.spec_from_file_location("mtt_run_form", KIT / ".claude/scripts/merge-to-target.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cfg(*groups):
    return {"hooks": {"SessionStart": [
        {**({"matcher": m} if m else {}), "hooks": [{"type": "command", "command": c, "timeout": 10} for c in cmds]}
        for m, cmds in groups]}}


def _cmds(cfg):
    return [(g.get("matcher"), h["command"]) for g in cfg["hooks"]["SessionStart"] for h in g["hooks"]]


KIT_CFG = _cfg(("startup|resume|clear", [BG]))


@pytest.mark.parametrize("target", [
    _cfg((None, [BASE])),                                          # 옛 동기 등록만 있음
    _cfg((None, [BASE]), ("startup|resume|clear", [BG])),          # 실제 IFRS·ICMAI 상태 (두 번)
    _cfg(("startup|resume|clear", [BG])),                          # 이미 맞음
    {"hooks": {}},                                                 # 새 대상
])
def test_one_background_registration(mtt, target):
    out = mtt.merge_settings(KIT_CFG, target, [])
    assert _cmds(out) == [("startup|resume|clear", BG)]
    assert mtt.merge_settings(KIT_CFG, out, []) == out             # 다시 돌려도 같음


def test_target_own_hooks_are_kept(mtt):
    own = ['bash "$CLAUDE_PROJECT_DIR/tools/my.sh" >/dev/null 2>&1 &',
           'bash "$CLAUDE_PROJECT_DIR/.claude/scripts/cleanup-sample.sh" --mine',
           "bash -c 'date > \"$CLAUDE_PROJECT_DIR/.claude/beat\"'"]
    out = mtt.merge_settings(KIT_CFG, _cfg((None, own)), [])
    assert [c for _, c in _cmds(out)] == own + [BG]


def test_different_arguments_stay_different(mtt):
    assert mtt.hook_key('bash "x/a.sh" pre') != mtt.hook_key('bash "x/a.sh" post')
    assert mtt.hook_key(BG) == mtt.hook_key(BASE)


def test_delta_shows_the_form_change(mtt):
    before = _cfg(("startup|resume|clear", [BASE]))
    after = mtt.merge_settings(KIT_CFG, before, [])
    assert any("cleanup-sample.sh &" in x for x in mtt._settings_delta(before, after))


def test_real_kit_settings_merge_into_old_copy_without_duplicates(mtt):
    kit = json.loads((KIT / ".claude/settings.json").read_text(encoding="utf-8-sig"))
    old = json.loads(json.dumps(kit))
    old["hooks"]["SessionStart"].insert(0, {"hooks": [
        {"type": "command", "command": 'bash "$CLAUDE_PROJECT_DIR/.claude/scripts/cleanup-pollution.sh"', "timeout": 10}]})
    out = mtt.merge_settings(kit, old, [])
    hits = [c for _, c in _cmds(out) if "cleanup-pollution.sh" in c]
    assert len(hits) == 1 and hits[0].startswith("nohup ")
