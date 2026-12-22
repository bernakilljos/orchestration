"""R375 e84cb641 잔여(12-22): «Git 공식 git-update-ref CAS 계약 확인, 실제 hook 및 역순 시험 대조».
공식 계약(https://git-scm.com/docs/git-update-ref «<oldvalue>»): 인자로 준 옛 값이 지금 ref 값과 다르면 갱신 거부 ·
빈 문자열/0000.. 은 «ref 가 없어야 함».  실제 코드 경로 = gate-isolated.publish_snapshot 의
  `update-ref -m … <브랜치> <새 스냅샷> <cur>` (cur = 확인 시점 브랜치 끝).
(A) git 자체 계약 (실제 git · 임시 저장소) · (B) publish_snapshot 이 «진짜 커밋 훅(precommit_check)» 을 거친 뒤 브랜치가 다른 쪽에 의해
앞서가면 거부 · (C) 역순 게시 · (D) 역검증: CAS 인자를 뺀 변형은 같은 상황에서 덮어씀 = 이 시험이 결함을 잡음.
게시 경합 시험(write-tree↔replace · 역순 종료)은 기존 test_gate_isolated / test_e84cb641_publish_order 가 담당 — 중복 없음."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r375_parallel_snapshot_gates_20261214 import _fake, _git, _stage, gi, repo  # noqa: E402,F401


def _git_rc(cwd, *a):
    r = subprocess.run(["git", *a], cwd=str(cwd), capture_output=True, text=True)
    return r.returncode, r.stderr.strip()


def _commit(repo, name, text, msg):
    _stage(repo, name, text)
    _git(repo, "commit", "-qm", msg)
    return _git(repo, "rev-parse", "HEAD")


# ---------- (A) git 공식 CAS 계약 ----------
def test_git_update_ref_old_value_mismatch_is_rejected_and_ref_unchanged(repo):
    base = _git(repo, "rev-parse", "main")
    c1 = _commit(repo, "x1.py", "a = 1\n", "c1")
    _git(repo, "update-ref", "refs/heads/side", base)
    rc, err = _git_rc(repo, "update-ref", "refs/heads/side", c1, c1)          # 옛 값을 틀리게 (실제는 base)
    assert rc != 0 and _git(repo, "rev-parse", "refs/heads/side") == base
    rc, err = _git_rc(repo, "update-ref", "refs/heads/side", c1, base)        # 맞는 옛 값 → 성공
    assert rc == 0 and _git(repo, "rev-parse", "refs/heads/side") == c1


def test_git_update_ref_empty_old_value_means_must_not_exist(repo):
    c1 = _git(repo, "rev-parse", "main")
    rc, _ = _git_rc(repo, "update-ref", "refs/heads/main", c1, "")           # 이미 있는 ref + 빈 옛 값 → 거부
    assert rc != 0
    rc, _ = _git_rc(repo, "update-ref", "refs/heads/brand-new", c1, "")      # 없는 ref → 생성 성공
    assert rc == 0
    rc, _ = _git_rc(repo, "update-ref", "refs/heads/brand-new", c1, "")      # 두 번째 = 이미 있음 → 거부 (SNAP_REF 생성 호출과 같은 형태)
    assert rc != 0


def test_git_update_ref_delete_with_wrong_old_value_is_rejected(repo):
    base = _git(repo, "rev-parse", "main")
    c1 = _commit(repo, "x2.py", "b = 1\n", "c1")
    _git(repo, "update-ref", "refs/orch-test/s", base)
    rc, _ = _git_rc(repo, "update-ref", "-d", "refs/orch-test/s", c1)         # _cleanup_snap_refs 와 같은 형태
    assert rc != 0 and _git(repo, "rev-parse", "refs/orch-test/s") == base


# ---------- (B) 실제 코드 경로: 실제 커밋 훅 뒤 브랜치가 앞서가면 거부 ----------
def _chain(repo):
    _stage(repo, "a1.py", "x = 1\n")
    s1 = gi.snapshot(repo, "S1")
    assert gi.run(repo, _fake("pass", 0, []), snap=s1) == 0
    return s1


def _publish_with_interloper(repo, sha, drop_cas=False, monkeypatch=None):
    """진짜 precommit_check(커밋 훅 실행)는 그대로 · 그 직후 다른 쪽이 main 을 앞으로 옮김 (확인~update-ref 사이 경합)."""
    real_check = gi.precommit_check
    box = {}

    def check(r, rec, cur, keep):
        out = real_check(r, rec, cur, keep)                                   # 진짜 훅 결과
        assert out == []                                                      # 훅은 통과해야 CAS 만 시험됨
        # 경합자: 현재 끝(cur) 위에 커밋 하나를 더해 main 을 직접 이동 (스냅샷의 조상이 아님)
        tree = _git(r, "rev-parse", f"{cur}^{{tree}}")
        box["other"] = _git(r, "commit-tree", tree, "-p", cur, "-m", "interloper")
        _git(r, "update-ref", "refs/heads/main", box["other"], cur)
        return out

    if drop_cas:
        real_git = gi._git

        def no_cas(cwd, *a, **kw):
            if a and a[0] == "update-ref" and "-d" not in a and len(a) == 6:   # (update-ref -m msg branch new old) → old 제거
                a = a[:5]
            return real_git(cwd, *a, **kw)
        monkeypatch.setattr(gi, "_git", no_cas)
    rc = gi.publish_snapshot(repo, sha, check=check)
    return rc, box["other"]


def test_branch_moved_after_real_hook_is_rejected_by_cas(repo, capsys):
    s1 = _chain(repo)
    rc, other = _publish_with_interloper(repo, s1["sha"])
    assert rc == 5
    assert "옛 값 대조 실패" in capsys.readouterr().out
    assert _git(repo, "rev-parse", "main") == other                           # 경합자의 값 보존 (스냅샷이 덮지 않음)
    assert s1["sha"] not in _git(repo, "rev-list", "main").split()


def test_default_real_hook_path_publishes_when_no_interloper(repo):
    s1 = _chain(repo)
    assert gi.publish_snapshot(repo, s1["sha"]) == 0                          # check=None → 진짜 precommit_check 경로
    assert _git(repo, "rev-parse", "main") == s1["sha"]


def test_mutation_without_old_value_would_overwrite_so_test_detects_it(repo, monkeypatch):
    """역검증: 옛 값 인자를 뺀 변형은 같은 경합에서 경합자의 커밋을 덮어쓴다 (= 위 시험이 그때 실패한다)."""
    s1 = _chain(repo)
    rc, other = _publish_with_interloper(repo, s1["sha"], drop_cas=True, monkeypatch=monkeypatch)
    assert rc == 0                                                            # 변형은 «게시 성공» 으로 오판
    assert _git(repo, "rev-parse", "main") == s1["sha"] != other              # 경합자 커밋이 이력에서 사라짐
    assert other not in _git(repo, "rev-list", "main").split()


# ---------- (C) 역순 게시 ----------
def test_reverse_order_publish_later_first_then_earlier_is_noop(repo):
    s1 = _chain(repo)
    _stage(repo, "a2.py", "y = 1\n")
    s2 = gi.snapshot(repo, "S2")
    assert s2["parent"] == s1["sha"]
    assert gi.run(repo, _fake("pass", 0, []), snap=s2) == 0
    assert gi.publish_snapshot(repo, s2["sha"]) == 0                          # 뒤(S2) 먼저 → S1 도 조상으로 함께 들어감
    tip = _git(repo, "rev-parse", "main")
    assert tip == s2["sha"]
    assert gi.publish_snapshot(repo, s1["sha"]) == 0                          # 앞(S1) 나중 = 이미 포함 → 변경 없음 (뒤로 되감지 않음)
    assert _git(repo, "rev-parse", "main") == tip


def test_reverse_order_sibling_snapshot_is_rejected_and_branch_kept(repo):
    _stage(repo, "a.py", "x = 5\n")
    a = gi.snapshot(repo, "A")
    _git(repo, "reset", "-q", "--mixed")                                      # 인덱스 비움 → B 는 A 와 형제
    _stage(repo, "b.py", "y = 2\n")
    b = gi.snapshot(repo, "B", parent=a["parent"])
    assert gi.run(repo, _fake("pass", 0, []), snap=b) == 0
    assert gi.run(repo, _fake("pass", 0, []), snap=a) == 0
    assert gi.publish_snapshot(repo, b["sha"]) == 0
    tip = _git(repo, "rev-parse", "main")
    assert gi.publish_snapshot(repo, a["sha"]) == 5                           # 늦게 끝난 형제 = 거부
    assert _git(repo, "rev-parse", "main") == tip
