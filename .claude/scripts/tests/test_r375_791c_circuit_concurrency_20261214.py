"""R375 791cb106 ChatGPT 판정(INDEPENDENT-20261214-db3a2099-B #1) 대응: FailureCircuit 프로세스 간 원자 갱신 · 반열림 탐침 소유권.

판정 지적: _load→_save 가 프로세스 간 잠금 없는 read-modify-write · PID별 tmp+replace 는 lost update 를 못 막음 ·
반열림 탐침이 동시에 여러 개 실행될 수 있음. → 실제 다중 프로세스로 검증 (mock 아님)."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIB = KIT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))
import failure_circuit as fc  # noqa: E402

_WORKER = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import failure_circuit as fc
root, scope, n, start = sys.argv[2], sys.argv[3], int(sys.argv[4]), float(sys.argv[5])
while time.time() < start:
    time.sleep(0.001)
info = {"class": "dll_init", "hint": "x"}
rec = 0
for i in range(n):
    r = fc.note_failure(root, scope, info, "same cause", max_retries=10**6, cooldown_s=60)
    rec += r["action"] != getattr(fc, "UNRECORDED", "unrecorded")   # 역검증용 옛 판에는 상수 없음 · 잠금 대기 상한 초과 = 설계상 기록 안 함 (유실 아님)
print(rec, flush=True)
"""

_PROBER = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import failure_circuit as fc
root, scope, start, hold = sys.argv[2], sys.argv[3], float(sys.argv[4]), float(sys.argv[5])
while time.time() < start:
    time.sleep(0.001)
