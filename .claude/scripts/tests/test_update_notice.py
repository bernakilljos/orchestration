"""Claude Code 업데이트 설치 뒤 재시작 알림 (2026-11-30 사용자 «다른 PC 가 될 수 있도록» · 자동 재시작은 하지 않음).
R375 42차 검토 반영: 구조화된 실행 버전 · shim 재확인 · «재시작 안전» 단정 X · seen 동시성 · 빈 sid.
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


def _transcript(tmp_path, ver="2.1.300", sid="s1", extra=()):
    t = tmp_path / "기록.jsonl"
    recs = [{"type": "user", "version": "2.1.200", "sessionId": sid},
            {"type": "assistant", "version": ver, "sessionId": sid}] + list(extra)
    t.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in recs) + "\n", encoding="utf-8")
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
    exe.write_bytes(b"x" * 2_000_000)                                  # 네이티브 실행 파일 크기 (shim 아님)
    monkeypatch.setenv("CLAUDE_EXE", str(exe))
    monkeypatch.setattr(m, "_run_version", fake_run)
    return m, _proj(tmp_path), calls, exe


def _payload(tmp_path, **kw):
    sid = kw.pop("session_id", "s1")
    d = {"session_id": sid,
         "transcript_path": str(_transcript(tmp_path, kw.pop("ver", "2.1.300"), kw.pop("tsid", sid), kw.pop("extra", ()))),
         "background_tasks": kw.pop("bg", [])}
    d.update(kw)
    return d


def test_notice_when_newer_installed_and_no_background_work(env, tmp_path):
    m, p, calls, _ = env
    msg = m.notice(_payload(tmp_path), p)
    assert msg and "2.1.300 → 설치 2.1.327" in msg and "claude --continue" in msg
    assert "재시작 안전" not in msg and "재시작 여부는 사용자 결정" in msg          # 42차: 안전 단정 금지
    assert "미완료 원장" in msg and "미커밋 변경" in msg


def test_no_notice_while_background_task_running(env, tmp_path):
    """게이트·대기 루프 같은 작업이 돌고 있으면 알리지 않고 기록도 안 함 (다음 Stop 에 다시)."""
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


def test_running_version_is_structured_not_text_regex(tmp_path):
    """42차 P0: 도구 결과·본문 속 «version» 글자, 다른 세션 레코드, 잘린 줄은 실행 버전으로 쓰지 않는다."""
    m = _load()
    extra = [{"type": "user", "sessionId": "s1", "message": {"content": '도구 결과 {"version": "9.9.9"}'}},
             {"type": "assistant", "version": "3.0.0", "sessionId": "다른세션"}]
    t = _transcript(tmp_path, "2.1.300", "s1", extra)
    with open(t, "a", encoding="utf-8") as fh:
        fh.write('{"type": "assistant", "version": "4.0.0", "sessionId": "s1"')   # 쓰는 중 잘린 줄
    assert m.running_version(str(t), "s1") == "2.1.300"
    assert m.running_version(str(tmp_path / "없음.jsonl"), "s1") is None


def test_empty_session_id_is_unknown(env, tmp_path):
    m, p, calls, _ = env
    assert m.notice(_payload(tmp_path, session_id="", tsid=""), p) is None


def test_installed_version_cached_by_file_signature(env, tmp_path):
    """평소 Stop 마다 claude --version 프로세스를 띄우지 않음 — 실행 파일이 바뀔 때만 다시 확인."""
    m, p, calls, exe = env
    st = p / ".claude" / "state"
    assert m.installed_version(st) == "2.1.327" and calls["n"] == 1
    assert m.installed_version(st) == "2.1.327" and calls["n"] == 1
    exe.write_bytes(b"y" * 2_000_001)                                # 업데이트로 실행 파일 교체
    assert m.installed_version(st) == "2.1.327" and calls["n"] == 2


def test_shim_launcher_rechecked_after_ttl(tmp_path, monkeypatch):
    """42차 P0: 작은 실행기(shim)는 실제 패키지가 바뀌어도 그대로 → 서명 캐시만 믿지 않고 시간 지나면 다시 확인."""
    m = _load()
    shim = tmp_path / "claude.cmd"
    shim.write_text("@echo off\r\n", encoding="ascii")
    monkeypatch.setenv("CLAUDE_EXE", str(shim))
    vers = iter(["2.1.300", "2.1.400"])
    monkeypatch.setattr(m, "_run_version", lambda exe: next(vers))
    st = tmp_path / "state"
    assert m.installed_version(st) == "2.1.300"
    c = json.loads((st / "claude-installed-version.json").read_text(encoding="utf-8"))
    c["checked_at"] -= m._SHIM_RECHECK_SEC + 1
    (st / "claude-installed-version.json").write_text(json.dumps(c), encoding="utf-8")
    assert m.installed_version(st) == "2.1.400"


def test_unknown_inputs_are_silent(env, tmp_path):
    m, p, calls, _ = env
    assert m.notice({"session_id": "s1", "transcript_path": str(tmp_path / "없음.jsonl")}, p) is None
    assert m.notice("깨진 입력", p) is None


def test_concurrent_stops_notify_once(env, tmp_path):
    """42차: seen 읽기→기록이 동시에 돌면 둘 다 알릴 수 있었다 → OS 잠금 안에서 1회."""
    m, p, calls, _ = env
    st = p / ".claude" / "state"
    script = ("import importlib.util, sys, json\n"
              "s = importlib.util.spec_from_file_location('u', sys.argv[1]); u = importlib.util.module_from_spec(s)\n"
              "s.loader.exec_module(u)\n"
              "print('1' if u._seen_once(__import__('pathlib').Path(sys.argv[2]), 'k|v', 'x') else '0')\n")
    ps = [subprocess.Popen([sys.executable, "-c", script, str(HOOKS / "prompt" / "update_notice.py"), str(st)],
                           stdout=subprocess.PIPE, text=True) for _ in range(4)]
    outs = [q.communicate(timeout=60)[0].strip() for q in ps]
    assert outs.count("1") == 1, outs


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
    assert "2.1.300 → 설치 2.1.999" in out and "재시작 여부는 사용자 결정" in out, (out, r.stderr.decode("utf-8", "replace")[-500:])


# ---- R375 44차 검토 P1 ----


def test_untracked_files_counted_and_labelled(env, tmp_path):
    import subprocess as sp
    m, p, calls, _ = env
    for a in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        sp.run(["git", "-C", str(p), *a], check=True, capture_output=True)
    (p / "새파일.txt").write_text("미추적 작업\n", encoding="utf-8")
    msg = m.notice(_payload(tmp_path), p)
    assert msg and "추적·미추적" in msg and "미커밋 변경 0개" not in msg


def test_already_notified_skips_heavy_work(env, tmp_path, monkeypatch):
    """이미 알린 세션은 매 Stop 마다 원장 import·git 조회를 다시 하지 않음."""
    m, p, calls, _ = env
    assert m.notice(_payload(tmp_path), p)
    called = []
    monkeypatch.setattr(m, "_work_state", lambda *a: called.append(1) or ([], 0, 0))
    assert m.notice(_payload(tmp_path), p) is None and not called


def test_running_version_reads_bounded_tail(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "_TAIL_BYTES", 200)
    t = tmp_path / "큰기록.jsonl"
    lines = [json.dumps({"type": "x", "version": "1.0.0", "sessionId": "s1", "pad": "p" * 100})] * 50
    lines.append(json.dumps({"type": "x", "version": "2.0.0", "sessionId": "s1"}))
    t.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert m.running_version(str(t), "s1") == "2.0.0"
