"""R375 P0 «회귀 대기 중 독립 개발» — gate-isolated.py 격리 시험 (가짜 게이트 실행기 · 실제 회귀 시험 미실행).
1 시험 중 메인 인덱스 그대로 → 정본 regression-gate.json 복사
2 시험 중 메인에서 다시 스테이징 → 트리별 결과만 보관 · 정본 복사 안 함 (종료 4)
3 같은 트리 통과 결과 재사용 (실행기 다시 안 부름)
4 다른 격리 게이트 실행 중(잠금) → 종료 3
5 실패 결과 = 실행기 종료 코드 그대로 · 재사용 안 함"""
import pytest
import ctypes
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("gate_isolated", ROOT / ".claude" / "scripts" / "gate-isolated.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    init_repo(repo, user=None)
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-qm", "init")
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    return repo


def _fake(status, rc, calls, before=None):
    def runner(wt):
        calls.append(wt)
        if before:
            before()
        p = wt / ".claude" / "state" / "regression-gate.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"tree": _git(wt, "write-tree"), "status": status, "at": int(time.time())}), encoding="utf-8")
        return rc
    return runner


def test_publish_reuse_restage_lock_and_failure(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    tree = _git(repo, "write-tree")
    calls = []
    # 1 정본 복사 · worktree 에서 시험한 트리 = 메인 인덱스 트리
    assert gi.run(repo, _fake("pass", 0, calls)) == 0
    gate = json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))
    assert gate["tree"] == tree and gate["status"] == "pass" and len(calls) == 1
    # 3 같은 트리 재사용
    assert gi.run(repo, _fake("pass", 0, calls)) == 0 and len(calls) == 1
    # 2 시험 중 메인에서 다시 스테이징 → 정본 그대로(옛 트리) · 종료 4
    (repo / "a.py").write_text("x = 3\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    tree3 = _git(repo, "write-tree")

    def restage():
        (repo / "a.py").write_text("x = 4\n", encoding="utf-8")
        _git(repo, "add", "a.py")
    assert gi.run(repo, _fake("pass", 0, calls, before=restage)) == 4
    assert json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))["tree"] == tree
    assert (repo / ".claude" / "state" / f"regression-gate.{tree3[:12]}.json").is_file()
    # 4 잠금
    holder = _hold_lock(repo / ".claude" / "state" / "gate-isolated.lock")   # 다른 프로세스가 커널 잠금 보유
    try:
        assert gi.run(repo, _fake("pass", 0, calls)) == 3
    finally:
        holder.kill()
        holder.wait()
    # 5 실패 = 실행기 종료 코드 · 재사용 안 함
    n = len(calls)
    assert gi.run(repo, _fake("regression", 2, calls)) == 2
    assert gi.run(repo, _fake("regression", 2, calls)) == 2 and len(calls) == n + 2


def test_staging_preflight_blocks_before_worktree_and_lists_repair(tmp_path, monkeypatch, capsys):
    """R375 T2: 누락 동반 파일이면 격리 worktree/회귀시험 생성 전에 파일과 git add 안내를 낸다."""
    from types import SimpleNamespace

    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    missing = ["guide.txt (§6-§12-§17)", ".claude-plugin/marketplace.json (alpha 버전 1.1 필요)"]
    checked = []
    monkeypatch.setattr(gi, "_iv_mod", lambda: SimpleNamespace(staging_preflight=lambda cwd: checked.append(cwd) or missing))
    calls = []

    assert gi.run(repo, _fake("pass", 0, calls)) == 1
    assert checked == [repo]
    assert calls == []
    assert not (tmp_path / "wt").exists()
    output = capsys.readouterr().out
    assert "git add --" in output and "guide.txt" in output and ".claude-plugin/marketplace.json" in output


def test_no_preflight_environment_flag_is_preserved(tmp_path, monkeypatch):
    """기존 REGRESSION_GATE_NO_PREFLIGHT=1은 격리 래퍼에서도 그대로 존중한다."""
    from types import SimpleNamespace

    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    monkeypatch.setenv("REGRESSION_GATE_NO_PREFLIGHT", "1")
    checked = []
    monkeypatch.setattr(gi, "_iv_mod", lambda: SimpleNamespace(staging_preflight=lambda cwd: checked.append(cwd) or ["guide.txt"]))
    calls = []

    assert gi.run(repo, _fake("pass", 0, calls)) == 0
    assert checked == []
    assert len(calls) == 1


def test_cli_preflight_uses_staged_hook_before_creating_worktree(tmp_path):
    """실제 CLI·기존 커밋 훅으로 누락을 찾아 worktree 생성 전에 종료한다."""
    bash = shutil.which("bash")
    if not bash:
        import pytest
        pytest.skip("bash 없음 (기존 커밋 훅 실행 불가)")
    repo = _repo(tmp_path)
    hook = repo / ".claude" / "hooks" / "pre-commit-full-check.sh"
    hook.parent.mkdir(parents=True)
    (repo / "plugins").mkdir()
    shutil.copy(ROOT / ".claude" / "hooks" / hook.name, hook)
    code = repo / ".claude" / "scripts" / "lib" / "example.py"
    code.parent.mkdir(parents=True)
    code.write_text("value = 1\n", encoding="utf-8")
    _git(repo, "add", ".claude/scripts/lib/example.py")
    wt = tmp_path / "cli-wt"
    env = {**os.environ, "ORCH_GATE_WORKTREE": str(wt)}
    env.pop("REGRESSION_GATE_NO_PREFLIGHT", None)

    p = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude" / "scripts" / "gate-isolated.py"), str(repo)],
                       cwd=str(ROOT), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)

    assert p.returncode == 1, p.stdout + p.stderr
    assert "git add -- guide.txt" in p.stdout and "guide.txt (§6-§12-§17)" in p.stdout, p.stdout
    assert not wt.exists()
    assert not (repo / ".claude" / "state" / "gate-isolated.lock").exists()


