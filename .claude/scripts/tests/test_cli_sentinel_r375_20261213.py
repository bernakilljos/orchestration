"""R375 P0-CLI-RECOVERY (12-13 a752d43b): CLI 세션 감시 — 종료 판정·재개 판단·터미널 복구 조건·실제 프로세스 종료 감지 (격리 fixture)."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("cli_sentinel_t", KIT / ".claude" / "scripts" / "lib" / "cli_sentinel.py")
cs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cs)


def _jsonl(p: Path, recs):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(json.dumps(r) for r in recs) + "\n", encoding="utf-8")
    return str(p)


TOOL = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash"}]}}
TEXT = {"type": "assistant", "message": {"content": [{"type": "text", "text": "끝"}]}}
USER = {"type": "user", "message": {"content": "해줘"}}


@pytest.mark.parametrize("recs,want", [
    ([USER, TOOL, {"type": "last-prompt"}], "abnormal_in_tool"),               # 12-13 17:47 형태
    ([USER, TOOL, {"type": "cost-state"}, {"type": "last-prompt"}], "normal_exit"),   # 도구 중 /quit
    ([USER, TEXT], "abnormal_idle"),
    ([USER, {"type": "cost-state"}, USER, TEXT, {"type": "ai-title"}], "abnormal_idle"),   # 앞 판 표지는 무효
    ([USER, {"type": "assistant", "isApiErrorMessage": True, "message": {"content": [{"type": "text", "text": "rate_limit_error"}]}}], "rate_limit"),
    ([{"type": "mode"}], "unknown"),
])
def test_classify_end(tmp_path, recs, want):
    assert cs.classify_end(_jsonl(tmp_path / "s.jsonl", recs)) == want


def test_classify_unreadable_is_unknown(tmp_path):
    assert cs.classify_end(str(tmp_path / "none.jsonl")) == "unknown"


def test_resume_decision_policy():
    now = 10_000.0
    assert cs.resume_decision("normal_exit", [], now, False)["action"] == "none"           # 사용자 종료 = 재개 금지
    assert cs.resume_decision("unknown", [], now, False)["action"] == "none"
    assert cs.resume_decision("abnormal_in_tool", [], now, True)["action"] == "blocked_approval"
    d = [cs.resume_decision("abnormal_in_tool", [now - 1] * n, now, False) for n in range(3)]
    assert [x["next_eligible"] - now for x in d] == [60, 120, 240]                          # 지수 백오프
    assert cs.resume_decision("abnormal_in_tool", [now - 5] * 3, now, False)["action"] == "circuit_open"
    assert cs.resume_decision("abnormal_in_tool", [now - 4000] * 5, now, False)["action"] == "checkpoint"   # 창 밖 이력은 셈 X


def test_restore_terminal_guards(monkeypatch):
    calls = []
    w = lambda pid, txt: calls.append((pid, txt))
    pl = cs._pl()
    assert cs.restore_terminal({}, w).startswith("skip") and not calls
    assert cs.restore_terminal({"ppid": 1, "pname": "explorer.exe"}, w).startswith("skip")      # 셸 아님
    monkeypatch.setattr(pl, "pid_state", lambda p: pl.DEAD)
    assert cs.restore_terminal({"ppid": 5, "pname": "cmd.exe"}, w) == "skip:부모 셸 종료·재사용"
    monkeypatch.setattr(pl, "pid_state", lambda p: pl.ALIVE)
    monkeypatch.setattr(pl, "proc_start", lambda p: "B")
    assert cs.restore_terminal({"ppid": 5, "pname": "cmd.exe", "pstart": "A"}, w) == "skip:부모 셸 종료·재사용"  # pid 재사용
    monkeypatch.setattr(cs, "_has_live_claude_child", lambda p: True)
    assert cs.restore_terminal({"ppid": 5, "pname": "cmd.exe", "pstart": "B"}, w) == "skip:같은 셸에서 새 CLI 실행 중"
    monkeypatch.setattr(cs, "_has_live_claude_child", lambda p: False)
    assert cs.restore_terminal({"ppid": 5, "pname": "cmd.exe", "pstart": "B"}, w) == "restored"
    assert calls == [(5, cs.TERM_RESET)] and "\x1b[?1003l" in cs.TERM_RESET and "\x1b[?1006l" in cs.TERM_RESET


_SHORT = []


@pytest.fixture(autouse=True)
def _short_cleanup():
    yield
    while _SHORT:
        shutil.rmtree(_SHORT.pop(), ignore_errors=True)


def _fake_env(tmp_path, pid, status="busy"):
    # 12-14 게이트 18db9f75: xdist 아래 tmp_path(popen-gwN·긴 시험 이름) + 프로젝트 경로 slug 폴더 + 세션 jsonl 이
    # Windows 경로 한도(260자)를 넘어 FileNotFoundError → 전체 실행에서만 실패 · 짧은 임시 폴더를 쓴다
    base = Path(tempfile.mkdtemp(prefix="cs"))
    _SHORT.append(base)
    tmp_path = base
    root = tmp_path / "proj"
    (root / ".claude" / "state").mkdir(parents=True)
    cfg = tmp_path / "cfg"
    (cfg / "sessions").mkdir(parents=True)
    sid = "abcd1234-0000-0000-0000-000000000000"
    (cfg / "sessions" / f"{pid}.json").write_text(json.dumps(
        {"pid": pid, "sessionId": sid, "cwd": str(root), "procStart": cs._pl().proc_start(pid),
         "kind": "interactive", "status": status}), encoding="utf-8")
    slug = __import__("re").sub(r"[^A-Za-z0-9]", "-", str(root))
    jl = cfg / "projects" / slug / f"{sid}.jsonl"
    return root, cfg, jl


def test_live_long_running_session_is_never_judged(tmp_path, monkeypatch):
    """정상 대기·장시간 작업 = 살아 있는 동안 종료 판정·조치 0 (강제 종료 없음)."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        root, cfg, jl = _fake_env(tmp_path, p.pid, status="waiting")
        _jsonl(jl, [USER, TOOL])
        for i in range(3):
            r = cs.tick(root, now=1000.0 + i, dirs=[cfg])
            assert r["ended"] == [] and r["tracked"] == 1
        assert p.poll() is None
    finally:
        p.kill()
        p.wait()


