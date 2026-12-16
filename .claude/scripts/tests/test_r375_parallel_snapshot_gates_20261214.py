"""12-14 «누적 스냅샷 기반 병렬 회귀시험 및 순차 Push» — gate-isolated.py --snapshot/--gate/--publish
(임시 git 저장소만 · 가짜 게이트 실행기 · 실제 회귀 시험·실제 원격 push 없음).
1 스냅샷 = 불변 커밋 · 메인 인덱스·HEAD 무수정 · 시험 중 메인 새 커밋·재스테이징에도 시험 트리 불변
2 늦게 시작한 뒤 스냅샷 게이트가 앞 스냅샷보다 먼저 끝남 (트리별 잠금 · 전역 잠금 종료 3 없음) · 끝나면 worktree 삭제·결과 유지
3 앞 스냅샷 실패·뒤 스냅샷 통과 → 앞 것은 게시 거부 · 뒤 것 게시 (12-15 병목 3: 미검증 앞 것은 뒤 것의 조상이 아니라 main 이력에 안 들어감)
4 동시 게시 2건 = 잠금으로 직렬 (하나 이기고 다른 하나는 다시 확인 → 형제면 거부 · 사슬이면 둘 다 성공·최종 = 뒤 것)
5 시험 뒤 HEAD·원격이 움직임 → 거부 · 6 결과 트리·기준선·환경·상태 불일치 → 거부 · 7 커밋 훅 차단·실행 불가 → 게시 안 함
8 자원 부족 → 정본 admission 이 대기했다가 예약이 풀리면 진행 · 9 push 실패(호출자 몫) 뒤에도 상태 일관 · 재게시 = 변경 없음
10 게이트별 격리 환경 (상태 DB·임시 폴더) · 기본 단일 게이트 실행기는 종전 그대로"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("gate_isolated_snap", ROOT / ".claude" / "scripts" / "gate-isolated.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)

HOOK = """#!/usr/bin/env bash
cd "${CLAUDE_PROJECT_DIR:-$PWD}" || exit 1
if [ "${PRECOMMIT_PREFLIGHT:-0}" != 1 ]; then
  if git diff --cached --name-only | grep -q '^BAD'; then echo "  - BAD 파일 커밋 금지" >&2; exit 2; fi
  T=$(git write-tree)
  grep -q "\\"tree\\": \\"$T\\"" .claude/state/regression-gate.json 2>/dev/null || { echo "  - 회귀 게이트 기록 없음" >&2; exit 2; }
