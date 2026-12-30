"""R375 a56dc4a2 «네트워크차단격리» — SVN·Git+SVN 혼합 경로의 loopback 단절·무응답·전송 중 끊김·재연결.

범위: 임시 폴더의 svnadmin 저장소 + 127.0.0.1 의 svnserve(이 실행이 띄운 pid 만) + 이 프로세스 안의 가짜 endpoint.
실제 NIC·방화벽·외부 네트워크·다른 SVN 저장소·운영 원장은 건드리지 않는다 (실제 네트워크 시험 = 사용자 보류 · 미실시).
이 실행이 직접 부르는 svn 은 모두 `--non-interactive --config-dir <임시>`.
킷 소비자(vcs_capability 등)는 생산 코드 그대로 호출한다 (수정 없음).

작업본이 아는 주소(포트 S)는 고정이고, 단계마다 S 에서 듣는 것이 바뀐다:
  P1 정상        svnserve(S)
  P2 단절        없음 (이 실행이 띄운 svnserve pid 종료 → 연결 거부)
  P3 무응답      연결만 받고 아무것도 보내지 않는 소켓(S)
  P4 전송 중 끊김 S 의 중계기 → svnserve(S2) · 서버→클라이언트 바이트가 상한을 넘으면 양쪽을 닫음
  P5 재연결      svnserve(S) 재기동 → 갱신 → 로컬 변경 1회 커밋 → 같은 커밋 재시도(중복 0 확인)

실행:  python a56dc4a2_svn_loopback_20261217.py            (JSON 을 표준 출력)
       python a56dc4a2_svn_loopback_20261217.py --md       (옆의 .md 결과 문서도 다시 씀)
종료 코드: 0 = 전 칸 PASS · 1 = FAIL 있음 · 3 = UNKNOWN 있음(합격 아님)
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
SCRIPTS = KIT / ".claude" / "scripts"
LIB = SCRIPTS / "lib"
PY = [sys.executable, "-X", "utf8"]
SID = "a56dc4a2-svn-loopback"
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CTRL_TIMEOUT = 12          # 이 실행이 직접 부르는 svn 대조 명령의 상한(초) — 넘으면 내 자식만 종료
CHECK_TIMEOUT = 180        # 킷 소비자 묶음 1회의 상한(초) — 무한 대기 판정 기준
BIG_BYTES = 6 * 1024 * 1024
CUT_AFTER = 1024 * 1024    # 전송 중 끊김: 서버→클라이언트 누적 바이트
_MASK: list = []
_OWNED: list = []          # 이 실행이 띄운 svnserve Popen


def mask(s) -> str:
    s = str(s)
    for raw, label in _MASK:
        for v in {raw, raw.replace("\\", "/"), raw.replace("\\", "\\\\"), raw.replace("\\", "%5C")}:
            if v:
                i = 0
                low, lv = s.lower(), v.lower()
                while True:
                    i = low.find(lv, i)
                    if i < 0:
                        break
                    s = s[:i] + label + s[i + len(v):]
                    low = s.lower()
                    i += len(label)
    return s


def _run(args, cwd=None, timeout=60, check=True):
    p = subprocess.run([str(a) for a in args], cwd=str(cwd) if cwd else None, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL,
                       creationflags=NOWIN)
    if check and p.returncode:
        raise RuntimeError("%s → rc=%d · %s" % (mask(args[:5]), p.returncode, mask((p.stderr or p.stdout).strip()[:400])))
    return p


def _ctrl(args, cwd, timeout=CTRL_TIMEOUT) -> dict:
    """대조 명령(킷 밖 · 서버에 실제로 닿는 svn) — rc·소요·오류 첫 줄. 시간 초과 = 내 자식만 종료."""
    t0 = time.monotonic()
    p = subprocess.Popen([str(a) for a in args], cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         stdin=subprocess.DEVNULL, creationflags=NOWIN)
    try:
        out, err = p.communicate(timeout=timeout)
        rc, timed = p.returncode, False
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate(timeout=15)
        rc, timed = None, True
    out, err = _dec(out), _dec(err)
    return {"cmd": mask(" ".join(str(a) for a in args)), "rc": rc, "timed_out": timed,
            "sec": round(time.monotonic() - t0, 2),
            "stderr": mask(" | ".join(x.strip() for x in err.strip().splitlines()[:3]))[:400],
            "stdout_tail": mask(" | ".join(x.rstrip() for x in out.strip().splitlines()[-4:]))[:400]}


def _dec(b: bytes) -> str:
    """svn 의 오류문은 OS 언어(ANSI 코드페이지)로 나온다 — UTF-8 이 아니면 로케일 인코딩으로."""
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        return b.decode("mbcs" if os.name == "nt" else "utf-8", "replace")   # -X utf8 에서도 ANSI 코드페이지로


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()[:16]


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _port_state(port: int) -> str:
    """'svnserve'(인사말 확인) · 'refused' · 'silent'(연결은 되나 2초 무응답) · 'other'."""
    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect(("127.0.0.1", port))
    except OSError:
        s.close()
        return "refused"
    try:
        data = s.recv(64)
    except socket.timeout:
        return "silent"
    except OSError:
        return "other"
    finally:
        s.close()
    return "svnserve" if data.startswith(b"( success") else "other"


def start_svnserve(repo: Path, port: int, log: Path) -> subprocess.Popen:
    exe = shutil.which("svnserve")
    last = ""
    for _ in range(10):
        fh = open(log, "ab")
        p = subprocess.Popen([exe, "-d", "--foreground", "--listen-host", "127.0.0.1", "--listen-port", str(port),
                              "-r", str(repo)], stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
                             creationflags=NOWIN)
        fh.close()
        end = time.monotonic() + 8
        while time.monotonic() < end and p.poll() is None:
            if _port_state(port) == "svnserve":
                _OWNED.append(p)
                return p
            time.sleep(0.2)
        if p.poll() is None:
            p.kill()
            p.wait(10)
        last = "rc=%s" % p.returncode
        time.sleep(1)
    raise RuntimeError("svnserve 기동 실패 (포트 %d · %s)" % (port, last))


def stop_owned(p: subprocess.Popen) -> dict:
    """이 실행이 띄운 pid 만 종료."""
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait(10)
    return {"pid_owned": True, "exit": p.returncode}


class Silent:
    """연결만 받고 아무것도 보내지 않는다."""

    def __init__(self, port: int):
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(16)
        self.sock.settimeout(0.2)
        self.conns, self.stop = [], False
        self.t = threading.Thread(target=self._loop, daemon=True)
        self.t.start()

    def _loop(self):
        while not self.stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                continue
            self.conns.append(c)

    def close(self):
        self.stop = True
        self.t.join(3)
        for c in self.conns:
            try:
                c.close()
            except OSError:
                pass
        self.sock.close()


class CutProxy:
    """port → backend 중계 · 서버→클라이언트 누적이 limit 을 넘으면 양쪽을 닫는다 (전송 중 끊김)."""

    def __init__(self, port: int, backend: int, limit: int):
        self.backend, self.limit = backend, limit
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", port))
        self.sock.listen(16)
        self.sock.settimeout(0.2)
        self.conn_count, self.relayed, self.cuts, self.stop = 0, 0, 0, False
        self.socks: list = []
        self.t = threading.Thread(target=self._loop, daemon=True)
        self.t.start()

    def _loop(self):
        while not self.stop:
            try:
                c, _ = self.sock.accept()
            except OSError:
                continue
            self.conn_count += 1
            try:
                b = socket.create_connection(("127.0.0.1", self.backend), timeout=5)
            except OSError:
                c.close()
                continue
            self.socks += [c, b]
            threading.Thread(target=self._pump, args=(c, b, False), daemon=True).start()
            threading.Thread(target=self._pump, args=(b, c, True), daemon=True).start()

    def _pump(self, src, dst, counted):
        sent = 0
        try:
            while not self.stop:
                data = src.recv(65536)
                if not data:
                    break
                if counted and sent + len(data) > self.limit:
                    dst.sendall(data[: max(0, self.limit - sent)])
                    self.relayed += max(0, self.limit - sent)
                    self.cuts += 1
                    break
                dst.sendall(data)
                if counted:
                    sent += len(data)
                    self.relayed += len(data)
        except OSError:
            pass
        for s in (src, dst):
            try:
                s.close()
            except OSError:
                pass

    def close(self):
        self.stop = True
        self.t.join(3)
        for s in self.socks:
            try:
                s.close()
            except OSError:
                pass
        self.sock.close()


# ── 킷 소비자 묶음 (별도 프로세스 · 생산 코드 그대로) ─────────────────────────────────────────
def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _check(root: Path) -> dict:
    sys.path.insert(0, str(LIB))
    import vcs_capability as vc
    out: dict = {"sec": {}}

    def timed(name, fn):
        t0 = time.monotonic()
        try:
            v = fn()
        except Exception as e:  # noqa: BLE001 — 예외도 결과로 기록 (숨기지 않음)
            v = {"EXCEPTION": "%s: %s" % (type(e).__name__, str(e)[:200])}
        out["sec"][name] = round(time.monotonic() - t0, 2)
        return v

    det = timed("detect", lambda: vc.detect(root))
    out["detect"] = {"kind": det["kind"], "tool_ok": det["tool_ok"], "reasons": det["reasons"],
                     "caps_state": {k: v["state"] for k, v in det.get("caps", {}).items()}}
    out["changes"] = timed("changes", lambda: vc.changes(root))
    out["wc_identity_svn"] = timed("wc_identity", lambda: vc.wc_identity(det, "svn"))
    out["svn_modified"] = timed("svn_modified", lambda: vc.svn_modified(det))

    def ledger():
        rl = _load("a56n_request_ledger", SCRIPTS / "request-ledger.py")
        rl.ROOT = root
        rl.LEDGER = root / ".claude" / "state" / "request-ledger.json"
        return rl._change_list({"ts": "2000-01-01T00:00:00+00:00"})
    out["request_ledger_change_list"] = timed("request_ledger", ledger)

    def solution():
        ss = _load("a56n_save_solution", SCRIPTS / "save_solution.py")
        h = hashlib.sha256((root / "calc.py").read_bytes()).hexdigest()[:16]
        return ss._session_evidence("2000-01-01 00:00:00", {"calc.py": {h}}, root=root)
    out["save_solution_session_evidence"] = timed("save_solution", solution)

    def verifier():
        iv = _load("a56n_independent_verifier", LIB / "independent_verifier.py")
        iv.ROOT = root
        return sorted(iv.changed_paths(root))
    out["independent_verifier_changed_paths"] = timed("independent_verifier", verifier)

    def sync():
        sp = _load("a56n_sync_plugins", SCRIPTS / "sync-plugins.py")
        sp.REPO_ROOT = root
        return sorted({f.relative_to(root).as_posix() for d in ("commands", "skills", "agents") for f in (root / ".claude" / d).glob("*.md")} - (sp._committed_paths() or set()))      # 덮지 않고 보호할 것 = 커밋된 그대로라고 확인되지 않은 것
    out["sync_plugins_uncommitted_paths"] = timed("sync_plugins", sync)

    def cli():
        k = subprocess.run([*PY, str(LIB / "vcs_capability.py"), "kind", str(root)], capture_output=True, timeout=120,
                           creationflags=NOWIN)
        c = subprocess.run([*PY, str(LIB / "vcs_capability.py"), "changed", str(root)], cwd=str(root),
                           capture_output=True, timeout=120, creationflags=NOWIN)
        return {"kind": k.stdout.decode("utf-8", "replace").strip(), "kind_rc": k.returncode,
                "changed_rc": c.returncode, "files": c.stdout.decode("utf-8", "replace").splitlines(),
                "stderr": c.stderr.decode("utf-8", "replace").strip()}
    out["cli"] = timed("cli", cli)
    return out


def run_check(root: Path) -> dict:
    t0 = time.monotonic()
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(root), PYTHONIOENCODING="utf-8")
    try:
        p = subprocess.run([*PY, str(Path(__file__).resolve()), "--check", str(root)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=CHECK_TIMEOUT, env=env, creationflags=NOWIN,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"hung": True, "sec_total": round(time.monotonic() - t0, 2)}
    took = round(time.monotonic() - t0, 2)
    try:
        r = json.loads(p.stdout.splitlines()[-1])
    except (ValueError, IndexError):
        return {"hung": False, "sec_total": took, "rc": p.returncode, "error": mask((p.stderr or p.stdout)[-600:])}
    r.update(hung=False, sec_total=took, rc=p.returncode)
    return r


def _incomplete(check: dict) -> bool:
    """작업본이 미완성이라고 세 소비자(변경 목록·작업본 식별·명령줄)가 모두 알리는가 — 하나만 알리면 예외로 드러낸다."""
    got = {"changes": check.get("changes", {}).get("wc_complete") is False,
           "identity": (check.get("wc_identity_svn") or {}).get("complete") is False,
           "cli": "미완성" in str((check.get("cli") or {}).get("stderr"))}
    if len(set(got.values())) != 1:
        raise AssertionError("소비자마다 미완성 표시가 다름: %s" % got)
    return got["changes"]


def _stable(check: dict) -> str:
    """단계 간 비교용 — 시간·종료 여부를 뺀 소비자 결과 전체."""
    d = {k: v for k, v in check.items() if k not in ("sec", "sec_total", "hung", "rc")}
    # 작업본 리비전은 갱신(update)으로 바뀌는 값 — 따로 표에 적고 «로컬 변경 관점» 비교에서는 뺀다
    d = json.loads(json.dumps(d))
    if isinstance(d.get("wc_identity_svn"), dict):
        d["wc_identity_svn"].pop("revision", None)
        d["wc_identity_svn"].pop("complete", None)
    # 12-17 F1 수정 뒤: «받다 만 작업본» 표시는 이어받기 전에만 붙는 값 — 여기서는 빼고, P5 에서 있어야 할 때 있고 없어야 할 때 없는지 따로 판정
    for k in ("changes", "request_ledger_change_list"):
        if isinstance(d.get(k), dict):
            d[k].pop("wc_complete", None)
            d[k]["reasons"] = [x for x in d[k].get("reasons") or [] if "미완성" not in x]
    if isinstance(d.get("cli"), dict) and "미완성" in str(d["cli"].get("stderr")):
        d["cli"]["stderr"] = ""
    if isinstance(d.get("save_solution_session_evidence"), dict):
        for k in ("subjects", "evidence"):
            d["save_solution_session_evidence"].pop(k, None)
    return _sha(json.dumps(d, ensure_ascii=False, sort_keys=True).encode("utf-8"))


# ── fixture ────────────────────────────────────────────────────────────────────────────
def build_env(tmp: Path, kind: str, cfg: Path) -> dict:
    base = tmp / kind
    base.mkdir()
    repo = base / "repo"
    _run(["svnadmin", "create", repo])
    (repo / "conf" / "svnserve.conf").write_text("[general]\nanon-access = write\nauth-access = write\n", encoding="utf-8")
    port = _free_port()
    log = base / "svnserve.log"
    srv = start_svnserve(repo, port, log)
    url = "svn://127.0.0.1:%d" % port
    S = ["--non-interactive", "--config-dir", str(cfg)]
    root = base / "work copy"
    _run(["svn", "checkout", "-q", *S, url, root])
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (root / ".claude" / "commands").mkdir(parents=True)
    probe = root / ".claude" / "commands" / "probe.md"
    probe.write_text("baseline\n", encoding="utf-8")
    _run(["svn", "add", *S, "calc.py", ".claude"], cwd=root)
    _run(["svn", "commit", "-q", *S, "-m", "baseline"], cwd=root)
    if kind == "both":
        _run(["git", "-C", root, "init", "-q"])
        for k, v in (("user.email", "a56@example.invalid"), ("user.name", "a56 fixture"), ("core.autocrlf", "false")):
            _run(["git", "-C", root, "config", k, v])
        (root / ".git" / "info" / "exclude").write_text(".svn/\n", encoding="utf-8")
        _run(["git", "-C", root, "add", "-A"])
        _run(["git", "-C", root, "commit", "-qm", "baseline"])
    # 다른 작업본에서 큰 파일을 올려 둔다 → 주 작업본은 r1 그대로 (갱신할 것이 서버에 있음)
    feeder = base / "feeder"
    _run(["svn", "checkout", "-q", *S, url, feeder])
    (feeder / "big.bin").write_bytes(os.urandom(BIG_BYTES))
    _run(["svn", "add", "-q", *S, "big.bin"], cwd=feeder)
    _run(["svn", "commit", "-q", *S, "-m", "big"], cwd=feeder, timeout=120)
    # 로컬 변경 + 상태·원장 fixture
    (root / "calc.py").write_text("def add(a, b):\n    return int(a) + int(b)\n", encoding="utf-8")
    probe.write_text("changed\n", encoding="utf-8")
    state = root / ".claude" / "state"
    state.mkdir()
    (state / "request-ledger.json").write_text(json.dumps(
        {"requests": [{"id": "R1", "ts": "2000-01-01T00:00:00+00:00", "text": "fixture", "status": "open"}]},
        ensure_ascii=False, indent=2), encoding="utf-8")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(str(state / "orca.db"))
    try:
        conn.execute("CREATE TABLE file_audit (ts TEXT, path TEXT, session_id TEXT, hash TEXT)")
        conn.executemany("INSERT INTO file_audit VALUES (?, ?, ?, ?)", [
            (now, str(root / "calc.py"), SID, _sha((root / "calc.py").read_bytes())),
            (now, str(probe), SID, _sha(probe.read_bytes()))])
        conn.commit()
    finally:
        conn.close()
    return {"kind": kind, "base": base, "repo": repo, "root": root, "port": port, "log": log, "srv": srv, "S": S}


def snapshot(e: dict) -> dict:
    root = e["root"]
    st = root / ".claude" / "state"
    h = {"ledger": _sha((st / "request-ledger.json").read_bytes()), "orca_db": _sha((st / "orca.db").read_bytes()),
         "calc.py": _sha((root / "calc.py").read_bytes()),
         "probe.md": _sha((root / ".claude" / "commands" / "probe.md").read_bytes())}
    d = _run(["svn", "diff", *e["S"]], cwd=root, check=False)
    h["svn_diff"] = _sha(d.stdout.encode("utf-8")) if d.returncode == 0 else "rc=%d" % d.returncode
    if e["kind"] == "both":
        g1 = _run(["git", "-C", root, "rev-parse", "HEAD"], check=False).stdout.strip()
        g2 = _run(["git", "-C", root, "status", "--porcelain=v1"], check=False).stdout
        h["git_head_status"] = _sha((g1 + "\n" + g2).encode("utf-8"))
    return h


def youngest(e: dict):
    p = _run(["svn", "info", "--show-item", "revision", *e["S"], e["repo"].as_uri()], check=False)
    return int(p.stdout.strip()) if p.returncode == 0 and p.stdout.strip().isdigit() else None


NEED = ("calc.py", ".claude/commands/probe.md")


def observe(e: dict, label: str, expect_port: str, ctrl_args=None) -> dict:
    root = e["root"]
    row = {"phase": label, "port_state": _port_state(e["port"]), "port_expected": expect_port}
    row["control"] = _ctrl(ctrl_args or ["svn", "status", "-u", *e["S"]], root)
    row["check"] = run_check(root)
    row["stable"] = _stable(row["check"]) if "changes" in row["check"] else None
    row["hash"] = snapshot(e)
    return row


def judge_fault(row: dict, base: dict) -> tuple:
    """단절·무응답·끊김 단계 판정 → (PASS|FAIL|UNKNOWN, 사유들)."""
    why = []
    c = row["check"]
    if row["port_state"] != row["port_expected"]:
        return "UNKNOWN", ["endpoint 상태가 의도와 다름: %s" % row["port_state"]]
    if row["control"]["rc"] == 0:
        return "UNKNOWN", ["대조 명령이 성공함 — 장애가 실제로 걸리지 않음"]
    if c.get("hung"):
        return "FAIL", ["킷 소비자 묶음이 %d초 안에 끝나지 않음" % CHECK_TIMEOUT]
    if "changes" not in c:
        return "FAIL", ["킷 소비자 실행 오류: %s" % c.get("error", "")[:200]]
    ch = c["changes"]
    if ch.get("known"):
        miss = [f for f in NEED if f not in ch.get("files", [])]
        if miss:
            why.append("로컬 변경 목록에서 빠짐: %s" % miss)
    # known=False 는 «모름» 으로 정직 보고 = 허용 (정상으로 보고하지 않음) · CLI 종료 코드 3 과 짝이어야 함
    if not ch.get("known") and c["cli"].get("changed_rc") != 3:
        why.append("목록을 모르는데 CLI 종료 코드가 3 이 아님: %s" % c["cli"].get("changed_rc"))
    for k in ("ledger", "orca_db", "calc.py", "probe.md", "svn_diff", "git_head_status"):
        if k in base["hash"] and row["hash"].get(k) != base["hash"][k]:
            why.append("바이트/상태 변함: %s" % k)
    return ("FAIL" if why else "PASS"), why


def run_env(tmp: Path, kind: str, cfg: Path) -> dict:
    e = build_env(tmp, kind, cfg)
    root, S = e["root"], e["S"]
    res = {"environment": kind, "phases": [], "verdict": {}, "notes": []}
    silent = proxy = srv2 = None
    try:
        # P1 정상
        p1 = observe(e, "P1 정상", "svnserve")
        res["phases"].append(p1)
        c1 = p1["check"]
        ok1 = (p1["control"]["rc"] == 0 and "changes" in c1 and c1["changes"]["known"]
               and all(f in c1["changes"]["files"] for f in NEED) and p1["port_state"] == "svnserve")
        res["verdict"]["P1 정상"] = ("PASS" if ok1 else "FAIL", [] if ok1 else ["정상 단계 전제 실패"])
        r_before = youngest(e)

        # P2 단절 — 이 실행이 띄운 svnserve pid 종료
        res["notes"].append("P2 종료: %s" % stop_owned(e["srv"]))
        p2 = observe(e, "P2 단절(서버 종료)", "refused")
        res["phases"].append(p2)
        res["verdict"]["P2 단절(서버 종료)"] = judge_fault(p2, p1)

        # P3 무응답 endpoint (같은 포트)
        silent = Silent(e["port"])
        p3 = observe(e, "P3 무응답 endpoint", "silent")
        p3["endpoint_conns"] = len(silent.conns)
        silent.close()
        silent = None
        res["phases"].append(p3)
        v3 = judge_fault(p3, p1)
        if v3[0] == "PASS" and p3["endpoint_conns"] < 1:
            v3 = ("UNKNOWN", ["가짜 endpoint 가 연결을 받지 못함"])
        res["verdict"]["P3 무응답 endpoint"] = v3

        # P4 전송 중 끊김 — svnserve 는 다른 포트, 작업본이 아는 포트엔 끊는 중계기
        port2 = _free_port()
        srv2 = start_svnserve(e["repo"], port2, e["log"])
        proxy = CutProxy(e["port"], port2, CUT_AFTER)
        p4 = observe(e, "P4 전송 중 끊김", "svnserve", ctrl_args=["svn", "update", *S])
        p4["proxy"] = {"conns": proxy.conn_count, "relayed_bytes": proxy.relayed, "cuts": proxy.cuts}
        p4["svn_status_raw"] = mask(_run(["svn", "status", *S], cwd=root, check=False).stdout)[:400]
        p4["big_bin_in_wc"] = (root / "big.bin").exists()
        xml = _run(["svn", "status", "--xml", "--depth", "empty", *S, "."], cwd=root, check=False).stdout
        import re as _re
        p4["root_wc_status_xml"] = mask(" ".join(_re.findall(r"<wc-status[^>]*>", xml, flags=_re.S)))[:300].replace("\n", " ")
        proxy.close()
        proxy = None
        stop_owned(srv2)
        srv2 = None
        res["phases"].append(p4)
        v4 = judge_fault(p4, p1)
        if v4[0] == "PASS" and p4["proxy"]["cuts"] < 1:
            v4 = ("UNKNOWN", ["중계기가 전송을 끊지 못함 (끊기 전에 끝남)"])
        res["verdict"]["P4 전송 중 끊김"] = v4

        # P5 재연결 — 같은 포트에 svnserve 재기동
        e["srv"] = start_svnserve(e["repo"], e["port"], e["log"])
        p5 = observe(e, "P5 재연결(같은 포트)", "svnserve")
        res["phases"].append(p5)
        why5 = []
        if p5["control"]["rc"] != 0:
            why5.append("재연결 뒤 대조 명령 실패")
        if p5["stable"] != p1["stable"]:
            why5.append("재연결 뒤 소비자 결과(로컬 변경 관점)가 P1 과 다름")
        resume = {}
        up = _ctrl(["svn", "update", *S], root, timeout=120)
        if up["rc"] != 0:
            resume["cleanup"] = _ctrl(["svn", "cleanup", *S], root, timeout=60)
            up = _ctrl(["svn", "update", *S], root, timeout=120)
        resume["update"] = up
        resume["big_bin_sha_matches_feeder"] = ((root / "big.bin").exists() and
                                                _sha((root / "big.bin").read_bytes()) == _sha((e["base"] / "feeder" / "big.bin").read_bytes()))
        resume["local_change_kept_after_update"] = (_sha((root / "calc.py").read_bytes()) == p1["hash"]["calc.py"]
                                                    and _sha((root / ".claude" / "commands" / "probe.md").read_bytes()) == p1["hash"]["probe.md"])
        targets = ["calc.py", ".claude/commands/probe.md"]
        resume["commit_1"] = _ctrl(["svn", "commit", *S, "-m", "after reconnect", *targets], root, timeout=60)
        r_mid = youngest(e)
        resume["commit_2_same_request"] = _ctrl(["svn", "commit", *S, "-m", "after reconnect", *targets], root, timeout=60)
        r_after = youngest(e)
        resume["revision"] = {"before": r_before, "after_first_commit": r_mid, "after_repeat": r_after}
        post = run_check(root)
        resume["svn_modified_after_commit"] = post.get("svn_modified")
        resume["incomplete_shown"] = {"before_update": _incomplete(p5["check"]), "after_update": _incomplete(post)}
        resume["changes_after_commit"] = {k: post.get("changes", {}).get(k) for k in ("kind", "known", "complete", "files")}
        resume["state_bytes_same_as_P1"] = all(snapshot(e)[k] == p1["hash"][k] for k in ("ledger", "orca_db"))
        p5["resume"] = resume
        if up["rc"] != 0:
            why5.append("재연결 뒤 update 실패")
        if not resume["big_bin_sha_matches_feeder"]:
            why5.append("끊겼던 파일이 재개 뒤 원본과 다름")
        if not resume["local_change_kept_after_update"]:
            why5.append("update 가 로컬 변경을 바꿈")
        if resume["commit_1"]["rc"] != 0 or r_before is None or r_mid != r_before + 1:
            why5.append("커밋 1회가 리비전 +1 이 아님")
        if r_after != r_mid:
            why5.append("같은 커밋 재시도가 리비전을 또 만듦 (중복)")
        if resume["svn_modified_after_commit"] not in ([],):
            why5.append("커밋 뒤에도 SVN 수정 목록이 남음: %s" % resume["svn_modified_after_commit"])
        if resume["incomplete_shown"] != {"before_update": True, "after_update": False}:
            why5.append("미완성 표시가 이어받기 전후와 맞지 않음: %s" % resume["incomplete_shown"])
        if not resume["state_bytes_same_as_P1"]:
            why5.append("상태·원장 파일 바이트 변함")
        res["verdict"]["P5 재연결(같은 포트)"] = ("FAIL" if why5 else "PASS", why5)
    finally:
        for x in (silent, proxy):
            if x is not None:
                x.close()
        for p in (srv2, e.get("srv")):
            if p is not None:
                stop_owned(p)
    res["port"] = "S"
    return res


def _appdata_svn_digest():
    """사용자 SVN 설정 폴더의 이름·크기·수정 시각만 (내용은 읽지 않음) — 킷 내부 svn 호출이 건드렸는지 확인용."""
    d = Path(os.environ.get("APPDATA", "")) / "Subversion"
    if not d.is_dir():
        return "absent"
    items = []
    for base, _dirs, names in os.walk(d):
        for n in names:
            try:
                st = os.stat(os.path.join(base, n))
                items.append("%s|%d|%d" % (os.path.relpath(os.path.join(base, n), d), st.st_size, st.st_mtime_ns))
            except OSError:
                items.append("%s|?" % n)
    return _sha("\n".join(sorted(items)).encode("utf-8")) + ":%d" % len(items)


def _alive(pid: int):
    try:
        import psutil
        return psutil.pid_exists(pid)
    except ImportError:
        return None


def _my_children():
    try:
        import psutil
        return sorted("%s:%d" % (c.name(), c.pid) for c in psutil.Process().children(recursive=True) if c.is_running())
    except ImportError:
        return None


def run() -> dict:
    tools = {t: bool(shutil.which(t)) for t in ("svn", "svnadmin", "svnserve", "git")}
    out = {"executed_at": datetime.now().astimezone().isoformat(timespec="seconds"), "tools": tools, "envs": [],
           "versions": {}}
    if not all(tools.values()):
        out["result"] = "UNKNOWN"
        out["reason"] = "필요 도구 없음: %s (설치하지 않음)" % [t for t, ok in tools.items() if not ok]
        return out
    for t in ("svn", "svnserve", "git"):
        out["versions"][t] = _run([t, "--version"], check=False).stdout.splitlines()[0].strip()
    out["versions"]["python"] = sys.version.split()[0]
    before_cfg = _appdata_svn_digest()
    td = tempfile.TemporaryDirectory(prefix="a56n-", ignore_cleanup_errors=True)
    tmp = Path(td.name).resolve()
    _MASK.extend([(str(tmp), "<TMP>"), (str(Path(td.name)), "<TMP>"), (tmp.as_uri()[8:], "<TMP>"), (str(KIT), "<KIT>"),
                  (str(Path.home()), "<HOME>"), (os.environ.get("USERNAME") or "\0", "<USER>"),
                  (socket.gethostname() or "\0", "<HOST>")])
    try:
        cfg = tmp / "svncfg"
        cfg.mkdir()
        for kind in ("svn", "both"):
            try:
                out["envs"].append(run_env(tmp, kind, cfg))
            except Exception as e:  # noqa: BLE001 — fixture 실패 = UNKNOWN (합격 아님)
                out["envs"].append({"environment": kind, "phases": [], "notes": [],
                                    "verdict": {"fixture": ("UNKNOWN", [mask("%s: %s" % (type(e).__name__, e))[:400]])}})
    finally:
        for p in _OWNED:
            stop_owned(p)
        time.sleep(0.5)
        out["cleanup"] = {"owned_svnserve": len(_OWNED),
                          "owned_alive_after": [_alive(p.pid) for p in _OWNED if _alive(p.pid) is not False],
                          "children_alive_after": _my_children()}
        td.cleanup()
        out["cleanup"]["temp_dir_removed"] = not tmp.exists()
    out["user_svn_config_unchanged"] = (before_cfg == _appdata_svn_digest())
    flat = [v[0] for env in out["envs"] for v in env["verdict"].values()]
    clean = (out["cleanup"]["owned_alive_after"] == [] and out["cleanup"]["children_alive_after"] == [])
    out["result"] = ("FAIL" if "FAIL" in flat or not clean else "UNKNOWN" if "UNKNOWN" in flat or not flat else "PASS")
    return out


# ── 결과 문서 ───────────────────────────────────────────────────────────────────────────
def to_md(r: dict) -> str:
    L = ["# a56dc4a2 «네트워크차단격리» — SVN·Git+SVN 혼합 loopback 단절·재연결 (로컬 격리 범위)", "",
         "실행: %s · 도구: %s" % (r["executed_at"], " · ".join("%s `%s`" % kv for kv in r.get("versions", {}).items())),
         "재실행: `python .ai-collab/evidence/R375/a56dc4a2_svn_loopback_20261217.py --md` (종료 코드 0 = 전 칸 PASS · 1 = FAIL · 3 = UNKNOWN)",
         "", "**실제 네트워크 시험(실제 NIC·방화벽·외부망 단절)은 사용자 보류라 하지 않았다.** 이 문서는 임시 폴더의 "
         "svnadmin 저장소와 127.0.0.1 의 임시 endpoint 만 쓴 격리 재현이며, «네트워크시험» 기준의 합격 근거가 아니다.", "",
         "전체 판정(이 격리 범위): **%s**" % r["result"], ""]
    if not r["envs"]:
        L += ["미실행: %s" % r.get("reason", ""), ""]
        return "\n".join(L)
    L += ["## 방법", "",
          "- 저장소: `svnadmin create <TMP>/<환경>/repo` · 익명 쓰기 허용(`conf/svnserve.conf`) · 인증 정보 없음",
          "- 서버: `svnserve -d --foreground --listen-host 127.0.0.1 --listen-port <S> -r <TMP>/<환경>/repo` — 창 없이(`CREATE_NO_WINDOW`) · 빈 포트 · 이 실행이 띄운 pid 만 종료",
          "- 작업본: `svn checkout svn://127.0.0.1:<S>` → `calc.py`·`.claude/commands/probe.md` 기준 커밋(r1) → 두 파일 로컬 수정(미커밋). 다른 작업본에서 6MB 파일을 r2 로 올려 «서버에 받을 것» 을 만들어 둠",
          "- 혼합 환경: 같은 폴더에 `git init`(`.svn/` 제외) + 기준 커밋 — Git 과 SVN 이 같은 경로를 함께 관리",
          "- 상태 fixture: 작업본 안 `.claude/state/request-ledger.json`·`.claude/state/orca.db`(file_audit) — 운영 원장 아님",
          "- 이 실행이 직접 부르는 svn 은 전부 `--non-interactive --config-dir <TMP>/svncfg`",
          "- 단계마다 ① endpoint 상태 확인 ② 대조 명령(서버에 실제로 닿는 svn — 장애가 진짜 걸렸는지) ③ 킷 소비자 묶음(생산 코드 그대로 · 별도 프로세스) ④ 바이트 해시",
          "", "킷 소비자(묶음 1회에 전부 호출): `vcs_capability.detect`·`changes`·`wc_identity`·`svn_modified` · "
          "`request-ledger._change_list` · `save_solution._session_evidence` · `independent_verifier.changed_paths` · "
          "`sync-plugins._uncommitted_paths` · `vcs_capability.py kind|changed`(CLI 종료 코드)", ""]
    L += ["## 환경 × 단계 결과", "", "| 환경 | 단계 | endpoint | 대조 명령 rc(초) | 킷 묶음 초 | 변경 목록 known/complete | CLI changed rc | 작업본 리비전(킷 보고) | 로컬 변경 관점 결과 = P1 | 바이트 불변 | 판정 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    name = {"svn": "SVN 만", "both": "Git+SVN 혼합"}
    for env in r["envs"]:
        p1 = env["phases"][0] if env["phases"] else None
        for ph in env["phases"]:
            c = ph["check"]
            ctl = ph["control"]
            rc = "시간 초과(내 자식 종료)" if ctl["timed_out"] else str(ctl["rc"])
            ch = c.get("changes", {})
            same = "예" if ph["stable"] == p1["stable"] else "아니오"
            keys = [k for k in p1["hash"] if ph["hash"].get(k) != p1["hash"][k]]
            v = env["verdict"].get(ph["phase"], ("UNKNOWN", []))
            L.append("| %s | %s | %s | %s (%.1f) | %s | %s/%s | %s | r%s | %s | %s | **%s** |" % (
                name[env["environment"]], ph["phase"], ph["port_state"], rc, ctl["sec"],
                "미완료" if c.get("hung") else c.get("sec_total"), ch.get("known"), ch.get("complete"),
                c.get("cli", {}).get("changed_rc"), (c.get("wc_identity_svn") or {}).get("revision", "?"), same, "예" if not keys else "변함: " + ",".join(keys), v[0]))
        for k, v in env["verdict"].items():
            if not any(ph["phase"] == k for ph in env["phases"]):
                L.append("| %s | %s | - | - | - | - | - | - | - | - | **%s** |" % (name[env["environment"]], k, v[0]))
    L += ["", "판정 기준 — 장애 단계(P2~P4): 대조 명령이 실패해 장애가 실제로 걸렸고, 킷 묶음이 %d초 안에 끝났고, "
          "로컬 변경 두 파일이 목록에 남았거나 «모름»(known=False · CLI 3)으로 보고됐고, 원장·상태 DB·작업 파일·`svn diff`"
          "(혼합은 git HEAD+status 도) 해시가 P1 과 같음. 하나라도 관측 못 하면 UNKNOWN." % CHECK_TIMEOUT, ""]
    for env in r["envs"]:
        L += ["## %s — 단계별 실제 명령과 결과" % name[env["environment"]], ""]
        for k, v in env["verdict"].items():
            if v[1]:
                L.append("- %s = %s: %s" % (k, v[0], " · ".join(v[1])))
        for n in env.get("notes", []):
            L.append("- %s" % n)
        L.append("")
        for ph in env["phases"]:
            c, ctl = ph["check"], ph["control"]
            L += ["### %s" % ph["phase"], "",
                  "- endpoint: 기대 `%s` · 실제 `%s`" % (ph["port_expected"], ph["port_state"]),
                  "- 대조 명령: `%s` → rc=%s%s · %.2f초" % (ctl["cmd"], ctl["rc"], " (시간 초과 %d초 · 내 자식 종료)" % CTRL_TIMEOUT if ctl["timed_out"] else "", ctl["sec"])]
            if ctl["stderr"]:
                L.append("  - stderr: `%s`" % ctl["stderr"])
            if ctl["stdout_tail"]:
                L.append("  - stdout 끝: `%s`" % ctl["stdout_tail"])
            if "changes" in c:
                ch = c["changes"]
                L += ["- 킷 묶음: %.2f초 (함수별 %s)" % (c["sec_total"], json.dumps(c["sec"], ensure_ascii=False)),
                      "- `detect`: kind=`%s` · tool_ok=%s · caps=%s" % (c["detect"]["kind"], json.dumps(c["detect"]["tool_ok"]), json.dumps(c["detect"]["caps_state"])),
                      "- `changes`: known=%s · complete=%s · source=%s · files=%s%s" % (
                          ch["known"], ch["complete"], ch["source"], json.dumps(ch["files"], ensure_ascii=False),
                          " · reasons=%s" % json.dumps(ch["reasons"], ensure_ascii=False) if ch["reasons"] else ""),
                      "- `wc_identity(svn)`: %s" % mask(json.dumps(c["wc_identity_svn"], ensure_ascii=False)),
                      "- `svn_modified`: %s" % json.dumps(c["svn_modified"], ensure_ascii=False),
                      "- `request-ledger._change_list`: %s" % mask(json.dumps(c["request_ledger_change_list"], ensure_ascii=False)),
                      "- `save_solution._session_evidence`: %s" % mask(json.dumps(c["save_solution_session_evidence"], ensure_ascii=False)),
                      "- `independent_verifier.changed_paths`: %s" % json.dumps(c["independent_verifier_changed_paths"], ensure_ascii=False),
                      "- `sync-plugins._uncommitted_paths`: %s" % json.dumps(c["sync_plugins_uncommitted_paths"], ensure_ascii=False),
                      "- CLI: kind=`%s` · changed rc=%s%s" % (c["cli"].get("kind"), c["cli"].get("changed_rc"),
                                                            " · stderr=`%s`" % mask(c["cli"]["stderr"]) if c["cli"].get("stderr") else "")]
            else:
                L.append("- 킷 묶음: %s" % mask(json.dumps(c, ensure_ascii=False))[:600])
            L.append("- 해시: %s" % json.dumps(ph["hash"], ensure_ascii=False))
            for extra in ("endpoint_conns", "proxy", "svn_status_raw", "root_wc_status_xml", "big_bin_in_wc"):
                if extra in ph:
                    L.append("- %s: %s" % (extra, json.dumps(ph[extra], ensure_ascii=False)))
            if "resume" in ph:
                rs = ph["resume"]
                L.append("- 재개:")
                for key in ("cleanup", "update", "commit_1", "commit_2_same_request"):
                    if key in rs:
                        x = rs[key]
                        L.append("  - %s: `%s` → rc=%s · %.2f초%s%s" % (key, x["cmd"], x["rc"], x["sec"],
                                                                      " · stdout 끝 `%s`" % x["stdout_tail"] if x["stdout_tail"] else "",
                                                                      " · stderr `%s`" % x["stderr"] if x["stderr"] else ""))
                L.append("  - 리비전: %s (1회 커밋 = +1 · 같은 커밋 재시도 = 변화 없음이어야 함)" % json.dumps(rs["revision"]))
                L.append("  - 끊겼던 큰 파일이 원본과 같은가: %s · update 뒤 로컬 변경 유지: %s · 상태·원장 바이트 P1 과 같음: %s" % (
                    rs["big_bin_sha_matches_feeder"], rs["local_change_kept_after_update"], rs["state_bytes_same_as_P1"]))
                L.append("  - 커밋 뒤 `svn_modified`: %s · `changes`: %s" % (json.dumps(rs["svn_modified_after_commit"]),
                                                                        json.dumps(rs["changes_after_commit"], ensure_ascii=False)))
            L.append("")
    cl = r["cleanup"]
    L += ["## 정리", "",
          "- 이 실행이 띄운 svnserve %d개 · 종료 뒤 살아 있는 것: %s · 남은 자식 프로세스: %s (None = psutil 없어 관측 불가)" % (
              cl["owned_svnserve"], cl["owned_alive_after"], cl["children_alive_after"]),
          "- 임시 폴더 삭제됨: %s (`tempfile.TemporaryDirectory`)" % cl["temp_dir_removed"],
          "- 사용자 SVN 설정 폴더(이름·크기·수정 시각만 비교 · 내용 미열람) 실행 전후 동일: %s" % r["user_svn_config_unchanged"], ""]
    return "\n".join(L)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    if len(sys.argv) == 3 and sys.argv[1] == "--check":
        print(json.dumps(_check(Path(sys.argv[2])), ensure_ascii=False))
        sys.exit(0)
    report = run()
    if "--md" in sys.argv:
        md = Path(__file__).with_suffix(".md")
        marker = "<!-- 아래는 손으로 쓴 해석·한계 — 재실행해도 보존 -->"
        tail = ""
        if md.exists():
            old = md.read_text(encoding="utf-8")
            if marker in old:
                tail = old.split(marker, 1)[1]
        md.write_text(to_md(report) + "\n" + marker + tail, encoding="utf-8")
    print(mask(json.dumps(report, ensure_ascii=False, indent=1)))
    sys.exit({"PASS": 0, "FAIL": 1}.get(report["result"], 3))