def test_abnormal_exit_detected_preserved_and_checkpointed(tmp_path, monkeypatch):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    root, cfg, jl = _fake_env(tmp_path, p.pid)
    _jsonl(jl, [USER, TOOL])
    monkeypatch.setattr(cs, "_approval_pending", lambda r: False)
    writes = []
    assert cs.tick(root, now=1000.0, dirs=[cfg])["tracked"] == 1
    p.kill()
    p.wait()
    (cfg / "sessions" / f"{p.pid}.json").unlink()           # CLI 가 사라지며 세션 파일도 없어진 경우
    t0 = time.perf_counter()
    r = cs.tick(root, now=1010.0, dirs=[cfg], writer=lambda *a: writes.append(a))
    assert time.perf_counter() - t0 < 30                     # 감지 목표 30초 (1회 점검 시간)
    assert len(r["ended"]) == 1
    e = r["ended"][0]
    assert e["end"] == "abnormal_in_tool" and e["resume"]["action"] == "checkpoint"
    assert e["detected_after_sec"] == 10.0
    assert "uncommitted" in e["preserved"]
    crash = (root / cs.CRASH_REL).read_text(encoding="utf-8").splitlines()
    assert len(crash) == 1 and json.loads(crash[0])["sid"].startswith("abcd1234")
    nxt = (root / cs.NEXT_REL).read_text(encoding="utf-8")
    assert "[CLI 비정상 종료 abcd1234]" in nxt
    assert cs.tick(root, now=1020.0, dirs=[cfg])["ended"] == []          # 같은 종료를 두 번 판정 X (중복 0)


