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
    assert sum(rec) > 0, rec                            # 잠금이 전혀 안 잡히는 결함 방지 (비율은 부하 의존 — 아래 ratio 시험이 기록만)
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
    blocked, tok = fc.open_probe(tmp_path, "scope:p", cooldown_s=1.0)              # 이 프로세스가 탐침 (세대 토큰)
    assert blocked is None and tok and tok["fp"] == fp
    d = fc.FailureCircuit(fc.state_path_for(tmp_path)).try_bounded_retry(fp, max_retries=1, cooldown_s=1.0, token=tok)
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
    n, seen = 25, []
    for k in range(3):                    # 경합은 확률적 — 최대 3회 중 한 번이라도 유실이 관측돼야 역검증 성립 (217dfdfd: got<=100 은 유실을 단언 못 함)
        root = tmp_path / f"run{k}"
        root.mkdir()
        rec = [int(o) for o in _run_parallel(_WORKER, [(d, root, "scope:same", n, time.time() + 1.5) for _ in range(4)])]
        got = [e for fp, e in _state(root).items() if fp.startswith("scope:same|")][0]["count"]
        seen.append((sum(rec), got))
        print(f"[역검증] 수정 전 판 {k + 1}회: 기록 성공 응답 {sum(rec)} · 상태 count {got} · 유실 {sum(rec) - got}")
        if got < sum(rec):
            break
    assert any(got < r for r, got in seen), seen


# ── 217dfdfd 재판정 반례 4건 (같은 PID 재진입 · 살아 있는 소유자 cooldown 뒤 · 시작 시각 UNKNOWN · 잠금 실패 낡은 상태) ──
def test_same_pid_reentry_does_not_start_second_probe(tmp_path):
    fp = _expired_open(tmp_path)
    assert fc.open_fingerprint(tmp_path, "scope:p", cooldown_s=1.0) is None          # 첫 탐침
    assert fc.open_fingerprint(tmp_path, "scope:p", cooldown_s=1.0) == fp            # 같은 PID 재진입 = 탐침 중
    assert _state(tmp_path)[fp]["probe"]["gen"] == 1


def test_live_owner_kept_after_cooldown_until_lease(tmp_path):
    fp = _expired_open(tmp_path)
    t = [time.time()]
    assert fc.FailureCircuit(fc.state_path_for(tmp_path), lambda: t[0]).claim_probe("scope:p", 1.0) is None
    t[0] += 5.0                                                                       # cooldown(1초) 지남 · 소유자 살아 있음
    assert fc.FailureCircuit(fc.state_path_for(tmp_path), lambda: t[0]).claim_probe("scope:p", 1.0) == fp
    t[0] += fc.PROBE_LEASE_MIN_S + 1                                                  # 임대 만료 = 멈춘 탐침 → 넘겨받음
    assert fc.FailureCircuit(fc.state_path_for(tmp_path), lambda: t[0]).claim_probe("scope:p", 1.0) is None
    assert _state(tmp_path)[fp]["probe"]["gen"] == 2


def test_unknown_start_time_treated_as_alive(tmp_path, monkeypatch):
    fp = _expired_open(tmp_path)
    assert fc.open_fingerprint(tmp_path, "scope:p", cooldown_s=1.0) is None
    st = _state(tmp_path)
    st[fp]["probe"]["pid"] = os.getppid()                                             # 살아 있는 다른 프로세스
    st[fp]["probe"]["start"] = "recorded"
    fc.state_path_for(tmp_path).write_text(json.dumps(st), encoding="utf-8")
    monkeypatch.setattr(fc._pl(), "proc_start", lambda pid: None)                     # 조회 불가
    assert fc.open_fingerprint(tmp_path, "scope:p", cooldown_s=1.0) == fp             # 넘겨받지 않음


def test_lock_failure_uses_fresh_file_not_stale_state(tmp_path, monkeypatch):
    sp = fc.state_path_for(tmp_path)
    circ = fc.FailureCircuit(sp)                                                      # 생성 시점 = 상태 없음 (낡은 빈 state)
    fp = _expired_open(tmp_path)                                                      # 그 뒤 다른 프로세스가 차단 기록
    monkeypatch.setattr(fc, "LOCK_WAIT_S", 0.0)
    pl = fc._pl()
    monkeypatch.setattr(pl, "lock_state", lambda p: (pl.BUSY, None))                  # 잠금 실패
    assert circ.claim_probe("scope:p", 1.0) == fp                                     # 낡은 빈 상태로 None(띄움) 금지
    other = fc.FailureCircuit(tmp_path / "none.json")
    assert other.claim_probe("scope:p", 1.0) is None                                  # 기록 없음 = 정상 진행


