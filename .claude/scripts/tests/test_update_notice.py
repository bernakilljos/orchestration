"""Claude Code 업데이트 설치 뒤 «재시작 안전» 알림 (2026-11-30 사용자 «다른 PC 가 될 수 있도록» · 자동 재시작은 하지 않음).

격리: 프로젝트·대화 기록·가짜 claude 실행 파일 모두 tmp_path.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
HOOKS = KIT / ".claude" / "hooks"


def _load():
    spec = importlib.util.spec_from_file_location("upd_notice_t", HOOKS / "prompt" / "update_notice.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _transcript(tmp_path, ver="2.1.300"):
    t = tmp_path / "기록.jsonl"
    t.write_text("\n".join(json.dumps({"type": "assistant", "version": v}) for v in ("2.1.200", ver)) + "\n",
                 encoding="utf-8")
    return t


def _proj(tmp_path):
    p = tmp_path / "프로젝트"
    (p / ".claude" / "state").mkdir(parents=True)
    (p / ".claude" / "scripts").mkdir(parents=True)
    # 정본 판정 함수 재사용 확인용: 실제 request-ledger.py 를 그대로 복사 (백그라운드 작업 판정)
    (p / ".claude" / "scripts" / "request-ledger.py").write_bytes(
        (KIT / ".claude" / "scripts" / "request-ledger.py").read_bytes())
    return p


@pytest.fixture
def env(tmp_path, monkeypatch):
    m = _load()
    calls = {"n": 0}

    def fake_run(exe):
        calls["n"] += 1
        return "2.1.327"
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"x")
    monkeypatch.setenv("CLAUDE_EXE", str(exe))
    monkeypatch.setattr(m, "_run_version", fake_run)
    return m, _proj(tmp_path), calls, exe


def _payload(tmp_path, **kw):
    d = {"session_id": "s1", "transcript_path": str(_transcript(tmp_path, kw.pop("ver", "2.1.300"))),
         "background_tasks": kw.pop("bg", [])}
    d.update(kw)
    return d


def test_notice_when_newer_installed_and_no_background_work(env, tmp_path):
    m, p, calls, _ = env
    msg = m.notice(_payload(tmp_path), p)
    assert msg and "2.1.300 → 설치 2.1.327" in msg and "재시작 안전" in msg and "claude --continue" in msg


def test_no_notice_while_background_task_running(env, tmp_path):
    """게이트·대기 루프 같은 작업이 돌고 있으면 재시작 안전이 아니다 → 알리지 않고 기록도 안 함 (다음 Stop 에 다시)."""
    m, p, calls, _ = env
    bg = [{"id": "b1", "type": "shell", "status": "running"}]
    assert m.notice(_payload(tmp_path, bg=bg), p) is None
    assert not (p / ".claude" / "state" / "update-notice.json").exists()
    assert m.notice(_payload(tmp_path), p)                          # 작업이 끝나면 그때 알림


def test_same_session_same_version_notified_once(env, tmp_path):
    m, p, calls, _ = env
    assert m.notice(_payload(tmp_path), p)
    assert m.notice(_payload(tmp_path), p) is None
    assert m.notice(_payload(tmp_path, session_id="s2"), p)          # 다른 세션은 따로


def test_no_notice_when_running_is_current_or_newer(env, tmp_path):
    m, p, calls, _ = env
    assert m.notice(_payload(tmp_path, ver="2.1.327"), p) is None
    assert m.notice(_payload(tmp_path, ver="2.1.400"), p) is None


def test_installed_version_cached_by_file_signature(env, tmp_path):
    """평소 Stop 마다 claude --version 프로세스를 띄우지 않음 — 실행 파일이 바뀔 때만 다시 확인."""
    m, p, calls, exe = env
    st = p / ".claude" / "state"
    assert m.installed_version(st) == "2.1.327" and calls["n"] == 1
    assert m.installed_version(st) == "2.1.327" and calls["n"] == 1
    exe.write_bytes(b"xy")                                           # 업데이트로 실행 파일 교체
    assert m.installed_version(st) == "2.1.327" and calls["n"] == 2


def test_unknown_inputs_are_silent(env, tmp_path):
    m, p, calls, _ = env
    assert m.notice({"session_id": "s1", "transcript_path": str(tmp_path / "없음.jsonl")}, p) is None
    assert m.notice("깨진 입력", p) is None


@pytest.mark.skipif(os.name != "nt", reason="가짜 실행 파일(.bat) 통합 시험은 Windows")
def test_stop_dispatcher_emits_notice_end_to_end(tmp_path):
    """실제 디스패처 stop 경로 — 가짜 claude(.bat) 가 새 버전을 말하면 systemMessage 로 알림 · Stop 차단(rc 2) 없음."""
    fake = tmp_path / "claude.bat"
    fake.write_text("@echo 2.1.999 (Claude Code)\r\n", encoding="ascii")
    p = _proj(tmp_path)
    payload = _payload(tmp_path)
    env = {**os.environ, "CLAUDE_EXE": str(fake), "CLAUDE_PROJECT_DIR": str(p)}   # 상태 기록도 격리 프로젝트에
    r = subprocess.run([sys.executable, "-X", "utf8", str(HOOKS / "tool-dispatch.py"), "stop"],
                       input=json.dumps(payload).encode("utf-8"), capture_output=True, env=env, timeout=120)
    out = r.stdout.decode("utf-8", "replace")
    assert "2.1.300 → 설치 2.1.999" in out and "재시작 안전" in out, (out, r.stderr.decode("utf-8", "replace")[-500:])
