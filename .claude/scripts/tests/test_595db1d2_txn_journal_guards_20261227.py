"""R375 595db1d2 설계 2판 (12-27) — 구현 API 에 기대는 반례 (kill_points 시험과 분리).
① intent 기록 실패 = 대상 그대로 ② 저널 줄 중간 잘림 뒤 다음 줄 보존 ③ 조작된 저널 path(대상 밖) = 손대지 않음 (2회 검토 N3)
④ 조작된 aside 이름(다른 파일의 옆 사본) = 되살리지 않음 (N2) ⑤ 대소문자만 다른 경로로 뒤 실행 = superseded 로 옛 저널 정리 (N1·A)
격리: kit 픽스처의 merge-to-target 모듈만 쓰고 대상은 tmp_path."""
import hashlib
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r375_parallel_propagation_20261214 import kit  # noqa: E402,F401


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def _fresh(tmp_path, name):
    t = tmp_path / name
    (t / ".claude" / "state").mkdir(parents=True)
    p = t / "f.txt"
    p.write_bytes(b"P0\n")
    return t, p


def _begin(m, t, rid):
    m._TXN = {}
    m._txn_begin(t, rid)


def _end(m):
    m._TXN = None
    m._TXN_DIR = None


def test_intent_write_failure_leaves_target_untouched(kit, tmp_path, monkeypatch):
    m, k, a = kit
    t, p = _fresh(tmp_path, "ti")
    _begin(m, t, "j-i")
    real = m._txn_journal_line

    def boom(rec):
        if rec.get("op") == "intent":
            raise OSError("disk full")
        return real(rec)
    monkeypatch.setattr(m, "_txn_journal_line", boom)
    with pytest.raises(m._TargetChanged):
        m._write_atomic(p, data=b"X\n", expect=b"P0\n", target_root=t)
    _end(m)
    assert (p.read_bytes(), sorted(x.name for x in t.iterdir() if x.is_file())) == (b"P0\n", ["f.txt"])


def test_mid_line_truncation_keeps_next_line(kit, tmp_path):
    m, k, a = kit
    t, p = _fresh(tmp_path, "tm")
    _begin(m, t, "j-m")
    m._txn_note(p)
    jp = m._TXN_DIR / "journal.jsonl"
    with open(jp, "ab") as f:
        f.write(b'{"op": "intent", "i": 1, "post_')          # 줄 중간 잘림 (프로세스는 계속)
    m._txn_journal_line({"op": "done", "i": 1, "post_sha": _sha(b"X\n")})
    ents = m._txn_load(m._TXN_DIR)
    _end(m)
    assert [e.get("post_sha") for _p, _pr, e in ents] == [_sha(b"X\n")]   # 다음 done 줄이 잘린 줄에 붙어 사라지지 않음


def test_forged_journal_path_outside_target_is_not_touched(kit, tmp_path):
    m, k, a = kit
    t, p = _fresh(tmp_path, "tf")
    victim = tmp_path / "victim.txt"
    victim.write_bytes(b"EVIL\n")
    j = m._txn_root(t) / "forged"
    j.mkdir(parents=True)
    (j / "000001.prior").write_bytes(b"P0\n")
    lines = [{"op": "begin", "seq": 1}, {"op": "note", "i": 1, "path": str(victim), "prior_sha": _sha(b"P0\n"), "absent": False,
                                         "parent": None, "post_sha": None},
             {"op": "done", "i": 1, "post_sha": _sha(b"EVIL\n")}]
    (j / "journal.jsonl").write_bytes(("\n".join(json.dumps(x) for x in lines) + "\n").encode("utf-8"))
    note = m._txn_recover(t)
    assert victim.read_bytes() == b"EVIL\n", note                      # 대상 밖 파일에 prior 를 쓰지 않음


