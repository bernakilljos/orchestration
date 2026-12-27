"""R375 595db1d2 (12-27 재설계 5줄 · 3번 반례): 되돌리기 저널의 강제 종료 지점·반쯤 쓴 결과·같은 경로 두 번 쓰기·옛 저널.
설계: .ai-collab/evidence/R375/595db1d2_txn_redesign_5lines_20261227.md · 격리·픽스처 = test_r375_df85_txn_journal_20261214 와 같음.
종료 지점은 새 함수 이름에 기대지 않는다 (os.replace·os.link·Path.unlink·_txn_done·_txn_journal_line) → 옛 판에서도 같은 지점에서 죽는다 (역검증)."""
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r375_parallel_propagation_20261214 import _tree, kit  # noqa: E402,F401
from test_r375_df85_txn_journal_20261214 import _no_txn, _setup_v1_then_pin_v2  # noqa: E402

HEAD = r'''
import importlib.util, os, sys, pathlib
spec = importlib.util.spec_from_file_location("m2t_kp", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
WHO = sys.argv[3]
def _hit(p):
    return str(p).replace("\\", "/").endswith(WHO)
'''
RUN = r'''
sys.argv = ["merge-to-target.py", sys.argv[2], "--apply"]
sys.exit(m.main())
'''
# K3: 임시 파일은 다 썼고 원본을 옆으로 옮기기 직전 (os.replace(dst, aside))
K3 = HEAD + r'''
real = os.replace
def rep(a, b, *x, **k):
    if _hit(a) and "kit-merge-aside" in str(b):
        os._exit(9)
    return real(a, b, *x, **k)
os.replace = rep
''' + RUN
# K6: done 기록까지 끝난 직후
K6 = HEAD + r'''
real = m._txn_done
def done(p, *a, **k):
    real(p, *a, **k)
    if _hit(p):
        os._exit(9)
m._txn_done = done
''' + RUN
# R4: 새 판 연결은 끝났고 옆 원본(aside) 삭제 직전
R4 = HEAD + r'''
real = pathlib.Path.unlink
def unl(self, *a, **k):
    if "kit-merge-aside" in self.name and self.name.startswith("." + WHO.rsplit("/", 1)[-1] + "."):
        os._exit(9)
    return real(self, *a, **k)
pathlib.Path.unlink = unl
''' + RUN
# T1: 첫 done 줄을 반쯤 쓰다 종료 (저널 마지막 줄 잘림)
T1 = HEAD + r'''
real = m._txn_journal_line
def line(rec):
    if rec.get("op") == "done" and m._TXN_DIR is not None:
        with open(m._TXN_DIR / "journal.jsonl", "ab") as f:
            f.write(b'{"op": "done", "i": ')
            f.flush(); os.fsync(f.fileno())
        os._exit(9)
    return real(rec)
m._txn_journal_line = line
''' + RUN


def _child(src, k, t, tmp_path, who, rc=9):
    script = tmp_path / "child_kp.py"
    script.write_text(src, encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), str(k / ".claude/scripts/merge-to-target.py"), str(t), who],
                       capture_output=True, env=dict(os.environ), timeout=120)
    assert r.returncode == rc, r.stdout.decode("utf-8", "replace")[-800:] + r.stderr.decode("utf-8", "replace")[-800:]


def _recovered_exactly(m, t, before):
    note = m._txn_recover(t)
    assert "외부 변경" not in note and "실패" not in note, note
    obs = lambda tr: {k2: v for k2, v in _no_txn(tr).items()
                      if not k2.endswith("propagation-smoke.jsonl") and "kit-merge-aside" not in k2}   # 104차: 관측 기록 제외 · 옆 원본은 아래서 따로
    after = _tree(t)
    assert obs(after) == obs(before), note                    # 임시 파일 고아까지 0 (트리에 그대로 잡힘)
    # 기존 계약(test_merge_pin:536 · df85_real_kill): 옆 원본(aside)은 복구 증거라 지우지 않음 → 남았다면 내용 = 실행 전 판
    assert all(v in set(before.values()) for k2, v in after.items() if "kit-merge-aside" in k2), note
    jroot = m._txn_root(t)
    assert not jroot.exists() or not any(jroot.iterdir()), note