def test_stale_or_mismatched_result_never_published(tmp_path, monkeypatch):
    """R375 리뷰 22:07: 재사용 폴더의 지난 PASS 결과 + 이번 실행기 결과 없음/다른 트리/종료 코드 불일치 → 정본 오염 0 ·
    같은 트리라도 HEAD 가 바뀌면 재사용하지 않고 다시 시험."""
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    calls = []
    assert gi.run(repo, _fake("pass", 0, calls)) == 0
    gate = repo / gi.GATE_REL
    before = gate.read_bytes()
    (repo / "a.py").write_text("x = 5\n", encoding="utf-8")
    _git(repo, "add", "a.py")

    def no_result(wt):                    # 실행기가 결과를 못 만듦 (지난 PASS 파일은 시작 때 치워짐)
        calls.append(wt)
        return 0
    assert gi.run(repo, no_result) == 1 and gate.read_bytes() == before

    def other_tree(wt):
        p = wt / gi.GATE_REL
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"tree": "0" * 40, "status": "pass", "at": int(time.time())}), encoding="utf-8")
        return 0
    assert gi.run(repo, other_tree) == 1 and gate.read_bytes() == before
    assert gi.run(repo, _fake("regression", 0, calls)) == 1 and gate.read_bytes() == before   # 종료 0 인데 상태 실패 = 불일치
    # 같은 트리 · 다른 HEAD(기준선) → 재사용 X
    assert gi.run(repo, _fake("pass", 0, calls)) == 0
    n = len(calls)
    assert gi.run(repo, _fake("pass", 0, calls)) == 0 and len(calls) == n          # 같은 트리·HEAD = 재사용
    _git(repo, "commit", "-qm", "c2")                                               # 인덱스 트리 그대로 · HEAD 만 바뀜
    assert gi.run(repo, _fake("pass", 0, calls)) == 0 and len(calls) == n + 1      # HEAD 바뀜 = 다시 시험


def test_env_change_or_unknown_env_blocks_reuse(tmp_path, monkeypatch):
    """34d592e7 표적 검토: 같은 트리·HEAD 라도 실행 환경 지문(실행 파일·파이썬·OS·설치 패키지)이 바뀌거나 못 읽으면 재사용 금지."""
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    calls = []
    monkeypatch.setattr(gi, "env_key", lambda: "envA")
    assert gi.run(repo, _fake("pass", 0, calls)) == 0
    assert gi.run(repo, _fake("pass", 0, calls)) == 0 and len(calls) == 1      # 같은 환경 = 재사용
    monkeypatch.setattr(gi, "env_key", lambda: "envB")                          # 패키지 판 변경 등
    assert gi.run(repo, _fake("pass", 0, calls)) == 0 and len(calls) == 2
    monkeypatch.setattr(gi, "env_key", lambda: None)                            # 환경 미확정
    assert gi.run(repo, _fake("pass", 0, calls)) == 0 and len(calls) == 3
    assert gi.run(repo, _fake("pass", 0, calls)) == 0 and len(calls) == 4      # None 끼리도 재사용 X


def test_real_env_key_tracks_affecting_env_vars_without_raw_values(monkeypatch):
    """270dad02 검토: mock 이 아닌 실제 env_key — 영향 환경 변수(PYTHONPATH·PYTEST_ADDOPTS·REGRESSION_GATE_*·ORCH_*)가 바뀌면 지문 변경 ·
    무관 변수·격리 폴더 위치는 무시 · 값 원문이 지문에 남지 않음 · 패키지 목록 미확정 = None."""
    monkeypatch.setitem(gi._ENV_CACHE, "pkgs", ["pkg==1.0"])
    for k in list(gi.os.environ):
        if k in gi.ENV_AFFECTING or k.startswith(gi.ENV_AFFECTING_PREFIX):
            monkeypatch.delenv(k, raising=False)
    base = gi.env_key()
    assert base and len(base) == 16
    monkeypatch.setenv("UNRELATED_VAR_X", "1")
    monkeypatch.setenv("ORCH_GATE_WORKTREE", "/somewhere")
    assert gi.env_key() == base
    for k, v in (("PYTHONPATH", "secret-path-value"), ("PYTEST_ADDOPTS", "-x"), ("REGRESSION_GATE_FULL", "1"), ("ORCH_SOMETHING", "a")):
        monkeypatch.setenv(k, v)
        kk = gi.env_key()
        assert kk != base and "secret" not in kk
        monkeypatch.delenv(k)
        assert gi.env_key() == base
    monkeypatch.setitem(gi._ENV_CACHE, "pkgs", ["pkg==2.0"])
    assert gi.env_key() != base
    monkeypatch.setitem(gi._ENV_CACHE, "pkgs", None)
    assert gi.env_key() is None


def test_env_key_structural_collision(monkeypatch):
    """b9c3a8a9 검토: 값 안에 구분자·다른 변수 형태(«|PYTEST_PLUGINS=x»)를 넣어도 별도 변수 설정과 지문이 달라야 함 (정규 직렬화)."""
    monkeypatch.setitem(gi._ENV_CACHE, "pkgs", ["pkg==1.0"])
    for k in list(gi.os.environ):
        if k in gi.ENV_AFFECTING or k.startswith(gi.ENV_AFFECTING_PREFIX):
            monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("PYTEST_ADDOPTS", "-q|PYTEST_PLUGINS=x")
    a = gi.env_key()
    monkeypatch.setenv("PYTEST_ADDOPTS", "-q")
    monkeypatch.setenv("PYTEST_PLUGINS", "x")
    b = gi.env_key()
    assert a and b and a != b


