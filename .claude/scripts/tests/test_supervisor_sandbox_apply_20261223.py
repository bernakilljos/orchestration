"""supervisor safe_mode sandbox 반영 순서 (12-23 · 12월 Fable 호출 계약 검증 결함 1·2).

재현 [확인] (임시 저장소 · 실제 repair_sandbox):
  1. 커밋 없이 apply_merge → {'ok': True, 'merged_to': 'main'} · status applied 인데 main 에 sandbox 변경 없음 (?? fixed.txt 미커밋 잔류)
  2. 같은 goal 두 번째 task 의 create → «sandbox 이미 존재» 로 건너뜀 · 건너뛴 task 가 있어도 all_verified 참
고침: _acquire_goal_sandbox (이번 호출에서 만든 것만 재사용) · _apply_goal_sandbox (커밋 → 병합 → 병합 확인 · real_repair_chain 순서).
실제 kit 저장소를 건드리지 않도록 자식 프로세스에서 CLAUDE_PROJECT_DIR=임시 저장소로 돌린다.
"""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"

CHILD = textwrap.dedent(r'''
    import json, os, sqlite3, subprocess, sys
    from pathlib import Path
    repo = Path(sys.argv[2])
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    assert str(sb.ROOT.resolve()).lower() == str(repo.resolve()).lower(), (sb.ROOT, repo)
    # review1052 S1: 메모리 admission 고정 (시험 대상은 반영 순서 · 메모리 판정 아님) — 종전엔 commit 87.5%↑ 면
    #   create 가 deferred → KeyError 'path' 로 간헐 실패. 다른 시험(test_7ef56c5b_* 등)과 같은 고정 방식.
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    import supervisor as sv
    sv.DB = repo.parent / "goals.db"
    sv.ensure_schema()
    with sqlite3.connect(str(sv.DB)) as c0:
        c0.executemany("INSERT INTO goals (goal_id, description, created_at, updated_at) VALUES (?, 'g', 1, 1)", [(7,), (8,)])
    out = {}
    held = {}
    a = sv._acquire_goal_sandbox(sb, 7, "HEAD", held)
    b = sv._acquire_goal_sandbox(sb, 7, "HEAD", held)
    out["first_ok"], out["second_ok"], out["second_reused"] = a.get("ok"), b.get("ok"), b.get("reused")
    out["same_path"] = a.get("path") == b.get("path")
    Path(a["path"], "fixed.txt").write_text("fix", encoding="utf-8")
    ap = sv._apply_goal_sandbox(sb, "g7-safe", "verified=2/2")
    out["apply"] = {k: ap.get(k) for k in ("ok", "noop", "merged_to", "reason")}
    ls = subprocess.run(["git", "ls-tree", "--name-only", "main"], cwd=str(repo), capture_output=True, text=True).stdout.split()
    out["main_has_fix"] = "fixed.txt" in ls
    lv = subprocess.run(["git", "ls-tree", "--name-only", "repair/verified/g7-safe"], cwd=str(repo), capture_output=True, text=True).stdout.split()
    out["verified_has_fix"] = "fixed.txt" in lv
    out["needs_approval"] = ap.get("needs_approval")
    held2 = {}
    c = sv._acquire_goal_sandbox(sb, 8, "HEAD", held2)
    ap2 = sv._apply_goal_sandbox(sb, "g8-safe", "verified=1/1")
    out["noop"] = {k: ap2.get(k) for k in ("ok", "noop")}
    sb.discard("g8-safe")
    # 01-02 R795: 일부만 반영하고 멈춘 목표를 다음 실행이 이어 감 (앞 변경 유지)
    d = sv._acquire_goal_sandbox(sb, 7, "HEAD", {})
    out["resume"] = [d.get("ok"), d.get("ok") and Path(d["path"], "fixed.txt").exists()]
    if d.get("ok"):
        Path(d["path"], "second.txt").write_text("2", encoding="utf-8")
        ap3 = sv._apply_goal_sandbox(sb, "g7-safe", "verified=1/1")
        lv = subprocess.run(["git", "ls-tree", "--name-only", "repair/verified/g7-safe"], cwd=str(repo), capture_output=True, text=True).stdout.split()
        out["resume"] += [ap3.get("ok"), {"fixed.txt", "second.txt"} <= set(lv)]
        # 미커밋 변경이 남은 폴더는 정리하지 않는다
        Path(d["path"], "dirty.txt").write_text("x", encoding="utf-8")
        e = sv._acquire_goal_sandbox(sb, 7, "HEAD", {})
        out["dirty_kept"] = [bool(e.get("ok")), Path(d["path"], "dirty.txt").exists()]
    sb.discard("g7-safe")
    # 폐기 뒤에도 검증 브랜치에서 이어 가고, 번호만 같은 옛 목표의 브랜치는 쓰지 않는다
    kept = []
    for shift in (0, 10 ** 11):
        with sqlite3.connect(str(sv.DB)) as c2:
            c2.execute("UPDATE goals SET created_at=created_at+? WHERE goal_id=7", (shift,))
        g = sv._acquire_goal_sandbox(sb, 7, "HEAD", {})
        kept.append([g.get("ok"), g.get("ok") and Path(g["path"], "fixed.txt").exists()])
        sb.discard("g7-safe")
    out["after_discard"] = kept
    print("RESULT " + json.dumps(out))
''')


