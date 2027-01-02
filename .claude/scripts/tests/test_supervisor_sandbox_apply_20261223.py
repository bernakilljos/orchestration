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


CREATE_CHILD = textwrap.dedent(r'''
    import contextlib, json, sys
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    name = {"save": "_save_state", "lock": "_state_lock"}[sys.argv[3]]
    real = getattr(sb, name)
    def fail(*a, **k):
        raise OSError(28, "no space")
    setattr(sb, name, fail)
    first = ""
    try:
        sb.create("g7-safe")
    except OSError as e:
        first = type(e).__name__
    setattr(sb, name, real)
    print("RESULT " + json.dumps([first, sb.create("g7-safe").get("ok"), list(sb._load_state())]))
''')


@pytest.mark.parametrize("step", ["save", "lock"])
def test_create_can_retry_after_state_record_failure(tmp_path, step):
    """01-03 설계 184회차: worktree 를 만든 뒤 상태 기록에 실패하면 기록 없는 폴더가 남아, 그 목표가 실행마다 «이미 존재» 로 건너뛰어졌다."""
    assert _run_child(tmp_path, CREATE_CHILD, step) == ["OSError", True, ["g7-safe"]]


HALF_CHILD = textwrap.dedent(r'''
    import json, subprocess, sys
    from pathlib import Path
    repo, how = Path(sys.argv[2]), sys.argv[3]
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    sb._policy = lambda: {"sparse_exclude": ["docs/"] if how == "sparse" else []}
    git = lambda *a: subprocess.run(["git", *a], cwd=str(repo), capture_output=True, text=True)
    (repo / "z.bin").write_text("z", encoding="utf-8")
    (repo / ".gitattributes").write_text("*.bin filter=broken", encoding="utf-8")
    git("add", "-A")
    git("-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", "filter")
    git("config", "filter.broken.smudge", "false")
    git("config", "filter.broken.required", "true")
    first = sb.create("g7-safe").get("ok")
    left = [git("branch", "--list", "repair/g7-safe").stdout.strip(), (repo / ".repair-sandbox" / "g7-safe").exists()]
    git("config", "filter.broken.smudge", "cat")
    again = sb.create("g7-safe")
    print("RESULT " + json.dumps([first, left, again.get("ok"), again.get("ok") and Path(again["path"], "z.bin").exists()]))
''')


@pytest.mark.parametrize("how", ["sparse", "full"])
def test_half_checked_out_sandbox_is_not_success(tmp_path, how):
    """01-03 설계 185회차: 파일을 다 꺼내지 못했는데 sandbox 생성 성공으로 돌려줘, 그 뒤 커밋에 없는 파일이 삭제로 들어갔다."""
    assert _run_child(tmp_path, HALF_CHILD, how) == [False, ["", False], True, True]


RACE_CHILD = textwrap.dedent(r'''
    import json, subprocess, sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    real, other = sb._git, Path(sys.argv[2], ".repair-sandbox", "g7-safe")
    def raced(*a, **k):
        if not other.exists():      # 존재 확인과 생성 사이에 다른 쪽이 먼저 만들고 쓰는 중
            real("worktree", "add", "-b", "repair/g7-safe", str(other))
            (other / "work.txt").write_text("x", encoding="utf-8")
        return real(*a, **k)
    sb._git = raced
    ok = sb.create("g7-safe").get("ok")
    print("RESULT " + json.dumps([ok, (other / "work.txt").exists(), bool(real("branch", "--list", "repair/g7-safe").stdout.strip())]))
''')


def test_create_does_not_remove_sandbox_made_by_other(tmp_path):
    assert _run_child(tmp_path, RACE_CHILD) == [False, True, True]


HOOK_CHILD = textwrap.dedent(r'''
    import json, sys
    from pathlib import Path
    repo, how, hook = Path(sys.argv[2]), sys.argv[3], sys.argv[4]
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    sb._policy = lambda: {"sparse_exclude": ["docs/"] if how == "sparse" else []}
    (repo / ".git" / "hooks").mkdir(exist_ok=True)
    (repo / ".git" / "hooks" / "post-checkout").write_bytes(("#!/bin/sh\n" + hook + "\nexit 1\n").encode())
    ok = sb.create("g7-safe").get("ok")
    print("RESULT " + json.dumps([ok, list(sb._load_state()), (repo / ".repair-sandbox" / "g7-safe").exists()]))
''')