def _hold_lock(lock):
    """다른 프로세스가 정본 proc_lock 커널 잠금을 잡고 «held» 를 찍은 뒤 대기."""
    import sys
    code = ("import sys,time;sys.path.insert(0,sys.argv[1]);import proc_lock as p;"
            "st,fd=p.lock_state(sys.argv[2]);print(st,flush=True);time.sleep(120)")
    pr = subprocess.Popen([sys.executable, "-c", code, str(ROOT / ".claude" / "scripts" / "lib"), str(lock)],
                          stdout=subprocess.PIPE, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert pr.stdout.readline().strip() == "acquired"
    return pr


def test_kernel_lock_busy_forced_kill_release_concurrent_and_unknown(tmp_path, monkeypatch):
    """R375 cb70a05a 검토: 잠금 회수(읽기→판정→unlink) TOCTOU 제거 — 정본 proc_lock 커널 잠금.
    ① 다른 프로세스 보유 = 종료 3 · 실행기 안 부름 · 잠금 파일 그대로 ② 보유자 강제 종료 = OS 가 풀어 바로 실행(회수 단계 없음)
    ③ 옛 형식 잠금 파일 내용(죽은 pid)은 막지 않음 ④ 같은 저장소 동시 실행 = 하나만 실행(barrier) ⑤ 잠금 상태 확인 불가 = 종료 1 · 실행 안 함
    ⑥ 정상 종료 뒤 파일은 남고 잠금은 풀림(남의 잠금을 지우는 경로 없음)."""
    import threading
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    lock = repo / ".claude" / "state" / "gate-isolated.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    calls = []
    h = _hold_lock(lock)
    assert gi.run(repo, _fake("pass", 0, calls)) == 3 and not calls and lock.exists()      # ①
    h.kill()                                                                              # ② 강제 종료
    h.wait()
    lock.write_text("22092 deadbeef 123", encoding="utf-8")                               # ③ 옛 형식 잔여 내용
    assert gi.run(repo, _fake("pass", 0, calls)) == 0 and len(calls) == 1
    assert lock.exists()                                                                  # ⑥ 파일은 남김
    pl = gi._proc_lib()
    st, fd = pl.lock_state(lock)
    assert st == pl.ACQUIRED                                                              # ⑥ 잠금은 풀림
    pl.release(fd)
    # ④ 동시 실행 (12-05 P0-3): 같은 트리·HEAD·환경 = B 는 A 결과를 기다려 공유 (실행기 1회) · 다른 트리 = 종료 3 (아래 시험)
    (repo / "a.py").write_text("x = 5\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    started, release_a, res = threading.Event(), threading.Event(), {}
    n0 = len(calls)

    def slow(wt):
        started.set()
        release_a.wait(60)
        return _fake("pass", 0, calls)(wt)
    ta = threading.Thread(target=lambda: res.setdefault("a", gi.run(repo, slow)))
    ta.start()
    assert started.wait(60)
    tb = threading.Thread(target=lambda: res.setdefault("b", gi.run(repo, _fake("pass", 0, calls))))
    tb.start()
    time.sleep(1.0)
    assert "b" not in res                                                                 # B 는 대기 중 (종료 3 X)
    release_a.set()
    ta.join(120)
    tb.join(120)
    assert res == {"a": 0, "b": 0} and len(calls) == n0 + 1                                # 실행기 1회 · 결과 공유
    # ⑤ 확인 불가
    real = pl.lock_state
    monkeypatch.setattr(gi, "_proc_lib", lambda: type("P", (), {"lock_state": staticmethod(lambda p: ("unknown", None)),
                                                               "BUSY": "busy", "ACQUIRED": "acquired",
                                                               "release": staticmethod(lambda fd: None)})())
    (repo / "a.py").write_text("x = 6\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    n = len(calls)
    assert gi.run(repo, _fake("pass", 0, calls)) == 1 and len(calls) == n
    assert real is not None


def test_r354_result_records_reproduction_metadata(tmp_path, monkeypatch):
    """R354 리뷰(3c6ac8be): 게이트 결과에 독립 재현 근거 — 재현 명령(HEAD·트리 SHA)·파이썬 판·OS·실행 파일·시작/종료 시각·실행기 PID.
    환경 변수·패키지 원문·절대 경로는 남기지 않는다 (env 는 지문만)."""
    import platform
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    tree, head = _git(repo, "write-tree"), _git(repo, "rev-parse", "HEAD")
    assert gi.run(repo, _fake("pass", 0, [])) == 0
    iso = json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))["isolated"]
    assert head in iso["repro"] and tree in iso["repro"] and "regression-gate" in iso["repro"]     # 전체 SHA
    assert iso["head"] == head and iso["tree"] == tree and iso["tree_in_head"] is False         # 스테이징 트리 = 커밋 전
    # 12-20 R375 4f65157a: worktree 준비 비용·새 생성 여부 기록 (종전 미기록)
    assert isinstance(iso["prep_sec"], float) and iso["prep_sec"] >= 0 and isinstance(iso["worktree_created"], bool)
    assert f"REGRESSION_GATE_TIMEOUT_SEC={iso['timeout_sec']}" in iso["repro"] and iso["env"] in iso["repro"]
    assert iso["python"] == platform.python_version() and iso["platform"] and iso["exe"]
    assert iso["ended"] >= iso["started"] and "runner_pid" in iso
    assert str(tmp_path) not in json.dumps(iso, ensure_ascii=False)          # 절대 경로 미기록



def test_r375_default_runner_records_real_pid(tmp_path, monkeypatch):
    """R375 f59fda98 검토: fake 실행기는 PID 키만 확인 → 실제 기본 실행기로 검증기 프로세스를 띄워 그 프로세스가 스스로 적은 PID 와 대조."""
    repo = _repo(tmp_path)
    lib = repo / ".claude" / "scripts" / "lib"
    lib.mkdir(parents=True)
    (lib / "independent_verifier.py").write_text(
        "import json, os, subprocess, time\n"
        "tree = subprocess.run(['git', 'write-tree'], capture_output=True, text=True).stdout.strip()\n"
        "p = os.path.join('.claude', 'state', 'regression-gate.json')\n"
        "os.makedirs(os.path.dirname(p), exist_ok=True)\n"
        "json.dump({'tree': tree, 'status': 'pass', 'at': int(time.time()), 'self_pid': os.getpid()}, open(p, 'w'))\n",
        encoding="utf-8")
    _git(repo, "add", ".claude/scripts/lib/independent_verifier.py")
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    assert gi.run(repo) == 0
    res = json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))
    assert res["isolated"]["runner_pid"] == res["self_pid"] and res["isolated"]["runner_pid"] != os.getpid()


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_r375_inflight_same_tree_share_fail_owner_gone_and_other_tree(tmp_path, monkeypatch):
    """12-05 P0-3: 진행 중 같은 입력 결과 공유 반례 - (1) 주인 실패 = 실패 공유(같은 입력 재실행 X - 다른 SHA 귀속 X)
    (2) 주인이 결과 없이 강제 종료 = 대기자가 한 번 직접 실행 (3) 다른 트리 시험 중 = 종래대로 종료 3 - 기록은 gate-reuse.log."""
    import threading
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    monkeypatch.setattr(gi, "env_key", lambda: "envA")
    calls, res = [], {}
    started, rel = threading.Event(), threading.Event()

    def slow_fail(wt):
        started.set()
        rel.wait(60)
        return _fake("regression", 2, calls)(wt)
    ta = threading.Thread(target=lambda: res.setdefault("a", gi.run(repo, slow_fail)))
    ta.start()
    assert started.wait(60)
    tb = threading.Thread(target=lambda: res.setdefault("b", gi.run(repo, _fake("pass", 0, calls))))
    tb.start()
    time.sleep(0.8)
    rel.set()
    ta.join(120)
    tb.join(120)
    assert res == {"a": 2, "b": 1} and len(calls) == 1                     # (1) 실패 공유
    g = repo / gi.GATE_REL
    assert not g.exists() or json.loads(g.read_text(encoding="utf-8"))["status"] != "pass"
    st_dir = repo / ".claude" / "state"                                    # (2) 주인 강제 종료
    (st_dir / "gate-isolated.running.json").write_text(json.dumps({
        "tree": _git(repo, "write-tree"), "head": _git(repo, "rev-parse", "HEAD"), "env": "envA", "pid": 1,
        "started": int(time.time()) + 5}), encoding="utf-8")
    h = _hold_lock(st_dir / "gate-isolated.lock")
    killer = threading.Timer(1.0, h.kill)
    killer.start()
    n = len(calls)
    assert gi.run(repo, _fake("pass", 0, calls)) == 0 and len(calls) == n + 1
    killer.join()
    h.wait()
    (st_dir / "gate-isolated.running.json").write_text(json.dumps({     # (3) 다른 트리 시험 중
        "tree": "0" * 40, "head": "x", "env": "envA", "pid": 1, "started": 0}), encoding="utf-8")
    h = _hold_lock(st_dir / "gate-isolated.lock")
    try:
        (repo / "a.py").write_text("x = 9\n", encoding="utf-8")
        _git(repo, "add", "a.py")
        t0 = time.time()
        assert gi.run(repo, _fake("pass", 0, calls)) == 3 and time.time() - t0 < 10
    finally:
        h.kill()
        h.wait()
    ev = [json.loads(x)["event"] for x in (repo / ".claude" / "logs" / "gate-reuse.log").read_text(encoding="utf-8").splitlines()]
    assert "share-fail" in ev and "share-owner-gone" in ev and "busy" in ev


