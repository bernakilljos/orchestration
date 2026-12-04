"""R375 P0 «회귀 대기 중 독립 개발» — gate-isolated.py 격리 시험 (가짜 게이트 실행기 · 실제 회귀 시험 미실행).
1 시험 중 메인 인덱스 그대로 → 정본 regression-gate.json 복사
2 시험 중 메인에서 다시 스테이징 → 트리별 결과만 보관 · 정본 복사 안 함 (종료 4)
3 같은 트리 통과 결과 재사용 (실행기 다시 안 부름)
4 다른 격리 게이트 실행 중(잠금) → 종료 3
5 실패 결과 = 실행기 종료 코드 그대로 · 재사용 안 함"""
import importlib.util
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("gate_isolated", ROOT / ".claude" / "scripts" / "gate-isolated.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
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
    (repo / ".claude" / "state" / "gate-isolated.lock").write_text("1 x", encoding="utf-8")
    assert gi.run(repo, _fake("pass", 0, calls)) == 3
    (repo / ".claude" / "state" / "gate-isolated.lock").unlink()
    # 5 실패 = 실행기 종료 코드 · 재사용 안 함
    n = len(calls)
    assert gi.run(repo, _fake("regression", 2, calls)) == 2
    assert gi.run(repo, _fake("regression", 2, calls)) == 2 and len(calls) == n + 2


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