fp = fc.open_fingerprint(root, scope, cooldown_s=1.0)
print("PROBE" if fp is None else "SKIP", flush=True)
time.sleep(hold)          # 탐침 중 (살아 있는 소유자)
"""


def _run_parallel(script: str, args_list, timeout=120):
    ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", script, *map(str, a)],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for a in args_list]
    out = []
    for p in ps:
        o, e = p.communicate(timeout=timeout)
        assert p.returncode == 0, e
        out.append(o.strip())
    return out


def _state(root: Path):
    return json.loads(fc.state_path_for(root).read_text(encoding="utf-8"))


def test_concurrent_same_and_different_fingerprints_no_lost_update(tmp_path):
    """8 프로세스 × 25회: 같은 범위(같은 지문) 4개 + 다른 범위 4개 동시 기록 → 지문별 count 가 정확히 합계 (유실 0)."""
    n, start = 25, time.time() + 1.5
    args = [(LIB, tmp_path, "scope:same", n, start) for _ in range(4)] + \
           [(LIB, tmp_path, f"scope:other{i}", n, start) for i in range(4)]
    rec = [int(o) for o in _run_parallel(_WORKER, args)]
    # 유실(lost update) = 기록 성공이라 답했는데 상태에 없는 것. 잠금 대기 상한(LOCK_WAIT_S) 초과는 설계상
    # unrecorded 로 답하고 기록하지 않으므로 기대값은 «기록 성공 수» (부하 중 전체 실행에서 고정 4*n 이 깨지던 것 · 12-14 게이트 287c2692)
    assert sum(rec) >= len(rec) * n // 2, rec          # 대부분은 기록돼야 함 (잠금이 사실상 안 잡히는 결함 방지)
    st = _state(tmp_path)
    same = [e for fp, e in st.items() if fp.startswith("scope:same|")]
    assert len(same) == 1 and same[0]["count"] == sum(rec[:4]), (same, rec)
    for i in range(4):
        e = [e for fp, e in st.items() if fp.startswith(f"scope:other{i}|")]
        assert len(e) == 1 and e[0]["count"] == rec[4 + i], (i, e, rec)


def _expired_open(root: Path, scope="scope:p"):
    fp = fc.fingerprint(scope, "dll_init", "x")
    sp = fc.state_path_for(root)
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps({fp: {"class": "dll_init", "count": 5, "action": "circuit_open",
                                   "opened_at": time.time() - 100, "opens": 1, "last_at": time.time() - 100}}),
                  encoding="utf-8")
    return fp


def test_half_open_probe_has_single_owner_across_processes(tmp_path):
    """대기가 끝난 차단 지문 · 6 프로세스 동시 확인 → 정확히 1개만 탐침 (나머지는 띄우지 않음)."""
    _expired_open(tmp_path)
    start = time.time() + 1.5
    out = _run_parallel(_PROBER, [(LIB, tmp_path, "scope:p", start, 2.0) for _ in range(6)])
    assert sorted(out) == ["PROBE"] + ["SKIP"] * 5, out


def test_dead_probe_owner_is_taken_over(tmp_path):
    """탐침 소유자가 죽으면(pid 종료) 다음 프로세스가 탐침을 넘겨받는다 (영구 차단 X)."""
    fp = _expired_open(tmp_path)
    out = _run_parallel(_PROBER, [(LIB, tmp_path, "scope:p", time.time(), 0.0)])
    assert out == ["PROBE"]
    owner = _state(tmp_path)[fp]["probe"]["pid"]
    assert fc._pl().pid_state(owner) == fc._pl().DEAD
    assert fc.open_fingerprint(tmp_path, "scope:p", cooldown_s=1.0) is None      # 넘겨받음
    assert _state(tmp_path)[fp]["probe"]["pid"] == os.getpid()


def test_probe_failure_reopens_and_releases_ownership(tmp_path):
    fp = _expired_open(tmp_path)
    assert fc.open_fingerprint(tmp_path, "scope:p", cooldown_s=1.0) is None        # 이 프로세스가 탐침
    d = fc.FailureCircuit(fc.state_path_for(tmp_path)).try_bounded_retry(fp, max_retries=1, cooldown_s=1.0)
    assert d["action"] == "circuit_open"
    e = _state(tmp_path)[fp]
    assert "probe" not in e and e["opens"] == 2


def test_lock_unavailable_records_nothing_and_never_retries(tmp_path, monkeypatch):
    """잠금을 못 잡으면 기록 안 함(unrecorded) · retry False (회로 우회 X) · 상태 파일 불변."""
    _expired_open(tmp_path)
    before = fc.state_path_for(tmp_path).read_text(encoding="utf-8")
    pl = fc._pl()
    lp = fc.state_path_for(tmp_path).with_name("failure-circuit.json.lock")
    holder = subprocess.Popen([sys.executable, "-X", "utf8", "-c",
                               "import sys,time;sys.path.insert(0,sys.argv[1]);import proc_lock as p;"
                               "s,fd=p.lock_state(sys.argv[2]);print(s,flush=True);time.sleep(10)", str(LIB), str(lp)],
                              stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == pl.ACQUIRED
        monkeypatch.setattr(fc, "LOCK_WAIT_S", 0.2)
        d = fc.note_failure(tmp_path, "scope:p", {"class": "dll_init", "hint": "x"}, "x", max_retries=5)
        assert d["action"] == fc.UNRECORDED and d["retry"] is False and d["summary"] is None
        assert fc.state_path_for(tmp_path).read_text(encoding="utf-8") == before
        assert fc.open_fingerprint(tmp_path, "scope:p", cooldown_s=1.0) is not None   # 잠금 실패 = 보수적으로 차단 쪽
    finally:
        holder.kill()
        holder.wait()


@pytest.mark.timing
def test_reverse_head_version_loses_updates(tmp_path):
    """역검증 (증거용 · 판정에 쓰지 않음): 수정 전(HEAD) 판으로 같은 동시 기록을 하면 유실이 생기는지 기록.
    경합은 확률적이라 «0이 아닐 수 있음» 만 확인 — 수정판은 위 시험이 정확히 합계를 단언한다."""
    old = subprocess.run(["git", "-C", str(KIT), "show", "db3a2099:.claude/scripts/lib/failure_circuit.py"],
                         capture_output=True, text=True, encoding="utf-8")
    if old.returncode != 0:
        pytest.skip("HEAD 판 조회 불가 (전파 대상·얕은 저장소)")
    d = tmp_path / "oldlib"
    d.mkdir()
    (d / "failure_circuit.py").write_text(old.stdout, encoding="utf-8")
    for f in ("self_healing.py", "backoff.py", "proc_lock.py"):
        if (LIB / f).exists():
            (d / f).write_text((LIB / f).read_text(encoding="utf-8"), encoding="utf-8")
    n, start = 25, time.time() + 1.5
    _run_parallel(_WORKER, [(d, tmp_path, "scope:same", n, start) for _ in range(4)])
    got = [e for fp, e in _state(tmp_path).items() if fp.startswith("scope:same|")][0]["count"]
    print(f"[역검증] 수정 전 판: 기대 {4 * n} · 실제 {got} · 유실 {4 * n - got}")
    assert got <= 4 * n
