"""R375 a56dc4a2 «네트워크시험» — git 만 쓰는 환경의 끊김 5단계 (임시 폴더의 시험 원격 · 127.0.0.1).

지시 USER-EXECUTION-20261229-1311·CLAUDE-CLI-EXECUTION-20261229-1100: SVN·혼합 환경에서 한 5단계를 git 단독으로 1회.
끊김 도구(무응답 소켓·중계기)와 킷 소비자 묶음, 장애 단계 판정은 a56dc4a2_svn_loopback_20261217.py 의 것을 그대로 불러 쓴다.
이 PC 의 네트워크 설정·방화벽·외부망·운영 원격은 건드리지 않는다. 실제 외부망 단절은 하지 않았다.

  P1 정상 → P2 단절(서버 종료 = 연결 거부) → P3 무응답 → P4 받는 중 끊김 → P5 재연결(받기 · 1회 커밋 · 1회 push · 같은 요청 반복)

실행: python -X utf8 a56dc4a2_git_loopback_20261229.py <결과.json>    종료 코드 0 = 전부 PASS · 1 = FAIL · 3 = UNKNOWN
"""
from __future__ import annotations

import importlib.util
import json
import os
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
_s = importlib.util.spec_from_file_location("a56_svn", HERE / "a56dc4a2_svn_loopback_20261217.py")
B = importlib.util.module_from_spec(_s)
sys.modules["a56_svn"] = B
_s.loader.exec_module(B)
IDENT = ["-c", "user.name=a56 fixture", "-c", "user.email=a56@example.invalid"]


def git(cwd, *a, check=True, timeout=60):
    return B._run(["git", "-C", cwd, *IDENT, *a], check=check, timeout=timeout)


def rev(cwd, ref="HEAD"):
    return git(cwd, "rev-parse", ref, check=False).stdout.strip()


def port_state(port):
    """refused · git(시험 원격이 대답함) · silent(연결은 되나 대답 없음)."""
    with socket.socket() as s:
        s.settimeout(2)
        try:
            s.connect(("127.0.0.1", port))
        except OSError:
            return "refused"
    try:
        r = B._run(["git", "ls-remote", "git://127.0.0.1:%d/r.git" % port], check=False, timeout=4)
    except subprocess.TimeoutExpired:
        return "silent"
    return "git" if r.returncode == 0 else "other"