def test_forged_aside_of_other_file_is_not_revived(kit, tmp_path):
    m, k, a = kit
    t, p = _fresh(tmp_path, "tg")
    p.unlink()                                                        # 대상 없음 (옮긴 뒤 죽은 모양)
    other = t / ".b.txt.kit-merge-aside.123.0123456789ab"
    other.write_bytes(b"OTHER\n")
    j = m._txn_root(t) / "forged"
    j.mkdir(parents=True)
    (j / "000001.prior").write_bytes(b"P0\n")
    lines = [{"op": "begin", "seq": 1}, {"op": "note", "i": 1, "path": str(p), "prior_sha": _sha(b"P0\n"), "absent": False,
                                         "parent": None, "post_sha": None},
             {"op": "aside", "i": 1, "aside": str(other)}]
    (j / "journal.jsonl").write_bytes(("\n".join(json.dumps(x) for x in lines) + "\n").encode("utf-8"))
    m._txn_recover(t)
    assert (p.read_bytes() if p.exists() else None) != b"OTHER\n"     # 다른 파일의 옆 사본으로 되살리지 않음
    assert other.read_bytes() == b"OTHER\n"                           # 그 파일도 그대로


@pytest.mark.skipif(os.name != "nt", reason="대소문자 무시 파일 시스템 전제 (Windows)")
def test_later_run_with_other_case_supersedes_old_journal(kit, tmp_path):
    m, k, a = kit
    t, p = _fresh(tmp_path, "tc")
    _begin(m, t, "j1")                                                 # 1: X 판 교체 뒤 done 전 종료 모양
    m._txn_note(p)
    m._txn_journal_line({"op": "intent", "i": 1, "post_sha": _sha(b"X\n"), "tmp": ""})
    _end(m)
    p.write_bytes(b"H\n")                                             # 2: 사람이 고침 → 복구는 충돌 → j1 남음
    m._txn_recover(t)
    _begin(m, t, "j2")                                                 # 3: 뒤 실행이 대소문자만 다른 경로로 같은 X 판을 씀
    m._write_atomic(Path(str(p).upper()), data=b"X\n", expect=b"H\n", target_root=t)
    m._txn_end(True)
    _end(m)
    note = m._txn_recover(t)                                           # 4: 그다음 복구
    jroot = m._txn_root(t)
    assert (p.read_bytes(), not jroot.exists() or not any(jroot.iterdir())) == (b"X\n", True), note


class _Killed(BaseException):
    pass


def test_note_only_later_run_does_not_supersede_old_journal(kit, tmp_path, monkeypatch):
    """105차 F-2·106차 #3: 뒤 실행이 note 만 하고(실제로 쓰지 않고) 죽으면 옛 저널의 «이 실행 판 → 실행 전 바이트» 책임이 남아야 함"""
    m, k, a = kit
    t, p = _fresh(tmp_path, "tn")
    _begin(m, t, "j1")                                           # A: X 판 교체 뒤 done 전 종료
    real_done = m._txn_done

    def die(*a2, **k2):
        raise _Killed()
    monkeypatch.setattr(m, "_txn_done", die)
    with pytest.raises(_Killed):
        m._write_atomic(p, data=b"X\n", expect=b"P0\n", target_root=t)
    monkeypatch.setattr(m, "_txn_done", real_done)
    _end(m)
    _begin(m, t, "j2")                                           # B: 옛 저널이 남은 채 같은 경로 note 만 하고 종료
    m._txn_note(p)
    _end(m)
    note = m._txn_recover(t)
    assert p.read_bytes() == b"P0\n", note


def test_orphan_tmp_before_intent_is_swept(kit, tmp_path):
    """105차 F-3: 임시 파일을 만든 뒤 intent 기록 전에 죽은 고아(죽은 pid) 는 복구가 정리 · 살아 있는 pid 것은 보존"""
    m, k, a = kit
    t, p = _fresh(tmp_path, "to")
    _begin(m, t, "j-o")
    m._txn_note(p)
    _end(m)
    dead = t / ".f.txt.kit-merge.999999.0123456789ab.tmp"
    dead.write_bytes(b"half")
    live = t / f".f.txt.kit-merge.{os.getpid()}.0123456789ab.tmp"
    live.write_bytes(b"mine")
    m._txn_recover(t)
    assert (dead.exists(), live.exists()) == (False, True)