def test_r375_641e_publish_when_only_collab_docs_restaged(tmp_path):
    """641ed5fa: 시험 중 .ai-collab 보고서·state.json 만 다시 스테이징 = 트리는 달라도 코드 지문 같음 → 정본 복사 ·
    코드가 바뀌면 복사 안 함 (종전: 트리가 다르면 무조건 버림 → 통과한 게이트를 다시 돌림)."""
    import shutil
    repo = _repo(tmp_path)
    lib = repo / ".claude" / "scripts" / "lib"
    lib.mkdir(parents=True)
    shutil.copy(ROOT / ".claude" / "scripts" / "lib" / "independent_verifier.py", lib / "independent_verifier.py")
    _git(repo, "add", ".claude")
    tested = _git(repo, "write-tree")
    spec = importlib.util.spec_from_file_location("_iv_t", lib / "independent_verifier.py")
    iv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(iv)
    res = tmp_path / "res.json"
    res.write_text(json.dumps({"tree": tested, "code_tree": iv.code_fingerprint(repo), "status": "pass"}), encoding="utf-8")
    (repo / ".ai-collab").mkdir()
    (repo / ".ai-collab" / "state.json").write_text("{}\n", encoding="utf-8")
    _git(repo, "add", ".ai-collab")                                          # 보고서·원장만 추가 스테이징
    assert _git(repo, "write-tree") != tested
    assert gi.publish(repo, tested, res) is True
    assert json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))["tree"] == tested
    (repo / gi.GATE_REL).unlink()
    (repo / "a.py").write_text("x = 3\n", encoding="utf-8")
    _git(repo, "add", "a.py")                                                # 코드 변경
    assert gi.publish(repo, tested, res) is False and not (repo / gi.GATE_REL).exists()


def test_r375_85a5_reuse_stats_isolates_bad_lines_and_mixed_time(tmp_path):
    """85a51e4d: gate-reuse.log 진단 — epoch 정수·ISO 문자열 시각 모두 · 깨진 줄은 bad 로만 세고 계속 (TypeError 로 전체 중단 X)."""
    logs = tmp_path / ".claude" / "logs"
    logs.mkdir(parents=True)
    (logs / "gate-reuse.log").write_text(
        '{"at": 100, "event": "run", "tree": "aaa"}\n'
        '{"at": "2026-12-07T00:00:00+00:00", "event": "run", "tree": "aaa"}\n'
        '{"at": 300, "event": "reuse", "tree": "aaa"}\n'
        '깨진 줄\n'
        '{"at": [1], "event": "run", "tree": "bbb"}\n', encoding="utf-8")
    s = gi.reuse_stats(tmp_path)
    assert s["runs"] == 2 and s["distinct_trees"] == 1 and s["same_tree_reruns"] == 1
    assert s["reuse"] == 1 and s["bad"] == 2 and s["first"] == 100.0
    assert gi.reuse_stats(tmp_path / "없음")["runs"] == 0                    # 파일 없음 = 빈 결과


def test_option_or_missing_path_creates_nothing(tmp_path):
    """R375 12-10: --help·없는 경로를 저장소로 받아 폴더를 만들지 않는다."""
    import subprocess
    import sys
    from pathlib import Path
    gate = Path(__file__).resolve().parents[1] / "gate-isolated.py"
    for arg, rc in (("--help", 0), ("--bogus", 1), ("nope", 1)):
        r = subprocess.run([sys.executable, "-X", "utf8", str(gate), arg], cwd=str(tmp_path), capture_output=True, timeout=60)
        assert r.returncode == rc, arg
    r = subprocess.run([sys.executable, "-X", "utf8", str(gate), "--reuse-stats", "nope"], cwd=str(tmp_path), capture_output=True, timeout=60)
    assert r.returncode == 0
    direct = "import importlib.util as u,pathlib,sys;s=u.spec_from_file_location('g',sys.argv[1]);m=u.module_from_spec(s);s.loader.exec_module(m);sys.exit(m.run(pathlib.Path('nope')))"
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", direct, str(gate)], cwd=str(tmp_path), capture_output=True, timeout=60)
    assert r.returncode == 1
    assert list(tmp_path.iterdir()) == []


