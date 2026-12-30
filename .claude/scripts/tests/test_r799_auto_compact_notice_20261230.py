"""12-30 R799: 자동 compact 안내의 숫자는 실제 적용값에서만 온다 (설정은 80 인데 97% 로 고정 안내하던 것)."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(os.environ.get("KIT97_SRC") or ROOT)          # 역검증: 고치기 전 사본 폴더
PY = SRC / ".claude/hooks/prompt/inject_compact_reminder.py"
SH = SRC / ".claude/hooks/inject-compact-reminder.sh"
CHECK = SRC / "plugins/exec_session_guard/hooks/auto-compact-check.sh"
CASES = [("80", "80% 자동 compact"), ("55", "55% 자동 compact"), (None, "자동 compact"), ("", "자동 compact"), ("abc", "자동 compact"), ("0", "자동 compact"), ("101", "자동 compact")]


def _set(monkeypatch, v):
    monkeypatch.delenv("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", raising=False)
    if v is not None:
        monkeypatch.setenv("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE", v)


@pytest.mark.parametrize("v,want", CASES)
def test_python_notice_uses_effective_value(monkeypatch, v, want):
    _set(monkeypatch, v)
    spec = importlib.util.spec_from_file_location("icr97", PY)
    m = importlib.util.module_from_spec(spec)
    monkeypatch.syspath_prepend(str(ROOT / ".claude/hooks/prompt"))
    spec.loader.exec_module(m)
    assert m._auto_compact() == want


@pytest.mark.skipif(not shutil.which("bash"), reason="bash 없음")
@pytest.mark.parametrize("v,want", CASES)
def test_shell_notice_uses_effective_value(monkeypatch, v, want):
    _set(monkeypatch, v)
    src = CHECK.read_text(encoding="utf-8")
    tail = src[src.index("# 6. stdout"):]                 # 안내를 만드는 끝부분만 실행 (앞부분은 세션 상태를 쓴다)
    r = subprocess.run([shutil.which("bash"), "-c", "TRIGGER=t\n" + tail], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0 and f"({want} 는" in r.stdout


@pytest.mark.parametrize("p", [PY, SH, CHECK], ids=lambda p: p.name)
def test_no_fixed_number_next_to_auto_compact(p):
    shown = "\n".join(ln for ln in p.read_text(encoding="utf-8").splitlines() if not re.match(r"\s*(#|\"\"\"|12-30)", ln))
    assert not re.search(r"\d+% 자동 compact|자동 compact\(\d+%\)", shown)


def test_setting_is_a_number_the_notice_can_show():
    v = json.loads((ROOT / ".claude/settings.json").read_text(encoding="utf-8"))["env"].get("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE")
    assert v is None or 1 <= int(v) <= 100
