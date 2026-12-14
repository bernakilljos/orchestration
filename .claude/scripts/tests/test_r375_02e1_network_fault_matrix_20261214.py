"""R375 02e1b556 «네트워크단절모의» (USER-DECISION 2026-12-14 재개 · reviews/R375.md:2228).

실제 NIC·방화벽·VPN·DNS·회사망은 건드리지 않는다 — 127.0.0.1 loopback 가짜 원격(프로세스 범위 fault injection)만.
실제 호출 경로(improvement_db._remote_fresh · worker_git._git → lib/runner.run_tree → 진짜 git)를 그대로 쓴다.

장애 5종 × 호출 경로 2개:
  refused(닫힌 포트) · silent(연결만 받고 무응답) · drop(받자마자 끊음) · partial(HTTP 머리 + 본문 일부 뒤 끊음) · garbage(HTTP 아닌 응답)
확인: ① 실패로 보고(최신·성공으로 추정 X) ② 상한 시간 안 반환 ③ 이 시험이 띄운 git 하위 프로세스 잔존 0
      ④ 원격 추적 참조·객체 무결성 불변(부분 응답이 참조를 바꾸지 않음 · git fsck)
재접속: 같은 원격 이름의 주소를 정상 로컬 원격으로 바꾸면 복구 · 같은 fetch 반복 = 참조 동일(중복·유실 0 · 멱등).
seed·모드·종료코드·시간은 출력(-s)으로 남긴다 (재현: pytest -s 이 파일)."""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r325_ai_collab import _repo  # noqa: E402

LIB = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(LIB))
import runner as _rn  # noqa: E402

MODES = ("refused", "silent", "drop", "partial", "garbage")
SHORT = 3          # 실제 상한(60·120초) 대신 — 경로·회수 계약은 같음
# R375 리뷰 bd1da889: «< SHORT + 20» 의 20 이 무엇인지 명시 — runner.run_tree 시간 초과 뒤 정리 단계의 코드상 최대 대기
#   (_kill_own_tree psutil.wait_procs 5초 + 종료 뒤 communicate 10초 + 감시 스레드 join 2초 = 17초) + git 기동 여유 3초.
#   측정 구간 = 호출 시작 ~ 잔존 프로세스 확인 끝 (정리 포함)
KILL_GRACE = 5 + 10 + 2
START_SLACK = 3
_RESULTS: list = []


class _FaultServer:
    """loopback 가짜 원격 — 모드별로 연결을 다르게 망가뜨린다 · 받은 연결 수 기록."""

    def __init__(self, mode: str):
        self.mode = mode
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.port = self.sock.getsockname()[1]
        self.conns, self.stop = [], False
        if mode == "refused":
            self.sock.close()                         # 닫힌 포트 = 연결 거부
            return
        self.sock.listen(16)
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        self.sock.settimeout(0.2)
        while not self.stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                continue
            self.conns.append(c)
            try:
                c.settimeout(2)
                try:
                    c.recv(65536)
                except OSError:
                    pass
                if self.mode == "drop":
                    c.close()
                elif self.mode == "partial":
                    c.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: application/x-git-upload-pack-advertisement\r\n"
                              b"Content-Length: 4096\r\n\r\n001e# service=git-upload-pack\n0000")
                    c.close()
                elif self.mode == "garbage":
                    c.sendall(b"\x00\xffnot-http-at-all\r\n\r\n")
                    c.close()
                # silent: 그대로 둔다 (close() 에서 정리)
            except OSError:
                pass

    def close(self):
        self.stop = True
        for c in self.conns:
            try:
                c.close()
            except OSError:
                pass
        try:
            self.sock.close()
        except OSError:
            pass


def _git_children_alive(marker: str):
    """잔존 git 프로세스 → pid 목록 · 관측 불가 = None (UNKNOWN · 빈 목록과 구분 — R375 리뷰 bd1da889).
    ① 이 시험 프로세스의 자손(소유 트리) 중 git 계열 — 명령줄에 포트가 없는 자손(git-remote-http 등)도 잡음
    ② 명령줄에 가짜 원격 포트가 있는 git (부모가 먼저 끝나 트리에서 떨어진 고아)."""
    try:
        import psutil
    except ImportError:
        return None
    out = set()
    try:
        for c in psutil.Process().children(recursive=True):
            try:
                if "git" in (c.name() or "").lower() and c.is_running():
                    out.add(c.pid)
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                pass
        for p in psutil.process_iter(["pid", "name"]):
            try:
                if "git" in str(p.info.get("name") or "").lower() and marker in " ".join(p.cmdline()):
                    out.add(p.pid)
            except (psutil.NoSuchProcess, psutil.ZombieProcess):
                pass
            except psutil.AccessDenied:
                continue          # 다른 사용자·보호 프로세스 = 이 시험이 띄운 것 아님
    except Exception:  # noqa: BLE001 — 목록 조회 자체 실패 = 관측 불가
        return None
    return sorted(out)


