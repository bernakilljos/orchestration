"""R375 02e1 나무 죽이기 헬퍼 테스트 (2026-12-14).

공유 헬퍼 lib/runner.run_tree 가 네트워크 타임아웃 시 프로세스 트리를 완전히 정리하고,
손자 프로세스(git-remote-http 모의)가 출력 통로를 계속 쥐지 않도록 보장.

테스트:
  1. run_tree 가 타임아웃된 직계 자식을 죽이고 반환 시간을 보장한다.
  2. 직계 자식이 손자를 띄운 경우, 나무 죽이기가 손자도 정리한다.
  3. improvement_db._remote_fresh 와 worker_git._git 이 네트워크 timeout 을 bounded 시간에 반환한다.
"""
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r325_ai_collab import _origin, _push_file, _repo, _run  # noqa: E402

SCRIPTS = Path(__file__).resolve().parents[1]
LIB = SCRIPTS / "lib"


def _closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _SilentServer:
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


def test_run_tree_times_out_bounded():
    """run_tree 가 timeout 으로 bounded 시간 내에 반환한다."""
    sys.path.insert(0, str(LIB))
    from runner import run_tree

    # 60초 sleep 프로세스를 3초 timeout 으로
    argv = ["python", "-c", "import time; time.sleep(60)"]
    t0 = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_tree(argv, timeout=3)
    took = time.monotonic() - t0
    # 3초 timeout + 10초 communicate + 여유 · 절대 60초까지 가면 안 됨
    assert took < 30, f"타임아웃 처리가 너무 오래 걸렸다: {took}초"


def test_run_tree_kills_grandchildren():
    """run_tree 가 직계 자식의 손자 프로세스도 정리한다."""
    sys.path.insert(0, str(LIB))
    from runner import run_tree

    try:
        import psutil
    except ImportError:
        pytest.skip("psutil 없음")

    # 실제 git 과 같은 모양: 자식(=git)은 살아서 기다리고, 손자(=git-remote-http)는 출력 통로를 물려받아 붙잡는다
    #   (종전 시험은 자식이 2초 뒤 스스로 끝나 시간 초과 자체가 안 났다 — 시험 결함)
    code = """
import subprocess, sys, time
subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)  # r375-02e1-grandchild'])
time.sleep(60)
"""
    argv = [sys.executable, "-c", code]
    t0 = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        run_tree(argv, timeout=3)
    took = time.monotonic() - t0

    # 타임아웃 후 약 1초 안에 모든 프로세스가 정리되어야 함
    time.sleep(0.5)
    # 손자가 정말 없는지 확인 (psutil 로 프로세스 검사)
    alive_sleeps = []
    for p in psutil.process_iter(["pid", "name"]):
        try:
            if "python" in str(p.info.get("name", "")).lower():
                # 현재 프로세스와 pytest 를 제외한 sleep 프로세스 찾기
                if "r375-02e1-grandchild" in " ".join(p.cmdline()):
                    alive_sleeps.append(p.pid)
        except Exception:
            pass

    assert took < 30, f"타임아웃 처리가 너무 오래: {took}초"
    assert len(alive_sleeps) == 0, f"정리되지 않은 손자 프로세스: {alive_sleeps}"


def test_improvement_db_remote_fresh_times_out_silent_remote(tmp_path, monkeypatch):
    """improvement_db._remote_fresh 가 응답 없는 원격을 bounded 시간 내에 처리한다."""
    r = _repo(tmp_path)
    srv = _SilentServer()
    try:
        # 고립된 git 저장소에 응답 없는 원격 설정
        subprocess.run(["git", "-C", str(r), "remote", "add", "origin", f"http://127.0.0.1:{srv.port}/x.git"],
                       check=True, capture_output=True)
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(r))
        monkeypatch.setenv("ORCH_KNOWLEDGE_REMOTE_URL", f"http://127.0.0.1:{srv.port}/x.git")

        sys.path.insert(0, str(LIB))
        import improvement_db
        import runner as _rn
        _orig = _rn.run_tree
        monkeypatch.setattr(_rn, "run_tree", lambda argv, timeout, **kw: _orig(argv, 3, **kw))   # 실제 상한(60·120초) 대신 3초 — 경로·회수는 같음

        t0 = time.monotonic()
        fresh, why = improvement_db._remote_fresh(r, "origin")
        took = time.monotonic() - t0

        # 실패해야 함 (최신이 아님)
        assert fresh is False
        assert "fetch" in why or "timeout" in why
        # 60초 상한 내에 반환
        assert took < 3 + 20, f"원격 조회가 너무 오래: {took}초"
        # 모의 서버가 실제로 연결을 받았는지 확인
        assert len(srv.conns) > 0, "모의 서버가 연결을 받지 못함"
    finally:
        srv.close()


def test_worker_git_network_timeout_bounded(tmp_path, monkeypatch):
    """worker_git._git 이 네트워크 호출(fetch)을 bounded 시간에 처리한다."""
    r = _repo(tmp_path)
    srv = _SilentServer()
    try:
        # 고립된 git 저장소에 응답 없는 원격 설정
        subprocess.run(["git", "-C", str(r), "remote", "add", "myorigin", f"http://127.0.0.1:{srv.port}/x.git"],
                       check=True, capture_output=True)

        sys.path.insert(0, str(LIB))
        import worker_git
        import runner as _rn
        _orig = _rn.run_tree
        monkeypatch.setattr(_rn, "run_tree", lambda argv, timeout, **kw: _orig(argv, 3, **kw))   # 실제 상한(60·120초) 대신 3초 — 경로·회수는 같음

        t0 = time.monotonic()
        result = worker_git._git(r, "fetch", "myorigin")
        took = time.monotonic() - t0

        # fetch 가 실패해야 함
        assert result.returncode != 0
        # 120초 상한 내에 반환 (실제로는 훨씬 빠름)
        assert took < 3 + 20, f"git fetch 가 너무 오래: {took}초"
        # 모의 서버가 실제로 연결을 받았는지 확인
        assert len(srv.conns) > 0, "모의 서버가 연결을 받지 못함"
    finally:
        srv.close()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