def test_k3_kill_before_aside_move_leaves_no_orphan_tmp(kit, tmp_path, monkeypatch):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    before = _tree(t)
    _child(K3, k, t, tmp_path, ".claude/rules/r1.md")
    _recovered_exactly(m, t, before)


def test_k6_kill_after_done_is_rolled_back(kit, tmp_path, monkeypatch):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    before = _tree(t)
    _child(K6, k, t, tmp_path, ".claude/rules/r1.md")
    _recovered_exactly(m, t, before)


def test_r4_kill_after_link_before_aside_unlink(kit, tmp_path, monkeypatch):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    before = _tree(t)
    _child(R4, k, t, tmp_path, ".claude/rules/r1.md")
    _recovered_exactly(m, t, before)


def test_t1_truncated_done_line(kit, tmp_path, monkeypatch):
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    before = _tree(t)
    _child(T1, k, t, tmp_path, ".claude/rules/r1.md")
    _recovered_exactly(m, t, before)


def test_c_atomic_json_kill_after_replace_before_done(kit, tmp_path, monkeypatch):
    """C: _atomic_json(_raw) 경로(kit-merge-provenance.json)도 교체 뒤·done 전 종료를 되돌림"""
    m, k, t, b = _setup_v1_then_pin_v2(kit, tmp_path, monkeypatch)
    before = _tree(t)
    src = HEAD + r'''
real = m._txn_done
def done(p, *a, **k):
    if _hit(p):
        os._exit(9)
    return real(p, *a, **k)
m._txn_done = done
''' + RUN
    _child(src, k, t, tmp_path, ".claude/state/kit-merge-provenance.json")
    _recovered_exactly(m, t, before)


# 함수 단위 (실행 하나 안에서 같은 경로 두 번 · 옛 부분 복구 저널) — 모듈 내부 이름은 옛 판에도 있는 것만
FN = r'''
import importlib.util, os, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("m2t_fn", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
t, p, mode = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
m._TXN = {}
if mode == "twice":                       # B: 같은 경로 A 판 쓰기 완료 → B 판 교체 뒤·done 전 종료
    m._txn_begin(t, "j-b")
    m._write_atomic(p, data=b"A\n", expect=p.read_bytes(), target_root=t)
    real = m._txn_done
    m._txn_done = lambda q, *a, **k: os._exit(9)
    m._write_atomic(p, data=b"B\n", expect=b"A\n", target_root=t)
elif mode == "kill":                      # A 1단계: X 판 교체 뒤·done 전 종료
    m._txn_begin(t, "j1")
    m._txn_done = lambda q, *a, **k: os._exit(9)
    m._write_atomic(p, data=b"X\n", expect=p.read_bytes(), target_root=t)
elif mode == "later":                     # A 3단계: 뒤 실행 = 먼저 복구(옛 저널은 충돌로 남음) → 같은 X 판을 정상으로 씀 → 저널 정리
    print(m._txn_recover(t))
    m._txn_begin(t, "j2")
    m._write_atomic(p, data=b"X\n", expect=p.read_bytes(), target_root=t)
    m._txn_end(True)
sys.exit(0)
'''


def _fn(k, t, p, mode, tmp_path, rc):
    script = tmp_path / "child_fn.py"
    script.write_text(FN, encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), str(k / ".claude/scripts/merge-to-target.py"), str(t), str(p), mode],
                       capture_output=True, env=dict(os.environ), timeout=120)
    assert r.returncode == rc, r.stdout.decode("utf-8", "replace")[-800:] + r.stderr.decode("utf-8", "replace")[-800:]
    return r.stdout.decode("utf-8", "replace")