def _refs(r: Path) -> str:
    return subprocess.run(["git", "-C", str(r), "for-each-ref", "refs/remotes"], capture_output=True, text=True).stdout


def _short_run_tree(monkeypatch):
    orig = _rn.run_tree
    monkeypatch.setattr(_rn, "run_tree", lambda argv, timeout, **kw: orig(argv, min(timeout, SHORT), **kw))


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("path", ("remote_fresh", "worker_git"))
def test_fault_reported_bounded_reaped_refs_intact(tmp_path, monkeypatch, mode, path):
    r = _repo(tmp_path)
    srv = _FaultServer(mode)
    url = f"http://127.0.0.1:{srv.port}/x.git"
    try:
        subprocess.run(["git", "-C", str(r), "remote", "add", "origin", url], check=True, capture_output=True)
        before = _refs(r)
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(r))
        monkeypatch.setenv("ORCH_KNOWLEDGE_REMOTE_URL", url)
        monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
        _short_run_tree(monkeypatch)
        t0 = time.monotonic()
        if path == "remote_fresh":
            import improvement_db
            fresh, why = improvement_db._remote_fresh(r, "origin")
            failed, detail = fresh is False, why
        else:
            import worker_git
            res = worker_git._git(r, "fetch", "origin")
            failed, detail = res.returncode != 0, f"rc={res.returncode}"
        time.sleep(0.5)
        left = _git_children_alive(str(srv.port))
        took = time.monotonic() - t0                        # 정리·잔존 확인까지 포함
        fsck = subprocess.run(["git", "-C", str(r), "fsck", "--no-progress"], capture_output=True, text=True)
        row = {"mode": mode, "path": path, "failed": failed, "detail": detail, "sec": round(took, 2),
               "conns": len(srv.conns), "left": left, "refs_same": _refs(r) == before, "fsck_rc": fsck.returncode}
        _RESULTS.append(row)
        print("[장애행렬]", json.dumps(row, ensure_ascii=False))
        assert failed, row                                  # ① 실패를 성공·최신으로 추정하지 않음
        assert took < SHORT + KILL_GRACE + START_SLACK, row  # ② 상한 시간(+정리 단계 코드상 최대 대기) 안 반환
        if left is None:
            pytest.skip("잔존 프로세스 관측 불가 (psutil 없음·조회 실패) = UNKNOWN · 통과로 보지 않음: " + json.dumps(row, ensure_ascii=False))
        assert not left, row                                # ③ 하위 프로세스 잔존 0
        assert row["refs_same"] and fsck.returncode == 0, row   # ④ 부분 응답이 참조·객체를 망가뜨리지 않음
        if mode != "refused":
            assert srv.conns, row                           # 가짜 원격이 실제로 연결을 받음 (빈 검사 방지)
    finally:
        srv.close()


def test_reconnect_recovers_and_refetch_is_idempotent(tmp_path, monkeypatch):
    """장애 뒤 같은 원격 이름의 주소를 정상 원격으로 바꾸면(재접속 모의) 복구 · 반복 fetch 는 참조 동일 (중복·유실 0)."""
    r = _repo(tmp_path)
    good = tmp_path / "good.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(r), str(good)], check=True, capture_output=True)
    srv = _FaultServer("drop")
    bad = f"http://127.0.0.1:{srv.port}/x.git"
    try:
        subprocess.run(["git", "-C", str(r), "remote", "add", "origin", bad], check=True, capture_output=True)
        monkeypatch.setenv("GIT_TERMINAL_PROMPT", "0")
        _short_run_tree(monkeypatch)
        import worker_git
        assert worker_git._git(r, "fetch", "origin").returncode != 0          # 단절 중
        assert _refs(r) == ""                                                 # 반쯤 받은 참조 없음
        good_url = good.as_posix()
        subprocess.run(["git", "-C", str(r), "remote", "set-url", "origin", good_url], check=True, capture_output=True)
        assert worker_git._git(r, "fetch", "origin").returncode == 0          # 재접속 복구
        first = _refs(r)
        assert first.strip(), "복구 뒤 참조가 생겨야 함"
        for _ in range(2):                                                    # 같은 요청 재전송 = 결과 동일 (멱등)
            assert worker_git._git(r, "fetch", "origin").returncode == 0
            assert _refs(r) == first
        head = subprocess.run(["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        assert head in first                                                  # 받은 참조 = 원본 커밋 (유실 0)
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(r))
        monkeypatch.setenv("ORCH_KNOWLEDGE_REMOTE_URL", good_url)
        import improvement_db
        fresh, why = improvement_db._remote_fresh(r, "origin")
        print("[재접속]", json.dumps({"fresh": fresh, "why": why}, ensure_ascii=False))
        assert fresh is True, why                                             # 재접속 뒤에만 최신으로 인정
    finally:
        srv.close()