@pytest.mark.parametrize("how", ["sparse", "full"])
@pytest.mark.parametrize("hook, made", [("echo gen > generated.txt", True), ("echo more >> a.txt", True), ("rm a.txt", False),
                                        ("exit 128", True), ("exit 255", True)])
def test_failing_checkout_hook_never_leaves_unrecorded_sandbox(tmp_path, how, hook, made):
    """01-03 설계 186회차: 파일은 다 꺼냈는데 훅만 실패한 sandbox 를 실패로 보고, 기록 없는 폴더를 남겨 계속 «이미 존재» 가 됐다."""
    assert _run_child(tmp_path, HOOK_CHILD, how, hook) == [made, ["g7-safe"] if made else [], made]


PROBE_CHILD = textwrap.dedent(r'''
    import json, subprocess, sys
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    real = sb._git
    real("branch", "repair/g7-safe")
    def probe_fails(*a, **k):
        if a[:2] == ("rev-parse", "--verify") and "refs/heads/repair/g7-safe" in a:
            return subprocess.CompletedProcess(a, 1, "", "[_git subprocess failure] TimeoutExpired: x")
        return real(*a, **k)
    sb._git = probe_fails
    ok = sb.create("g7-safe").get("ok")
    print("RESULT " + json.dumps([ok, bool(real("branch", "--list", "repair/g7-safe").stdout.strip()), (sb.SANDBOX_ROOT / "g7-safe").exists()]))
''')


def test_existing_branch_survives_failed_branch_probe(tmp_path):
    """01-03 설계 186회차: branch 확인 명령이 시간 초과하면 «없음» 으로 보고 사용자의 기존 branch 를 지웠다."""
    assert _run_child(tmp_path, PROBE_CHILD) == [False, True, False]


LONG_CHILD = textwrap.dedent(r'''
    import json, os, subprocess, sys
    from pathlib import Path
    os.environ.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")     # 이 PC 의 전역 긴 경로 설정이 결함을 가리지 않게
    repo, step = Path(sys.argv[2]), sys.argv[3]
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    git = lambda *a: subprocess.run(["git", *a], cwd=str(repo), capture_output=True, text=True)
    git("config", "core.longpaths", "false")
    blob = git("rev-parse", "HEAD:a.txt").stdout.strip()
    git("update-index", "--add", "--cacheinfo", "100644," + blob + "," + "d" * 120 + "/" + "f" * 120)
    git("-c", "commit.gpgsign=false", "commit", "-q", "--no-verify", "-m", "long")
    real = sb._save_state
    if step == "undo":
        def fail(*a, **k):
            raise OSError(28, "no space")
        sb._save_state = fail
    try:
        made = sb.create("g7-safe").get("ok")
    except OSError:
        made = "OSError"
    sb._save_state = real
    if step == "discard":
        sb.discard("g7-safe")
    if step == "commit":
        f = str(sb.SANDBOX_ROOT / "g7-safe" / ("d" * 120) / ("f" * 120))
        with open(("\\\\?\\" if os.name == "nt" else "") + f, "w", encoding="utf-8") as h:
            h.write("fixed")
        sb.commit_changes("g7-safe", "fix")
        print("RESULT " + json.dumps(len(git("diff", "--name-only", "main", "repair/g7-safe").stdout.split())))
        sys.exit()
    print("RESULT " + json.dumps([made, (sb.SANDBOX_ROOT / "g7-safe").exists()]))
''')


@pytest.mark.parametrize("step, made", [("undo", "OSError"), ("discard", True)])
def test_long_path_sandbox_is_removed_without_git_setting(tmp_path, step, made):
    """01-03 설계 188회차: git 의 긴 경로 설정이 꺼진 저장소에서 260자 넘는 파일이 남아, 그 목표가 계속 «이미 존재» 가 됐다."""
    assert _run_child(tmp_path, LONG_CHILD, step) == [made, False]


def test_long_path_fix_is_committed_without_git_setting(tmp_path):
    """01-03 설계 195회차: 같은 저장소에서 260자 넘는 파일을 고치면 커밋에서 빠진 채 성공으로 적혔다."""
    assert _run_child(tmp_path, LONG_CHILD, "commit") == 1


