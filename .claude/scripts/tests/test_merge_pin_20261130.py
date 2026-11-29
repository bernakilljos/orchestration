"""2026-11-30 — 대상 고정 목록(kit-merge-pin.txt) 이 있는 파일은 kit 소유로 잡혀도 덮지 않는다.

사고: lottoclaude 가 kit 판 시험 2개를 HEAD 판으로 되돌려도, 그 HEAD 판이 kit 옛 커밋과 같아 kit 소유로 판정돼
전파마다 다시 덮였다 (11-29 20:48 · 11-30 01:42·02:02·03:22). 격리: kit·대상 모두 tmp_path.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

_P = Path(__file__).resolve().parents[1] / "merge-to-target.py"
REL = ".claude/rules/a.md"


def _load():
    spec = importlib.util.spec_from_file_location("merge_to_target_pin", _P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def env(tmp_path, monkeypatch):
    m = _load()
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    (kit / ".claude" / "rules").mkdir(parents=True)
    (kit / REL).write_text("kit 새 판\n", encoding="utf-8")
    (tgt / ".claude" / "rules").mkdir(parents=True)
    (tgt / ".claude" / "state").mkdir(parents=True)
    (tgt / REL).write_text("kit 옛 판 (대상이 되돌림)\n", encoding="utf-8")
    # 대상 내용을 이 도구가 쓴 것으로 기록 = kit 소유 판정 (사고 조건)
    (tgt / ".claude" / "state" / "kit-merge-manifest.json").write_text(
        json.dumps({REL: m.md5(m.norm((tgt / REL).read_bytes()))}), encoding="utf-8")
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setattr(m, "TREES", [".claude/rules"])
    monkeypatch.setattr(m, "three_way", lambda rel, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda rel, target: False)

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--only", REL, *extra])
        return m.main()
    return m, tgt, run


def test_without_pin_owned_file_is_overwritten(env):
    """기준선: 고정이 없으면 kit 소유 파일은 kit 판으로 바뀐다 (사고 재현)."""
    m, tgt, run = env
    assert run("--apply") == 0
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 새 판\n"


def test_pinned_file_is_kept_and_reported(env, capsys):
    m, tgt, run = env
    (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(
        "# 대상 고정\n" + REL.replace("/", "\\") + "   # 백슬래시도 같은 경로\n\n", encoding="utf-8-sig")
    assert run("--apply") == 1                       # 불일치를 성공으로 숨기지 않음
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"
    assert "pinned" in capsys.readouterr().out


def test_pin_missing_file_still_copied(env):
    """고정은 있는 파일을 지키는 것 — 대상에 없으면 종전대로 새로 넣는다."""
    m, tgt, run = env
    (tgt / REL).unlink()
    (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(REL + "\n", encoding="utf-8")
    assert run("--apply") == 0
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 새 판\n"


def test_read_pins_bad_file_is_empty(tmp_path):
    m = _load()
    assert m._read_pins(tmp_path) == set()