def test_keep_awake_only_while_running_and_released_on_error(tmp_path, monkeypatch):
    """R375 12-10: 절전 방지는 시험이 도는 동안만 — 정상 종료·예외 모두 해제 (전원 설정 변경 없음)."""
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("gi_awake", Path(__file__).resolve().parents[1] / "gate-isolated.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    calls = []
    monkeypatch.setattr(m, "_keep_awake", lambda on: calls.append(on))

    class P:
        pid = 1

        def __init__(self, *a, **k):
            pass

        def wait(self):
            if fail:
                raise KeyboardInterrupt
            return 0
    monkeypatch.setattr(m.subprocess, "Popen", P)
    fail = False
    assert m._default_runner(tmp_path) == 0 and calls == [True, False]
    fail = True
    try:
        m._default_runner(tmp_path)
    except KeyboardInterrupt:
        pass
    assert calls == [True, False] * 2


def test_separate_index_tested_but_not_leaked_to_worktree_or_runner(tmp_path, monkeypatch):
    """12-11 실측: 메인 저장소 별도 인덱스(GIT_INDEX_FILE)로 게이트를 돌리면 그 변수가 격리 worktree git·시험 실행기에 물려져 145건 실패
    → 시험 입력 = 별도 인덱스 트리 · worktree 쪽 git·실행기 환경에는 저장소 위치 변수 없음 · 제한 시간은 명시값 우선·아니면 정본."""
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    alt = tmp_path / "alt-index"
    env_alt = {**os.environ, "GIT_INDEX_FILE": str(alt)}
    subprocess.run(["git", "read-tree", "HEAD"], cwd=str(repo), env=env_alt, check=True)
    (repo / "b.py").write_text("y = 1\n", encoding="utf-8")
    subprocess.run(["git", "add", "b.py"], cwd=str(repo), env=env_alt, check=True)
    alt_tree = subprocess.run(["git", "write-tree"], cwd=str(repo), env=env_alt, capture_output=True, text=True, check=True).stdout.strip()
    assert alt_tree != _git(repo, "write-tree")                       # 기본 인덱스와 다른 트리
    seen = {}

    def runner(wt):
        seen["wt_tree"] = _git(wt, "write-tree")                      # 변수 없는 git = worktree 자기 인덱스
        seen["leak"] = os.environ.get("GIT_INDEX_FILE")                # (부모 환경 · 실행기 env 는 _clean_env 로 확인)
        p = wt / ".claude" / "state" / "regression-gate.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"tree": seen["wt_tree"], "status": "pass", "at": int(time.time())}), encoding="utf-8")
        return 0
    monkeypatch.setenv("GIT_INDEX_FILE", str(alt))
    assert gi.run(repo, runner) == 0
    assert seen["wt_tree"] == alt_tree                                  # 시험한 것 = 별도 인덱스 트리
    assert "GIT_INDEX_FILE" not in gi._clean_env() and "GIT_DIR" not in gi._clean_env({"GIT_DIR": "x", "A": "1"})
    monkeypatch.setenv("REGRESSION_GATE_TIMEOUT_SEC", "777")
    assert gi._timeout_sec(repo) == "777"


def _evidence_only_commit(repo, rel="ev.md", text="증거\n"):
    """메인 인덱스를 건드리지 않고 HEAD 위에 증거 파일만 더한 커밋을 만들어 main(HEAD) 을 옮긴다 (4b0506f1 게시 경로와 같은 방식)."""
    env = dict(os.environ, GIT_INDEX_FILE=str(repo / ".git" / "ev-index"))
    run = lambda *a: subprocess.run(["git", *a], cwd=str(repo), env=env, capture_output=True, text=True, check=True).stdout.strip()
    run("read-tree", "HEAD")
    blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(repo), input=text, capture_output=True,
                          text=True, check=True).stdout.strip()
    run("update-index", "--add", "--cacheinfo", f"100644,{blob},.ai-collab/evidence/{rel}")
    tree = run("write-tree")
    c = run("commit-tree", tree, "-p", "HEAD", "-m", "evidence only")
    _git(repo, "update-ref", "HEAD", c)
    return c


def test_r375_4b05_evidence_publish_during_gate_keeps_result(tmp_path, monkeypatch):
    """4b0506f1 P0: 회귀 실행 중 증거만 게시(HEAD 이동)해도 시험 트리·HEAD 는 고정 · 결과 정본 복사 · 커밋 훅 코드 지문 유지 ·
    반례: 같은 시간에 코드가 다시 스테이징되면 복사 안 함 (종료 4)."""
    monkeypatch.setattr(gi, "worktree_path", lambda repo: tmp_path / "wt")
    repo = _repo(tmp_path)
    tested_tree, tested_head = _git(repo, "write-tree"), _git(repo, "rev-parse", "HEAD")
    calls = []
    moved = {}
    rc = gi.run(repo, _fake("pass", 0, calls, before=lambda: moved.setdefault("c", _evidence_only_commit(repo))))
    assert rc == 0 and len(calls) == 1
    assert _git(repo, "rev-parse", "HEAD") == moved["c"] != tested_head            # main 은 증거 커밋으로 이동
    assert _git(repo, "write-tree") == tested_tree                                 # 메인 인덱스(코드 후보) 그대로
    res = json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))
    assert res["tree"] == tested_tree and res["isolated"]["head"] == tested_head   # 결과는 시험한 트리·HEAD 귀속
    assert _git(tmp_path / "wt", "rev-parse", "HEAD") == tested_head               # 격리 폴더 HEAD 는 영향 없음
    (repo / gi.GATE_REL).unlink()
    (tmp_path / "b").mkdir()
    repo2 = _repo(tmp_path / "b")
    monkeypatch.setattr(gi, "worktree_path", lambda repo: tmp_path / "wt2")

    def restage_code():
        _evidence_only_commit(repo2)
        (repo2 / "a.py").write_text("x = 9\n", encoding="utf-8")
        _git(repo2, "add", "a.py")
    assert gi.run(repo2, _fake("pass", 0, [], before=restage_code)) == 4           # 코드 바뀜 = 정본 복사 안 함
    assert not (repo2 / gi.GATE_REL).exists()