NO_GIT_CHILD = textwrap.dedent(r'''
    import json, sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    box = Path(sb.create("g7-safe")["path"])
    (box / "a.txt").write_text("fixed", encoding="utf-8")
    (Path(sys.argv[2]) / "user.txt").write_text("user", encoding="utf-8")
    (box / ".git").rename(box / "gone")
    before = sb._git("rev-parse", "HEAD").stdout
    ok = sb.commit_changes("g7-safe", "fix")["ok"]
    print("RESULT " + json.dumps([ok, sb._git("rev-parse", "HEAD").stdout == before]))
''')


def test_sandbox_without_git_link_does_not_commit_user_files(tmp_path):
    """01-03 설계 195회차: .git 이 없어진 sandbox 를 커밋하면 상위 저장소(main)에 사용자의 미커밋 파일이 커밋됐다."""
    assert _run_child(tmp_path, NO_GIT_CHILD) == [False, True]


def test_create_reports_folder_permission_error(tmp_path, monkeypatch):
    """01-03 설계 189회차: 폴더를 못 만들면 실패 결과 대신 예외가 올라가 부르는 쪽이 작업을 대기로 되돌리지 못했다."""
    monkeypatch.syspath_prepend(str(LIB))
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "SANDBOX_ROOT", tmp_path / "box")
    monkeypatch.setattr(sb, "STATE_FILE", tmp_path / "s.json")
    monkeypatch.setattr(sb, "RESERVATION_FILE", tmp_path / "r.json")
    monkeypatch.setattr(sb, "memory_gate", lambda *a, **k: None)
    monkeypatch.setattr(sb, "volume_guard", lambda **k: {"write_ok": True, "volumes": [{"free_gb": 99}]})
    real = Path.mkdir

    def denied(self, *a, **k):
        if self.name == "g7-safe":
            raise PermissionError(13, "거부")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "mkdir", denied)
    r = sb.create("g7-safe")
    assert (r["ok"], "PermissionError" in r["reason"]) == (False, True)


RELEASE_CHILD = textwrap.dedent(r'''
    import json, sys
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    real = sb._save_reservations
    def release_fails(res):
        if "g7-safe" not in res:
            raise OSError(28, "no space")
        real(res)
    sb._save_reservations = release_fails
    try:
        ok = sb.create("g7-safe").get("ok")
    except OSError as e:
        ok = type(e).__name__
    print("RESULT " + json.dumps([ok, list(sb._load_state())]))
''')


CLEAN_CHILD = textwrap.dedent(r'''
    import json, sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    case, seen = sys.argv[4], Path.exists
    sb.IS_OPERATIONAL_ROOT = case != "no_record"
    def not_yet(self):                     # 늦게 온 쪽: 폴더가 생기기 직전에 확인하고 지나감
        if self.name == "g7-safe":
            Path.exists = seen
            return False
        return seen(self)
    if case != "no_record":
      sb._save_state({"g7-safe": {"status": "discarded", "path": str(sb.SANDBOX_ROOT / "g7-safe"), "created_at": 1, "discarded_at": 1}})
    real = sb._git
    def raced(*a, **k):
        r = real(*a, **k)
        if sys.argv[3] in a:               # 만드는 중에 다른 쪽이 정리를 돌림
            sb._git = real
            if case == "loser":
                Path.exists = not_yet
                assert not sb.create("g7-safe")["ok"]
            sb.cleanup_orphans()
        return r
    sb._git = raced
    ok = sb.create("g7-safe").get("ok")
    print("RESULT " + json.dumps([ok, (sb.SANDBOX_ROOT / "g7-safe" / "a.txt").exists()]))
''')


@pytest.mark.parametrize("during, case", [("add", "record"), ("--is-inside-work-tree", "record"), ("add", "loser"), ("add", "no_record")])
def test_cleanup_keeps_sandbox_being_created_again(tmp_path, during, case):
    """01-03 설계 190~192회차: 만드는 중인 폴더를 정리가 지워, 생성은 성공인데 폴더가 없었다.
    loser = 같은 이름을 만들려다 진 쪽이 남의 예약까지 풂 · no_record = 시험용 root 의 기록 없는 폴더."""
    assert _run_child(tmp_path, CLEAN_CHILD, during, case) == [True, True]


