"""SessionStart 훅을 시작 방식(matcher)으로 나눈다 (2026-12-15 R375 공통 장애 복구).

사고: 대화 요약(compact) 직후 SessionStart 가 matcher 없는 묶음의 bash 훅 27개를 동시에 띄웠다.
게이트가 돌아 RAM 80% 인 상태에서 Git Bash fork 가 실패했다 (cygheap child_copy · Win32 error 299 · 종료 45/66/127).
고침: 문맥을 넣는 훅만 모든 시작 방식에서 돌고, 설치·등록·점검 훅은 'startup|resume|clear' 에서만 돈다.
공식 근거: https://code.claude.com/docs/en/hooks — SessionStart matcher = startup·resume·clear·compact·fork.
"""
import importlib.util
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parents[1] / "merge-to-target.py"
CTX = ("hook-00-init.sh", "load-recent-conversations.sh", "session-start-load-snapshot.sh",
       "resume-last-24h.sh", "session-start-recap.sh", "session-start-replay-standing.sh",
       "notify-changelog-new.sh")


def _runs_on(group, source):
    m = group.get("matcher") or ""
    return not m or re.fullmatch(m, source) is not None


@pytest.mark.parametrize("rel", [".claude/settings.json", "setup/templates/settings.template.json"])
def test_compact_runs_only_context_hooks(rel):
    groups = json.loads((ROOT / rel).read_text(encoding="utf-8"))["hooks"]["SessionStart"]
    on_compact = [h["command"] for g in groups if _runs_on(g, "compact") for h in g["hooks"]]
    assert on_compact, "compact 때 문맥 훅이 하나도 없으면 요약 뒤 이어 갈 정보가 사라진다"
    assert all(any(c in cmd for c in CTX) for cmd in on_compact), on_compact
    assert any("resume-last-24h.sh" in c for c in on_compact)   # 남은 일 재주입은 compact 의 핵심
    on_startup = [h["command"] for g in groups if _runs_on(g, "startup") for h in g["hooks"]]
    assert len(on_startup) >= 20 and len(on_compact) * 3 <= len(on_startup)   # 새 세션은 전부 그대로
    every = [h["command"] for g in groups for h in g["hooks"]]
    assert len(every) == len(set(every)), "훅이 두 묶음에 중복 등록되면 두 번 돈다"


@pytest.fixture(scope="module")
def mtt():
    spec = importlib.util.spec_from_file_location("mtt_compact", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _h(name):
    return {"type": "command", "command": f'bash "$CLAUDE_PROJECT_DIR/.claude/hooks/{name}"'}


def test_merge_narrows_kit_hooks_in_target_and_keeps_target_own(mtt):
    kit = {"hooks": {"SessionStart": [{"hooks": [_h("resume-last-24h.sh")]},
                                      {"matcher": "startup|resume|clear", "hooks": [_h("check-workers.sh")]}]}}
    tgt = {"hooks": {"SessionStart": [{"hooks": [_h("resume-last-24h.sh"), _h("check-workers.sh"),
                                                 _h("target-own.sh")]}]}}
    report = []
    out = mtt.merge_settings(kit, tgt, report)
    groups = out["hooks"]["SessionStart"]
    on_compact = {h["command"].split("/")[-1].rstrip('"') for g in groups if _runs_on(g, "compact") for h in g["hooks"]}
    on_startup = {h["command"].split("/")[-1].rstrip('"') for g in groups if _runs_on(g, "startup") for h in g["hooks"]}
    assert on_compact == {"resume-last-24h.sh", "target-own.sh"}      # 대상 고유 훅은 손대지 않음
    assert on_startup == {"resume-last-24h.sh", "check-workers.sh", "target-own.sh"}
    assert any("시작 방식 한정 1" in r for r in report)
    again = mtt.merge_settings(kit, out, [])                            # 두 번 돌려도 같은 결과
    assert again["hooks"]["SessionStart"] == groups
