"""R375 02e1b556 «네트워크 단절 모의» (2026-12-14 사용자 «네트워크부분도 진행해야해» · 12-13 일시 보류 해제).

실제 네트워크는 끊지 않는다 — 격리 시험 저장소의 origin 만 닿지 않는 주소로 바꿔 모의한다:
  ① 연결 거부: 방금 닫은 로컬 포트 (즉시 실패)
  ② 응답 없음: 연결은 받고 아무 말도 하지 않는 로컬 서버 (시간 초과 경로)
확인: 정해진 시간 안에 끝남(bounded timeout) · 실패를 성공·«새것 없음»으로 오인하지 않음(rc·문구) ·
      원장(state.json) 바이트 보존 · 승인 반영은 원격 최신 확인 불가면 전부 거부 · 시간 초과 뒤 git 자손 프로세스 잔존 0."""
import importlib.util
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r325_ai_collab import _origin, _push_file, _repo, _run  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "ai-collab-report.py"
KIT = Path(__file__).resolve().parents[3]


def _closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _Silent:
    """연결은 받고 응답하지 않는 서버 (응답 없는 원격 모의) · 받은 연결 수 기록."""

    def __init__(self):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(16)
        self.port = self.sock.getsockname()[1]
        self.conns = []
        self.stop = False
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        self.sock.settimeout(0.2)
        while not self.stop:
            try:
                c, _ = self.sock.accept()
                self.conns.append(c)
            except OSError:
                continue

    def close(self):
        self.stop = True
        for c in self.conns:
            try:
                c.close()
            except OSError:
                pass
        self.sock.close()


def _env(tmp_path):
    r = _repo(tmp_path)
    other = _origin(tmp_path, r)
    subprocess.run(["git", "-C", str(r), "remote", "set-head", "origin", "-a"], check=True, capture_output=True)
    assert _run(r, "report", "R1").returncode == 0
    _push_file(other, ".ai-collab/requests/R9.md", '---\nrequest_id: "R9"\n---\n# 새 지시\n')
    subprocess.run(["git", "-C", str(r), "fetch", "-q", "origin"], check=True, capture_output=True)   # 끊기기 전에 받아 둔 판
    return r


def _point(r, url):
    subprocess.run(["git", "-C", str(r), "remote", "set-url", "origin", url], check=True, capture_output=True)


def _git_children_for(port: int) -> list:
    try:
        import psutil
    except ImportError:
        pytest.skip("psutil 없음 — 자손 잔존 확인 불가")
    out = []
    for p in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            cl = " ".join(p.info.get("cmdline") or [])
        except Exception:  # noqa: BLE001
            continue
        if f"127.0.0.1:{port}" in cl and "git" in str(p.info.get("name") or "").lower():
            out.append(p.info["pid"])
    return out


def test_poll_connection_refused_is_fetch_failure_and_keeps_state(tmp_path):
    r = _env(tmp_path)
    st = r / ".ai-collab" / "state.json"
    before = st.read_bytes()
    _point(r, f"http://127.0.0.1:{_closed_port()}/x.git")
    t0 = time.monotonic()
    p = _run(r, "poll")
    took = time.monotonic() - t0
    assert p.returncode == 2, p.stdout + p.stderr            # fetch 실패 = 2 (새것 없음 3 · 새것 0 과 구별)
    assert "fetch 실패" in p.stderr
    assert took < 30                                          # 연결 거부는 즉시 실패 (60초 상한까지 기다리지 않음)
    assert st.read_bytes() == before                         # 원장 보존 (부분 쓰기 X)


def test_pending_lines_silent_remote_times_out_bounded_and_reaps_git(tmp_path, monkeypatch):
    r = _env(tmp_path)
    srv = _Silent()
    try:
        _point(r, f"http://127.0.0.1:{srv.port}/x.git")
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(r))      # 모듈 수준 경로(캐시·state)도 시험 폴더로 — 종전 실제 kit 의 ai-collab-pending.json 오염
        spec = importlib.util.spec_from_file_location("acr_net", SCRIPT)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        monkeypatch.setattr(m, "ROOT", r)
        t0 = time.monotonic()
        lines = m.pending_lines(fetch_timeout=3)
        took = time.monotonic() - t0
        assert took < 3 + 20, took                               # fetch 상한 3초 + 로컬 판정 (무한 대기 X)
        assert any("원격 확인" in x for x in lines), lines      # 실패를 숨기지 않음 (마지막으로 받아 둔 판 기준이라고 명시)
        assert any("R9" in x for x in lines), lines             # 오프라인이어도 받아 둔 판의 지시는 알린다 (유실 X)
        assert srv.conns, "모의 서버가 연결을 받지 못함 — 시험 무효"
        deadline = time.monotonic() + 10
        left = _git_children_for(srv.port)
        while left and time.monotonic() < deadline:
            time.sleep(0.5)
            left = _git_children_for(srv.port)
        assert left == [], f"시간 초과 뒤 git 자손 잔존 {left}"
        kp = KIT / ".claude" / "state" / "ai-collab-pending.json"
        assert not kp.exists() or "R9" not in kp.read_text(encoding="utf-8")      # 실제 kit 오염 0
    finally:
        srv.close()


def test_review_approvals_reject_all_when_remote_unreachable(tmp_path):
    r = _env(tmp_path)
    st = r / ".ai-collab" / "state.json"
    before = st.read_bytes()
    _point(r, f"http://127.0.0.1:{_closed_port()}/x.git")
    p = _run(r, "review-approvals", "R1", "--apply")
    out = p.stdout + p.stderr
    assert "완료 연결" not in out                             # 원격 최신 확인 불가 = 승인 반영 0
    assert st.read_bytes() == before
