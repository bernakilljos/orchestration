"""2026-12-22 R375 4b7ec129 — 실제 kit 로 임시 폴더(시험) 대상에 merge-to-target 을 돌리면
전역 프로젝트 메모리(~/.claude/projects/<임시경로>/memory)에 스타일 프로필·MEMORY.md 를 써서 남겼다.

실측: ~/.claude/projects 26개 중 4개가 임시 대상 메모리 찌꺼기 (scratchpad-4b7ec129-tA · r375-0e64 · r375-t7-baseline · r375-t7-isolated).
같은 종류 소비자(kit 상태 폴더 `_state_on` · 버전 매핑 2574 · 운영 전파 목록 2824)는 이미 임시 대상을 건너뛰는데 메모리만 빠져 있었다.
격리: kit·대상·메모리 모두 tmp_path · 임시 판정만 주입.
"""
import importlib.util
import sys
from pathlib import Path

import pytest

_P = Path(__file__).resolve().parents[1] / "merge-to-target.py"
REL = ".claude/rules/a.md"
PROF = "setup/templates/user_style_profile.md"


def _load():
    spec = importlib.util.spec_from_file_location("merge_to_target_tmpmem", _P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def env(tmp_path, monkeypatch):
    m = _load()
    kit, tgt, mem = tmp_path / "kit", tmp_path / "tgt", tmp_path / "home" / "memory"
    (kit / ".claude" / "rules").mkdir(parents=True)
    (kit / REL).write_text("kit 판\n", encoding="utf-8")
    (kit / PROF).parent.mkdir(parents=True)
    (kit / PROF).write_text("스타일\n", encoding="utf-8")
    (tgt / ".claude" / "state").mkdir(parents=True)
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setenv("KIT_MERGE_WORKTREE", "1")
    monkeypatch.setattr(m, "TREES", [".claude/rules"])
    monkeypatch.setattr(m, "three_way", lambda rel, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda rel, target: False)
    monkeypatch.setattr(m, "proj_memory_dir", lambda t: mem)

    def run(temp_target, temp_kit):
        def is_temp(p):
            p = Path(p)
            return temp_kit if p == kit else (temp_target if p == tgt else False)
        monkeypatch.setattr(m, "_is_temp_target", is_temp)
        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--apply"])
        return m.main()
    return m, tgt, mem, run


def test_real_kit_to_temp_target_does_not_write_global_memory(env, capsys):
    """결함 재현: 실제 kit → 임시 대상 = 전역 메모리 폴더를 만들지 않는다 (대상 안 .claude/state 사본은 그대로)."""
    m, tgt, mem, run = env
    run(temp_target=True, temp_kit=False)
    assert not (mem / "user_style_profile.md").exists()
    assert not (mem / "MEMORY.md").exists()
    assert (tgt / ".claude" / "state" / "user_style_profile.md").read_text(encoding="utf-8") == "스타일\n"
    assert "임시 폴더" in capsys.readouterr().out


def test_real_target_still_writes_memory(env):
    """대조군: 운영 대상(임시 아님)은 지금처럼 메모리 프로필·색인을 쓴다."""
    m, tgt, mem, run = env
    run(temp_target=False, temp_kit=False)
    assert (mem / "user_style_profile.md").read_text(encoding="utf-8") == "스타일\n"
    assert "user_style_profile.md" in (mem / "MEMORY.md").read_text(encoding="utf-8")


def test_temp_kit_to_temp_target_keeps_existing_behavior(env):
    """대조군: kit 도 임시(시험 사본)면 기존 동작 유지 — `_state_on` 과 같은 기준 (기존 47차 시험 계약)."""
    m, tgt, mem, run = env
    run(temp_target=True, temp_kit=True)
    assert (mem / "user_style_profile.md").exists()
