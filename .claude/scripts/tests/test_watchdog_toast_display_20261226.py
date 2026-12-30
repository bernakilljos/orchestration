"""12-26 R375 0e8bed1d 잔여 «사용자 표시 문구 전수 대조»: external-watchdog 알림 제목이 옛 이름 «Orca» 고정이었다.
제목은 명칭 정본(orch_names.DISPLAY)을 따라야 하고, 정본을 못 읽어도 옛 이름이 나오면 안 된다."""
import builtins
import re
import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]


def _load():
    spec = importlib.util.spec_from_file_location("external_watchdog_t", SCRIPTS / "external-watchdog.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_toast_title_follows_display_name():
    import sys
    sys.path.insert(0, str(SCRIPTS / "lib"))
    from orch_names import DISPLAY
    assert _load().toast_title("경고") == "Claude %s 경고" % DISPLAY


def test_toast_title_without_resolver_is_orch(monkeypatch, capsys, tmp_path):
    mod = _load()
    real = builtins.__import__

    def deny(name, *a, **k):
        if name == "orch_names":
            raise ImportError("시험: 정본 없음")
        return real(name, *a, **k)

    monkeypatch.delitem(__import__("sys").modules, "orch_names", raising=False)
    monkeypatch.setattr(builtins, "__import__", deny)
    assert mod.toast_title("경고", tmp_path) == "Claude ORCH 경고"
    assert "명칭 정본 불러오기 실패" in capsys.readouterr().err
    assert "명칭 정본 불러오기 실패" in (tmp_path / mod.LOG_FILE).read_text(encoding="utf-8")   # 예약 작업 실행에서도 남음


def test_no_legacy_display_literal_in_script():
    src = (SCRIPTS / "external-watchdog.py").read_text(encoding="utf-8")
    assert [ln for ln in src.splitlines() if re.search(r"""["']Claude Orca""", ln)] == []


def test_no_legacy_display_name_in_script_titles():
    """화면에 보이는 줄(title·echo·Write-Host·알림)에 옛 표시명 «Orca» 단어가 없어야 한다 (기능 이름 Orca-auto·물리 이름은 제외)."""
    import subprocess
    root = SCRIPTS.parents[1]
    files = subprocess.run(["git", "ls-files", ".claude/scripts", "setup", "install.bat"], cwd=str(root),
                           capture_output=True, text=True, encoding="utf-8").stdout.split()
    rx = re.compile(r"""^\s*(?i:@?title|echo|Write-Host)\b.*\bOrca\b(?!-auto)|["']Claude Orca""", re.M)   # 대문자 표시명만 (orca-dispatch 같은 소문자 물리 이름 제외)
    hits = []
    for f in files:
        if "/tests/" in f or not f.endswith((".bat", ".cmd", ".sh", ".ps1", ".py")):
            continue
        try:
            text = (root / f).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        hits += ["%s: %s" % (f, m.group(0).strip()) for m in rx.finditer(text)]
    assert hits == []


def test_hang_toast_body_is_korean(monkeypatch, tmp_path):
    """12-26 설계 검증 4차 D7: 멈춤 의심 알림 본문은 한글 (옛 «VSCode hang suspected» 영문 X)."""
    mod = _load()
    sent = []
    monkeypatch.setattr(mod, "find_process", lambda n, errors=None: True)
    monkeypatch.setattr(mod, "heartbeat_age_sec", lambda r: mod.STALE_THRESHOLD_SEC + 7)
    monkeypatch.setattr(mod, "windows_toast", lambda t, m: sent.append(m))
    monkeypatch.setenv("WATCHDOG_NOTIFY", "1")
    monkeypatch.delenv("WATCHDOG_AUTO_RESTART", raising=False)
    assert mod.run_once(tmp_path) == 2
    assert sent == ["VS Code 멈춤 의심 (작동 신호 %d초 없음)" % (mod.STALE_THRESHOLD_SEC + 7)]


def test_failed_process_lookup_is_unknown_not_dead(monkeypatch, tmp_path):
    """12-29 영역 2: tasklist 시간 초과를 «프로세스 없음» 으로 읽어 살아 있는 Claude 를 DEAD 로 적던 것."""
    import subprocess
    mod = _load()

    def slow(*a, **k):
        raise subprocess.TimeoutExpired("tasklist", 5)
    monkeypatch.setattr(mod.subprocess, "check_output", slow)
    monkeypatch.setattr(mod.subprocess, "run", slow)
    monkeypatch.setattr(mod, "restart_vscode", lambda root: pytest.fail("모르는데 재시작"))
    monkeypatch.setenv("WATCHDOG_AUTO_RESTART", "1")
    rc = mod.run_once(tmp_path)
    log = (tmp_path / mod.LOG_FILE).read_text(encoding="utf-8")
    assert (rc, "claude=UNKNOWN" in log, "DEAD" in log, "TimeoutExpired" in log) == (3, True, False, True)


def test_one_failed_lookup_is_not_ok(monkeypatch, tmp_path):
    """VS Code 는 보이고 Claude 조회만 실패하면 «정상 0» 으로 끝나던 것."""
    mod = _load()
    monkeypatch.setattr(mod, "find_process", lambda name, errors=None: True if name == "Code.exe" else None)
    rc = mod.run_once(tmp_path)
    assert (rc, "OK —" in (tmp_path / mod.LOG_FILE).read_text(encoding="utf-8")) == (3, False)
