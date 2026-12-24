"""R375@4e032ad0 반례: kit 에서 지운 빈 자리표시 훅(command == "true" + _disabled_command)이 전파 대상에 영원히 남던 결함.

12-23 실측: IFRS·ICMAI settings.json 에 SessionStart 1 · PostToolUse 3 개가 남음 · 미리보기 «대체로 제거 0».
원인(12-25 코드 확인): _retire 는 command 의 스크립트 파일명 또는 확장자 없는 표식의 부분 문자열로만 고른다 →
command 가 "true" 뿐인 자리표시는 지울 길이 없고, "true" 를 표식으로 넣으면 `… || true` 같은 정상 훅까지 지운다.
수정: spec 의 disabled_placeholders = 파일명 목록 · command 가 정확히 "true" 이고 _disabled_command 의 파일명이 목록에 있을 때만 제거.
"""
import importlib.util
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIVE_TRUE = 'bash "$CLAUDE_PROJECT_DIR/.claude/scripts/live.sh" || true'


@pytest.fixture()
def mtt():
    spec = importlib.util.spec_from_file_location("mtt_retire_placeholder", KIT / ".claude/scripts/merge-to-target.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _ph(script):
    return {"type": "command", "command": "true", "_disabled_command": f'bash "$CLAUDE_PROJECT_DIR/plugins/x/hooks/{script}"'}


def _tgt():
    return {"hooks": {
        "PostToolUse": [{"matcher": "Edit|Write", "hooks": [
            _ph("post-edit-test-gen.sh"), _ph("keep-me.sh"),
            {"type": "command", "command": LIVE_TRUE},
            {"type": "command", "command": "true"},          # _disabled_command 없는 자리표시 = 출처 불명 → 남김
        ]}],
    }}


RETIRED = {"PostToolUse": [{"replaced_by": "", "hooks": [], "disabled_placeholders": ["post-edit-test-gen.sh"]}]}


def _cmds(out):
    return [(h["command"], h.get("_disabled_command", "")) for g in out["hooks"]["PostToolUse"] for h in g["hooks"]]


def test_listed_placeholder_removed_others_kept(mtt, monkeypatch):
    monkeypatch.setattr(mtt, "_kit_json", lambda rel: RETIRED if rel.endswith("retired-hooks.json") else {})
    report = []
    out = mtt.merge_settings({"hooks": {}}, _tgt(), report)
    cmds = _cmds(out)
    assert not any("post-edit-test-gen.sh" in d for _, d in cmds)     # 목록에 있는 자리표시만 제거
    assert any("keep-me.sh" in d for _, d in cmds)                     # 목록 밖 자리표시 보존
    assert (LIVE_TRUE, "") in cmds                                     # 반례: «|| true» 정상 훅 보존
    assert ("true", "") in cmds                                        # 출처 없는 자리표시 보존
    assert "settings.hooks 대체로 제거 1" in report


def test_remerge_idempotent(mtt, monkeypatch):
    monkeypatch.setattr(mtt, "_kit_json", lambda rel: RETIRED if rel.endswith("retired-hooks.json") else {})
    once = mtt.merge_settings({"hooks": {}}, _tgt(), [])
    report = []
    assert mtt.merge_settings({"hooks": {}}, once, report) == once
    assert "settings.hooks 대체로 제거 0" in report


def test_real_retired_json_lists_the_four_placeholders():
    import json
    d = json.loads((KIT / ".claude/scripts/retired-hooks.json").read_text(encoding="utf-8"))
    got = {(ev, f) for ev, v in d.items() if not ev.startswith("_")
           for s in (v if isinstance(v, list) else [v]) for f in s.get("disabled_placeholders", [])}
    assert got == {("SessionStart", "install-sec-tools.sh"), ("PostToolUse", "post-edit-test-gen.sh"),
                   ("PostToolUse", "post-sec-doc.sh"), ("PostToolUse", "post-test-sec-scan.sh")}