STATUS_CHILD = textwrap.dedent(r'''
    import json, sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb, supervisor as sup
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    box = Path(sb.create("g7-safe")["path"])
    (box / "a.txt").write_text("fixed", encoding="utf-8")
    (Path((box / ".git").read_text(encoding="utf-8").split(":", 1)[1].strip()) / "index").write_bytes(b"broken")
    r = sup._apply_goal_sandbox(sb, "g7-safe", "verified=1/1")
    print("RESULT " + json.dumps([r["ok"], "status" in r.get("reason", "")]))
''')


BROKEN_LINK_CHILD = textwrap.dedent(r'''
    import json, sys
    from pathlib import Path
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    sb.admission_now = lambda *a, **k: {"max_parallel": 4, "level": "normal"}
    sb.memory_gate = lambda *a, **k: None
    user = Path(sys.argv[2]).parent / "user"
    sb._git("worktree", "add", "-b", "mine", str(user))
    box = Path(sb.create("g7-safe")["path"])
    if sys.argv[3] == "gone":
        box.rename(box.parent.parent / "moved")
    else:
        with open(box / ".git", "r+", encoding="utf-8") as f:     # 숨김 파일이라 "w" 로는 못 연다 (Windows)
            f.truncate(0)
            f.write("gitdir: nowhere")
    user.rename(user.with_name("away"))                # 사용자 worktree 가 잠시 안 보이는 동안 폐기
    sb.discard("g7-safe")
    user.with_name("away").rename(user)
    print("RESULT " + json.dumps([sb.create("g7-safe")["ok"], sb._git("status", cwd=user).returncode]))
''')


@pytest.mark.parametrize("how", ["broken", "gone"])
def test_sandbox_can_be_made_again_after_discard_of_broken_one(tmp_path, how):
    """01-03 설계 193·194회차: sandbox 의 .git 이 망가지거나 폴더가 없어지면 폐기 뒤에도 branch 가 남아, 그 목표가 계속 건너뛰어졌다.
    등록은 그 sandbox 것만 지운다 (사용자의 다른 worktree 는 그대로)."""
    assert _run_child(tmp_path, BROKEN_LINK_CHILD, how) == [True, 0]


def test_unreadable_sandbox_is_not_reported_as_unchanged(tmp_path):
    """01-03 설계 192회차: git status 가 실패하면 «변경 없음» 성공으로 봐, 고친 내용을 버리고 작업을 완료로 적었다."""
    assert _run_child(tmp_path, STATUS_CHILD) == [False, True]


@pytest.mark.parametrize("step", ["discard", "cleanup"])
def test_finished_step_does_not_mark_recreated_sandbox(tmp_path, monkeypatch, step):
    """01-03 설계 191회차: 폐기하는 사이 같은 이름으로 다시 만든 sandbox 가 «폐기됨» 으로 적혀 나중에 정리 대상이 됐다."""
    monkeypatch.syspath_prepend(str(LIB))
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "STATE_FILE", tmp_path / "s.json")
    monkeypatch.setattr(sb, "SANDBOX_ROOT", tmp_path)
    monkeypatch.setattr(sb, "RESERVATION_FILE", tmp_path / "r.json")
    (tmp_path / "g1").mkdir()
    old = {"status": "applied", "path": str(tmp_path / "g1"), "branch": "repair/g1", "created_at": 1}
    sb._save_state({"g1": old})

    def git(*a, **k):
        if a[:2] in (("worktree", "remove"), ("branch", "-D")):
            sb._save_state({"g1": {**old, "status": "active", "created_at": 2}})
        return subprocess.CompletedProcess(a, 0, "", "")
    monkeypatch.setattr(sb, "_git", git)
    sb.discard("g1") if step == "discard" else sb.cleanup_orphans()
    assert sb._load_state()["g1"]["status"] == "active"


def test_reservation_release_failure_keeps_created_sandbox(tmp_path):
    """01-03 설계 188회차 후보: 예약을 풀지 못하면 만든 폴더가 기록 없이 남아 그 목표가 계속 «이미 존재» 가 됐다."""
    assert _run_child(tmp_path, RELEASE_CHILD) == [True, ["g7-safe"]]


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


