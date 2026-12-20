"""R796(Q06 Durable Execution) 공백 3: supervisor goal 실행자를 실제 프로세스 강제 종료 → lease 만료 → 인수 · 늦은 토큰 fencing.

기존 test_supervisor_queue_r375::test_55/test_61 은 lease 만료를 `UPDATE … executor_claim_at-1000` 로 모사했다.
여기서는 실행자 자식 프로세스가 실제로 claim + _LeaseKeeper 갱신을 하다가 강제 종료(TerminateProcess/SIGKILL)된다.
  1) 살아 있는 동안: 갱신이 lease 를 지켜 다른 실행자가 lease 시간이 지나도 인수 못 함 (중복 실행 X)
  2) 죽은 뒤: 갱신이 멈춰 lease 만료 → 다른 실행자가 인수 (시간 조작 없음)
  3) 죽은 실행자의 토큰: 상태 전환·해제 모두 거부 (새 소유자 상태를 덮지 않음)
"""
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "lib"
LEASE = 2

_CHILD = (
    "import sys, time, sqlite3\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "import supervisor as sup\n"
    "g = int(sys.argv[2])\n"
    "tok = sup._try_claim_goal(g, 'A', lease_s=int(sys.argv[3]))\n"
    "print(tok, flush=True)\n"
    "if not tok: sys.exit(3)\n"
    "with sup._LeaseKeeper(g, tok, every=0.3):\n"
    "    time.sleep(600)\n"
)


def _claim_at(db: Path, g: int):
    with sqlite3.connect(str(db)) as c:
        return c.execute("SELECT executor_claim_by, executor_claim_at FROM goals WHERE goal_id=?", (g,)).fetchone()


def test_killed_executor_lease_expires_then_takeover_and_old_token_fenced(tmp_path, monkeypatch):
    sys.path.insert(0, str(LIB))
    import supervisor as sup
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    db = tmp_path / ".claude" / "state" / "orca.db"
    monkeypatch.setattr(sup, "DB", db)
    sup.ensure_schema()
    g = sup.create_goal("실제 강제 종료 인수")
    with sqlite3.connect(str(db)) as c:
        c.execute("UPDATE goals SET status='RUNNING' WHERE goal_id=?", (g,))

    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", _CHILD, str(LIB), str(g), str(LEASE)],
                         env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        old = p.stdout.readline().strip()
        assert old.startswith("A#"), p.stderr.read() if p.poll() is not None else old
        assert _claim_at(db, g)[0] == old

        # 1) 살아 있는 동안 lease 시간(2초)을 넘겨도 갱신 때문에 인수 불가
        t_end = time.time() + LEASE + 1.5
        while time.time() < t_end:
            assert sup._try_claim_goal(g, "B", lease_s=LEASE) == ""
            time.sleep(0.4)
        assert p.poll() is None and _claim_at(db, g)[0] == old

        # 2) 실제 강제 종료 (정리 코드·해제 실행 X)
        p.kill()
        p.wait(timeout=30)
    finally:
        if p.poll() is None:
            p.kill()
            p.wait(timeout=30)
    assert _claim_at(db, g)[0] == old                                  # 죽어도 claim 은 남아 있음 (해제 안 됨)
    new = ""
    deadline = time.time() + LEASE + 10
    while time.time() < deadline and not new:
        new = sup._try_claim_goal(g, "B", lease_s=LEASE)
        if not new:
            time.sleep(0.3)
    assert new.startswith("B#")                                        # 갱신이 멈춰 만료 → 인수

    # 3) 죽은 실행자 토큰은 전환·해제 모두 거부 · 새 소유자는 정상
    assert sup.advance(g, "VERIFIED", "늦은 A", "t", owner_token=old) is False
    assert sup._release_claim(g, old) is False
    assert _claim_at(db, g)[0] == new
    with sqlite3.connect(str(db)) as c:
        n = c.execute("SELECT COUNT(*) FROM goal_transitions WHERE goal_id=? AND to_status='VERIFIED'", (g,)).fetchone()[0]
    assert n == 0
    assert sup.advance(g, "VERIFIED", "소유자 B", "t", owner_token=new) is True
    assert sup.show_goal(g)["status"] == "VERIFIED"