def test_later_run_rolled_back_revives_old_journal(kit, tmp_path, monkeypatch):
    """107차 F1: 뒤 실행 B 가 같은 경로를 쓰고(superseded 표시) 되돌렸으면 옛 저널 A 가 다시 그 경로를 책임져 실행 전 바이트로"""
    m, k, a = kit
    t, p = _fresh(tmp_path, "tr")
    _begin(m, t, "j1")                                           # A: X 판 교체 뒤 done 전 종료
    real_done = m._txn_done

    def die(*a2, **k2):
        raise _Killed()
    monkeypatch.setattr(m, "_txn_done", die)
    with pytest.raises(_Killed):
        m._write_atomic(p, data=b"X\n", expect=b"P0\n", target_root=t)
    monkeypatch.setattr(m, "_txn_done", real_done)
    _end(m)
    p.write_bytes(b"H\n")                                        # 사람이 고침 → 첫 복구는 충돌(보존) → j1 남음
    m._txn_recover(t)
    p.write_bytes(b"X\n")                                        # 사람이 다시 X 로 (j1 집합 판)
    _begin(m, t, "j2")                                           # B: 같은 경로 Y 판 쓰기(superseded) → 예외로 되돌림
    m._write_atomic(p, data=b"Y\n", expect=b"X\n", target_root=t)
    ok, msg = m._txn_rollback()
    m._txn_end(ok)
    _end(m)
    assert p.read_bytes() == b"X\n", msg                         # B 는 자기 실행 전(X)으로
    note = m._txn_recover(t)
    assert p.read_bytes() == b"P0\n", note                       # A 책임 복원 → A 실행 전 바이트


def test_manifest_write_text_kill_before_done_is_rolled_back(kit, tmp_path):
    """107차 F2: manifest 처럼 write_text 로 바로 쓰는 경로도 쓰기 직전 intent → 쓴 뒤 done 전 종료면 실행 전 바이트로"""
    m, k, a = kit
    t, p = _fresh(tmp_path, "tm2")
    _begin(m, t, "j-m2")
    m._txn_note(p)
    md = '{\n"v": 1\n}'
    m._txn_intent_bytes(p, md.replace("\n", os.linesep).encode("utf-8"))
    p.write_text(md, encoding="utf-8")
    _end(m)                                                       # done 없이 종료
    note = m._txn_recover(t)
    assert p.read_bytes() == b"P0\n", note


def test_rollback_revive_does_not_undo_other_run_settle(kit, tmp_path, monkeypatch):
    """108차 S1: A 교체 뒤 종료 → 사람 H → C 정상 완료(X · A 해결) → B 가 쓰다 되돌림 → 복구해도 C 의 X 유지 (B 의 revive 는 B 가 붙인 표시만 취소)"""
    m, k, a = kit
    t, p = _fresh(tmp_path, "rs")
    _begin(m, t, "jA")
    real_done = m._txn_done

    def die(*a2, **k2):
        raise _Killed()
    monkeypatch.setattr(m, "_txn_done", die)
    with pytest.raises(_Killed):
        m._write_atomic(p, data=b"X\n", expect=b"P0\n", target_root=t)
    monkeypatch.setattr(m, "_txn_done", real_done)
    _end(m)
    p.write_bytes(b"H\n")
    m._txn_recover(t)
    _begin(m, t, "jC")
    m._write_atomic(p, data=b"X\n", expect=b"H\n", target_root=t)
    m._txn_end(True)
    _end(m)
    _begin(m, t, "jB")
    m._write_atomic(p, data=b"Y\n", expect=b"X\n", target_root=t)
    ok, msg = m._txn_rollback()
    m._txn_end(ok)
    _end(m)
    note = m._txn_recover(t)
    assert p.read_bytes() == b"X\n", note