def _git(repo, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a],
                          cwd=str(repo), capture_output=True, text=True)


def _run_child(tmp_path, code, *args):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-q", "-b", "main", ".").returncode == 0
    (repo / "a.txt").write_text("base", encoding="utf-8")
    _git(repo, "add", "a.txt")
    assert _git(repo, "commit", "-q", "--no-verify", "-m", "base").returncode == 0
    child = tmp_path / "child.py"
    child.write_text(code, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "REPAIR_SANDBOX"))}
    env.update({"CLAUDE_PROJECT_DIR": str(repo), "ORCHESTRATION_ROOT": str(repo),
                "REPAIR_SANDBOX_MIN_FREE_GB": "1",      # 이 PC 의 실제 디스크 여유에 결과가 좌우되지 않게 (12-29 여유 8.4GB < 10GB 로 실패 · 디스크 판정은 이 시험의 대상이 아님)
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    r = subprocess.run([sys.executable, "-X", "utf8", str(child), str(LIB), str(repo), *args], cwd=str(repo), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=540)
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")]
    assert line, r.stdout[-3000:] + r.stderr[-3000:]
    return json.loads(line[0][7:])


CRASH_CHILD = textwrap.dedent(r'''
    import json, sqlite3, subprocess, sys
    from pathlib import Path
    lib, repo, how = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
    sys.path.insert(0, str(lib))
    import supervisor as sv
    kit = repo.parent / "kit" / ".claude" / "scripts" / "lib"
    kit.mkdir(parents=True)
    (kit / "runner.py").write_text(
        "from pathlib import Path\n"
        "def run(cmd, task_id='', cwd='.', **k):\n"
        "    if cmd == 'work':\n"
        "        with open(Path(cwd, 'log.txt'), 'a') as f: f.write(task_id + chr(10))\n"
        "    return {'exit_code': 0, 'stdout': '1 passed', 'stderr': ''}\n"
        "def mark_verified(*a): pass\n", encoding="utf-8")
    (kit / "repair_sandbox.py").write_text(
        (lib / "repair_sandbox.py").read_text(encoding="utf-8")
        + "\nadmission_now = lambda *a, **k: {'max_parallel': 4, 'level': 'normal'}\nmemory_gate = lambda *a, **k: None\n"
        + "_real_save = _save_state\n"
          "def _save_state(s):\n"
          "    stop = Path(__file__).with_name('stop')\n"
          "    if stop.exists() and any(str(e.get('status')).startswith('applied') for e in s.values()):\n"
          "        half = stop.read_text() == 'half'\n"
          "        stop.unlink()\n"
          "        if half:\n"                                  # 상태 파일을 쓰는 도중에 끊김
          "            def cut(self, text, **k):\n"
          "                with open(self, 'w') as f: f.write(text[:20])\n"
          "                raise KeyboardInterrupt\n"
          "            keep, Path.write_text = Path.write_text, cut\n"
          "            try: _real_save(s)\n"
          "            finally: Path.write_text = keep\n"
          "        raise KeyboardInterrupt\n"
          "    _real_save(s)\n", encoding="utf-8")
    sv.ROOT, sv.DB = repo.parent / "kit", repo.parent / "goals.db"
    sv._is_allowed_cmd, sv._check_approval_gate = (lambda c: True), (lambda c: {})
    sv.ensure_schema()
    def sql(q, *a):
        with sqlite3.connect(str(sv.DB)) as c:
            return c.execute(q, a).fetchall()
    sql("CREATE TABLE IF NOT EXISTS tasks (task_id TEXT PRIMARY KEY, task_file TEXT, status TEXT, created_at INTEGER, completed_at INTEGER)")
    sql("INSERT INTO goals (goal_id, description, created_at, updated_at) VALUES (7, 'g', 1, 1)")
    def add(n):
        sql("INSERT INTO tasks (task_id, task_file, status, created_at) VALUES (?, ?, 'pending', 1)", f"t{n}",
            json.dumps({"cmd": "work", "verify": "check", "kind": "fix", "safe_mode": True}))
        sql("INSERT INTO goal_tasks (goal_id, task_id, sequence) VALUES (7, ?, ?)", f"t{n}", n)
    add(1); add(2)
    real = sv._apply_goal_sandbox
    def killed(*a, **k):
        assert real(*a, **k)["ok"]
        raise KeyboardInterrupt
    if how == "kill":
        sv._apply_goal_sandbox = killed
    elif how in ("state", "half"):                # 브랜치를 옮긴 뒤 sandbox 상태를 적기 전
        (kit / "stop").write_text(how, encoding="utf-8")
    else:
        sql("CREATE TRIGGER no_done BEFORE UPDATE ON tasks WHEN NEW.status='completed' BEGIN SELECT RAISE(ABORT, 'full'); END")
    stopped = ""
    try:
        sv.execute_goal(7)
    except (KeyboardInterrupt, sqlite3.Error) as e:
        stopped = type(e).__name__
    sv._apply_goal_sandbox = real
    sql("DROP TRIGGER IF EXISTS no_done")
    add(3)
    res = sv.execute_goal(7)
    log = subprocess.run(["git", "show", "repair/verified/g7-safe:log.txt"], cwd=str(repo), capture_output=True, text=True).stdout.split()
    print("RESULT " + json.dumps([bool(stopped), log, res["verified"], sorted({r[0] for r in sql("SELECT status FROM tasks")})]))
''')


@pytest.mark.parametrize("how", ["kill", "db", "state", "half"])
def test_applied_task_is_not_run_twice_after_stop_before_record(tmp_path, how):
    """01-02 설계 162회차: 반영과 completed 기록 사이에 끊기면 다음 실행이 같은 작업을 검증 브랜치에 두 번 반영했다."""
    assert _run_child(tmp_path, CRASH_CHILD, how) == [True, ["t1", "t2", "t3"], 3, ["completed"]]


def test_state_read_during_replace_is_not_empty(tmp_path, monkeypatch):
    """01-02 설계 166회차: 다른 프로세스가 상태 파일을 교체하는 순간의 읽기 거부를 «기록 없음» 으로 보면 다음 저장이 전체를 지운다."""
    monkeypatch.syspath_prepend(str(LIB))
    import repair_sandbox as sb
    state = tmp_path / "s.json"
    state.write_text('{"g1": {"status": "active"}}', encoding="utf-8")
    monkeypatch.setattr(sb, "STATE_FILE", state)
    real, calls = Path.read_text, []

    def busy(self, *a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise PermissionError(13, "사용 중")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", busy)
    assert sb._load_state() == {"g1": {"status": "active"}}


def test_sandbox_reuse_and_commit_before_merge(tmp_path):
    out = _run_child(tmp_path, CHILD)
    assert out["first_ok"] and out["second_ok"] and out["second_reused"] and out["same_path"], out
    # review1052 S2: main 직접 병합 금지 — 검증 브랜치에만 올리고 main 은 승인 대기 (종전 1차: ok·applied 인데 어디에도 없음)
    assert out["apply"]["ok"] and not out["apply"]["noop"] and out["apply"]["merged_to"] == "repair/verified/g7-safe", out
    assert out["verified_has_fix"] and not out["main_has_fix"] and out["needs_approval"], out
    assert out["noop"] == {"ok": True, "noop": True}, out
    assert out["resume"] == [True, True, True, True], out
    assert out["dirty_kept"] == [False, True], out
    assert out["after_discard"] == [[True, True], [True, False]], out


_ENC_CODE = {   # 부모를 UTF-8 모드 없이 띄워 실제 함수를 부른다 (Windows 기본 cp949 재현)
    "health": """
import importlib.util
s = importlib.util.spec_from_file_location("hc", root / ".claude/scripts/health-check.py")
m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
m.ROOT = str(tmp)
print(ascii(m._run_py("say.py", [])))""",
    "sandbox": """
import repair_sandbox as m
m._load_state = lambda: {"1": {"path": str(tmp)}}
m._save_state = lambda st: None
r = m.test("1", cmd)
print(ascii((0 if r["ok"] else 1, r["stdout_tail"].strip())))""",
    "supervisor": """
import supervisor as m
print(ascii((0 if m._next_status_hook("RUNNING", "GENERAL", "verify:cmd:" + cmd, 1, False) == "VERIFIED" else 1, "\uc815\uc0c1 \u2014 \ud1b5\uacfc")))""",
}


@pytest.mark.parametrize("who", sorted(_ENC_CODE))
def test_korean_child_output_is_not_lost_without_utf8_mode(who, tmp_path):
    """12-31: 하위 프로그램이 UTF-8 한글을 내면 cp949 부모에서 출력이 None 이 되어 정상(rc 0)이 실패로 보였다."""
    say = tmp_path / ".claude" / "scripts" / "say.py"
    say.parent.mkdir(parents=True)
    say.write_text("import sys\nsys.stdout.buffer.write('정상 — 통과'.encode('utf-8'))\n", encoding="utf-8")
    root = ROOT
    head = ("import sys, pathlib\nroot = pathlib.Path(sys.argv[1]); tmp = pathlib.Path(sys.argv[2]); cmd = sys.argv[3]\n"
            "sys.path.insert(0, str(root / '.claude/scripts/lib'))\n")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    env.update(PYTHONUTF8="0", CLAUDE_PROJECT_DIR=str(tmp_path))   # 운영 상태를 건드리지 않게
    r = subprocess.run([sys.executable, "-c", head + _ENC_CODE[who], str(root), str(tmp_path), f'"{sys.executable}" "{say}"'],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, env=env, cwd=str(root))
    assert r.stdout.strip().splitlines()[-1:] == [ascii((0, "정상 — 통과"))], r.stderr[-800:]