def test_unrecorded_ratio_measured_under_contention(tmp_path):
    """잠금 대기 상한 초과(unrecorded) 비율 실측 — 기록만 (부하 의존 · 판정은 위 시험의 기록 성공 수 = 상태 count)."""
    n, start = 25, time.time() + 1.5
    rec = [int(o) for o in _run_parallel(_WORKER, [(LIB, tmp_path, "scope:same", n, start) for _ in range(8)])]
    total = 8 * n
    print(f"[실측] 8프로세스×{n}: 기록 {sum(rec)} · unrecorded {total - sum(rec)} ({(total - sum(rec)) / total:.1%})")
    got = [e for fp, e in _state(tmp_path).items() if fp.startswith("scope:same|")][0]["count"]
    assert got == sum(rec)


def _live_other_probe(tmp_path):
    """살아 있는 다른 프로세스가 탐침을 소유한 차단 지문 상태 → (회로, 지문, 프로세스)."""
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    pl = fc._pl()
    for _ in range(50):
        if pl.proc_start(p.pid):
            break
        time.sleep(0.05)
    fp = "scope:fence|dll_init|x"
    st = fc.state_path_for(tmp_path)
    st.parent.mkdir(parents=True, exist_ok=True)
    st.write_text(json.dumps({fp: {"count": 3, "action": "circuit_open", "opened_at": 0, "opens": 1,
                                   "probe": {"pid": p.pid, "start": pl.proc_start(p.pid), "at": time.time(), "gen": 2}}}),
                  encoding="utf-8")
    return fc.FailureCircuit(st), fp, p


def test_stale_probe_success_does_not_delete_live_owner_state(tmp_path):
    """R375 리뷰 bd1da889 fencing: 임대가 끝나 다른 프로세스가 넘겨받은 탐침 상태를 오래된 탐침의 성공 보고가 지우지 않는다
    · 소유자가 죽으면 정리된다."""
    circ, fp, p = _live_other_probe(tmp_path)
    try:
        assert circ.clear_scope("scope:fence") == []
        assert circ.mark_success(fp) is None
        assert fp in _state(tmp_path)                             # 새 소유자 상태 보존
    finally:
        p.kill()
        p.wait()
    assert [k for k, _ in fc.FailureCircuit(fc.state_path_for(tmp_path)).clear_scope("scope:fence")] == [fp]


def test_lock_failure_fallback_unreadable_state_is_unknown_not_launch(tmp_path, monkeypatch):
    """R375 리뷰 bd1da889: 잠금 실패 + 상태 파일 접근 오류 = «판정 불가» (띄우지 않음) · 확정된 파일 없음만 None."""
    st = fc.state_path_for(tmp_path)
    circ = fc.FailureCircuit(st)
    monkeypatch.setattr(fc.FailureCircuit, "_locked", lambda self, fn, default=None: default)   # 잠금 실패 강제
    assert circ.claim_probe("scope:x") is None                     # 파일 없음 확정 = 차단 기록 없음
    st.parent.mkdir(parents=True, exist_ok=True)
    st.mkdir()                                                     # 읽기 OSError (디렉터리) = 접근 실패
    monkeypatch.setattr(fc, "LOCK_WAIT_S", 0.05)
    assert circ.claim_probe("scope:x") == "scope:x|UNKNOWN"