def test_recover_revive_does_not_undo_other_run_settle(kit, tmp_path, monkeypatch):
    """108차 S2: 위와 같고 B 가 note 만 하고 종료 → 복구 두 번 뒤에도 C 의 X 유지"""
    m, k, a = kit
    t, p = _fresh(tmp_path, "rr")
    _begin(m, t, "jA")
    real_done = m._txn_done

    def die(*a2, **k2):
        raise _Killed()
    monkeypatch.setattr(m, "_txn_done", die)
    with pytest.raises(_Killed):
        m._write_atomic(p, data=b"X\n", expect=b"P0\n", target_root=t)
    monkeypatch.setattr(m, "_txn_done", real_done)
    _end(m)
    p.write_bytes(b"H\n")
    m._txn_recover(t)
    _begin(m, t, "jC")
    m._write_atomic(p, data=b"X\n", expect=b"H\n", target_root=t)
    m._txn_end(True)
    _end(m)
    _begin(m, t, "jB")
    m._txn_note(p)
    _end(m)
    m._txn_recover(t)
    note = m._txn_recover(t)
    assert p.read_bytes() == b"X\n", note


def test_byless_revive_does_not_clear_other_run_settle(kit, tmp_path):
    """110차 F2: 실행 C 가 해결(superseded by=C)한 저널에 by 없는 revive 줄이 붙어도 해결 표시는 남는다 (누가 되돌렸는지 모르면 무시)"""
    m, k, a = kit
    t, p = _fresh(tmp_path, "bl")
    _begin(m, t, "jA")
    m._txn_note(p)
    jd = m._TXN_DIR
    _end(m)
    with open(jd / "journal.jsonl", "ab") as f:
        f.write((json.dumps({"op": "superseded", "path": str(p), "by": "jC"}) + "\n").encode("utf-8"))
        f.write((json.dumps({"op": "revive", "path": str(p)}) + "\n").encode("utf-8"))
    ents = m._txn_load(jd)
    assert [e.get("superseded") for _p, _pr, e in ents] == [True]


def test_unhashable_by_does_not_crash_load(kit, tmp_path):
    """111차 D3: 조작 저널의 목록 by 가 TypeError 로 복구 전체를 멈추지 않고 superseded 로 남는다 (보수 쪽)"""
    m, k, a = kit
    t, p = _fresh(tmp_path, "uh")
    _begin(m, t, "jA")
    m._txn_note(p)
    jd = m._TXN_DIR
    _end(m)
    with open(jd / "journal.jsonl", "ab") as f:
        f.write((json.dumps({"op": "superseded", "path": str(p), "by": ["x"]}) + "\n").encode("utf-8"))
    assert [e.get("superseded") for _p, _pr, e in m._txn_load(jd)] == [True]


def test_malformed_lines_do_not_crash_and_keep_journal(tmp_path, kit):
    """113차 D9: 배열·숫자 줄 · i 글자 · path 없음 · done i 목록 이 복구 전체를 멈추지 않고, 그런 저널은 지우지 않는다"""
    m = kit[0]
    bad_lines = ("[1, 2]", "5", '{"op":"note","i":"x","path":"a.txt","absent":true}',
                 '{"op":"note","i":1,"absent":true}', '{"op":"done","i":[1]}')
    got = []
    for k, bl in enumerate(bad_lines):
        tgt = tmp_path / f"t{k}"
        jd = m._txn_root(tgt) / "run"
        jd.mkdir(parents=True)
        (jd / "journal.jsonl").write_text('{"op":"begin","seq":1}\n' + bl + "\n", encoding="utf-8")
        m._txn_load(jd)
        m._txn_recover(tgt)
        got.append(jd.is_dir())
    assert got == [True] * len(bad_lines)