def test_r375_publish_preexisting_when_only_docs_restaged(tmp_path):
    """12-14 실측(7병렬 게이트 10edb1b6): 기준선 실패만 있는 preexisting 결과도 문서만 다시 스테이징됐으면 정본 복사 —
    커밋 훅 합격 집합(pass·preexisting·skip)과 같게 (종전 pass 만 → 증거 게시 한 번에 6분 59초 결과가 버려짐)."""
    import shutil
    repo = _repo(tmp_path)
    lib = repo / ".claude" / "scripts" / "lib"
    lib.mkdir(parents=True)
    shutil.copy(ROOT / ".claude" / "scripts" / "lib" / "independent_verifier.py", lib / "independent_verifier.py")
    _git(repo, "add", ".claude")
    tested = _git(repo, "write-tree")
    spec = importlib.util.spec_from_file_location("_iv_t2", lib / "independent_verifier.py")
    iv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(iv)
    res = tmp_path / "res.json"
    for st, ok in (("preexisting", True), ("skip", True), ("pass", True), ("fail", False), ("blocked", False)):
        res.write_text(json.dumps({"tree": tested, "code_tree": iv.code_fingerprint(repo), "status": st}), encoding="utf-8")
        (repo / ".ai-collab").mkdir(exist_ok=True)
        (repo / ".ai-collab" / "state.json").write_text(json.dumps({"s": st}) + "\n", encoding="utf-8")
        _git(repo, "add", ".ai-collab")
        assert gi.publish(repo, tested, res) is ok, st
        if (repo / gi.GATE_REL).exists():
            (repo / gi.GATE_REL).unlink()


# ---- 12-15 누적 회귀 자동 묶음 (1~3 회귀 중 4~7 개발 완료 → 다음 게이트 누적 1회) ----

