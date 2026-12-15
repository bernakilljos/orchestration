"""R375 후속 스냅샷 병렬 게이트 · 병목 3 (12-15 부록 C): 실패·미검증 스냅샷이 뒤 스냅샷의 조상이 되어
뒤 것의 통과만으로 main 이력에 들어가던 것 (임시 저장소 재현: S2 이력 = S2 → S1(실패) → base).
수정: 새 스냅샷 부모 = 통과한 미게시 스냅샷 또는 HEAD · 게시 때 브랜치 끝~스냅샷 사이 중간 커밋도 전부 자기 통과 필요.
공통 준비(임시 저장소·가짜 게이트 실행기·커밋 훅)는 기존 스냅샷 시험 것을 재사용 — 실제 회귀·원격 push 없음.
6~10 번 사례(원격 변경·SHA/트리 변경·중복/동시 게시·push 실패·재게시)는 기존 test_r375_parallel_snapshot_gates_20261214 가 담당."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r375_parallel_snapshot_gates_20261214 import _fake, _git, _stage, gi, repo  # noqa: E402,F401


def _main_history(repo):
    return _git(repo, "rev-list", "main").split()


def test_a_pass_then_b_pass_chain_publishes_both_verified(repo):
    """1 A 성공 → B 성공: B 는 통과한 A 위에 누적 · B 게시 = A·B 둘 다 검증된 커밋만 이력에."""
    _stage(repo, "a.py", "x = 1\n")
    a = gi.snapshot(repo, "A")
    assert gi.run(repo, _fake("pass", 0, []), snap=a) == 0
    _stage(repo, "b.py", "y = 1\n")
    b = gi.snapshot(repo, "B")
    assert b["parent"] == a["sha"]                                    # 검증된 앞 것 위에 누적
    assert gi.run(repo, _fake("pass", 0, []), snap=b) == 0
    assert gi.publish_snapshot(repo, b["sha"]) == 0
    assert _main_history(repo)[:2] == [b["sha"], a["sha"]]


def test_a_fail_then_b_pass_b_not_on_failed_parent(repo):
    """2·4 A 실패 → 독립 작업 B(C) 검증·게시: 실패 A 는 부모가 되지 않음 · A 는 이력에 없음 · A 단독 게시 거부."""
    _stage(repo, "BAD_a.py", "assert False\n")
    a = gi.snapshot(repo, "A")
    assert gi.run(repo, _fake("regression", 2, []), snap=a) == 2
    _git(repo, "rm", "-q", "--cached", "BAD_a.py")                    # 실패 작업 격리 (인덱스에서 뺌)
    _stage(repo, "c.py", "z = 1\n")
    c = gi.snapshot(repo, "C 독립")
    assert c["parent"] == a["parent"] and "BAD_a.py" not in _git(repo, "ls-tree", "--name-only", c["tree"]).split()
    assert gi.run(repo, _fake("pass", 0, []), snap=c) == 0
    assert gi.publish_snapshot(repo, c["sha"]) == 0
    assert a["sha"] not in _main_history(repo) and _main_history(repo)[0] == c["sha"]
    assert gi.publish_snapshot(repo, a["sha"]) == 5


def test_a_running_then_b_verified_b_publishes_alone(repo):
    """3 A 시험 중 → B 검증 완료: B 는 미검증 A 위가 아님 → 먼저 게시 가능 · 나중에 A 가 통과해도 B 와 형제라 게시 거부(새 스냅샷 필요)."""
    _stage(repo, "a.py", "x = 1\n")
    a = gi.snapshot(repo, "A")                                        # 아직 결과 없음 = 시험 중
    _stage(repo, "b.py", "y = 1\n")
    b = gi.snapshot(repo, "B")
    assert b["parent"] == a["parent"]
    assert gi.run(repo, _fake("pass", 0, []), snap=b) == 0
    assert gi.publish_snapshot(repo, b["sha"]) == 0 and a["sha"] not in _main_history(repo)
    assert gi.run(repo, _fake("pass", 0, []), snap=a) == 0
    assert gi.publish_snapshot(repo, a["sha"]) == 5                    # 끝이 조상 아님 → 조용히 이력 재작성 X


def test_dependent_on_failed_parent_is_blocked_at_publish(repo):
    """5 실패 작업에 의존하는 뒤 스냅샷(부모 = 실패 A · 옛 방식 사슬)은 자기 통과가 있어도 게시 거부 — 수정 전에는 게시됐다.
    (파일명은 커밋 훅 BAD 규칙에 안 걸리게 — 거부 이유가 중간 커밋 검사여야 함)"""
    _stage(repo, "fail_a.py", "assert False\n")
    a = gi.snapshot(repo, "A")
    assert gi.run(repo, _fake("regression", 2, []), snap=a) == 2
    _stage(repo, "d.py", "w = 1\n")
    d = gi.snapshot(repo, "D (A 에 의존)", parent=a["sha"])          # 명시 부모 = 실패 A
    assert d["parent"] == a["sha"]
    h0 = _git(repo, "rev-parse", "main")
    assert gi.run(repo, _fake("pass", 0, []), snap=d) == 0             # (가짜 실행기라 자기 통과는 남)
    assert gi.publish_snapshot(repo, d["sha"]) == 5 and _git(repo, "rev-parse", "main") == h0
    assert a["sha"] not in _main_history(repo)