def test_first_line_array_seq_is_zero(tmp_path, kit):
    m = kit[0]
    jd = tmp_path / "j"
    jd.mkdir()
    (jd / "journal.jsonl").write_text("[]\n", encoding="utf-8")
    assert m._txn_seq_of(jd) == 0


def test_line_separator_in_path_keeps_note(tmp_path, kit):
    """113차 D11: 경로에 U+2028·NEL 이 있어도 note 줄을 잃지 않는다 (잃으면 «기록 없음» 으로 저널 삭제)"""
    m = kit[0]
    got = []
    for k, sep in enumerate(("\u2028", "\x85")):
        jd = tmp_path / f"j{k}"
        jd.mkdir()
        rec = json.dumps({"op": "note", "i": 1, "path": f"a{sep}b.txt", "absent": True}, ensure_ascii=False)
        (jd / "journal.jsonl").write_bytes(('{"op":"begin","seq":1}\n' + rec + "\n").encode("utf-8"))
        got.append([p for p, _pr, _e in m._txn_load(jd)])
    assert got == [["a\u2028b.txt"], ["a\x85b.txt"]]


def test_forged_field_types_do_not_stop_recovery_and_keep_journal(tmp_path, kit):
    """115차 D1·D2·D4·D5: 복원 단계까지 가서 멈추던 꼴 · 가운데 깨진 줄 · 대상 안 경로의 i 글자 → 예외 없이 그 저널 보존"""
    m = kit[0]
    got = []
    for k, mk in enumerate((
            lambda f: '{"op":"note","i":1,"path":5,"absent":true}',
            lambda f: '{"op":"note","i":1,"path":null,"absent":true}',
            lambda f: json.dumps({"op": "note", "i": 1, "path": f, "absent": True}) + '\n{"op":"done","i":1,"post_sha":[1]}',
            lambda f: json.dumps({"op": "note", "i": 1, "path": f, "absent": True}) + '\n{"op":"intent","i":1,"post_sha":"a","tmp":["x"]}',
            lambda f: '{"op":"note","i":1e400,"path":"%s","absent":true}' % f.replace("\\", "\\\\"),
            lambda f: json.dumps({"op": "note", "i": 1, "path": f, "absent": True, "prior_sha": [1]}),
            lambda f: json.dumps({"op": "note", "i": "x", "path": f, "absent": True}),
            lambda f: "[" * 200000 + '\n' + json.dumps({"op": "note", "i": 1, "path": f, "absent": True}),
            lambda f: '{"op":"note", BROKEN\n{"op":"done","i":1,"post_sha":"z"}')):
        tgt = tmp_path / f"t{k}"
        tgt.mkdir()
        f = str(tgt / "f.txt")
        (tgt / "f.txt").write_text("MINE", encoding="utf-8")
        jd = m._txn_root(tgt) / "run"
        jd.mkdir(parents=True)
        (jd / "journal.jsonl").write_text('{"op":"begin","seq":1}\n' + mk(f) + "\n", encoding="utf-8")
        m._txn_recover(tgt)
        got.append((jd.is_dir(), (tgt / "f.txt").read_text(encoding="utf-8")))
    assert got == [(True, "MINE")] * 9


def test_overflow_seq_is_zero(tmp_path, kit):
    m = kit[0]
    jd = tmp_path / "j"
    jd.mkdir()
    (jd / "journal.jsonl").write_text('{"op":"begin","seq":1e400}\n', encoding="utf-8")
    assert m._txn_seq_of(jd) == 0