fi
exit 0
"""


def _git(cwd, *a):
    return subprocess.run(["git", *a], cwd=str(cwd), capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    if not shutil.which("bash"):
        pytest.skip("bash 없음 — 커밋 훅 실행 불가")
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    (r / ".claude" / "hooks").mkdir(parents=True)
    (r / ".claude" / "hooks" / "pre-commit-full-check.sh").write_text(HOOK, encoding="utf-8", newline="\n")
    (r / "a.py").write_text("x = 0\n", encoding="utf-8")
    _git(r, "add", "a.py", ".claude/hooks/pre-commit-full-check.sh")
    _git(r, "commit", "-qm", "init")
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    monkeypatch.setenv("ORCH_GATE_PUBLISH_WAIT_SEC", "60")
    monkeypatch.setattr(gi, "env_key", lambda: "envT")
    return r


def _stage(repo, name, text):
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", name)


def _fake(status, rc, calls, before=None):
    def runner(wt):
        calls.append(wt)
        if before:
            before()
        p = wt / ".claude" / "state" / "regression-gate.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"tree": _git(wt, "write-tree"), "status": status, "at": int(time.time()), "tests": ["t1", "t2"],
                                 "env_fp": "env:policyT"}), encoding="utf-8")
        return rc
    return runner


def _md5(p):
    import hashlib
    return hashlib.md5(Path(p).read_bytes()).hexdigest()


def test_snapshot_is_immutable_and_main_index_head_untouched(repo):
    _stage(repo, "a.py", "x = 1\n")
    idx = repo / ".git" / "index"
    before, head = _md5(idx), _git(repo, "rev-parse", "HEAD")
    rec = gi.snapshot(repo, "dev 1")
    assert rec and _md5(idx) == before and _git(repo, "rev-parse", "HEAD") == head                  # 인덱스·HEAD 무수정
    assert rec["parent"] == head and rec["base"] == head and rec["tree"] == _git(repo, "write-tree")
    assert _git(repo, "rev-parse", "refs/orch-gate/" + rec["sha"][:12]) == rec["sha"]               # GC 보호 참조
    assert gi.load_snapshot(repo, rec["sha"][:12])[0]["sha"] == rec["sha"]
    calls = []

    def dev_continues():                                           # 시험 중 메인 개발 계속: 재스테이징 + 새 커밋
        _stage(repo, "a.py", "x = 99\n")
        _git(repo, "commit", "-qm", "other")
    assert gi.run(repo, _fake("pass", 0, calls, before=dev_continues), snap=rec) == 0
    res = json.loads((repo / ".claude" / "state" / f"regression-gate.{rec['tree'][:12]}.json").read_text(encoding="utf-8"))
    assert res["tree"] == rec["tree"] and res["snapshot"]["sha"] == rec["sha"]                    # 시험 트리 = 스냅샷 트리
    assert res["bound"] == {"tests": 2, "nodeids": None, "policy_env_fp": "env:policyT", "env": "envT"}
    assert _git(repo, "rev-parse", f"{rec['sha']}^{{tree}}") == rec["tree"]                       # 스냅샷 불변
    assert not gi.worktree_path(repo, rec["tree"]).exists()                                        # worktree 정리 · 결과는 남음
    assert not gi.worktree_path(repo).exists()                                                     # 기본 단일 게이트 폴더 안 건드림
    _stage(repo, "a.py", "x = 99\n")
    assert gi.snapshot(repo) is None                                                               # 변경 없음 = 스냅샷 안 만듦


def test_later_snapshot_gate_finishes_before_earlier_in_parallel(repo):
    _stage(repo, "a.py", "x = 1\n")
    a = gi.snapshot(repo, "dev 1-3")
    _stage(repo, "b.py", "y = 1\n")
    b = gi.snapshot(repo, "dev 1-6")
    # 12-15 병목 3: a 가 아직 시험 전(미검증)이면 b 는 a 위가 아니라 HEAD 위 (내용은 인덱스 전체라 누적 그대로)
    assert b["parent"] == a["parent"] and b["base"] == a["base"]
    started, release, out, calls = threading.Event(), threading.Event(), {}, []

    def slow(wt):
        started.set()
        release.wait(60)
        return _fake("pass", 0, calls)(wt)
    ta = threading.Thread(target=lambda: out.setdefault("a", gi.run(repo, slow, snap=a)))
    ta.start()
    assert started.wait(60)
    t0 = time.monotonic()
    assert gi.run(repo, _fake("pass", 0, calls), snap=b) == 0                                      # 앞 게이트가 도는 중에 끝남
    assert "a" not in out and time.monotonic() - t0 < 30
    release.set()
    ta.join(120)
    assert out == {"a": 0} and len(calls) == 2
    for s in (a, b):
        assert (repo / ".claude" / "state" / f"regression-gate.{s['tree'][:12]}.json").is_file()
        assert not gi.worktree_path(repo, s["tree"]).exists()


def test_earlier_fails_later_passes_publish_skips_middle(repo):
    _stage(repo, "a.py", "x = 1\n")
    a = gi.snapshot(repo, "dev 1-3")
    _stage(repo, "b.py", "y = 1\n")
    b = gi.snapshot(repo, "dev 1-6")
    _stage(repo, "c.py", "z = 1\n")
    c = gi.snapshot(repo, "dev 1-9")
    calls = []
    assert gi.run(repo, _fake("regression", 2, calls), snap=a) == 2
    assert gi.run(repo, _fake("pass", 0, calls), snap=c) == 0
    h0 = _git(repo, "rev-parse", "main")
    assert gi.publish_snapshot(repo, a["sha"]) == 5 and _git(repo, "rev-parse", "main") == h0      # 실패한 앞 것 = 게시 X
    assert gi.publish_snapshot(repo, b["sha"]) == 5 and _git(repo, "rev-parse", "main") == h0      # 실패 포함 · 자기 통과 없음 = X
    assert gi.publish_snapshot(repo, c["sha"]) == 0 and _git(repo, "rev-parse", "main") == c["sha"]  # 뒤 것만
    assert a["sha"] not in _git(repo, "rev-list", "main").split()                                   # 실패 커밋은 이력에 없음
    assert c["sha"][:12] not in _git(repo, "for-each-ref", "refs/orch-gate/")                       # 게시된 참조만 정리
    assert gi.publish_snapshot(repo, a["sha"]) == 5                                                # 앞 것은 여전히 단독 게시 X


def test_concurrent_publish_is_serialized(repo, tmp_path):
    _stage(repo, "a.py", "x = 1\n")
    s1 = gi.snapshot(repo, "sib 1")
    h0 = s1["base"]
    _stage(repo, "b.py", "y = 1\n")
    s2 = gi.snapshot(repo, "sib 2", parent=h0)                                                     # 형제 (같은 부모)
    calls = []
    for s in (s1, s2):
        assert gi.run(repo, _fake("pass", 0, calls), snap=s) == 0
    holder = _hold_lock(repo / ".claude" / "state" / "gate-publish.lock")
    out = {}
    ts = [threading.Thread(target=lambda k=k, s=s: out.setdefault(k, gi.publish_snapshot(repo, s["sha"]))) for k, s in (("1", s1), ("2", s2))]
    for t in ts:
        t.start()
    time.sleep(1.0)
    assert out == {} and _git(repo, "rev-parse", "main") == h0                                     # 둘 다 잠금 대기
    holder.kill()
    holder.wait()
    for t in ts:
        t.join(120)
    assert sorted(out.values()) == [0, 5]                                                         # 하나 이기고 다른 하나는 재확인 후 거부
    win = s1 if out["1"] == 0 else s2
    assert _git(repo, "rev-parse", "main") == win["sha"]
    # 사슬(뒤 것이 앞 것 포함)은 순서와 무관하게 둘 다 성공 · 최종 = 뒤 것
    _stage(repo, "c.py", "z = 1\n")
    c1 = gi.snapshot(repo, "chain 1")
    assert gi.run(repo, _fake("pass", 0, calls), snap=c1) == 0                                   # 12-15: 통과한 스냅샷만 부모 → c1 통과 뒤 c2
    _stage(repo, "d.py", "w = 1\n")
    c2 = gi.snapshot(repo, "chain 2")
    assert c2["parent"] == c1["sha"]
    assert gi.run(repo, _fake("pass", 0, calls), snap=c2) == 0
    out2 = {}
    ts = [threading.Thread(target=lambda k=k, s=s: out2.setdefault(k, gi.publish_snapshot(repo, s["sha"]))) for k, s in (("1", c1), ("2", c2))]
    for t in ts:
        t.start()
    for t in ts:
        t.join(120)
    assert out2 == {"1": 0, "2": 0} and _git(repo, "rev-parse", "main") == c2["sha"]


def test_head_moved_or_remote_moved_after_test_refused(repo, tmp_path):
    bare = tmp_path / "remote.git"
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", str(bare))
    _git(repo, "remote", "add", "origin", str(bare))
    _git(repo, "push", "-q", "-u", "origin", "main")
    _stage(repo, "a.py", "x = 1\n")
    s = gi.snapshot(repo, "dev")
    calls = []
    assert gi.run(repo, _fake("pass", 0, calls), snap=s) == 0
    # 원격이 앞섬 (다른 PC push) → 거부
    other = tmp_path / "other"
    _git(tmp_path, "clone", "-q", str(bare), str(other))
    _git(other, "config", "user.email", "o@example.invalid")
    _git(other, "config", "user.name", "o")
    (other / "o.txt").write_text("o\n", encoding="utf-8")
    _git(other, "add", "o.txt")
    _git(other, "commit", "-qm", "other pc")
    _git(other, "push", "-q", "origin", "main")
    _git(repo, "fetch", "-q", "origin")
    h0 = _git(repo, "rev-parse", "main")
    assert gi.publish_snapshot(repo, s["sha"]) == 5 and _git(repo, "rev-parse", "main") == h0
    # HEAD 가 시험 뒤 다른 커밋으로 움직임 → 거부
    _git(repo, "branch", "--unset-upstream")
    _git(repo, "commit", "-qm", "direct", "--allow-empty")
    h1 = _git(repo, "rev-parse", "main")
    assert gi.publish_snapshot(repo, s["sha"]) == 5 and _git(repo, "rev-parse", "main") == h1


def test_result_mismatch_status_env_and_missing_refused(repo, monkeypatch):
    _stage(repo, "a.py", "x = 1\n")
    s = gi.snapshot(repo, "dev")
    h0 = s["base"]
    assert gi.publish_snapshot(repo, s["sha"]) == 5                                                # 결과 없음
    calls = []
    assert gi.run(repo, _fake("pass", 0, calls), snap=s) == 0
    keep = repo / ".claude" / "state" / f"regression-gate.{s['tree'][:12]}.json"
    good = keep.read_text(encoding="utf-8")
    for mut in (lambda d: d.update(tree="0" * 40), lambda d: d["isolated"].update(head="1" * 40),
                lambda d: d["snapshot"].update(tree="2" * 40), lambda d: d.update(status="regression")):
        d = json.loads(good)
        mut(d)
        keep.write_text(json.dumps(d), encoding="utf-8")
        assert gi.publish_snapshot(repo, s["sha"]) == 5 and _git(repo, "rev-parse", "main") == h0
    keep.write_text(good, encoding="utf-8")
    monkeypatch.setattr(gi, "env_key", lambda: "envOTHER")                                         # 실행 환경 바뀜
    assert gi.publish_snapshot(repo, s["sha"]) == 5
    monkeypatch.setattr(gi, "env_key", lambda: "envT")
    assert gi.publish_snapshot(repo, "f" * 40) == 5                                                # 없는 SHA
    plain = _git(repo, "commit-tree", s["tree"], "-p", h0, "-m", "not a snapshot")
    assert gi.publish_snapshot(repo, plain) == 5                                                   # 같은 트리라도 이 도구 스냅샷 아님
    assert _git(repo, "rev-parse", "main") == h0


def test_precommit_hook_blocks_and_unavailable_is_fail_closed(repo):
    _stage(repo, "BAD.py", "b = 1\n")
    s = gi.snapshot(repo, "bad")
    calls = []
    assert gi.run(repo, _fake("pass", 0, calls), snap=s) == 0
    h0 = s["base"]
    assert gi.publish_snapshot(repo, s["sha"]) == 5 and _git(repo, "rev-parse", "main") == h0      # 실제 훅(스냅샷 트리)이 차단
    assert not Path(str(gi.worktree_path(repo, s["tree"])) + "-pub").exists()                      # 검사 worktree 정리
    assert gi.publish_snapshot(repo, s["sha"], check=lambda *a: None) == 1                          # 훅 실행 불가 = 게시 안 함
    assert _git(repo, "rev-parse", "main") == h0


def test_publish_passes_real_hook_and_push_failure_keeps_state_consistent(repo, tmp_path):
    _stage(repo, "a.py", "x = 1\n")
    s = gi.snapshot(repo, "dev ok")
    calls = []
    assert gi.run(repo, _fake("pass", 0, calls), snap=s) == 0
    idx_before = _md5(repo / ".git" / "index")
    assert gi.publish_snapshot(repo, s["sha"]) == 0
    assert _git(repo, "rev-parse", "main") == s["sha"] and _git(repo, "log", "-1", "--format=%s") == "dev ok"
    assert _md5(repo / ".git" / "index") == idx_before and _git(repo, "status", "--porcelain", "--", "a.py") == ""
    # push 는 호출자 몫 — 닿지 않는 원격으로 실패해도 로컬 게시 상태는 그대로 · 재게시 = 변경 없음(0)
    _git(repo, "remote", "add", "origin", str(tmp_path / "nowhere.git"))
    r = subprocess.run(["git", "push", "origin", "main"], cwd=str(repo), capture_output=True, text=True)
    assert r.returncode != 0
    assert _git(repo, "rev-parse", "main") == s["sha"] and gi.publish_snapshot(repo, s["sha"]) == 0


def test_resource_shortage_admission_waits_then_resumes(tmp_path, monkeypatch):
    """병렬 스냅샷 게이트의 동시 수 = 정본 예약 admission (고정 개수 없음) — 다른 게이트 예약이 예산을 다 쓰면 대기 · 풀리면 진행."""
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import independent_verifier as iv
    psutil = pytest.importorskip("psutil")
    monkeypatch.setenv("ORCH_GATE_RESV_IN_TEST", "1")
    monkeypatch.setenv("ORCH_GATE_HISTORY_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_GATE_RESV_WAIT_SEC", "60")

    def workers(cwd, tests):
        other, _ = iv._gate_other_reserved()
        if other >= 2:
            iv._LAST_GATE_WORKERS["wait_for_others"] = True
            return 0
        return 2
    monkeypatch.setattr(iv, "_gate_workers", workers)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        ct = psutil.Process(other.pid).create_time()
        (tmp_path / "gate-reservations.json").write_text(json.dumps({str(other.pid): {"pid": other.pid, "ct": ct, "workers": 2}}), encoding="utf-8")
        out = {}
        t = threading.Thread(target=lambda: out.setdefault("w", iv._gate_admit_and_reserve(tmp_path, ["t"])))
        t.start()
        time.sleep(2.5)
        assert "w" not in out                                                                     # 자원 부족 = 대기
    finally:
        other.kill()
        other.wait()
    t.join(30)
    assert out == {"w": 2}                                                                        # 예약 풀림 → 진행
    tbl = json.loads((tmp_path / "gate-reservations.json").read_text(encoding="utf-8"))
    assert str(os.getpid()) in tbl
    iv._gate_release()


def test_isolation_env_per_gate_and_default_runner_unchanged(tmp_path, monkeypatch):
    e1, e2 = gi._isolation_env(tmp_path / "wt-aaa"), gi._isolation_env(tmp_path / "wt-bbb")
    assert e1["ORCHESTRATION_ROOT"] != e2["ORCHESTRATION_ROOT"] and e1["TEMP"] != e2["TEMP"]
    assert all(Path(e["TEMP"]).is_dir() and e["TEMP"] == e["TMP"] == e["TMPDIR"] for e in (e1, e2))
    seen = []

    class P:
        pid = 1

        def __init__(self, *a, env=None, **k):
            seen.append(env)

        def wait(self):
            return 0
    monkeypatch.setattr(gi.subprocess, "Popen", P)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "x")
    monkeypatch.delenv("ORCHESTRATION_ROOT", raising=False)
    gi._default_runner(tmp_path / "wt-ccc", isolate=True)
    gi._default_runner(tmp_path / "wt-ddd")
    assert seen[0]["ORCHESTRATION_ROOT"] == str(tmp_path / "wt-ccc") and "CLAUDE_PROJECT_DIR" not in seen[0]
    assert "ORCHESTRATION_ROOT" not in seen[1] and seen[1].get("TEMP") == os.environ.get("TEMP")   # 기본 = 종전 그대로
    assert gi.worktree_path(tmp_path, "abcdef1234567890") != gi.worktree_path(tmp_path)


def _hold_lock(lock):
    code = ("import sys,time;sys.path.insert(0,sys.argv[1]);import proc_lock as p;"
            "st,fd=p.lock_state(sys.argv[2]);print(st,flush=True);time.sleep(120)")
    pr = subprocess.Popen([sys.executable, "-c", code, str(ROOT / ".claude" / "scripts" / "lib"), str(lock)],
                          stdout=subprocess.PIPE, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert pr.stdout.readline().strip() == "acquired"
    return pr