def test_normal_exit_records_nothing(tmp_path):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    root, cfg, jl = _fake_env(tmp_path, p.pid)
    _jsonl(jl, [USER, TOOL, {"type": "cost-state"}])
    cs.tick(root, now=1000.0, dirs=[cfg])
    p.kill()
    p.wait()
    r = cs.tick(root, now=1005.0, dirs=[cfg])
    assert r["ended"][0]["end"] == "normal_exit" and "resume" not in r["ended"][0]
    assert not (root / cs.CRASH_REL).exists() and not (root / cs.NEXT_REL).exists()


def test_other_project_sessions_ignored(tmp_path):
    root, cfg, jl = _fake_env(tmp_path, os.getpid())
    other = tmp_path / "other"
    other.mkdir()
    assert cs.live_sessions(other, [cfg]) == []
    assert len(cs.live_sessions(root, [cfg])) == 1


def test_unknown_pid_state_defers(tmp_path, monkeypatch):
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    root, cfg, jl = _fake_env(tmp_path, p.pid)
    _jsonl(jl, [USER, TOOL])
    cs.tick(root, now=1000.0, dirs=[cfg])
    p.kill()
    p.wait()
    (cfg / "sessions" / f"{p.pid}.json").unlink()
    pl = cs._pl()
    monkeypatch.setattr(pl, "pid_state", lambda x: pl.UNKNOWN)
    assert cs.tick(root, now=1010.0, dirs=[cfg])["ended"] == []          # 확인 불가 = 판정 보류


@pytest.mark.skipif(os.name != "nt", reason="종료 코드 조회 = Windows 핸들 (그 밖은 unknown 기록만)")
@pytest.mark.parametrize("how,want", [("exit7", 7), ("kill", 1)])
def test_02e1_exit_code_recorded_from_held_handle(tmp_path, monkeypatch, how, want):
    """R375 02e1 «CLI종료원인_종료코드»: 추적 중 열어 둔 핸들로 실제 종료 코드 기록 (스스로 종료 7 · 강제 종료 = TerminateProcess 1) ·
    종료 원인 분류(end)와 별도 필드 · 추측 값 없음."""
    code = "import time,os; time.sleep(1.5); os._exit(7)" if how == "exit7" else "import time; time.sleep(60)"
    p = subprocess.Popen([sys.executable, "-c", code])
    root, cfg, jl = _fake_env(tmp_path, p.pid)
    _jsonl(jl, [USER, TOOL])
    monkeypatch.setattr(cs, "_approval_pending", lambda r: False)
    assert cs.tick(root, now=1000.0, dirs=[cfg])["tracked"] == 1
    if how == "kill":
        p.kill()
    p.wait(timeout=30)
    (cfg / "sessions" / f"{p.pid}.json").unlink()
    e = cs.tick(root, now=1010.0, dirs=[cfg], writer=lambda *a: None)["ended"][0]
    assert e["exit_code"] == want and e["exit_source"] == "GetExitCodeProcess" and e["exit_hex"] == "0x%08X" % want
    assert e["end"] == "abnormal_in_tool"                                   # 원인 분류는 그대로 · 코드는 별도 근거
    assert json.loads((root / cs.CRASH_REL).read_text(encoding="utf-8").splitlines()[-1])["exit_code"] == want


def test_02e1_exit_code_unknown_without_handle(tmp_path, monkeypatch):
    """감시가 핸들을 열기 전에 끝난 세션 = exit_code None + unknown 사유 (0·1 로 추측하지 않음)."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    root, cfg, jl = _fake_env(tmp_path, p.pid)
    _jsonl(jl, [USER, TOOL])
    monkeypatch.setattr(cs, "_approval_pending", lambda r: False)
    monkeypatch.setattr(cs, "_open_handle", lambda pid: None)
    assert cs.tick(root, now=1000.0, dirs=[cfg])["tracked"] == 1
    p.kill()
    p.wait()
    (cfg / "sessions" / f"{p.pid}.json").unlink()
    e = cs.tick(root, now=1010.0, dirs=[cfg], writer=lambda *a: None)["ended"][0]
    assert e["exit_code"] is None and e["exit_source"].startswith("unknown")