def _rl_with_log(tmp_path, monkeypatch, events):
    spec = importlib.util.spec_from_file_location("rl_bundle_t", ROOT / ".claude" / "scripts" / "request-ledger.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    log = tmp_path / "dispatch-log.jsonl"
    log.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
    monkeypatch.setattr(m, "DISPATCH_LOG", log)
    monkeypatch.setattr(gi, "_ledger_mod", lambda repo: m)
    return m


def test_bundle_four_done_items_one_gate_open_item_excluded(tmp_path, monkeypatch):
    """A(a.py 스테이징) 뒤 4~7 중 완료 3건(f1~f3) + 개발 중 1건(f4·f5) → 묶음 = a.py+f1~f3 · f4·f5 제외 · 게이트 1회 ·
    같은 트리 재요청 = 재사용(게이트 0회 추가) · 작업별 파일 내역 기록."""
    from datetime import datetime, timezone
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    for n in range(1, 6):
        (repo / f"f{n}.py").write_text(f"v = {n}\n", encoding="utf-8")
    now = datetime.now(timezone.utc).isoformat()
    ev = []
    for cid, fl in (("R1@aaaa", ["f1.py"]), ("R1@bbbb", ["f2.py"]), ("R1@cccc", ["f3.py"])):
        ev += [{"at": now, "sid": "s", "event": "start", "cid": cid, "agent": "c", "lane": "dev", "gen": "g"},
               {"at": now, "sid": "s", "event": "end", "cid": cid, "result": "done", "evidence": "x" * 9, "gen": "g", "files": fl}]
    ev += [{"at": now, "sid": "s", "event": "start", "cid": "R1@dddd", "agent": "c", "lane": "dev", "gen": "h"},
           {"at": now, "sid": "s", "event": "beat", "cid": "R1@dddd", "gen": "h", "files": ["f4.py", "f5.py"]}]
    _rl_with_log(tmp_path, monkeypatch, ev)
    plan = gi.bundle_plan(repo)
    assert plan["files"] == ["a.py", "f1.py", "f2.py", "f3.py"]
    assert plan["excluded_open"] == ["f4.py", "f5.py"] and set(plan["items"]) == {"R1@aaaa", "R1@bbbb", "R1@cccc"}
    calls = []
    assert gi.run_bundle(repo, runner=_fake("pass", 0, calls)) == 0
    assert len(calls) == 1                                                    # 4회가 아니라 누적 1회
    staged = set(_git(repo, "diff", "--cached", "--name-only").split())
    assert staged == {"a.py", "f1.py", "f2.py", "f3.py"}                      # 개발 중 f4·f5 는 스테이징 안 됨
    tree = _git(repo, "write-tree")
    mf = json.loads((repo / ".claude" / "state" / f"gate-bundle.{tree[:12]}.json").read_text(encoding="utf-8"))
    assert mf["items"]["R1@bbbb"] == ["f2.py"]                                # 작업별 근거 연결
    assert gi.run_bundle(repo, runner=_fake("pass", 0, calls)) == 0 and len(calls) == 1   # 같은 트리 = 재사용


def test_bundle_waits_when_gate_running_and_rejects_open_staged(tmp_path, monkeypatch):
    """게이트가 돌고 있으면 인덱스를 바꾸지 않고 3 (예약 중복 X) · 개발 중 파일이 이미 스테이징돼 있으면 1 (미검증 섞임 X)."""
    from datetime import datetime, timezone
    repo = _repo(tmp_path)
    (repo / "f1.py").write_text("v = 1\n", encoding="utf-8")
    now = datetime.now(timezone.utc).isoformat()
    _rl_with_log(tmp_path, monkeypatch, [
        {"at": now, "sid": "s", "event": "start", "cid": "R1@aaaa", "agent": "c", "lane": "dev", "gen": "g"},
        {"at": now, "sid": "s", "event": "end", "cid": "R1@aaaa", "result": "done", "evidence": "x" * 9, "gen": "g", "files": ["f1.py"]}])
    pl = gi._proc_lib()
    lock = repo / ".claude" / "state" / "gate-isolated.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    st, fd = pl.lock_state(lock)
    assert st == pl.ACQUIRED
    try:
        before = _git(repo, "write-tree")
        assert gi.run_bundle(repo, runner=_fake("pass", 0, [])) == 3
        assert _git(repo, "write-tree") == before
    finally:
        pl.release(fd)
    _rl_with_log(tmp_path, monkeypatch, [
        {"at": now, "sid": "s", "event": "start", "cid": "R1@eeee", "agent": "c", "lane": "dev", "gen": "k"},
        {"at": now, "sid": "s", "event": "beat", "cid": "R1@eeee", "gen": "k", "files": ["a.py"]}])
    assert gi.run_bundle(repo, runner=_fake("pass", 0, [])) == 1             # a.py 는 스테이징돼 있으나 개발 중


def test_bundle_suspects_point_to_item_not_whole_bundle():
    man = {"items": {"R1@aaaa": [".claude/scripts/request-ledger.py"], "R1@bbbb": ["setup/x.bat"]}}
    res = {"new_failures": [".claude/scripts/tests/test_request_ledger_x.py::test_y"]}
    assert gi.bundle_suspects(man, res) == {"R1@aaaa": [".claude/scripts/tests/test_request_ledger_x.py::test_y"]}


def test_0489578f_both_fingerprints_react_to_same_env_set(monkeypatch, tmp_path):
    """R375 0489578f (12-19 재현): env_key 와 _env_fp_calc 이 같은 의미별 환경 변수 집합(gate_env_inputs.gate_env_items)에 같이 반응 —
    종전 ORCH_GATE_WORKERS 는 env_key 만 그대로, ORCH_*·PYTHONHASHSEED·STATUSLINE_* 는 _env_fp_calc 만 그대로였다.
    격리 폴더 위치는 둘 다 무시 · NO_REUSE 는 일반 검증기에선 지문이 아닌 스위치(기존 계약)."""
    import independent_verifier as iv
    monkeypatch.setitem(gi._ENV_CACHE, "pkgs", ["pkg==1.0"])
    for k in list(gi.os.environ):
        if k in gi.ENV_AFFECTING or k.startswith(gi.ENV_AFFECTING_PREFIX) or k.startswith("PYTEST_"):
            monkeypatch.delenv(k, raising=False)

    def both():
        return gi.env_key(), iv._env_fp_calc(tmp_path, True)
    base = both()
    for k, v in (("ORCH_GATE_WORKERS", "1"), ("ORCH_WEB_CONTROL", "0"), ("PYTHONHASHSEED", "1"),
                 ("STATUSLINE_CACHE_SEC", "9"), ("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1"), ("REGRESSION_GATE_FULL", "1")):
        monkeypatch.setenv(k, v)
        a = both()
        assert a[0] != base[0] and a[1] != base[1], k
        monkeypatch.delenv(k)
    for k in ("ORCH_GATE_WORKTREE", "ORCH_GATE_HISTORY_DIR", "UNRELATED_VAR_X"):
        monkeypatch.setenv(k, str(tmp_path / "x"))
        assert both() == base, k
        monkeypatch.delenv(k)


def test_e84cb641_publish_reverse_order_does_not_overwrite_newer(tmp_path, monkeypatch):
    """R375 e84cb641 반례: 게시 A(옛 트리 T1)가 인덱스 확인 뒤 복사하는 사이 인덱스가 T2 로 바뀌고 게시 B(T2)가 먼저 끝나면,
    A 의 늦은 os.replace 가 더 새 T2 결과를 덮어 정본이 인덱스와 어긋난다(커밋 훅은 stale 로 막지만 불필요한 재게이트).
    → publish 가 gate-publish 잠금 안에서 확인·복사 → B 는 A 뒤에 재확인해 T2 를 게시 · 최종 정본 = 지금 인덱스 트리."""
    repo = _repo(tmp_path)
    state = repo / ".claude" / "state"
    state.mkdir(parents=True, exist_ok=True)
    t1 = _git(repo, "write-tree")
    k1 = state / f"regression-gate.{t1[:12]}.json"
    k1.write_text(json.dumps({"tree": t1, "status": "pass"}), encoding="utf-8")
    (repo / "a.py").write_text("x = 9\n", encoding="utf-8")
    t2_src = repo / "a.py"
    monkeypatch.setenv("ORCH_GATE_PUBLISH_WAIT_SEC", "30")
    script = ("import importlib.util,sys,json;from pathlib import Path;"
              "s=importlib.util.spec_from_file_location('g',sys.argv[1]);g=importlib.util.module_from_spec(s);s.loader.exec_module(g);"
              "r=Path(sys.argv[2]);print(g.publish(r,sys.argv[3],Path(sys.argv[4])))")
    real_copy = gi.shutil.copyfile
    box = {}

    def racing_copy(src, dst):
        if "b" not in box:     # A 의 확인 뒤·복사 전 창: 인덱스 T2 로 바꾸고 B 게시를 별도 프로세스로
            _git(repo, "add", "a.py")
            t2 = _git(repo, "write-tree")
            k2 = state / f"regression-gate.{t2[:12]}.json"
            k2.write_text(json.dumps({"tree": t2, "status": "pass"}), encoding="utf-8")
            box["t2"] = t2
            box["b"] = subprocess.Popen([sys.executable, "-X", "utf8", "-c", script, str(ROOT / ".claude" / "scripts" / "gate-isolated.py"),
                                         str(repo), t2, str(k2)], stdout=subprocess.PIPE, text=True,
                                        env={**os.environ, "ORCH_GATE_PUBLISH_WAIT_SEC": "30"})
            try:
                box["b"].wait(timeout=8)      # 잠금 없으면 B 가 먼저 끝남 · 잠금 있으면 A 가 놓을 때까지 B 대기
            except subprocess.TimeoutExpired:
                pass
        return real_copy(src, dst)

    monkeypatch.setattr(gi.shutil, "copyfile", racing_copy)
    assert t2_src.is_file()
    a_ok = gi.publish(repo, t1, k1)
    out, _ = box["b"].communicate(timeout=60)
    final = json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))
    assert _git(repo, "write-tree") == box["t2"]
    assert final["tree"] == box["t2"], f"옛 T1 결과가 더 새 T2 를 덮음 (A={a_ok} B={out.strip()})"