def test_torn_last_line_then_append_is_not_damage(tmp_path, kit):
    """116차 D1: 강제 종료로 끊긴 마지막 줄 뒤에 revive·superseded 가 덧붙어도 정상 저널을 «손상»으로 굳히지 않는다"""
    m = kit[0]
    jd = tmp_path / "j"
    jd.mkdir()
    jp = jd / "journal.jsonl"
    jp.write_bytes(b'{"op":"begin","seq":1}\n{"op":"note","i":1,"pa')
    m._txn_append(jp, {"op": "revive", "path": "x.txt", "by": "n"})
    m._txn_load(jd)
    assert str(jd) not in m._TXN_LOAD_BAD


def test_torn_marker_itself_cut_then_append_is_not_damage(tmp_path, kit):
    """119차 W2: 끊긴 줄을 닫는 표시를 쓰다가 다시 끊겨도(«{"op": "to») 다음 덧붙임 뒤 정상 저널을 영구 «손상»으로 굳히지 않는다"""
    m = kit[0]
    jd = tmp_path / "j"
    jd.mkdir()
    jp = jd / "journal.jsonl"
    jp.write_bytes(b'{"op":"begin","seq":1}\n{"op":"note","i":1,"pa\n{"op": "to')
    m._txn_append(jp, {"op": "revive", "path": "x.txt", "by": "n"})
    m._txn_load(jd)
    assert str(jd) not in m._TXN_LOAD_BAD


def test_append_encoding_failure_is_oserror(tmp_path, kit):
    """116차 D2: 짝 없는 서로게이트 경로 기록 실패 = OSError (부르는 쪽의 보수적 처리) · 파일에는 아무것도 안 씀"""
    m = kit[0]
    jp = tmp_path / "journal.jsonl"
    jp.write_bytes(b'{"op":"begin","seq":1}\n')
    with pytest.raises(OSError):
        m._txn_append(jp, {"op": "revive", "path": "a\ud800", "by": "n"})
    assert jp.read_bytes() == b'{"op":"begin","seq":1}\n'


def test_surrogate_path_journals_do_not_stop_recovery(tmp_path, kit):
    """116차 D2: 조작된 서로게이트 경로 저널 2개 — 되살림 단계 예외가 복구 밖으로 나가지 않는다"""
    m = kit[0]
    tgt = tmp_path / "t"
    tgt.mkdir()
    f = str(tgt / "a") + "\ud800"
    for seq in (1, 2):
        jd = m._txn_root(tgt) / f"run{seq}"
        jd.mkdir(parents=True)
        (jd / "journal.jsonl").write_text(
            json.dumps({"op": "begin", "seq": seq}) + "\n" + json.dumps({"op": "note", "i": 1, "path": f, "absent": True}) + "\n",
            encoding="utf-8")
    got = m._txn_recover(tgt)
    assert (isinstance(got, str), sorted(d.name for d in m._txn_root(tgt).iterdir())) == (True, [])   # 117차 C5: 그 경로는 실행 전에도 없었고 지금도 없음 = 되돌릴 것 없이 끝난 저널이라 둘 다 정리 (되살림 기록 실패는 무시 · 잃는 것 없음)


def test_unencodable_path_is_treated_as_absent_like_linux(tmp_path, kit, monkeypatch):
    """R375#4: Linux 는 외톨이 서로게이트 경로를 읽을 때 UnicodeEncodeError 를 낸다(Windows 는 «없음») — 그 조건을 흉내 내 같은 결과를 확인."""
    m = kit[0]
    tgt = tmp_path / "t"
    tgt.mkdir()
    jd = m._txn_root(tgt) / "run1"
    jd.mkdir(parents=True)
    (jd / "journal.jsonl").write_text(json.dumps({"op": "begin", "seq": 1}) + "\n"
                                      + json.dumps({"op": "note", "i": 1, "path": str(tgt / "a") + "\ud800", "absent": True}) + "\n", encoding="utf-8")
    real = Path.read_bytes

    def linux_like(self):
        if "\ud800" in str(self):
            raise UnicodeEncodeError("utf-8", str(self), 0, 1, "surrogates not allowed")
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", linux_like)
    got = m._txn_recover(tgt)
    assert (isinstance(got, str), list(m._txn_root(tgt).iterdir())) == (True, [])