def test_b_same_path_twice_kill_before_second_done(kit, tmp_path):
    m, k, a = kit
    t = tmp_path / "tb"
    (t / ".claude" / "state").mkdir(parents=True)
    p = t / "f.txt"
    p.write_bytes(b"P0\n")
    _fn(k, t, p, "twice", tmp_path, 9)
    note = m._txn_recover(t)
    assert "외부 변경" not in note, note
    assert p.read_bytes() == b"P0\n", note                   # 이 실행이 쓴 A·B 판 모두 «이 실행 것» → 실행 전 바이트로


def test_a_old_partial_journal_does_not_revert_later_successful_run(kit, tmp_path):
    m, k, a = kit
    t = tmp_path / "ta"
    (t / ".claude" / "state").mkdir(parents=True)
    p = t / "f.txt"
    p.write_bytes(b"P0\n")
    _fn(k, t, p, "kill", tmp_path, 9)                        # 1: X 판 쓰고 done 전 종료 → 저널 j1 남음
    p.write_bytes(b"H\n")                                     # 2: 사람이 고침 → 복구는 충돌(보존)로 j1 을 남김
    _fn(k, t, p, "later", tmp_path, 0)                        # 3: 뒤 실행이 같은 X 판을 정상 적용 · 자기 저널 정리
    assert p.read_bytes() == b"X\n"
    m._txn_recover(t)                                         # 4: 그다음 실행의 복구
    assert p.read_bytes() == b"X\n"                           # 옛 j1 이 뒤 실행의 정상 결과를 P0 로 되돌리면 안 됨


# 설계 2판 추가 반례 (12-27 · 1회 검토 높음 3 · 복구 도중 종료 · 옛 형식) — 종료 지점은 옛 판에도 있는 이름만
FN2 = r'''
import importlib.util, os, sys
from pathlib import Path
spec = importlib.util.spec_from_file_location("m2t_fn2", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
t, p, mode = Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4]
real_link, real_rep = os.link, os.replace
def _is(q):
    return os.path.normcase(os.path.abspath(str(q))) == os.path.normcase(os.path.abspath(str(p)))
m._TXN = {}
if mode == "twice_1b":                    # B×1b: A 판 완료 → B 판 교체에서 원본(A)을 옆으로 옮긴 뒤·새 판 연결 전 종료
    m._txn_begin(t, "j-b1b")
    m._write_atomic(p, data=b"A\n", expect=p.read_bytes(), target_root=t)
    def lnk(s, d, *a, **k):
        if _is(d):
            os._exit(9)
        return real_link(s, d, *a, **k)
    os.link = lnk
    m._write_atomic(p, data=b"B\n", expect=b"A\n", target_root=t)
elif mode == "changed_restore":           # 확인 뒤 사람이 U 로 고침 → 옮긴 내용이 달라 되돌리는(_restore) 연결 직전 종료
    m._txn_begin(t, "j-cr")
    real_app = m._recovery_append
    def app(lp, rec):
        if rec.get("stage") == "intent" and _is(rec.get("dst")):
            p.write_bytes(b"U\n")
        return real_app(lp, rec)
    m._recovery_append = app
    def lnk(s, d, *a, **k):
        if _is(d):
            os._exit(9)
        return real_link(s, d, *a, **k)
    os.link = lnk
    m._write_atomic(p, data=b"X\n", expect=p.read_bytes(), target_root=t)
elif mode == "recover_killed":            # 복구가 원본으로 교체하는 순간 종료 (복구 도중)
    def rep(s, d, *a, **k):
        if _is(d):
            os._exit(9)
        return real_rep(s, d, *a, **k)
    os.replace = rep
    m._txn_recover(t)
sys.exit(0)
'''