def test_running_marker_removed_after_finish_only_own(tmp_path, monkeypatch):
    """12-24 상태 찌꺼기: 끝난 게이트의 진행 표시(running.json)가 남아 트리별로 쌓이던 것 — 내 것만 지우고 남의 것은 둔다."""
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    tree = _git(repo, "write-tree")
    st = repo / ".claude" / "state"
    calls = []
    gi.run(repo, _fake("regression", 2, calls))       # 진행 표시 정리는 스냅샷·기본 경로 공용 finally (snap 은 snapshot() 기록 dict 라 기본 경로로)
    assert calls and not (st / "gate-isolated.running.json").exists()
    # 반례: 다른 pid 가 쓴 표시는 실행 중 보았다면 지우지 않음 (실행기가 끝나기 직전 다른 주인 표시로 바뀐 경우)
    marker = st / "gate-isolated.running.json"
    def other_owner():
        marker.write_text(json.dumps({"tree": tree, "pid": os.getpid() + 1}), encoding="utf-8")
    gi.run(repo, _fake("regression", 2, calls, before=other_owner))
    assert marker.exists() and json.loads(marker.read_text(encoding="utf-8"))["pid"] == os.getpid() + 1


def test_running_marker_kept_when_runner_raises(tmp_path, monkeypatch):
    """설계 검증 반례(12-24): 실행기가 예외로 끝나면 진행 표시를 남긴다 — web-control 은 «표시 있음 + 결과 없음» 을 중단으로 본다."""
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    def boom(wt):
        raise RuntimeError("실행기 중단")
    with pytest.raises(RuntimeError):
        gi.run(repo, boom)
    assert (repo / ".claude" / "state" / "gate-isolated.running.json").exists()


def _runs(repo):
    f = repo / ".claude" / "logs" / "gate-runs.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def test_failure_path_forced_kill_marker_recorded_as_interrupted(tmp_path, monkeypatch):
    """실패 경로 표 «강제 종료·정전»: 주인 없는 표식이 남아 있으면 다음 실행이 «중단됨» 을 1줄 기록하고 덮어쓴다."""
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    st = repo / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    (st / "gate-isolated.running.json").write_text(json.dumps({"tree": "deadbeef0000", "pid": 999999, "started": 1}), encoding="utf-8")
    gi.run(repo, _fake("regression", 2, []))
    rows = _runs(repo)
    assert [r for r in rows if r.get("interrupted") and r["tree"] == "deadbeef0000"]
    assert rows[-1]["finished"] is True and not (st / "gate-isolated.running.json").exists()


def test_run_log_says_how_much_was_run(tmp_path, monkeypatch):
    """시간만 적혀 있어 게이트가 느려진 까닭(시험 증가·일꾼 감소·부하)을 가를 수 없었다 · 재지 못한 값은 0 이 아니라 null."""
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))

    def full(wt):
        rc = _fake("regression", 2, [])(wt)
        p = wt / ".claude" / "state" / "regression-gate.json"
        p.write_text(json.dumps({**json.loads(p.read_text(encoding="utf-8")), "node_sets": {"executed": 11739}, "memory_during": {"cpu_avg": 71.9},
                                 "slowest_by_run": [{"workers": 0}, {"workers": 5}]}), encoding="utf-8")
        return rc
    gi.run(repo, full)
    gi.run(repo, _fake("regression", 2, []))
    got = [[r[k] for k in ("status", "tests", "workers", "cpu_avg")] for r in _runs(repo)]
    assert got == [["regression", 11739, [0, 5], 71.9], ["regression", None, None, None]]


def test_failure_path_exception_logged_once(tmp_path, monkeypatch):
    """실패 경로 표 «예외»: 표식은 남기고(중단 판정) 그 실행이 1번 기록 · 다음 실행이 같은 중단을 다시 세지 않음."""
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    def boom(wt):
        raise RuntimeError("x")
    with pytest.raises(RuntimeError):
        gi.run(repo, boom)
    gi.run(repo, _fake("regression", 2, []))
    rows = _runs(repo)
    assert len(rows) == 2 and rows[0]["finished"] is False and not any(r.get("interrupted") for r in rows)


def test_failure_path_half_written_result_not_visible(tmp_path, monkeypatch):
    """실패 경로 표 «결과 반쯤 씀»: 결과는 임시 이름에 쓰고 이름을 바꾼다 — 쓰다 죽으면 결과 파일은 없고 표식은 남는다."""
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    real_replace = os.replace
    def crash(src, dst):
        if str(dst).endswith(".json") and "regression-gate" in str(dst) and str(src).endswith(".tmp"):
            raise OSError("정전 흉내")
        return real_replace(src, dst)
    monkeypatch.setattr(gi.os, "replace", crash)
    tree = _git(repo, "write-tree")
    with pytest.raises(OSError):
        gi.run(repo, _fake("pass", 0, []))
    st = repo / ".claude" / "state"
    assert not (st / f"regression-gate.{tree[:12]}.json").exists()
    assert (st / "gate-isolated.running.json").exists()


@pytest.mark.parametrize("ac,warned", [(0, True), (1, False), (255, False)])
def test_battery_is_announced_before_long_run(tmp_path, monkeypatch, capsys, ac, warned):
    """12-31: Modern Standby 는 배터리에서 절전 방지 요청을 풀어 버린다 → 배터리일 때만 시작하면서 알린다."""
    spec = importlib.util.spec_from_file_location("gi_battery", Path(__file__).resolve().parents[1] / "gate-isolated.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)

    def status(buf):
        buf[0] = ac
        return 1
    fake = SimpleNamespace(kernel32=SimpleNamespace(GetSystemPowerStatus=status, SetThreadExecutionState=lambda f: 1))
    monkeypatch.setattr(ctypes, "windll", fake, raising=False)
    monkeypatch.setattr(m, "os", SimpleNamespace(**{**vars(m.os), "name": "nt"}))
    monkeypatch.setattr(m, "_kill_on_close_job", lambda pid: None)
    monkeypatch.setattr(m.subprocess, "Popen", lambda *a, **k: SimpleNamespace(pid=1, wait=lambda: 0))
    assert m._default_runner(tmp_path) == 0
    assert ("배터리" in capsys.readouterr().err) is warned
