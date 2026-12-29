# -*- coding: utf-8 -*-
"""a56dc4a2 네트워크 시험: 127.0.0.1 시험 저장소 + 끊을 수 있는 중계기. 외부 접속·PC 네트워크 설정·운영 원격 사용 0.

사용: python -X utf8 a56dc4a2_network_loopback_20261229.py <kit 루트> <새 작업 폴더>
"""
import importlib.util
import json
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

NOWIN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


class Relay:
    """mode: pass(그대로) · hang(받고 응답 없음) · cut(서버→클라이언트 limit 바이트 뒤 끊음) · lost_reply(요청은 다 전달하고 응답만 끊음)"""
    def __init__(self, port):
        self.up, self.mode, self.limit, self.hold = port, "pass", 0, []
        self.s = socket.socket()
        self.s.bind(("127.0.0.1", 0))
        self.s.listen(16)
        self.port = self.s.getsockname()[1]
        threading.Thread(target=self.loop, daemon=True).start()

    def loop(self):
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            if self.mode == "hang":
                self.hold.append(c)
                continue
            u = socket.create_connection(("127.0.0.1", self.up))
            sent = [0]
            threading.Thread(target=self.pump, args=(c, u, None, sent), daemon=True).start()
            threading.Thread(target=self.pump, args=(u, c, self.limit if self.mode == "cut" else None, None,
                                                     sent if self.mode == "lost_reply" else None), daemon=True).start()

    @staticmethod
    def pump(a, b, limit, sent=None, drop_after=None):
        n = 0
        try:
            while True:
                d = a.recv(4096)
                if not d:
                    break
                if limit is not None and n + len(d) > limit:
                    b.sendall(d[:max(0, limit - n)])
                    a.close()
                    b.close()
                    return
                n += len(d)
                if sent is not None:
                    sent[0] += len(d)
                if drop_after is not None and drop_after[0] > 150:      # 요청 줄(약 50바이트) 뒤 묶음까지 보냈으면 응답은 버린다
                    continue
                b.sendall(d)
            b.shutdown(socket.SHUT_WR)
        except OSError:
            pass


def load(kit, rel, name):
    sp = importlib.util.spec_from_file_location(name, Path(kit) / rel)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *a], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60, stdin=subprocess.DEVNULL, **NOWIN)


def leftovers(port):
    import psutil
    out = []
    for p in psutil.process_iter(["name", "cmdline"]):
        try:
            if "git" in (p.info["name"] or "").lower() and str(port) in " ".join(p.info["cmdline"] or []):
                out.append(p)
        except psutil.Error:
            pass
    return out