@pytest.mark.parametrize("step", ["test", "discard", "cleanup"])
def test_other_goal_record_survives_long_sandbox_step(tmp_path, monkeypatch, step):
    """01-02 설계 174회차: 시험·git 작업 전에 읽은 전체 기록을 그대로 저장해, 그사이 다른 goal 이 적은 기록이 사라졌다."""
    monkeypatch.syspath_prepend(str(LIB))
    import repair_sandbox as sb
    box = tmp_path / "root" / "g1"
    box.mkdir(parents=True)
    state = tmp_path / "s.json"
    monkeypatch.setattr(sb, "STATE_FILE", state)
    monkeypatch.setattr(sb, "SANDBOX_ROOT", box.parent)
    monkeypatch.setattr(sb, "IS_OPERATIONAL_ROOT", True)      # 미등록 폴더는 보고만 (지우지 않음)
    status = "applied" if step == "cleanup" else "active"
    sb._save_state({"g1": {"status": status, "path": str(box), "branch": "b", "created_at": 1}})

    done = []

    def other_goal(*a, **k):                                  # 오래 걸리는 작업 도중 다른 goal 이 자기 기록을 적음
        rec = json.loads(state.read_text(encoding="utf-8"))
        if not done:
            done.append(1)
            rec["g2"] = {"status": "active", "path": str(tmp_path)}
            state.write_text(json.dumps(rec), encoding="utf-8")
        return subprocess.CompletedProcess(a, 0, "", "")
    if step == "test":
        monkeypatch.setattr(sb.subprocess, "run", other_goal)
        sb.test("g1", "x")
    else:
        monkeypatch.setattr(sb, "_git", other_goal)
        sb.discard("g1") if step == "discard" else sb.cleanup_orphans()
    assert sorted(sb._load_state()) == ["g1", "g2"]


@pytest.mark.parametrize("change", [{"preserve": True}, {"status": "active"}])
def test_cleanup_rechecks_record_before_removing_checkout(tmp_path, monkeypatch, change):
    """01-02 설계 175회차: 앞 항목을 지우는 사이 보존 표시했거나 다시 만든 sandbox 를 처음 읽은 옛 기록으로 판단해 지웠다."""
    monkeypatch.syspath_prepend(str(LIB))
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "STATE_FILE", tmp_path / "s.json")
    monkeypatch.setattr(sb, "SANDBOX_ROOT", tmp_path)
    monkeypatch.setattr(sb, "IS_OPERATIONAL_ROOT", True)
    for g in ("g1", "g2"):
        (tmp_path / g).mkdir()
    sb._save_state({g: {"status": "applied", "path": str(tmp_path / g), "created_at": 1} for g in ("g1", "g2")})
    removed = []

    def git(*a, **k):
        if a[:2] == ("worktree", "remove"):
            removed.append(Path(a[-1]).name)
            sb._save_state({**sb._load_state(), "g2": {**sb._load_state()["g2"], **change}})
        return subprocess.CompletedProcess(a, 0, "", "")
    monkeypatch.setattr(sb, "_git", git)
    sb.cleanup_orphans()
    assert removed == ["g1"]


def test_parallel_processes_keep_each_others_records(tmp_path):
    """01-02 설계 174회차: 세 프로세스가 자기 goal 만 고쳐도 서로의 기록을 옛 값으로 되돌렸다."""
    state = tmp_path / "s.json"
    state.write_text(json.dumps({f"g{i}": {"status": "active"} for i in range(3)}), encoding="utf-8")
    code = ("import sys, time; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import repair_sandbox as sb\n"
            "sb.STATE_FILE, g, lost = Path(sys.argv[2]), sys.argv[3], 0\n"
            "print('ready', flush=True); sys.stdin.readline()\n"
            "for i in range(60):\n"
            "    sb.preserve(g, i % 2 == 0)\n"
            "    time.sleep(0.002)\n"
            "    lost += sb._load_state().get(g, {}).get('preserve') != (i % 2 == 0)\n"
            "print(lost)\n")
    ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, str(LIB), str(state), f"g{i}"], text=True,
                           stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for i in range(3)]
    for p in ps:
        assert p.stdout.readline().strip() == "ready"
    for p in ps:
        p.stdin.write("go\n")
        p.stdin.flush()
    assert [p.communicate(timeout=120) for p in ps] == [("0\n", "")] * 3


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