def test_memory_error_in_recover_is_not_swallowed(tmp_path, kit, monkeypatch):
    """116차 C2: 복구 중 MemoryError 는 «그 저널만 보존하고 다음으로» 가 아니라 그대로 올라가고 저널은 남는다"""
    m = kit[0]
    tgt = tmp_path / "t"
    tgt.mkdir()
    jd = m._txn_root(tgt) / "run"
    jd.mkdir(parents=True)
    (jd / "journal.jsonl").write_text('{"op":"begin","seq":1}\n' + json.dumps({"op": "note", "i": 1, "path": str(tgt / "f.txt"), "absent": True}) + "\n", encoding="utf-8")

    def boom(*a, **k):
        raise MemoryError()
    monkeypatch.setattr(m, "_txn_restore", boom)
    with pytest.raises(MemoryError):
        m._txn_recover(tgt)
    assert jd.is_dir()


def test_unreadable_journal_is_kept_with_prior(tmp_path, kit):
    """117차 D1: journal.jsonl 을 읽지 못하면(폴더로 바뀜 등) «기록 없음» 으로 원본 사본째 지우지 않는다 · 빈 폴더는 지움"""
    m = kit[0]
    tgt = tmp_path / "t"
    tgt.mkdir()
    jd = m._txn_root(tgt) / "j1"
    (jd / "journal.jsonl").mkdir(parents=True)
    (jd / "000001.prior").write_bytes(b"ORIG")
    empty = m._txn_root(tgt) / "j0"
    empty.mkdir()
    m._txn_recover(tgt)
    assert ((jd / "000001.prior").is_file(), empty.exists()) == (True, False)


def _lock_rb_tmp(monkeypatch):
    real = os.unlink

    def unlink(p, *a, **k):
        if "kit-merge-rb" in str(p):
            raise PermissionError(13, "locked", str(p))
        return real(p, *a, **k)
    monkeypatch.setattr(os, "unlink", unlink)


def test_restore_conflict_then_tmp_unlink_fail_reports_once(tmp_path, monkeypatch, kit):
    """되돌리기 임시 파일 삭제 실패(공유 잠금)가 «교체 직전 외부 수정 → 보존» 을 덮어 같은 경로가 보존·실패 두 번 나오던 것 → 보존 1번 + 임시 파일 남음 알림"""
    m = kit[0]
    f = tmp_path / "a.txt"
    f.write_bytes(b"post")
    ent = {"i": 0, "post_sha": m._sha(b"post")}
    real_fsync = os.fsync

    def fsync(fd):
        real_fsync(fd)
        f.write_bytes(b"external")
    monkeypatch.setattr(os, "fsync", fsync)
    _lock_rb_tmp(monkeypatch)
    ok, msg = m._txn_restore([(f, b"orig", ent)])
    assert (ok, msg.count(str(f) + " "), "실패" in msg, "임시 파일 남음 1" in msg) == (False, 1, False, True)


def test_restore_replace_fail_keeps_replace_error_name(tmp_path, monkeypatch, kit):
    """교체 실패 + 임시 삭제 실패 → 실패 사유는 교체 쪽 예외 이름 그대로"""
    m = kit[0]
    f = tmp_path / "a.txt"
    f.write_bytes(b"post")
    ent = {"i": 0, "post_sha": m._sha(b"post")}

    def replace(a, b):
        raise IsADirectoryError(21, "replace blocked")
    monkeypatch.setattr(os, "replace", replace)
    _lock_rb_tmp(monkeypatch)
    ok, msg = m._txn_restore([(f, b"orig", ent)])
    assert (ok, "IsADirectoryError" in msg, "PermissionError" in msg) == (False, True, False)
