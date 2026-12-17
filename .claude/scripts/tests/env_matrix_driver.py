"""R375 환경·형상관리 합격 행렬 — 같은 작은 프로젝트·같은 작업을 Git만·SVN만·둘 다·없음에서 처음부터 끝까지 실행 (a56dc4a2).

사용: python env_matrix_driver.py <빈 작업 폴더> [--overlay] [--env git,svn,both,none] [--json 결과.json]
  --overlay  커밋 안 된 kit 수정본을 대상에 덮어 실행 (없으면 커밋된 판 = 전파가 실제로 보내는 판)
순서: 대상 만들기 → kit 전파(merge-to-target --apply) → 상태 초기화 → 사용자 지시 → 수정 전 훅 → 수정 → 수정 후 훅·검증 →
      영향 시험 → 범위 검사 → 독립 판정 → 커밋 전 검사 → 스냅샷 → 경험 저장 근거 → 응답 종료 훅.
격리: HOME·USERPROFILE 은 작업 폴더 안 가짜 홈(NO-SCHTASKS 있음) · 원격·예약 작업·운영 원장에 쓰지 않음.
pytest 가 모으지 않는 이름 (전파가 무거워 회귀 시험에 넣지 않음 · 공통 함수 시험은 test_r375_88_vcs_capability.py).
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
PY = [sys.executable, "-X", "utf8"]
SID = "envmatrix-0001"
GOOD = "def add(a, b):\n    return a + b\n"
TEST = "from calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"


class Env:
    def __init__(self, base: Path, kind: str, overlay: bool):
        self.kind = kind
        self.base = base / kind
        # svn 명령줄 도구는 한글 경로를 코드페이지에 따라 다르게 만들어(원장 R16) SVN 쪽은 영문+공백
        self.root = self.base / ("work copy" if kind in ("svn", "both") else "작업 폴더")
        self.home = self.base / "home"
        self.overlay = overlay
        self.rows = []
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".claude" / "NO-SCHTASKS").write_text("", encoding="utf-8")
        self.env = {**os.environ, "HOME": str(self.home), "USERPROFILE": str(self.home), "CLAUDE_PROJECT_DIR": str(self.root),
                    "CLAUDE_CONFIG_DIR": str(self.home / ".claude"), "CLAUDE_CODE_SESSION_ID": SID,
                    "HF_HUB_OFFLINE": "1"}          # 가짜 홈에 검색 모델 458MB 를 내려받지 않게
        for k in ("PYTHONIOENCODING", "PYTHONUTF8", "PROJECT_ROOT", "GIT_DIR", "GIT_INDEX_FILE"):
            self.env.pop(k, None)

    def run(self, args, stdin="", timeout=240, env=None):
        t0 = time.perf_counter()
        try:
            r = subprocess.run(args, cwd=str(self.root), env={**self.env, **(env or {})}, input=stdin, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=timeout)
            rc, out = r.returncode, r.stdout + r.stderr
        except subprocess.TimeoutExpired:
            rc, out = "timeout", ""
        return rc, out, round(time.perf_counter() - t0, 2)

    def row(self, name, ok, got, sec=0.0):
        """ok: True=PASS · False=FAIL · None=해당 없음/미검증 (got 에 이유)"""
        self.rows.append({"step": name, "result": {True: "PASS", False: "FAIL", None: "N/A"}[ok], "got": got[:400], "sec": sec})

    def event(self, name, **kw):
        return json.dumps({"session_id": SID, "hook_event_name": name, "cwd": str(self.root), **kw}, ensure_ascii=False)

    def hook(self, script, *args):
        return [*PY, str(self.root / ".claude" / "hooks" / script), *args]


def _must(args, cwd=None):
    r = subprocess.run(args, cwd=str(cwd) if cwd else None, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0:
        raise RuntimeError("%s → %s" % (args[:3], (r.stderr or r.stdout)[:300]))
    return r.stdout


def make_project(e: Env):
    repo = e.base / "svnrepo"
    if e.kind in ("svn", "both"):
        _must(["svnadmin", "create", str(repo)])
        _must(["svn", "checkout", "-q", "--non-interactive", repo.as_uri(), str(e.root)])
    else:
        e.root.mkdir(parents=True)
    (e.root / "calc.py").write_text(GOOD, encoding="utf-8")
    (e.root / "test_calc.py").write_text(TEST, encoding="utf-8")
    if e.kind in ("svn", "both"):
        _must(["svn", "add", "-q", "calc.py", "test_calc.py"], e.root)
        _must(["svn", "commit", "-q", "--non-interactive", "-m", "base"], e.root)
        _must(["svn", "update", "-q", "--non-interactive"], e.root)
    if e.kind in ("git", "both"):
        _must(["git", "init", "-q"], e.root)
        for k, v in (("user.email", "t@t"), ("user.name", "t"), ("core.autocrlf", "false")):
            _must(["git", "config", k, v], e.root)
        if e.kind == "both":
            (e.root / ".git" / "info" / "exclude").write_text(".svn/\n", encoding="utf-8")
        _must(["git", "add", "calc.py", "test_calc.py"], e.root)
        _must(["git", "commit", "-q", "-m", "base"], e.root)


def install_kit(e: Env):
    t0 = time.perf_counter()
    r = subprocess.run([*PY, str(KIT / ".claude" / "scripts" / "merge-to-target.py"), str(e.root), "--apply"], cwd=str(KIT),
                       env={**e.env, "CLAUDE_PROJECT_DIR": str(KIT)}, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    n = sum(1 for _ in (e.root / ".claude").rglob("*.py"))
    e.row("kit 전파", (e.root / ".claude" / "settings.json").is_file() and n > 100, "rc=%s · py %d개" % (r.returncode, n),
          round(time.perf_counter() - t0, 1))
    if e.overlay:
        out = _must(["git", "-c", "core.quotepath=off", "diff", "--name-only", "HEAD", "--", ".claude", "plugins"], KIT)
        for rel in out.split("\n"):
            if rel.strip() and (KIT / rel).is_file() and rel.endswith((".py", ".sh")):
                (e.root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(KIT / rel, e.root / rel)
        man = e.root / ".claude" / "state" / "kit-merge-manifest.json"     # 덮은 판도 «kit 이 보낸 것» 으로 (사용자 변경 아님)
        if man.is_file():
            import hashlib
            d = json.loads(man.read_text(encoding="utf-8"))
            for rel in list(d):
                f = e.root / rel
                if f.is_file():
                    d[rel] = hashlib.md5(f.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            man.write_text(json.dumps(d), encoding="utf-8")
    if e.kind in ("git", "both"):                                          # 실제 git 대상처럼 kit 을 커밋해 둠
        _must(["git", "add", "-A"], e.root)
        _must(["git", "commit", "-q", "--no-verify", "-m", "kit"], e.root)
        (e.root / "readme.txt").write_text("calc\n", encoding="utf-8")     # 직전 커밋 = kit 전체인 첫날 상태가 아니라 평소 상태
        _must(["git", "add", "readme.txt"], e.root)
        _must(["git", "commit", "-q", "--no-verify", "-m", "readme"], e.root)


def scenario(e: Env):
    S, B = e.root / ".claude" / "scripts", shutil.which("bash")
    vcs = e.kind != "none"
    tb = lambda out: "Traceback" in out

    rc, out, s = e.run([B, str(e.root / ".claude" / "hooks" / "ensure-state.sh")], e.event("SessionStart", source="startup"))
    e.row("세션 시작 상태 준비", rc == 0 and (e.root / ".claude/state/orca.db").is_file() and not tb(out), "rc=%s" % rc, s)

    rc, out, s = e.run(e.hook("prompt-dispatch.py"), e.event("UserPromptSubmit", prompt="calc.py 의 add 함수에 정수 검사를 추가하고 시험해줘"))
    led = e.root / ".claude/state/request-ledger.json"
    rid = ""
    try:
        rid = json.loads(led.read_text(encoding="utf-8"))["requests"][-1]["id"]
    except (OSError, ValueError, LookupError):
        pass
    e.row("지시 등록(원장)", rc == 0 and bool(rid) and not tb(out), "rc=%s · %s" % (rc, rid or out[-200:]), s)
    e.row("협업 안내가 대상에 안 나옴", "ai-collab" not in out, "ai-collab 문구 %s" % ("있음" if "ai-collab" in out else "없음"))

    target = e.root / "calc.py"
    ti = {"file_path": str(target), "old_string": GOOD, "new_string": GOOD.replace("    return", "    a, b = int(a), int(b)\n    return")}
    rc, out, s = e.run(e.hook("tool-dispatch.py", "pre"), e.event("PreToolUse", tool_name="Edit", tool_input=ti))
    e.row("수정 전 검사", rc == 0 and '"block"' not in out and not tb(out), "rc=%s %s" % (rc, out[-160:]), s)
    target.write_text(ti["new_string"], encoding="utf-8")
    post = e.event("PostToolUse", tool_name="Edit", tool_input=ti, tool_response={"filePath": str(target)})
    rc, out, s = e.run(e.hook("tool-dispatch.py", "post"), post)
    n = 0
    try:
        with sqlite3.connect(str(e.root / ".claude/state/orca.db")) as c:
            n = c.execute("SELECT count(*) FROM file_audit WHERE path LIKE '%calc.py'").fetchone()[0]
    except sqlite3.Error:
        pass
    e.row("수정 기록 저장", rc == 0 and n >= 1 and not tb(out), "rc=%s · 기록 %d건" % (rc, n), s)

    piv = [B, str(e.root / "plugins/review_qa/hooks/post-impl-verify.sh")]
    rc, out, s = e.run(piv, post)
    e.row("수정 후 자동 검증(정상 파일)", rc == 0 and "검사 안 함" not in out, "rc=%s · %s" % (rc, out.strip()[-160:]), s)
    target.write_text("def add(a, b:\n", encoding="utf-8")
    rc, out, s = e.run(piv, post)
    e.row("수정 후 자동 검증이 문법 오류를 잡음", rc == 2 and "calc.py" in out, "rc=%s · %s" % (rc, out.strip()[-160:]), s)
    target.write_text(ti["new_string"], encoding="utf-8")

    rc, out, s = e.run([*PY, str(S / "lib/independent_verifier.py"), "codex-check"], "")
    try:
        j = json.loads(out.strip().splitlines()[-1])
        names = [x["test"] for x in j.get("tests", [])]
    except (ValueError, IndexError):
        j, names = {}, []
    e.row("영향 시험 선택·실행", "test_calc.py" in names and all(x["exit_code"] == 0 for x in j.get("tests", [])),
          "변경 %d개 · 시험 %s · %s" % (len(j.get("changed", [])), names[:4], j.get("reason", out[-160:])), s)

    rc, out, s = e.run([*PY, str(S / "request-ledger.py"), "scope-check", rid or "R1"])
    e.row("범위 검사가 바뀐 파일을 봄", "calc.py" in out and not tb(out), "rc=%s · %s" % (rc, " ".join(out.split())[-260:]), s)

    code = ("import sys,json;sys.path.insert(0,%r);import independent_verifier as v;from pathlib import Path;"
            "c=v.changed_paths(Path(%r));sc=v._check_scope(c,['docs/']);"
            "print(json.dumps({'changed':c[:5],'violations':sc['violations'][:5]},ensure_ascii=False))") % (str(S / "lib"), str(e.root))
    rc, out, s = e.run([*PY, "-c", code])
    e.row("허용 범위 밖 수정을 잡음", rc == 0 and '"violations": ["' in out, out.strip()[-200:], s)

    if vcs:
        tool = "svn" if e.kind == "svn" else "git"
        cmd = "%s commit -m \"fix: calc\"%s" % (tool, "" if tool == "git" else " --non-interactive")
        if tool == "git":
            _must(["git", "add", "calc.py"], e.root)
        rc, out, s = e.run(e.hook("tool-dispatch.py", "pre"), e.event("PreToolUse", tool_name="Bash", tool_input={"command": cmd}))
        e.row("검증 기록 없는 커밋을 막음", "block" in out or rc == 2, "rc=%s · %s" % (rc, " ".join(out.split())[-200:]), s)
        bad = e.root / "conf.py"
        bad.write_text("TOKEN = '" + "ghp_" + "a1B2" * 9 + "'\n", encoding="utf-8")
        _must([tool, "add", "conf.py"], e.root)
        rc, out, s = e.run(e.hook("tool-dispatch.py", "pre"), e.event("PreToolUse", tool_name="Bash", tool_input={"command": cmd}))
        e.row("비밀값 든 커밋을 막음", ("block" in out or rc == 2) and any(w in out for w in ("시크릿", "비밀", "secret", "PAT", "ghp_")),
              "rc=%s · %s" % (rc, " ".join(out.split())[-220:]), s)
        _must(["git", "rm", "-q", "--cached", "conf.py"] if tool == "git" else ["svn", "revert", "-q", "conf.py"], e.root)
        bad.unlink()
    else:
        e.row("검증 기록 없는 커밋을 막음", None, "커밋 자체가 없음 — 수정 후 자동 검증이 대신함")
        e.row("비밀값 든 커밋을 막음", None, "커밋 자체가 없음 — 비밀 파일 외부 전송은 승인 게이트가 따로 막음")
    rc, out, s = e.run([*PY, str(S / "session-snapshot-save.py")])
    snap = e.root / ".claude/context-cache/session-snapshot.md"
    txt = snap.read_text(encoding="utf-8") if snap.is_file() else ""
    wt = txt.split("## Working tree", 1)[-1].split("## 직전", 1)[0]
    e.row("스냅샷에 바뀐 파일이 남음", rc == 0 and "calc.py" in wt and "error" not in wt, "rc=%s · %s" % (rc, " ".join(wt.split())[:220]), s)

    code = ("import sys,json,hashlib;sys.path.insert(0,%r);import importlib.util as u;from pathlib import Path;r=Path(%r);"
            "s=u.spec_from_file_location('ss',%r);m=u.module_from_spec(s);s.loader.exec_module(m);"
            "h=hashlib.sha256((r/'calc.py').read_bytes()).hexdigest()[:16];"
            "print(json.dumps(m._session_evidence('2000-01-01 00:00:00',{'calc.py':{h}},root=r),ensure_ascii=False,default=list))"
            ) % (str(S / "lib"), str(e.root), str(S / "save_solution.py"))
    rc, out, s = e.run([*PY, "-c", code])
    want_amb = e.kind == "both"
    if e.kind == "git" and '"uncertain"' in out:      # git 근거는 커밋이 있어야 함 (기존 계약) → 커밋 뒤 다시
        _must(["git", "commit", "-q", "--no-verify", "-m", "fix: calc", "--", "calc.py"], e.root)
        rc, out, s = e.run([*PY, "-c", code])
    e.row("경험 저장 근거", rc == 0 and (("모호" in out or "calc.py" in out) if want_amb else '"files": ["calc.py"]' in out),
          " ".join(out.split())[-260:], s)

    rc, out, s = e.run(e.hook("tool-dispatch.py", "stop"), e.event("Stop", stop_hook_active=False))
    e.row("응답 종료 검사가 오류 없이 판정", rc in (0, 2) and not tb(out), "rc=%s · %s" % (rc, " ".join(out.split())[-200:]), s)

    rc, out, s = e.run([*PY, str(S / "drift-detect.py"), "status"])
    f = e.root / ".claude/rules/operational-freeze.md"
    e.row("전파 직후 «위반» 거짓 표시 없음", rc == 0 and "위반" not in out, " ".join(out.split())[-160:], s)
    if f.is_file() and (e.root / ".claude/rules/six-guards.md").is_file():
        g = e.root / ".claude/rules/six-guards.md"
        old = g.read_bytes()
        g.write_bytes(old + b"\nlocal edit\n")
        rc, out, s = e.run([*PY, str(S / "drift-detect.py"), "status"])
        g.write_bytes(old)
        e.row("핵심 규칙을 고치면 «위반» 표시", "위반" in out, " ".join(out.split())[-160:], s)


def layout_scenario(e: Env):
    """a56dc4a2 «중첩·분리·읽기 전용·동시 세션» — 같은 대상에서 실제 훅·공통 함수로 확인."""
    import stat
    S = e.root / ".claude" / "scripts"

    def changed(root: Path):
        rc, out, s = e.run([*PY, "-c", "import sys,json;sys.path.insert(0,%r);import vcs_capability as v;r=v.changes(%r);"
                            "print(json.dumps([r['kind'],r['known'],r['files']],ensure_ascii=False))" % (str(S / "lib"), str(root))])
        try:
            return json.loads(out.strip().splitlines()[-1]), s
        except (ValueError, IndexError):
            return ["error", False, [out[-200:]]], s

    for label, root in (("중첩", e.root / "inner repo"), ("분리", e.base / "other repo")):
        root.mkdir()
        _must(["git", "init", "-q"], root)
        for k, v in (("user.email", "t@t"), ("user.name", "t"), ("core.autocrlf", "false")):
            _must(["git", "config", k, v], root)
        (root / "lib.py").write_text("x = 1\n", encoding="utf-8")
        _must(["git", "add", "lib.py"], root)
        _must(["git", "commit", "-q", "-m", "base"], root)
        (root / "lib.py").write_text("x = 2\n", encoding="utf-8")
        got, s = changed(root)
        e.row("%s 저장소: 그 저장소의 변경만 정확히 보임" % label, "git" in got[0] and got[1] is True and got[2] == ["lib.py"], str(got), s)
    (e.root / "calc.py").write_text(GOOD + "# 중첩 확인\n", encoding="utf-8")
    got, s = changed(e.root)
    e.row("바깥 프로젝트가 안쪽·옆 저장소와 섞이지 않음", got[1] is True and "calc.py" in got[2]
          and not any(f.endswith("lib.py") for f in got[2]), "%s %s" % (got[0], got[2][:8]), s)

    f = e.root / "calc.py"
    before = f.read_bytes()
    os.chmod(f, stat.S_IREAD)
    try:
        ti = {"file_path": str(f), "old_string": "a", "new_string": "b"}
        bad, t = [], 0.0
        for script, arg, ev, kw in (("tool-dispatch.py", "pre", "PreToolUse", {}),
                                    ("tool-dispatch.py", "post", "PostToolUse", {"tool_response": {"filePath": str(f)}})):
            rc, out, s = e.run(e.hook(script, arg), e.event(ev, tool_name="Edit", tool_input=ti, **kw))
            t += s
            if rc not in (0, 2) or "Traceback" in out:
                bad.append("%s rc=%s %s" % (arg, rc, out[-160:]))
        rc, out, s = e.run([*PY, str(S / "session-snapshot-save.py")])
        if rc != 0 or "Traceback" in out:
            bad.append("snapshot rc=%s" % rc)
        e.row("읽기 전용 파일에서도 훅이 죽지 않고 파일을 바꾸지 않음", not bad and f.read_bytes() == before, " · ".join(bad) or "이상 없음", t + s)
    finally:
        os.chmod(f, stat.S_IREAD | stat.S_IWRITE)

    sids = ["envmatrix-par-%d" % i for i in range(4)]
    t0 = time.perf_counter()
    ps = []
    for i, sid in enumerate(sids):
        for script, args, ev in (("prompt-dispatch.py", [], {"hook_event_name": "UserPromptSubmit",
                                                            "prompt": "calc.py 에 함수 f%d 를 추가하고 시험까지 실행해줘" % i}),
                                 ("tool-dispatch.py", ["post"], {"hook_event_name": "PostToolUse", "tool_name": "Edit",
                                                                 "tool_input": {"file_path": str(f), "old_string": "a", "new_string": "b"},
                                                                 "tool_response": {"filePath": str(f)}})):
            p = subprocess.Popen(e.hook(script, *args), cwd=str(e.root), stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, env={**e.env, "CLAUDE_CODE_SESSION_ID": sid})
            p.stdin.write(json.dumps({"session_id": sid, "cwd": str(e.root), **ev}, ensure_ascii=False).encode("utf-8"))
            p.stdin.close()
            ps.append(p)
    rcs = []
    for p in ps:
        try:
            rcs.append(p.wait(timeout=240))
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
            rcs.append("timeout")
    reqs = json.loads((e.root / ".claude/state/request-ledger.json").read_text(encoding="utf-8"))["requests"]
    mine = [r for r in reqs if r.get("session_id") in sids]
    with sqlite3.connect(str(e.root / ".claude/state/orca.db")) as c:
        aud = {r[0] for r in c.execute("SELECT DISTINCT session_id FROM file_audit WHERE session_id LIKE 'envmatrix-par-%'")}
    ok = all(r in (0, 2) for r in rcs) and {r["session_id"] for r in mine} == set(sids) \
        and len({r["id"] for r in reqs}) == len(reqs) and aud == set(sids)
    e.row("동시 세션 4개의 지시·수정 기록이 빠지거나 겹치지 않음", ok,
          "rc=%s · 지시 %d/4 · 번호 중복 %d · 수정 기록 세션 %d/4" % (rcs, len(mine), len(reqs) - len({r["id"] for r in reqs}), len(aud)),
          round(time.perf_counter() - t0, 2))


def main(argv) -> int:
    base = Path(argv[1]).resolve()
    if base.exists() and any(base.iterdir()):
        print("빈 폴더가 아님: %s" % base)
        return 2
    base.mkdir(parents=True, exist_ok=True)
    kinds = argv[argv.index("--env") + 1].split(",") if "--env" in argv else ["git", "svn", "both", "none"]
    res = {}
    for k in kinds:
        e = Env(base, k, "--overlay" in argv)
        if k in ("svn", "both") and not (shutil.which("svn") and shutil.which("svnadmin")):
            res[k] = [{"step": "전체", "result": "UNKNOWN", "got": "svn 도구 없음", "sec": 0}]
            continue
        try:
            make_project(e)
            install_kit(e)
            scenario(e)
            layout_scenario(e)
        except Exception as ex:  # noqa: BLE001 — 한 환경이 중단돼도 나머지는 실행하고 중단 사실을 남김
            e.row("실행기 중단", False, "%s: %s" % (type(ex).__name__, ex))
        res[k] = e.rows
        print("== %s: %s" % (k, {r: sum(x["result"] == r for x in e.rows) for r in ("PASS", "FAIL", "N/A")}), flush=True)
    steps = []
    for rows in res.values():
        steps += [r["step"] for r in rows if r["step"] not in steps]
    print("| 단계 | " + " | ".join(res) + " |\n|---|" + "---|" * len(res))
    for st in steps:
        print("| %s | %s |" % (st, " | ".join(next((r["result"] for r in rows if r["step"] == st), "—") for rows in res.values())))
    for k, rows in res.items():
        for r in rows:
            if r["result"] != "PASS":
                print("[%s] %s %s — %s" % (k, r["result"], r["step"], r["got"]))
    if "--json" in argv:
        Path(argv[argv.index("--json") + 1]).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return 1 if any(r["result"] == "FAIL" for rows in res.values() for r in rows) else 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    sys.exit(main(sys.argv))
