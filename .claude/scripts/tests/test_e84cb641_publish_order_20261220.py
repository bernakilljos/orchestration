"""R375 e84cb641 게시 순서 반례 (기존 test_gate_isolated.py::test_e84cb641_publish_reverse_order_does_not_overwrite_newer 가
(b) 두 게시 역순 종료를 이미 시험 → 여기서는 중복 작성하지 않고 그 시험 이름만 참조) — 추가 반례:
(a) write-tree 확인 뒤 os.replace 사이 인덱스가 바뀌어도 게시본은 «시험한 트리 T1 의 온전한 결과» (섞임·반쪽 X) · 그 뒤 T2 게시가 정상 교체
(b') 게시 잠금을 이미 다른 쪽이 쥐고 있으면 대기 초과 시 복사 안 함(정본 불변) · 잠금 모듈 적재 실패 = 복사 안 함 (fail-closed)
(c) 복사가 중간에 실패해도 기존 정본은 그대로(원자적 교체) — 운영 state 는 임시 저장소만 사용."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests._gitkit import init_repo

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("gate_isolated_e84", ROOT / ".claude" / "scripts" / "gate-isolated.py")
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
    (repo / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    return repo


def _result(repo, tree, status="pass"):
    k = repo / ".claude" / "state" / f"regression-gate.{tree[:12]}.json"
    k.write_text(json.dumps({"tree": tree, "status": status, "pad": "z" * 4096}), encoding="utf-8")
    return k


def test_a_index_changes_between_write_tree_and_replace_publishes_intact_T1_then_T2_replaces(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    t1 = _git(repo, "write-tree")
    k1 = _result(repo, t1)
    real_replace = os.replace
    box = {}

    def racing_replace(src, dst):
        if "t2" not in box and str(dst).endswith("regression-gate.json"):   # write-tree 확인 통과 뒤 · 교체 직전에 인덱스 변경
            (repo / "a.py").write_text("x = 9\n", encoding="utf-8")
            _git(repo, "add", "a.py")
            box["t2"] = _git(repo, "write-tree")
        return real_replace(src, dst)

    monkeypatch.setattr(gi.os, "replace", racing_replace)
    assert gi.publish(repo, t1, k1) is True
    pub = json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))
    assert pub["tree"] == t1 and pub["pad"] == "z" * 4096                    # 시험한 T1 의 온전한 결과 (섞임·잘림 X)
    assert _git(repo, "write-tree") == box["t2"] != t1                        # 정본(T1) ≠ 지금 인덱스(T2) = 훅이 stale 로 막을 상태
    k2 = _result(repo, box["t2"])
    assert gi.publish(repo, box["t2"], k2) is True                            # 새 트리 게시는 정상 교체
    assert json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))["tree"] == box["t2"]


def test_older_result_never_published_once_index_moved_on(tmp_path):
    """게시 시점에 인덱스가 이미 T2 면 T1 결과는 복사 안 함 (정본 = 이전 값 그대로)."""
    repo = _repo(tmp_path)
    t1 = _git(repo, "write-tree")
    k1 = _result(repo, t1)
    assert gi.publish(repo, t1, k1) is True
    (repo / "a.py").write_text("x = 7\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    t2 = _git(repo, "write-tree")
    k_old = _result(repo, t1)
    assert gi.publish(repo, t1, k_old) is False
    assert json.loads((repo / gi.GATE_REL).read_text(encoding="utf-8"))["tree"] == t1
    assert t2 != t1


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_busy_lock_timeout_does_not_copy_and_keeps_canonical(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    t1 = _git(repo, "write-tree")
    k1 = _result(repo, t1)
    pl = gi._proc_lib()
    assert pl is not None
    lock = repo / ".claude" / "state" / "gate-publish.lock"
    st, fd = pl.lock_state(lock)
    assert st == pl.ACQUIRED
    try:
        monkeypatch.setenv("ORCH_GATE_PUBLISH_WAIT_SEC", "0.4")
        t0 = time.monotonic()
        assert gi.publish(repo, t1, k1) is False
        assert time.monotonic() - t0 < 10
    finally:
        pl.release(fd)
    assert not (repo / gi.GATE_REL).exists()
    assert gi.publish(repo, t1, k1) is True                                   # 잠금 풀리면 정상 게시


def test_lock_module_missing_is_fail_closed(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    t1 = _git(repo, "write-tree")
    k1 = _result(repo, t1)
    monkeypatch.setattr(gi, "_proc_lib", lambda: None)
    assert gi.publish(repo, t1, k1) is False
    assert not (repo / gi.GATE_REL).exists()


def test_copy_failure_keeps_previous_canonical_intact(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    t1 = _git(repo, "write-tree")
    k1 = _result(repo, t1)
    assert gi.publish(repo, t1, k1) is True
    before = (repo / gi.GATE_REL).read_bytes()
    k1b = _result(repo, t1, status="pass")
    monkeypatch.setattr(gi.os, "replace", lambda s, d: (_ for _ in ()).throw(OSError("boom")))
    with pytest.raises(OSError):
        gi.publish(repo, t1, k1b)
    monkeypatch.undo()
    assert (repo / gi.GATE_REL).read_bytes() == before                         # 정본은 교체 전 그대로 (반쪽 파일 X)
    # 잠금은 예외 뒤에도 풀려 다음 게시가 대기 없이 가능해야 함
    monkeypatch.setenv("ORCH_GATE_PUBLISH_WAIT_SEC", "0.5")
    assert gi.publish(repo, t1, k1b) is True
