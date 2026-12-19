"""R375 4f65157a (검토 N14 · P1 캐시·잠금·격리) — 패키지 목록 캐시 수명 빈틈.

실측 빈틈: gate-isolated.env_key() 는 패키지 목록을 프로세스당 1회만 읽는다(_ENV_CACHE).
  ① 시험 도중(30분+) 패키지를 설치·삭제해도 결과에 시작 때 지문이 «끝난 뒤 지문» 으로 기록 → 다음 실행이 바뀐 환경에서 재사용
  ② 공유 대기자는 대기 시작 때 지문으로 재사용 판정 → 대기 중 패키지가 바뀌어도 주인의 통과 결과를 공유
  ③ ②에서 재사용이 거부되면 «실패 공유» 분기로 떨어져 통과 결과를 실패(종료 1)로 보고
수정: env_key_fresh() (캐시 비우고 다시 읽기) · 끝난 뒤 지문이 다르면 env=None(재사용·커밋 근거 불가) ·
      대기 뒤 판정 직전 다시 읽기 · 통과 결과 + 환경 변경 = 'rerun'(지금 환경에서 한 번 직접 실행).
실제 env_key 사용 (mock 은 _packages 만 · 패키지 판 변경 재현)."""
import importlib.util
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from tests._gitkit import init_repo  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("gate_isolated_4f65", ROOT / ".claude" / "scripts" / "gate-isolated.py")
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


class _Pkgs:
    """_packages 대체 — 현재 판을 바꿀 수 있는 설치 목록."""
    def __init__(self, ver="1.0"):
        self.ver = ver
        self.reads = 0

    def __call__(self):
        self.reads += 1
        return ["pkg==%s" % self.ver]


def _runner(calls, during=None):
    def run(wt):
        calls.append(wt)
        if during:
            during()
        p = wt / ".claude" / "state" / "regression-gate.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"tree": _git(wt, "write-tree"), "status": "pass", "at": int(time.time())}), encoding="utf-8")
        return 0
    return run


def _setup(tmp_path, monkeypatch, ver="1.0"):
    repo = _repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    pk = _Pkgs(ver)
    monkeypatch.setattr(gi, "_packages", pk)
    monkeypatch.setattr(gi, "_ENV_CACHE", {})
    return repo, pk


def test_env_key_fresh_rereads_cached_package_list(tmp_path, monkeypatch):
    _, pk = _setup(tmp_path, monkeypatch)
    a = gi.env_key()
    pk.ver = "2.0"
    assert gi.env_key() == a and pk.reads == 1          # 캐시: 바뀐 판이 안 보임 (빈틈의 원인)
    b = gi.env_key_fresh()
    assert b != a and pk.reads == 2 and gi.env_key() == b


def test_package_change_during_run_blocks_reuse(tmp_path, monkeypatch):
    repo, pk = _setup(tmp_path, monkeypatch)
    calls = []
    assert gi.run(repo, _runner(calls, during=lambda: setattr(pk, "ver", "2.0"))) == 0
    tree = _git(repo, "write-tree")
    rec = json.loads((repo / ".claude" / "state" / f"regression-gate.{tree[:12]}.json").read_text(encoding="utf-8"))
    iso = rec["isolated"]
    assert iso["env"] is None and iso["env_start"] != iso["env_end"]
    assert not gi.reusable(rec, tree, _git(repo, "rev-parse", "HEAD"))
    assert gi.run(repo, _runner(calls)) == 0 and len(calls) == 2   # 재사용 X → 다시 시험


def test_unchanged_packages_still_reused(tmp_path, monkeypatch):
    repo, _ = _setup(tmp_path, monkeypatch)
    calls = []
    assert gi.run(repo, _runner(calls)) == 0
    tree = _git(repo, "write-tree")
    iso = json.loads((repo / ".claude" / "state" / f"regression-gate.{tree[:12]}.json").read_text(encoding="utf-8"))["isolated"]
    assert iso["env"] is not None and iso["env"] == iso["env_start"] == iso["env_end"]
    assert gi.run(repo, _runner(calls)) == 0 and len(calls) == 1     # 기존 재사용 계약 유지


def _hold_lock(lock):
    code = ("import sys,time;sys.path.insert(0,sys.argv[1]);import proc_lock as p;"
            "st,fd=p.lock_state(sys.argv[2]);print(st,flush=True);time.sleep(120)")
    pr = subprocess.Popen([sys.executable, "-c", code, str(ROOT / ".claude" / "scripts" / "lib"), str(lock)],
                          stdout=subprocess.PIPE, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert pr.stdout.readline().strip() == "acquired"
    return pr


def test_waiter_does_not_share_pass_after_package_change(tmp_path, monkeypatch):
    """주인 통과 결과(환경 A) · 대기 중 환경이 B 로 바뀜 → 통과 공유 X · 실패 공유 X · 지금 환경에서 직접 1회 실행."""
    repo, pk = _setup(tmp_path, monkeypatch)
    tree, head = _git(repo, "write-tree"), _git(repo, "rev-parse", "HEAD")
    env_a = gi.env_key()
    st_dir = repo / ".claude" / "state"
    st_dir.mkdir(parents=True, exist_ok=True)
    now = int(time.time())
    (st_dir / "gate-isolated.running.json").write_text(json.dumps(
        {"tree": tree, "head": head, "env": env_a, "pid": 1, "started": now}), encoding="utf-8")
    h = _hold_lock(st_dir / "gate-isolated.lock")

    def release():                # 주인이 통과 결과(환경 A)를 남기고 끝남 · 그 사이 패키지 변경
        (st_dir / f"regression-gate.{tree[:12]}.json").write_text(json.dumps(
            {"tree": tree, "status": "pass", "at": now,
             "isolated": {"head": head, "tree": tree, "env": env_a, "started": now}}), encoding="utf-8")
        pk.ver = "2.0"
        h.kill()
    t = threading.Timer(1.0, release)
    t.start()
    calls = []
    try:
        assert gi.run(repo, _runner(calls)) == 0
    finally:
        t.join()
        h.wait()
    assert len(calls) == 1                                           # 새 환경에서 직접 1회
    ev = [json.loads(x)["event"] for x in (repo / ".claude" / "logs" / "gate-reuse.log").read_text(encoding="utf-8").splitlines()]
    assert "share-env-changed" in ev and "share-pass" not in ev and "share-fail" not in ev
    rec = json.loads((st_dir / f"regression-gate.{tree[:12]}.json").read_text(encoding="utf-8"))
    assert rec["isolated"]["env"] == gi.env_key_fresh() != env_a