def main(kit, work, only=""):
    kit, work = Path(kit).resolve(), Path(work).resolve()
    work.mkdir(parents=True)
    sys.path[:0] = [str(kit / ".claude/scripts"), str(kit / ".claude/scripts/lib")]
    seed, bare, clone = work / "seed", work / "srv" / "r.git", work / "clone"
    bare.parent.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", str(seed)], check=True, **NOWIN)
    (seed / "a.txt").write_bytes(__import__("os").urandom(200_000))
    g(seed, "add", ".")
    g(seed, "commit", "-qm", "1")
    subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(bare)], check=True, **NOWIN)
    subprocess.run(["git", "clone", "-q", str(bare), str(clone)], check=True, **NOWIN)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        dport = s.getsockname()[1]
    daemon = subprocess.Popen(["git", "daemon", "--listen=127.0.0.1", f"--port={dport}", f"--base-path={bare.parent}", "--export-all",
                               "--enable=receive-pack", "--reuseaddr"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **NOWIN)
    relay = Relay(dport)
    url = f"git://127.0.0.1:{relay.port}/r.git"
    g(clone, "remote", "set-url", "origin", url)
    g(clone, "config", "sendpack.sideband", "false")      # Windows git daemon 은 이 설정이 없으면 정상 push 도 멈춘다
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        closed = s.getsockname()[1]
    acr, dp, wg = load(kit, ".claude/scripts/ai-collab-report.py", "acr"), load(kit, ".claude/scripts/doc-publish.py", "dp"), load(kit, ".claude/scripts/lib/worker_git.py", "wg")
    import runner
    real_tree = runner.run_tree
    runner.run_tree = lambda argv, timeout=8, **k: real_tree(argv, min(timeout, 8), **k)      # 시험 시간만 줄임 (운영 상한 30~120초)
    calls = {"보고 도구 _run_net": lambda *a: acr._run_net(["git", "-C", str(clone), *a], 8),
             "문서 게시 _run": lambda *a: dp._run(clone, *a, timeout=8),
             "일꾼 git _git": lambda *a: wg._git(clone, *a)}
    res = []

    def run(label, name, fn, *a):
        before = g(clone, "rev-parse", "origin/main").stdout.strip()
        t = time.time()
        box = {}

        def body():
            try:
                r = fn(*a)
                box["r"] = f"rc={r.returncode} {(r.stderr or '').strip().splitlines()[-1:] }"
            except Exception as e:
                box["r"] = f"예외 {type(e).__name__}"
        th = threading.Thread(target=body, daemon=True)
        th.start()
        th.join(25)
        sec = round(time.time() - t, 1)
        left = leftovers(relay.port)
        res.append({"상황": label, "호출": name, "결과": box.get("r", "25초 안에 돌아오지 않음"), "초": sec, "남은 git": [p.info["name"] for p in left],
                    "원격 추적 값 그대로": g(clone, "rev-parse", "origin/main").stdout.strip() == before, "저장소 검사": g(clone, "fsck", "--connectivity-only").returncode})
        for p in left:
            p.kill()
        for c in relay.hold:
            c.close()
        relay.hold.clear()
        th.join(5)

    ref = "+refs/heads/main:refs/remotes/origin/main"
    try:
        time.sleep(1)
        for name, fn in ({} if only == "push" else calls).items():
            relay.mode = "pass"
            run("정상", name, fn, "fetch", "-q", "origin", ref)
            run("연결 거부", name, fn, "fetch", "-q", f"git://127.0.0.1:{closed}/r.git", ref)
            relay.mode = "hang"
            run("응답 없음 git://", name, fn, "fetch", "-q", "origin", ref)
            run("응답 없음 http://", name, fn, "fetch", "-q", f"http://127.0.0.1:{relay.port}/r.git", ref)
            (seed / "a.txt").write_bytes(__import__("os").urandom(200_000))
            g(seed, "commit", "-qam", name)
            g(seed, "push", "-q", str(bare), "main")
            relay.mode, relay.limit = "cut", 60_000
            run("받는 중 끊김", name, fn, "fetch", "-q", "origin", ref)
            relay.mode = "pass"
            run("재연결", name, fn, "fetch", "-q", "origin", ref)
            res[-1]["새 커밋 받음"] = g(clone, "rev-parse", "origin/main").stdout == g(seed, "rev-parse", "HEAD").stdout
        # 승인된 push: 올라갔는데 응답만 잃은 경우와 연결 거부
        db = work / "gate.db"
        with sqlite3.connect(db) as c:
            c.execute("CREATE TABLE tasks(task_id TEXT, approval_state TEXT, status TEXT, risk_detail TEXT)")
        wg._gate = lambda: type("G", (), {"get_db_path": staticmethod(lambda: db)})
        g(clone, "reset", "-q", "--hard", "origin/main")
        for label, mode, limit in (("push 연결 거부", "refuse", 0), ("push 응답 유실", "lost_reply", 0), ("push 정상", "pass", 0)):
            (clone / "b.txt").write_text(label, encoding="utf-8")
            g(clone, "add", ".")
            g(clone, "commit", "-qm", label)
            sha = g(clone, "rev-parse", "HEAD").stdout.strip()
            with sqlite3.connect(db) as c:
                c.execute("INSERT INTO tasks VALUES(?,?,?,?)", ("push-" + str(len(res)), "approved", "", json.dumps({"detail": {
                    "root": str(clone), "commit": sha, "remote": "origin", "branch": "main"}})))
            g(clone, "remote", "set-url", "origin", f"git://127.0.0.1:{closed}/r.git" if mode == "refuse" else url)
            relay.mode, relay.limit = ("pass" if mode == "refuse" else mode), limit
            t = time.time()
            r = wg.push_approved(clone)
            with sqlite3.connect(db) as c:
                st = c.execute("SELECT approval_state FROM tasks ORDER BY rowid DESC LIMIT 1").fetchone()[0]
            res.append({"상황": label, "보고": r[-1].get("pushed"), "승인 상태": st, "실제로 올라감": g(bare, "rev-parse", "main").stdout.strip() == sha, "초": round(time.time() - t, 1)})
    finally:
        daemon.kill()
        for p in leftovers(dport):
            p.kill()
        relay.s.close()
    for r in res:
        print(json.dumps(r, ensure_ascii=False))


if __name__ == "__main__":
    main(*sys.argv[1:4])
