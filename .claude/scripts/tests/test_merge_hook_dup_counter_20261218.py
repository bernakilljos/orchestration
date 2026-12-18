"""전파 병합 반례 (R375 20261218 반복 검증): 7종 이벤트 중복 개수 · 첫 병합 멱등 · 사용자 지정 로그·경로 보존.

비교기 = Counter((이벤트, hooks 를 뺀 묶음 정렬 JSON, 개별 hook 정렬 JSON)) — 원문 명령을 단언 문구에 남기지 않는다.
"""
import collections
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
EVENTS = ["SessionStart", "PostToolUseFailure", "PreCompact", "SessionEnd", "PostCompact", "SubagentStart", "SubagentStop"]
A = 'bash "$CLAUDE_PROJECT_DIR/.claude/scripts/sample-a.sh"'
B = 'bash "$CLAUDE_PROJECT_DIR/.claude/scripts/sample-b.sh" pre'
BG = f"nohup {A} >/dev/null 2>&1 &"


@pytest.fixture(scope="module")
def mtt():
    spec = importlib.util.spec_from_file_location("mtt_dup_counter", KIT / ".claude/scripts/merge-to-target.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _hook(c):
    return {"type": "command", "command": c, "timeout": 10}


def _cfg(ev, groups):
    return {"hooks": {ev: [{**({"matcher": m} if m else {}), "hooks": [_hook(c) for c in cs]} for m, cs in groups]}}


def counter(cfg):
    return collections.Counter(
        (ev, json.dumps({k: v for k, v in g.items() if k != "hooks"}, sort_keys=True), json.dumps(h, sort_keys=True))
        for ev, gs in (cfg.get("hooks") or {}).items() for g in gs for h in g.get("hooks", []))


def excess(cfg):
    return sum(n - 1 for n in counter(cfg).values() if n > 1)


@pytest.mark.parametrize("ev", EVENTS)
@pytest.mark.parametrize("rep,want", [(1, 0), (2, 2), (3, 4)])
def test_21_combos_excess_and_remerge(mtt, ev, rep, want):
    kit = _cfg(ev, [(None, [A, B])])
    tgt = _cfg(ev, [(None, [A, B] * rep)])
    assert excess(tgt) == want                                       # 독립 대조: 입력 초과 수
    out = mtt.merge_settings(kit, tgt, [])
    assert excess(out) == 0                                          # kit 소유 완전 중복은 기대 개수로
    assert [h["command"] for g in out["hooks"][ev] for h in g["hooks"]] == [A, B]   # 순서 보존·누락/추가 없음
    assert mtt.merge_settings(kit, out, []) == out                   # 재병합 무변경
    delta = [x for x in mtt._settings_delta(tgt, out) if " hook " in x]   # 훅 줄만 (env·permissions 빈 키 추가는 별개) · 개수 변화도 보임
    assert bool(delta) == (want > 0)


def test_first_merge_of_duplicate_kit_group_is_idempotent(mtt):
    kit = _cfg("SessionStart", [("startup", [BG, BG])])
    first = mtt.merge_settings(kit, {"hooks": {}}, [])
    assert sum(len(g["hooks"]) for g in first["hooks"]["SessionStart"]) == 1
    assert mtt.merge_settings(kit, first, []) == first


@pytest.mark.parametrize("tail", [" >> audit.log", " > release.log", " >> audit.log 2>&1 &"])
def test_custom_log_destination_is_kept(mtt, tail):
    kit = _cfg("SessionStart", [("startup", [BG])])
    mine = A + tail
    out = mtt.merge_settings(kit, _cfg("SessionStart", [(None, [mine])]), [])
    cmds = [h["command"] for g in out["hooks"]["SessionStart"] for h in g["hooks"]]
    assert mine in cmds                                              # 사용자 로그 목적지 그대로
    assert BG in cmds                                                # kit 훅은 따로 들어감 (치환 아님)
    assert mtt.merge_settings(kit, out, []) == out


def test_same_name_other_local_path_is_separate(mtt):
    kit = _cfg("SessionStart", [("startup", [BG])])
    mine = 'bash "$CLAUDE_PROJECT_DIR/tools/sample-a.sh"'
    tgt = _cfg("SessionStart", [("resume", [mine])])
    rep = []
    out = mtt.merge_settings(kit, tgt, rep)
    got = {(g.get("matcher"), h["command"]) for g in out["hooks"]["SessionStart"] for h in g["hooks"]}
    assert ("resume", mine) in got and ("startup", BG) in got        # 로컬 matcher 불변 · kit 훅 추가
    assert any("충돌" in r or "다른 경로" in r for r in rep)
    assert mtt.hook_key(mine) != mtt.hook_key(A)


def test_three_differences_are_distinguished(mtt):
    base = mtt.hook_key(A)
    assert mtt.hook_key(A + " --x") != base                          # 인자
    assert mtt.hook_key(A + " >> a.log") != base                     # 로그 목적지
    assert mtt.hook_key('bash "$CLAUDE_PROJECT_DIR/tools/sample-a.sh"') != base   # 경로
    assert mtt.hook_key(A + " >/dev/null 2>&1 &") == base            # 실행 방식은 같음
    assert mtt.hook_key('bash ".claude/hooks/sample-a.sh"') == mtt.hook_key('bash "plugins/x/hooks/sample-a.sh"')  # kit 소유 폴더끼리 동일


def test_different_timeout_duplicates_are_not_collapsed(mtt):
    kit = _cfg("SessionStart", [(None, [A])])
    tgt = {"hooks": {"SessionStart": [{"hooks": [_hook(A), {**_hook(A), "timeout": 99}]}]}}
    out = mtt.merge_settings(kit, tgt, [])
    assert sum(len(g["hooks"]) for g in out["hooks"]["SessionStart"]) == 2   # JSON 이 다르면 완전 중복 아님


def test_tmp_target_dry_apply_reapply_rollback_and_untouched(mtt, tmp_path):
    """격리 대상 폴더: dry-run 무변경 → 적용 → 재적용 무변경 → 백업으로 되돌림 · 비대상 설정 불변."""
    kit_p = KIT / ".claude/scripts/merge-to-target.py"
    tgt = tmp_path / "proj"
    (tgt / ".claude").mkdir(parents=True)
    sp = tgt / ".claude/settings.json"
    other = tgt / ".claude/other.json"
    other.write_text('{"keep": 1}', encoding="utf-8")
    kit_cfg = json.loads((KIT / ".claude/settings.json").read_text(encoding="utf-8-sig"))
    ev = "SessionStart"
    first = kit_cfg["hooks"][ev][0]["hooks"][0]["command"]
    tgt_cfg = {"hooks": {ev: [{"hooks": [_hook(first)] * 2 + [_hook(first + " >> mine.log")]}]}}
    sp.write_text(json.dumps(tgt_cfg), encoding="utf-8")
    raw0 = sp.read_bytes()
    report = []
    backup = tmp_path / "bk"
    backup.mkdir()
    assert mtt._merge_settings_file(tgt, backup, False, report) in (True, False)
    assert sp.read_bytes() == raw0                                   # dry-run 무변경
    mtt._merge_settings_file(tgt, backup, True, report)
    after = sp.read_bytes()
    assert after != raw0
    cmds = [h["command"] for g in json.loads(after)["hooks"][ev] for h in g["hooks"]]
    assert cmds.count(first) == 1 and first + " >> mine.log" in cmds  # 완전 중복만 줄고 사용자 로그 훅 보존
    mtt._merge_settings_file(tgt, tmp_path / "bk2", True, [])
    assert sp.read_bytes() == after                                  # 재적용 무변경
    assert (backup / ".claude/settings.json").read_bytes() == raw0   # 백업 = 원본 → 되돌림 가능
    sp.write_bytes((backup / ".claude/settings.json").read_bytes())
    assert sp.read_bytes() == raw0 and other.read_text(encoding="utf-8") == '{"keep": 1}'


def test_both_call_paths_use_same_merge_settings():
    src = (KIT / ".claude/scripts/merge-to-target.py").read_text(encoding="utf-8")
    assert src.count("_merge_settings_file(") >= 3                    # 정의 + --only·일반 두 호출 경로
    assert "merge_settings(kit_s, tgt_s, report)" in src