def start(base, port):
    core = Path(B._run(["git", "--exec-path"]).stdout.strip())
    exe = next((core / n for n in ("git-daemon.exe", "git-daemon") if (core / n).is_file()), None)
    if exe is None:
        raise RuntimeError("git daemon 없음")
    env = dict(os.environ, PATH=os.pathsep.join([str(core), str(core.parents[1] / "bin"), os.environ.get("PATH", "")]))
    p = subprocess.Popen([str(exe), "--listen=127.0.0.1", "--port=%d" % port, "--base-path=%s" % base, "--export-all",
                          "--enable=receive-pack", "--reuseaddr"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, env=env, creationflags=B.NOWIN)
    B._OWNED.append(p)
    end = time.monotonic() + 15
    while time.monotonic() < end and p.poll() is None:
        if port_state(port) == "git":
            return p
        time.sleep(0.2)
    raise RuntimeError("git daemon 이 대답하지 않음 rc=%s" % p.poll())


def snapshot(root):
    st = root / ".claude" / "state"
    return {"ledger": B._sha((st / "request-ledger.json").read_bytes()), "orca_db": B._sha((st / "orca.db").read_bytes()),
            "calc.py": B._sha((root / "calc.py").read_bytes()), "probe.md": B._sha((root / ".claude/commands/probe.md").read_bytes()),
            "git_head_status": B._sha((rev(root) + "\n" + git(root, "status", "--porcelain=v1").stdout).encode())}


def repo_health(root):
    """받다 만 것이 저장소를 망가뜨렸는지 — 추적 값 · 객체 검사 · 남은 잠금."""
    return {"origin_main": rev(root, "refs/remotes/origin/main"), "fsck_rc": git(root, "fsck", "--connectivity-only", check=False).returncode,
            "locks": sorted(p.relative_to(root).as_posix() for p in (root / ".git").rglob("*.lock"))}


def run_env(tmp):
    base = tmp / "git"
    srvdir, seed, root = base / "srv", base / "feeder", base / "work copy"
    srvdir.mkdir(parents=True)
    bare = srvdir / "r.git"
    B._run(["git", "init", "-q", "-b", "main", seed])
    (seed / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (seed / ".claude/commands").mkdir(parents=True)
    (seed / ".claude/commands/probe.md").write_text("baseline\n", encoding="utf-8")
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "baseline")
    B._run(["git", "clone", "-q", "--bare", seed, bare])
    port = B._free_port()
    srv = start(srvdir, port)
    B._run(["git", "-c", "core.autocrlf=false", "clone", "-q", "git://127.0.0.1:%d/r.git" % port, root])
    for k, v in (("core.autocrlf", "false"), ("sendpack.sideband", "false")):      # 뒤엣것: Windows git daemon 은 이 설정이 없으면 정상 push 도 멈춘다
        git(root, "config", k, v)
    # 서버에 받을 것(6MB 커밋)을 만들어 둔다
    (seed / "big.bin").write_bytes(os.urandom(B.BIG_BYTES))
    git(seed, "add", "big.bin")
    git(seed, "commit", "-qm", "big")
    git(seed, "push", "-q", str(bare), "main")
    # 로컬 변경(미커밋) + 상태·원장 fixture
    (root / "calc.py").write_text("def add(a, b):\n    return int(a) + int(b)\n", encoding="utf-8")
    (root / ".claude/commands/probe.md").write_text("changed\n", encoding="utf-8")
    state = root / ".claude" / "state"
    state.mkdir()
    (state / "request-ledger.json").write_text(json.dumps({"requests": [{"id": "R1", "ts": "2000-01-01T00:00:00+00:00", "text": "fixture", "status": "open"}]}), encoding="utf-8")
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(str(state / "orca.db"))
    conn.execute("CREATE TABLE file_audit (ts TEXT, path TEXT, session_id TEXT, hash TEXT)")
    conn.executemany("INSERT INTO file_audit VALUES (?, ?, ?, ?)", [(now, str(root / f), B.SID, B._sha((root / f).read_bytes())) for f in B.NEED])
    conn.commit()
    conn.close()

    LS, FETCH = ["git", "ls-remote", "origin", "refs/heads/main"], ["git", "fetch", "-q", "origin"]
    res = {"environment": "git", "phases": [], "verdict": {}}

    def observe(label, want, ctrl):
        row = {"phase": label, "port_state": port_state(port), "port_expected": want, "control": B._ctrl(ctrl, root)}
        row["check"] = B.run_check(root)
        row["stable"] = B._stable(row["check"]) if "changes" in row["check"] else None
        row["hash"], row["repo"] = snapshot(root), repo_health(root)
        res["phases"].append(row)
        return row

    def fault(row, extra=None):
        v, why = B.judge_fault(row, p1)
        bad = [k for k in ("origin_main", "fsck_rc", "locks") if row["repo"][k] != p1["repo"][k]]
        if bad:
            v, why = "FAIL", [*why, "저장소 상태가 P1 과 다름: %s" % bad]
        if v == "PASS" and row["stable"] != p1["stable"]:
            v, why = "FAIL", ["소비자 결과가 P1 과 다름"]
        if v == "PASS" and extra:
            v, why = "UNKNOWN", [extra]
        res["verdict"][row["phase"]] = (v, why)

    silent = proxy = srv2 = None
    try:
        p1 = observe("P1 정상", "git", LS)
        c = p1["check"]
        ok = (p1["control"]["rc"] == 0 and "changes" in c and c["changes"]["known"] and c["changes"]["kind"] == "git"
              and all(f in c["changes"]["files"] for f in B.NEED) and p1["port_state"] == "git" and p1["repo"]["fsck_rc"] == 0 and not p1["repo"]["locks"])
        res["verdict"]["P1 정상"] = ("PASS" if ok else "FAIL", [] if ok else ["정상 단계 전제 실패"])

        B.stop_owned(srv)
        fault(observe("P2 단절(서버 종료)", "refused", LS))

        silent = B.Silent(port)
        row = observe("P3 무응답", "silent", LS)
        row["endpoint_conns"] = len(silent.conns)
        silent.close()
        silent = None
        fault(row, None if row["endpoint_conns"] else "가짜 endpoint 가 연결을 받지 못함")

        port2 = B._free_port()
        srv2 = start(srvdir, port2)
        proxy = B.CutProxy(port, port2, B.CUT_AFTER)
        row = observe("P4 받는 중 끊김", "git", FETCH)
        row["proxy"] = {"conns": proxy.conn_count, "relayed_bytes": proxy.relayed, "cuts": proxy.cuts}
        proxy.close()
        proxy = None
        B.stop_owned(srv2)
        srv2 = None
        fault(row, None if row["proxy"]["cuts"] else "중계기가 전송을 끊지 못함")

        srv = start(srvdir, port)
        p5 = observe("P5 재연결(같은 포트)", "git", LS)
        count = lambda: int(git(bare, "rev-list", "--count", "main").stdout)
        n0 = count()
        r = {"fetch": B._ctrl(FETCH, root, timeout=60), "merge": B._ctrl(["git", "merge", "-q", "--ff-only", "origin/main"], root, timeout=60)}
        r["big_same_as_server"] = (root / "big.bin").is_file() and B._sha((root / "big.bin").read_bytes()) == B._sha((seed / "big.bin").read_bytes())
        r["local_change_kept"] = all(B._sha((root / f).read_bytes()) == p1["hash"][k] for f, k in zip(B.NEED, ("calc.py", "probe.md")))
        commit, push = ["git", *IDENT, "commit", "-qm", "after reconnect", "--", *B.NEED], ["git", "push", "-q", "origin", "HEAD:refs/heads/main"]
        r["commit_1"], r["push_1"] = B._ctrl(commit, root, timeout=30), B._ctrl(push, root, timeout=60)
        n1 = count()
        r["commit_2_same_request"], r["push_2_same_request"] = B._ctrl(commit, root, timeout=30), B._ctrl(push, root, timeout=60)
        n2 = count()
        r["server_commits"] = {"before": n0, "after_first": n1, "after_repeat": n2}
        r["server_equals_local"] = rev(bare, "main") == rev(root)
        post = B.run_check(root)
        r["need_left_after_commit"] = [f for f in B.NEED if f in post.get("changes", {}).get("files", [])]
        r["state_bytes_same_as_P1"] = all(snapshot(root)[k] == p1["hash"][k] for k in ("ledger", "orca_db"))
        r["repo"] = repo_health(root)
        p5["resume"] = r
        why = [m for bad, m in (
            (p5["control"]["rc"] != 0 or p5["port_state"] != "git", "재연결 뒤 대조 명령 실패"),
            (p5["stable"] != p1["stable"], "재연결 뒤 소비자 결과가 P1 과 다름"),
            (r["fetch"]["rc"] != 0 or r["merge"]["rc"] != 0, "받기 실패"),
            (not r["big_same_as_server"], "끊겼던 파일이 서버와 다름"),
            (not r["local_change_kept"], "로컬 변경이 바뀜"),
            (r["commit_1"]["rc"] != 0 or r["push_1"]["rc"] != 0 or n1 != n0 + 1, "커밋·push 1회가 서버 커밋 +1 이 아님"),
            (n2 != n1 or r["push_2_same_request"]["rc"] != 0, "같은 요청 반복이 서버 커밋을 또 만들거나 실패함"),
            (not r["server_equals_local"], "서버와 로컬의 마지막 커밋이 다름"),
            (bool(r["need_left_after_commit"]), "커밋 뒤에도 변경 목록에 남음"),
            (not r["state_bytes_same_as_P1"], "상태·원장 파일이 바뀜"),
            (r["repo"]["fsck_rc"] != 0 or bool(r["repo"]["locks"]), "저장소 검사 실패·잠금 잔존")) if bad]
        res["verdict"][p5["phase"]] = ("FAIL" if why else "PASS", why)
    finally:
        for x in (silent, proxy):
            if x is not None:
                x.close()
        for p in (srv2, srv):
            if p is not None:
                B.stop_owned(p)
    return res


def main(out_path):
    out = {"executed_at": datetime.now().astimezone().isoformat(timespec="seconds"), "scope": "임시 폴더 시험 원격 · 127.0.0.1 · 실제 외부망 단절 미실시",
           "git": B._run(["git", "--version"]).stdout.strip(), "python": sys.version.split()[0],
           "kit_head": rev(B.KIT), "vcs_capability_blob": B._run(["git", "-C", B.KIT, "hash-object", B.LIB / "vcs_capability.py"]).stdout.strip()}
    td = tempfile.TemporaryDirectory(prefix="a56n-", ignore_cleanup_errors=True)
    tmp = Path(td.name).resolve()
    B._MASK.extend([(str(tmp), "<TMP>"), (str(Path(td.name)), "<TMP>"), (str(B.KIT), "<KIT>"), (str(Path.home()), "<HOME>"),
                    (os.environ.get("USERNAME") or "\0", "<USER>"), (socket.gethostname() or "\0", "<HOST>")])
    try:
        try:
            env = run_env(tmp)
        except Exception as e:  # noqa: BLE001 — 준비 실패 = UNKNOWN (합격 아님)
            env = {"environment": "git", "phases": [], "verdict": {"fixture": ("UNKNOWN", ["%s: %s" % (type(e).__name__, e)])}}
    finally:
        for p in B._OWNED:
            B.stop_owned(p)
        time.sleep(0.5)
        left = B._my_children()
        td.cleanup()
    out.update(env, children_alive_after=left, temp_dir_removed=not tmp.exists())
    v = [x[0] for x in env["verdict"].values()]
    out["result"] = "FAIL" if "FAIL" in v or left else "UNKNOWN" if "UNKNOWN" in v or len(v) != 5 else "PASS"
    Path(out_path).write_text(B.mask(json.dumps(out, ensure_ascii=False, indent=1)) + "\n", encoding="utf-8", newline="\n")
    for k, x in env["verdict"].items():
        print(k, x)
    print(out["result"], "남은 하위 프로세스", left, "임시 폴더 삭제", out["temp_dir_removed"])
    return {"PASS": 0, "FAIL": 1}.get(out["result"], 3)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
