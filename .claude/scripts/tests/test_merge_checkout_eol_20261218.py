"""전파가 Windows 스크립트를 CRLF 로 쓴다 (2026-12-18).

실측: 커밋 스냅샷(LF blob) 바이트를 그대로 써서 주차 13개 · lottoclaude 12개 .bat 이 LF 가 됐다 (kit 체크아웃은 .gitattributes 로 CRLF).
내용이 같으면 «같음» 이라 다시 전파해도 안 고쳐졌다. 격리: kit·대상 모두 tmp_path.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LF, CRLF = b"@echo off\necho kit\n", b"@echo off\r\necho kit\r\n"


@pytest.fixture
def env(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("mtt_eol", KIT / ".claude/scripts/merge-to-target.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    for r in (kit, tgt):
        (r / ".claude" / "scripts").mkdir(parents=True)
    (tgt / ".claude" / "state").mkdir()
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setenv("KIT_MERGE_WORKTREE", "1")
    monkeypatch.setattr(m, "TREES", [".claude/scripts"])
    monkeypatch.setattr(m, "three_way", lambda rel, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda rel, target: False)

    def run(name, kit_bytes, old=None, pin=False, apply=True):
        rel = f".claude/scripts/{name}"
        (kit / rel).write_bytes(kit_bytes)
        if old is not None:
            (tgt / rel).write_bytes(old)
            (tgt / ".claude/state/kit-merge-manifest.json").write_text(json.dumps({rel: m.md5(m.norm(old))}), encoding="utf-8")
        if pin:
            (tgt / ".claude/state/kit-merge-pin.txt").write_text(rel + "\n", encoding="utf-8")
        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--only", rel] + (["--apply"] if apply else []))
        return m.main(), (tgt / rel).read_bytes()
    return run


@pytest.mark.parametrize("name", ["a.bat", "a.CMD", "a.ps1"])
@pytest.mark.parametrize("old", [None, b"@echo off\r\necho old\r\n", LF], ids=["new", "replaced", "same-but-lf"])
def test_windows_scripts_are_written_crlf(env, name, old):
    assert env(name, LF, old) == (0, CRLF)


def test_crlf_source_is_not_doubled_and_bom_kept(env):
    assert env("b.ps1", b"\xef\xbb\xbf" + CRLF)[1] == b"\xef\xbb\xbf" + CRLF


@pytest.mark.parametrize("name", ["a.sh", "a.py"])
def test_other_files_stay_lf(env, name):
    assert env(name, LF) == (0, LF)


def test_utf16_is_left_alone(env):
    raw = "echo\n".encode("utf-16")
    assert env("u.ps1", raw)[1] == raw


def test_dry_run_and_pin_do_not_touch_eol(env):
    assert env("c.bat", LF, LF, apply=False)[1] == LF
    assert env("d.bat", LF, LF, pin=True)[1] == LF
