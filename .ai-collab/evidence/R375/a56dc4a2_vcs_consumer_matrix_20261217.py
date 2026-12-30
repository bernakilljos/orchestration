"""T7: 같은 작은 프로젝트에서 VCS 네 종류와 일곱 소비자 경로를 실제 실행한다.

운영 원장·사용자 홈·원격 저장소는 사용하지 않는다. 모든 저장소와 file_audit DB는 임시 폴더에 만든다.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
SCRIPTS = KIT / ".claude" / "scripts"
LIB = SCRIPTS / "lib"
PY = [sys.executable, "-X", "utf8"]
SID = "a56dc4a2-matrix-session"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError("모듈 로드 실패: %s" % path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _run(args, cwd: Path = None):
    p = subprocess.run(args, cwd=str(cwd) if cwd else None, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=60)
    if p.returncode:
        raise RuntimeError("%s → rc=%d · %s" % (args[:4], p.returncode, (p.stderr or p.stdout).strip()[:300]))
    return p.stdout


def _git(root: Path):
    _run(["git", "-C", str(root), "init", "-q"])
    for key, value in (("user.email", "t7@example.invalid"), ("user.name", "T7 fixture"), ("core.autocrlf", "false")):
        _run(["git", "-C", str(root), "config", key, value])


def _svn(tmp: Path, root: Path):
    repo = tmp / ("svnrepo-" + hashlib.sha256(root.name.encode("utf-8")).hexdigest()[:10])
    _run(["svnadmin", "create", str(repo)])
    _run(["svn", "checkout", "-q", "--non-interactive", repo.as_uri(), str(root)])


def _create_project(tmp: Path, kind: str) -> tuple[Path, str]:
    base = tmp / kind
    root = base / ("work copy" if kind in ("svn", "both") else "project")
    base.mkdir(parents=True)
    if kind in ("svn", "both"):
        _svn(base, root)
    else:
        root.mkdir()
    (root / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (root / "test_calc.py").write_text("from calc import add\n\ndef test_add():\n    assert add(1, 2) == 3\n", encoding="utf-8")
    (root / ".claude" / "commands").mkdir(parents=True)
    command = root / ".claude" / "commands" / "probe.md"
    command.write_text("T7 fixture baseline\n", encoding="utf-8")
    if kind in ("svn", "both"):
        _run(["svn", "add", "--non-interactive", "calc.py", "test_calc.py", ".claude"], cwd=root)
        _run(["svn", "commit", "-q", "--non-interactive", "-m", "기준"], cwd=root)
    if kind in ("git", "both"):
        _git(root)
        if kind == "both":
            exclude = root / ".git" / "info" / "exclude"
            exclude.write_text(".svn/\n", encoding="utf-8")
        _run(["git", "-C", str(root), "add", "-A"])
        _run(["git", "-C", str(root), "commit", "-qm", "기준"])
    base_hash = hashlib.sha256((root / "calc.py").read_bytes()).hexdigest()[:16]
    (root / "calc.py").write_text("def add(a, b):\n    return int(a) + int(b)\n", encoding="utf-8")
    command.write_text("T7 fixture changed\n", encoding="utf-8")
    state = root / ".claude" / "state"
    state.mkdir(parents=True, exist_ok=True)
    (root / ".claude" / "scripts" / "lib").mkdir(parents=True, exist_ok=True)
    shutil.copyfile(LIB / "vcs_capability.py", root / ".claude" / "scripts" / "lib" / "vcs_capability.py")
    db = state / "orca.db"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    conn = sqlite3.connect(str(db))
    try:
        conn.execute("CREATE TABLE file_audit (ts TEXT, path TEXT, session_id TEXT, hash TEXT)")
        conn.executemany("INSERT INTO file_audit VALUES (?, ?, ?, ?)", [
            (now, str(root / "calc.py"), SID, hashlib.sha256((root / "calc.py").read_bytes()).hexdigest()[:16]),
            (now, str(command), SID, hashlib.sha256(command.read_bytes()).hexdigest()[:16]),
        ])
        conn.commit()
    finally:
        conn.close()
    return root, base_hash


def _check(root: Path, kind: str, base_hash: str) -> dict:
    sys.path.insert(0, str(LIB))
    import vcs_capability as vc

    det = vc.detect(root)
    expected_kind = {"git": "git", "svn": "svn", "both": "git+svn", "none": "none"}[kind]
    changed = vc.changes(root)
    calc_seen = "calc.py" in changed["files"]
    command_seen = ".claude/commands/probe.md" in changed["files"]
    result = {"environment": kind, "detect": det["kind"], "expected_detect": expected_kind,
              "core_changes": changed, "consumers": {}}

    acr = _load("a56_acr", SCRIPTS / "ai-collab-report.py")
    acr.ROOT = root
    last = vc.last_edit_at(root, SID, "calc.py")
    claim_active = acr._claim_active(
        {"claims": {"candidate": "2000-01-01T00:00:00+00:00"},
         "claim_owner": {"candidate": {"sid": SID, "file": "calc.py"}}}, "candidate")
    result["consumers"]["ai-collab-report.last_edit_at"] = {
        "expected": "만료 claim을 세션 file_audit heartbeat로 활성 판정",
        "actual": {"last_edit_at": last, "claim_active": claim_active}, "pass": bool(last) and claim_active}

    rl = _load("a56_request_ledger", SCRIPTS / "request-ledger.py")
    rl.ROOT = root
    rl.LEDGER = root / ".claude" / "state" / "request-ledger.json"
    scope = rl._change_list({"ts": "2000-01-01T00:00:00+00:00"})
    result["consumers"]["request-ledger._change_list"] = {
        "expected": "%s 환경에서 calc.py 관측" % expected_kind,
        "actual": scope, "pass": "calc.py" in scope["files"] and scope["kind"] == expected_kind}

    ss = _load("a56_save_solution", SCRIPTS / "save_solution.py")
    evidence_hash = (hashlib.sha256((root / "calc.py").read_bytes()).hexdigest()[:16]
                     if kind in ("svn", "none", "both") else base_hash)
    evidence = ss._session_evidence("2000-01-01 00:00:00", {"calc.py": {evidence_hash}}, root=root)
    evidence_ok = (bool(evidence["notes"]) if kind == "both" else "calc.py" in evidence["files"])
    result["consumers"]["save_solution._session_evidence"] = {
        "expected": "둘 다=동일 깊이 모호 제외" if kind == "both" else "calc.py 근거",
        "actual": evidence, "pass": evidence_ok}

    snap = _load("a56_snapshot", SCRIPTS / "session-snapshot-save.py")
    snap.ROOT = root
    snap.CACHE = root / ".claude" / "context-cache"
    snap.CACHE.mkdir(parents=True, exist_ok=True)
    snap.SNAPSHOT = snap.CACHE / "session-snapshot.md"
    snap.main()
    snapshot_text = snap.SNAPSHOT.read_text(encoding="utf-8", errors="replace")
    working = snapshot_text.split("## Working tree", 1)[-1].split("## 직전", 1)[0]
    result["consumers"]["session-snapshot-save._other_status"] = {
        "expected": "calc.py와 .claude/commands/probe.md 변경 관측",
        "actual": {"calc_seen": "calc.py" in working, "command_seen": ".claude/commands/probe.md" in working,
                   "working_tree_excerpt": working[-900:]},
        "pass": "calc.py" in working and ".claude/commands/probe.md" in working}

    sync = _load("a56_sync_plugins", SCRIPTS / "sync-plugins.py")
    sync.REPO_ROOT = root
    # 12-29: 보호 판정이 «변경 목록에 있는 것» 에서 «커밋된 그대로라고 확인되지 않은 것» 으로 바뀜 (sync-plugins._committed_paths)
    protected = sorted({f.relative_to(root).as_posix() for d in ("commands", "skills", "agents") for f in (root / ".claude" / d).glob("*.md")} - (sync._committed_paths() or set()))
    result["consumers"]["sync-plugins._committed_paths"] = {
        "expected": ".claude/commands/probe.md 보호", "actual": protected,
        "pass": ".claude/commands/probe.md" in protected}

    iv = _load("a56_independent_verifier", LIB / "independent_verifier.py")
    iv.ROOT = root
    iv_paths = iv.changed_paths(root)
    result["consumers"]["independent_verifier.changed_paths"] = {
        "expected": "calc.py와 명령 파일 변경 관측", "actual": iv_paths,
        "pass": calc_seen and "calc.py" in iv_paths and ".claude/commands/probe.md" in iv_paths}

    cli = _run([*PY, str(LIB / "vcs_capability.py"), "kind", str(root)])
    cli_changed = subprocess.run([*PY, str(LIB / "vcs_capability.py"), "changed", str(root)], cwd=str(root),
                                  capture_output=True, timeout=30)
    cli_files = cli_changed.stdout.decode("utf-8", "replace").splitlines()
    expected_cli_rc = 4 if kind == "none" else 0
    result["consumers"]["vcs_capability CLI"] = {
        "expected": {"kind": expected_kind, "changed_exit": expected_cli_rc,
                     "files": ["calc.py", ".claude/commands/probe.md"]},
        "actual": {"kind": cli.strip(), "changed_exit": cli_changed.returncode, "files": cli_files},
        "pass": cli.strip() == expected_kind and cli_changed.returncode == expected_cli_rc
                and calc_seen and command_seen}
    result["pass"] = (det["kind"] == expected_kind and calc_seen and command_seen
                      and all(c["pass"] for c in result["consumers"].values()))
    return result


def run(output: Path = None) -> dict:
    if not shutil.which("git"):
        raise RuntimeError("git 실행 파일 없음 — 네 환경 중 git 포함 환경 미실행")
    svn_ok = bool(shutil.which("svn") and shutil.which("svnadmin"))
    env_kinds = ("git", "svn", "both", "none")
    rows = {}
    with tempfile.TemporaryDirectory(prefix="r375-a56dc4a2-") as td:
        tmp = Path(td)
        for kind in env_kinds:
            if kind in ("svn", "both") and not svn_ok:
                rows[kind] = {"environment": kind, "pass": None,
                              "result": "UNKNOWN", "reason": "svn 또는 svnadmin 실행 파일 없음"}
                continue
            root, base_hash = _create_project(tmp, kind)
            p = subprocess.run([*PY, str(Path(__file__).resolve()), "--check", kind, str(root), base_hash],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
            if p.stdout.strip():
                try:
                    rows[kind] = json.loads(p.stdout.splitlines()[-1])
                except ValueError:
                    rows[kind] = {"environment": kind, "pass": False, "result": "FAIL",
                                  "reason": "소비자 실행기 JSON 해석 실패 rc=%d: %s" % (p.returncode, p.stdout[-1000:])}
            else:
                rows[kind] = {"environment": kind, "pass": False, "result": "FAIL",
                              "reason": "소비자 실행기 rc=%d: %s" % (p.returncode, (p.stderr or p.stdout).strip()[-1000:])}
    result = {"svn_tools_available": svn_ok, "rows": rows,
              "pass": all(row.get("pass") is True for row in rows.values())}
    if output:
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--check":
        check = _check(Path(sys.argv[3]), sys.argv[2], sys.argv[4])
        print(json.dumps(check, ensure_ascii=False))
        sys.exit(0 if check["pass"] else 1)
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    report = run(target)
    for env, row in report["rows"].items():
        print("== %s: %s" % (env, "PASS" if row.get("pass") is True else row.get("result", "FAIL")))
        for name, consumer in row.get("consumers", {}).items():
            print("[%s] %s: %s" % (env, "PASS" if consumer["pass"] else "FAIL", name))
    print("전체: %s" % ("PASS" if report["pass"] else "FAIL/UNKNOWN"))
    sys.exit(0 if report["pass"] else 1)
