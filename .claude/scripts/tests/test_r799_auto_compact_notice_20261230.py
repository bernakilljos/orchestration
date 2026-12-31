"""12-30 R799: 자동 compact 안내의 숫자는 실제 적용값에서만 온다 (설정은 80 인데 97% 로 고정 안내하던 것)."""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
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


@pytest.mark.skipif(not shutil.which("bash"), reason="bash 없음")
def test_usage_is_measured_on_the_calling_session(tmp_path, monkeypatch):
    """12-31 설계 검증: 훅이 transcript_path 를 넘기지 않아, 동시에 도는 다른 세션의 사용률로 기록했다."""
    monkeypatch.delenv("CLAUDE_TRANSCRIPT_PATH", raising=False)
    own = tmp_path / "내 세션.jsonl"
    own.write_text("{}\n", encoding="utf-8")
    probe = tmp_path / ".claude" / "scripts" / "context-usage-pct.py"
    probe.parent.mkdir(parents=True)
    (tmp_path / "plugins").mkdir()                        # 없으면 훅이 바로 끝난다
    probe.write_text("import os, pathlib\npathlib.Path(__file__).with_name('seen.txt').write_text("
                     "os.environ.get('CLAUDE_TRANSCRIPT_PATH', ''), encoding='utf-8')\nprint(0)\n", encoding="utf-8")
    subprocess.run([shutil.which("bash"), str(CHECK)], input=json.dumps({"session_id": "s1", "transcript_path": str(own)}),
                   text=True, encoding="utf-8", timeout=60, env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)})
    assert (probe.parent / "seen.txt").read_text(encoding="utf-8") == str(own)


@pytest.mark.parametrize("kind", ["py", "sh"])
def test_rules_reminder_counts_each_session(tmp_path, kind):
    """12-31 설계 검증: 폴더 이름에 «_» 가 있으면 세션을 못 찾아 모든 세션이 unknown.prompts 하나를 같이 셌다."""
    root = tmp_path / "my_kit"
    (root / "plugins").mkdir(parents=True)
    hooks = SRC / ".claude" / "hooks"
    if kind == "sh":
        if not shutil.which("bash"):
            pytest.skip("bash 없음")
        cmd = [shutil.which("bash"), str(hooks / "periodic-rules-reminder.sh")]
    else:
        code = ("import sys; sys.path[:0] = [r'%s', r'%s']; import _common, periodic_rules_reminder as p; "
                "p.run(_common.Ctx(sys.stdin.read()))" % (hooks / "prompt", ROOT / ".claude/hooks/prompt"))
        cmd = [sys.executable, "-B", "-X", "utf8", "-c", code]
    for sid in ("aaa-1", "bbb-2", "aaa-1"):
        subprocess.run(cmd, input=json.dumps({"session_id": sid, "prompt": "안녕"}), text=True, encoding="utf-8", timeout=60,
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(root)}, check=True)
    turns = root / ".claude" / "state" / "session-turns.d"
    assert {p.name: p.read_text(encoding="utf-8").strip() for p in turns.glob("*.prompts")} == {"aaa-1.prompts": "2", "bbb-2.prompts": "1"}


@pytest.mark.skipif(not shutil.which("bash"), reason="bash 없음")
def test_clear_is_suggested_only_after_the_save_is_confirmed():
    """01-01 R799 지시: 저장이 확인된 때만 clear 를 권한다 (작업이 끝났는지만 조건으로 적던 것)."""
    src = CHECK.read_text(encoding="utf-8")
    r = subprocess.run([shutil.which("bash"), "-c", "TRIGGER=t\n" + src[src.index("# 6. stdout"):]], capture_output=True, text=True, encoding="utf-8", timeout=60)
    line = next(ln for ln in r.stdout.splitlines() if "/clear 해도 됩니다" in ln)
    assert "저장" in line.split("/clear 해도 됩니다")[0] and "권하지 않는다" in line


@pytest.mark.parametrize("p", [PY, SH], ids=lambda p: p.name)
def test_safe_verdict_also_asks_for_the_saved_handoff(p):
    """01-01 R799 지시: 미커밋 0 만 보고 «clear 해도 안전» 이라고 했다."""
    line = next(ln for ln in p.read_text(encoding="utf-8").splitlines() if "/clear 해도 안전 (" in ln)
    assert "인계 저장" in line