def _fn2(k, t, p, mode, tmp_path, rc=9):
    script = tmp_path / "child_fn2.py"
    script.write_text(FN2, encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), str(k / ".claude/scripts/merge-to-target.py"), str(t), str(p), mode],
                       capture_output=True, env=dict(os.environ), timeout=120)
    assert r.returncode == rc, r.stdout.decode("utf-8", "replace")[-800:] + r.stderr.decode("utf-8", "replace")[-800:]


def _fresh(tmp_path, name):
    t = tmp_path / name
    (t / ".claude" / "state").mkdir(parents=True)
    p = t / "f.txt"
    p.write_bytes(b"P0\n")
    return t, p


def _bytes(p):
    return p.read_bytes() if p.exists() else None          # 없으면 None (예외 대신 값 비교로 실패)


def _siblings(p):
    return sorted(x.name for x in p.parent.iterdir() if x.name != p.name and x.is_file())


def test_b_x_1b_second_write_aside_is_first_write(kit, tmp_path):
    m, k, a = kit
    t, p = _fresh(tmp_path, "tbb")
    _fn2(k, t, p, "twice_1b", tmp_path)
    note = m._txn_recover(t)
    # 기존 계약 우선 (자동 복구 X): 대상은 덮지 않고 비어 있음 · 옆 원본(=앞 쓰기 판 A) 1개 보존 · 임시 파일 0 · «복구 필요» 알림 (외부 변경 오분류 X)
    assert (_bytes(p), [(_bytes(p.parent / n)) for n in _siblings(p)], "복구 필요" in note, "외부 변경" in note) == (None, [b"A\n"], True, False), note


def test_changed_held_kill_before_restore_keeps_user_content(kit, tmp_path):
    m, k, a = kit
    t, p = _fresh(tmp_path, "tcr")
    _fn2(k, t, p, "changed_restore", tmp_path)
    note = m._txn_recover(t)
    # 기존 계약 우선: 사람이 고친 U 는 옆 파일에 그대로 보존 · 이 실행 판(X)은 대상에 없음 · 임시 파일 0 · «복구 필요» 알림
    assert (_bytes(p), [(_bytes(p.parent / n)) for n in _siblings(p)], "복구 필요" in note) == (None, [b"U\n"], True), note


def test_recover_killed_midway_then_recovered_again(kit, tmp_path):
    m, k, a = kit
    t, p = _fresh(tmp_path, "trk")
    _fn(k, t, p, "kill", tmp_path, 9)                              # X 판 교체 뒤·done 전 종료
    _fn2(k, t, p, "recover_killed", tmp_path)                       # 복구가 교체하는 순간 종료
    m._txn_recover(t)                                              # 다시 복구 = 멱등
    assert (_bytes(p), _siblings(p)) == (b"P0\n", [])
    jroot = m._txn_root(t)
    assert not jroot.exists() or not any(jroot.iterdir())


def test_old_format_journal_still_recovered(kit, tmp_path):
    """옛 형식(begin·intent 없음 · note+done 만) 저널 = 종전 규칙 그대로 되돌림"""
    import hashlib
    import json as _json
    m, k, a = kit
    t, p = _fresh(tmp_path, "tof")
    p.write_bytes(b"NEW\n")
    j = m._txn_root(t) / "oldjournal0000000000000000000000"
    j.mkdir(parents=True)
    (j / "000001.prior").write_bytes(b"P0\n")
    sha = lambda b: hashlib.sha256(b).hexdigest()
    lines = [{"op": "note", "i": 1, "path": str(p), "prior_sha": sha(b"P0\n"), "absent": False, "parent": None, "post_sha": None},
             {"op": "done", "i": 1, "post_sha": sha(b"NEW\n")}]
    (j / "journal.jsonl").write_bytes(("\n".join(_json.dumps(x) for x in lines) + "\n").encode("utf-8"))
    note = m._txn_recover(t)
    assert p.read_bytes() == b"P0\n", note
    assert not j.exists(), note