def test_8397fe4c_generation_fencing_late_results(tmp_path, monkeypatch):
    """R375 8397fe4c: 탐침 결과는 그 탐침 세대 토큰으로만 상태를 바꾼다.
    ① 토큰 없는 같은 PID 결과(옛 세대) = 성공해도 지우지 않고 실패해도 탐침을 지우지 않음
    ② 임대가 끝나 다른 세대가 탐침을 가져간 뒤 늦게 온 옛 세대 성공·실패 = 무시(실패는 횟수만)
    ③ 지금 세대 토큰 = 성공이면 정리 · 실패면 재차단·탐침 해제."""
    fp = _expired_open(tmp_path)
    blocked, tok1 = fc.open_probe(tmp_path, "scope:p", cooldown_s=1.0)
    assert blocked is None and tok1["gen"] >= 1
    assert fc.note_success(tmp_path, "scope:p") == [] and fp in _state(tmp_path)                       # ① 성공
    fc.note_failure(tmp_path, "scope:p", {"class": "dll_init", "hint": "x"}, "x", max_retries=1)        # ① 실패
    e = _state(tmp_path)[fp]
    assert e["probe"]["gen"] == tok1["gen"] and e["count"] == 6 and e["opens"] == 1           # 횟수만 · 재차단 X
    st = _state(tmp_path)                                                       # ② 세대 2 가 넘겨받음 (임대 만료 흉내)
    st[fp]["probe"]["gen"] = st[fp]["probe_gen"] = tok1["gen"] + 1           # claim_probe 가 남기는 것과 같게
    st[fp]["probe"]["run"] = "run-2"
    fc.state_path_for(tmp_path).write_text(json.dumps(st), encoding="utf-8")
    before_open = st[fp]["opened_at"]
    d = fc.note_failure(tmp_path, "scope:p", {"class": "dll_init", "hint": "x"}, "x", max_retries=1, token=tok1)
    e = _state(tmp_path)[fp]
    assert d["retry"] is False and e["probe"]["gen"] == tok1["gen"] + 1 and e["opened_at"] == before_open
    assert fc.note_success(tmp_path, "scope:p", token=tok1) == [] and fp in _state(tmp_path)
    tok2 = {"fp": fp, "gen": tok1["gen"] + 1, "run": "run-2"}                 # ③ 지금 세대
    d = fc.note_failure(tmp_path, "scope:p", {"class": "dll_init", "hint": "x"}, "x", max_retries=1, token=tok2)
    e = _state(tmp_path)[fp]
    assert d["action"] == "circuit_open" and "probe" not in e and e["opens"] == 2              # ③ 지금 세대 실패 = 재차단
    blocked, tok3 = fc.open_probe(tmp_path, "scope:p", cooldown_s=0.0)
    assert blocked is None and tok3["gen"] == tok2["gen"] + 1
    assert fc.note_success(tmp_path, "scope:p", token=tok3) and fp not in _state(tmp_path)    # ③ 지금 세대 성공 = 정리


def test_fda036d1_aba_generation_reuse_and_missing_probe(tmp_path):
    """R375 fda036d1: ① 성공 정리 뒤 같은 지문이 다시 차단되면 gen 이 1 부터 재사용됨 → 옛 토큰(같은 gen)의 늦은 결과가
    새 탐침을 건드리면 안 됨 (실행마다 유일 run ID) ② 토큰 지문의 탐침 기록이 없거나 기록 자체가 지워진 뒤 온 늦은 결과 = 무시."""
    fp = _expired_open(tmp_path)
    b, old = fc.open_probe(tmp_path, "scope:p", cooldown_s=1.0)
    assert b is None and old.get("run")
    st = _state(tmp_path)                                    # ① 성공 정리 → 새 실패로 같은 지문 재생성·재차단 (probe_gen 초기화)
    assert fc.note_success(tmp_path, "scope:p", token=old) and fp not in _state(tmp_path)
    _expired_open(tmp_path)
    st = _state(tmp_path)
    st[fp].pop("probe_gen", None)
    fc.state_path_for(tmp_path).write_text(json.dumps(st), encoding="utf-8")
    b, new = fc.open_probe(tmp_path, "scope:p", cooldown_s=1.0)
    assert b is None and new["gen"] == old["gen"] and new["run"] != old["run"]   # 같은 gen 재사용 재현
    before = _state(tmp_path)[fp]
    fc.note_failure(tmp_path, "scope:p", {"class": "dll_init", "hint": "x"}, "x", max_retries=1, token=old)
    e = _state(tmp_path)[fp]
    assert e["probe"]["run"] == new["run"] and e["opened_at"] == before["opened_at"]     # 옛 실패 = 새 탐침 유지
    assert fc.note_success(tmp_path, "scope:p", token=old) == [] and fp in _state(tmp_path)  # 옛 성공 = 정리 X
    d = fc.note_failure(tmp_path, "scope:p", {"class": "dll_init", "hint": "x"}, "x", max_retries=1, token=new)
    assert d["action"] == "circuit_open" and "probe" not in _state(tmp_path)[fp]           # 지금 run 실패 = 재차단
    c = _state(tmp_path)[fp]["count"]
    d = fc.note_failure(tmp_path, "scope:p", {"class": "dll_init", "hint": "x"}, "x", max_retries=1, token=new)
    e = _state(tmp_path)[fp]
    assert d.get("stale") and e["opened_at"] == _state(tmp_path)[fp]["opened_at"] and e["count"] == c + 1  # ② 탐침 없음
    assert fc.note_success(tmp_path, "scope:p", token=new) == [] and fp in _state(tmp_path)
    st = _state(tmp_path)                                    # ② 기록 자체가 지워진 뒤 늦은 실패 = 새 기록 안 만듦
    st.pop(fp)
    fc.state_path_for(tmp_path).write_text(json.dumps(st), encoding="utf-8")
    d = fc.note_failure(tmp_path, "scope:p", {"class": "dll_init", "hint": "x"}, "x", max_retries=1, token=new)
    assert d.get("stale") and fp not in _state(tmp_path)
