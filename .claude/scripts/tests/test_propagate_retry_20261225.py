"""12-25 전파 재시도 경로 — 건너뛴·밀린 전파가 git pull 없이도 다시 시도되는지 (반례 12건 · 설계
.ai-collab/evidence/R375/propagation_retry_design5_20261225.md 수정안).

결함 [확인]: merge-to-target 은 skipped 를 «재시도 가능» 으로 남기지만 다시 부르는 곳이 post-merge(git pull) 뿐이라
pull 없는 PC 에서 12-23 16:19 뒤 전파 0회 · 84커밋 밀림. 고치기 전 판에는 _retry_decision·_retry_pending 이 없어 전부 실패.
실행은 가짜 spawn 으로 바꿔 운영 대상 쓰기 0.
"""
import importlib.util
import json
import os
from pathlib import Path

import pytest

SRC = Path(os.environ.get("MTT_SRC") or Path(__file__).resolve().parents[1] / "merge-to-target.py")
TIP = "a" * 40
OLD = "b" * 40
NOW = 1_800_000_000.0
T1, T2 = r"C:\IFRS_PJT", r"C:\ICMAI_PJT"


def _load():
    spec = importlib.util.spec_from_file_location("mtt_retry_under_test", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def m():
    return _load()


def _runs(*rows):
    return [json.dumps({"at": "2026-12-25T00:00:00", "head": h, "target": t, "status": s}) for t, h, s in rows]


def dec(m, runs, state=None, running_alive=False, tip=TIP, targets=(T1, T2), minutes=30):
    return m._retry_decision(list(targets), runs, tip, state, running_alive, NOW, minutes)[0]


def test_1_behind_and_no_recent_try_runs(m):
    assert dec(m, _runs((T1, OLD, "ok"), (T2, OLD, "ok"))) is True


def test_2_all_targets_at_tip_does_nothing(m):
    assert dec(m, _runs((T1, TIP, "ok"), (T2, TIP, "ok"))) is False


def test_3_recent_try_same_pin_within_interval_waits(m):
    st = {"pin": TIP, "at": NOW - 10 * 60, "fails": 0}
    assert dec(m, _runs((T1, OLD, "ok")), state=st) is False


def test_4_broken_runs_line_ignored_no_exception(m):
    lines = _runs((T1, TIP, "ok"), (T2, TIP, "ok")) + ['{"at": "2026-12-25', "not json"]
    assert dec(m, lines) is False


def test_7_last_ok_but_behind_tip_runs(m):
    # 원안 결함: 마지막 기록이 ok 면 재시도 안 함 → pull 없는 PC 에서 다시 밀림
    assert dec(m, _runs((T1, TIP, "ok"), (T2, OLD, "ok"))) is True


def test_7b_skipped_after_ok_uses_last_ok_head(m):
    assert dec(m, _runs((T1, TIP, "ok"), (T1, TIP, "skipped"), (T2, TIP, "ok"))) is False
    assert dec(m, _runs((T1, OLD, "ok"), (T1, TIP, "skipped"), (T2, TIP, "ok"))) is True


def test_8_tip_unknown_does_nothing(m):
    assert dec(m, _runs((T1, OLD, "ok")), tip="") is False


def test_9_running_alive_does_nothing(m):
    assert dec(m, _runs((T1, OLD, "ok")), running_alive=True) is False


def test_10_repeated_failure_same_pin_backs_off(m):
    st = {"pin": TIP, "at": NOW - 40 * 60, "fails": 1}     # 2회째 → 60분 간격
    assert dec(m, _runs((T1, OLD, "ok")), state=st) is False
    st = {"pin": TIP, "at": NOW - 61 * 60, "fails": 1}
    assert dec(m, _runs((T1, OLD, "ok")), state=st) is True


def test_10b_new_pin_resets_backoff(m):
    st = {"pin": OLD, "at": NOW - 5 * 60, "fails": 4}
    assert dec(m, _runs((T1, OLD, "ok")), state=st) is True


def test_11_disabled_by_zero(m):
    assert dec(m, _runs((T1, OLD, "ok")), minutes=0) is False


def test_6_no_targets_does_nothing(m):
    assert dec(m, _runs((T1, OLD, "ok")), targets=()) is False


def test_target_case_and_slash_normalized(m):
    # Windows 는 대소문자·구분자만 다르면 같은 대상 · POSIX 는 다른 폴더라 그 대상의 성공 기록이 아님 → 다시 전파
    assert dec(m, _runs(("c:/ifrs_pjt", TIP, "ok"), (T2, TIP, "ok"))) is (os.name != "nt")


# ── 파일·표식 경로 (_retry_pending) ──

def _root(tmp_path, targets="default", runs=None):
    if targets == "default":                       # 실제 있는 폴더 (대상 폴더 존재 확인을 통과)
        tgt = tmp_path / "tgt"
        tgt.mkdir()
        targets = (str(tgt),)
        runs = runs or _runs((str(tgt), OLD, "ok"))
    st = tmp_path / ".claude" / "state"
    lg = tmp_path / ".claude" / "logs"
    st.mkdir(parents=True)
    lg.mkdir(parents=True)
    if targets is not None:
        (st / "merge-targets.txt").write_text("\n".join(targets) + "\n", encoding="utf-8")
    (lg / "merge-to-target-runs.jsonl").write_text("\n".join(runs or _runs((T1, OLD, "ok"))) + "\n", encoding="utf-8")
    return tmp_path


def _pend(m, root, calls, alive=lambda pid: False, now=NOW, minutes=30):
    def spawn(pin):
        calls.append(pin)
        return 4242
    return m._retry_pending(root, now=now, spawn=spawn, tip_fn=lambda: TIP, alive_fn=alive, min_minutes=minutes)


def test_5_two_calls_within_interval_spawn_once(m, tmp_path):
    root, calls = _root(tmp_path), []
    assert _pend(m, root, calls) == 1
    assert _pend(m, root, calls, alive=lambda pid: False, now=NOW + 60) == 0
    assert calls == [TIP]
    st = json.loads((root / ".claude/state/propagate-retry.json").read_text(encoding="utf-8"))
    assert st == {"pin": TIP, "at": NOW, "fails": 0}


def test_6b_no_targets_file_does_nothing(m, tmp_path):
    root, calls = _root(tmp_path, targets=None), []
    assert _pend(m, root, calls) == 0 and calls == []


def test_4b_broken_state_file_treated_as_missing(m, tmp_path):
    root, calls = _root(tmp_path), []
    (root / ".claude/state/propagate-retry.json").write_text("{broken", encoding="utf-8")
    assert _pend(m, root, calls) == 1


def test_12_dead_running_pid_allows_new_run(m, tmp_path):
    root, calls = _root(tmp_path), []
    (root / ".claude/state/propagate-retry.running.json").write_text(json.dumps({"pid": 999999, "at": NOW - 7200, "pin": TIP}), encoding="utf-8")
    assert _pend(m, root, calls, alive=lambda pid: False) == 1


def test_9b_alive_running_pid_blocks(m, tmp_path):
    root, calls = _root(tmp_path), []
    (root / ".claude/state/propagate-retry.running.json").write_text(json.dumps({"pid": 4242, "at": NOW - 60, "pin": TIP}), encoding="utf-8")
    assert _pend(m, root, calls, alive=lambda pid: pid == 4242) == 0 and calls == []


def test_9c_running_marker_older_than_4h_is_stale_even_if_pid_alive(m, tmp_path):
    root, calls = _root(tmp_path), []
    (root / ".claude/state/propagate-retry.running.json").write_text(json.dumps({"pid": 4242, "at": NOW - 5 * 3600, "pin": TIP}), encoding="utf-8")
    assert _pend(m, root, calls, alive=lambda pid: True) == 1


@pytest.mark.parametrize("start, extra", [("", {}), ("777", {"pstart": "777"})])
def test_running_marker_written_after_spawn(m, tmp_path, monkeypatch, start, extra):
    # 가짜 pid 4242 를 그 PC 의 진짜 프로세스가 쓰고 있으면 시작 시각이 덧붙어 실패했다 (CI 9d58c6c2) → 시작 시각 조회도 가짜로
    monkeypatch.setattr(m, "_pid_start", lambda pid: start)
    root, calls = _root(tmp_path), []
    _pend(m, root, calls)
    r = json.loads((root / ".claude/state/propagate-retry.running.json").read_text(encoding="utf-8"))
    assert r == {"pid": 4242, "at": NOW, "pin": TIP, **extra}


def test_second_attempt_same_pin_increments_fails(m, tmp_path):
    root, calls = _root(tmp_path), []
    _pend(m, root, calls)
    _pend(m, root, calls, now=NOW + 31 * 60)
    st = json.loads((root / ".claude/state/propagate-retry.json").read_text(encoding="utf-8"))
    assert st["fails"] == 1 and len(calls) == 2


def test_spawn_failure_records_attempt_without_running_marker(m, tmp_path):
    root = _root(tmp_path)

    def bad(pin):
        raise OSError("spawn 실패")
    assert m._retry_pending(root, now=NOW, spawn=bad, tip_fn=lambda: TIP, alive_fn=lambda p: False, min_minutes=30) == 0
    assert not (root / ".claude/state/propagate-retry.running.json").exists()
    assert (root / ".claude/state/propagate-retry.json").exists()


def test_13_missing_target_dir_never_triggers(m, tmp_path):
    # 설계 검증 반례: 경로 없는 대상은 _run_all 이 «경로 없음» skipped(retryable False) 로만 남겨 ok 가 영원히 안 생김
    #   → 걸러내지 않으면 30분~8시간마다 끝없이 재시도
    missing = str(tmp_path / "no_such_target")
    root, calls = _root(tmp_path, targets=(missing,), runs=_runs((missing, OLD, "skipped"))), []
    assert _pend(m, root, calls) == 0 and calls == []


def test_14_targets_file_read_same_as_run_all(m, tmp_path):
    # 설계 검증 반례(12:3x): 재시도는 BOM 을 벗기고(_run_all 은 utf-8 그대로 읽어 BOM 붙은 첫 줄 = «경로 없음») 대상으로 셌다
    #   → _run_all 은 그 대상을 영원히 전파 안 하는데 재시도는 «밀림» 으로 보고 끝없이 재시도 · 둘이 같은 규칙으로 읽어야 함
    tgt = tmp_path / "tgt"
    tgt.mkdir()
    root, calls = _root(tmp_path / "r", targets=(str(tgt),), runs=_runs((str(tgt), OLD, "ok"))), []
    (root / ".claude/state/merge-targets.txt").write_bytes(b"\xef\xbb\xbf" + (str(tgt) + "\n").encode("utf-8"))
    assert m._read_targets_lines(root / ".claude/state/merge-targets.txt") == [str(tgt)]   # _run_all 도 같은 정본
    assert _pend(m, root, calls) == 1 and calls == [TIP]


def test_12b_dead_running_marker_removed_even_when_nothing_to_retry(m, tmp_path):
    """12-26 결함 점검 영역4: 재시도할 것이 없으면 끝난 pid 표식이 지워지지 않고 영원히 남았다."""
    root = _root(tmp_path)
    tgt = str(tmp_path / "tgt")
    (root / ".claude/logs/merge-to-target-runs.jsonl").write_text(_runs((tgt, TIP, "ok"))[0] + "\n", encoding="utf-8")
    mk = root / ".claude/state/propagate-retry.running.json"
    mk.write_text(json.dumps({"pid": 999999, "at": NOW - 7200, "pin": TIP}), encoding="utf-8")
    calls = []
    assert _pend(m, root, calls, alive=lambda pid: False) == 0 and calls == []
    assert not mk.exists()


def test_12c_alive_running_marker_kept(m, tmp_path):
    root = _root(tmp_path)
    mk = root / ".claude/state/propagate-retry.running.json"
    mk.write_text(json.dumps({"pid": 4242, "at": NOW - 60, "pin": TIP}), encoding="utf-8")
    _pend(m, root, [], alive=lambda pid: pid == 4242)
    assert mk.exists()


def test_12d_broken_marker_removed(m, tmp_path):
    """37차 D3: 깨진 표식(dict 아님·JSON 손상)은 끝난 것으로 정리."""
    root = _root(tmp_path)
    mk = root / ".claude/state/propagate-retry.running.json"
    for raw in ("[1,2]", "{broken"):
        mk.write_text(raw, encoding="utf-8")
        _pend(m, root, [], alive=lambda pid: True)
        assert not mk.exists() or mk.read_text(encoding="utf-8") != raw


def test_12e_dead_marker_removed_without_targets_file(m, tmp_path):
    """37차 D4: 대상 목록이 없어 일찍 끝나도 끝난 표식은 정리."""
    root = _root(tmp_path, targets=None)
    mk = root / ".claude/state/propagate-retry.running.json"
    mk.write_text(json.dumps({"pid": 999999, "at": NOW - 60, "pin": TIP}), encoding="utf-8")
    assert _pend(m, root, [], alive=lambda pid: False) == 0
    assert not mk.exists()


def test_12f_marker_rewritten_between_read_and_delete_kept(m, tmp_path):
    """37차 D2: 읽은 뒤 다른 판정이 새 표식을 썼으면 지우지 않는다."""
    root = _root(tmp_path)
    mk = root / ".claude/state/propagate-retry.running.json"
    mk.write_text(json.dumps({"pid": 999999, "at": NOW - 60, "pin": TIP}), encoding="utf-8")
    new = json.dumps({"pid": 4242, "at": NOW, "pin": TIP})

    def alive(pid):
        mk.write_text(new, encoding="utf-8")          # 판정 사이에 다른 판정이 새 실행 표식을 씀
        return False
    m._retry_running_alive(mk, NOW, alive)
    assert mk.read_text(encoding="utf-8") == new


def _held(*rows):
    return [json.dumps({"target": t, "head": TIP, "status": "skipped", "held": "volume"}) for t in rows]


def test_disk_hold_waits_for_space_and_not_for_the_backoff(m):
    """디스크 보류를 실패로 세어 여유가 생겨도 최대 8시간 뒤에 전파하던 것 · 5분 안에는 다시 띄우지 않는다 (하한 근처에서 오르내릴 때)."""
    runs = _runs((T1, OLD, "ok"), (T2, OLD, "ok")) + _held(T1, T2)

    def go(space, lines, ago=600):
        st = {"pin": TIP, "at": NOW - ago, "fails": 4}
        return m._retry_decision([T1, T2], lines, TIP, st, False, NOW, 30, lambda t: space)
    mixed = _runs((T1, OLD, "ok"), (T2, TIP, "failed")) + _held(T1)
    assert (go(False, runs), go(True, runs)[0], go(True, runs, 60), go(True, mixed)[0], go(False, mixed)) == (
        (False, "디스크 여유 대기"), True, (False, "디스크 여유 대기"), True, (False, "간격 대기"))


def test_recorded_reason_is_masked(m):
    got = m._mask_reason("[오류] https://user:TOKEN123@host/x 실패\n둘째 줄")
    assert ("TOKEN123" in got, got.startswith("[오류]"), "\n" in got) == (False, True, False)


@pytest.mark.parametrize("rows, bad", [
    ([("A", "ok", 0, None)], False), ([("A", "ok", 0, None), ("A", "skipped", 0, None)], False),      # 같은 커밋 이미 적용 = 정상
    ([("A", "ok", 0, None), ("A", "skipped", 2, "volume")], True), ([("A", "ok", 0, None, "c1"), ("A", "skipped", 2, "volume", "c1")], False),
    ([("A", "ok", 0, None, "c1"), ("A", "skipped", 2, "volume", "c2")], True), (["끊긴 {", ("A", "ok", 0, None)], False), ([("A", "skipped", None, None)], True), ([("A", "skipped", 0, None, "c1", "경로 없음")], True), ([("A", "ok", 0, None), "끊긴 {"], True),
    ([("A", "ok", 0, None), ("A", "failed", 2, None)], True),
    ([("GONE", "failed", 2, None), ("A", "ok", 0, None)], False), ([("GONE", "ok", 0, None)], True)])      # 등록에서 뺀 대상 · 결과를 모르는 대상
def test_deploy_mark_follows_the_last_result_of_registered_targets(tmp_path, rows, bad):
    spec = importlib.util.spec_from_file_location("sl_deploy", Path(__file__).resolve().parents[1] / "statusline_context.py")
    s = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(s)
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    (tmp_path / ".claude" / "state").mkdir()
    (tmp_path / ".claude" / "state" / "merge-targets.txt").write_text("# 설명\nA\n", encoding="utf-8")
    (tmp_path / ".claude" / "logs" / "merge-to-target-runs.jsonl").write_text(
        "".join((x if isinstance(x, str) else json.dumps(dict(zip(("target", "status", "rc", "held", "head", "reason"), x)))) + "\n" for x in rows), encoding="utf-8")
    assert s._deploy_troubled(str(tmp_path)) is bad
    st = tmp_path / ".claude" / "state"                       # 전부 보류해 목록 이름을 나눠 둔 설치: 두 번째 목록의 대상도 본다
    (st / "merge-targets.txt").rename(st / "merge-targets.off1.txt")
    (st / "merge-targets.off2.txt").write_text("NEVER\n", encoding="utf-8")
    assert s._deploy_troubled(str(tmp_path)) is True


@pytest.mark.parametrize("case, bad", [("no_log", False), ("log_unreadable", True), ("list_unreadable", True), ("pushed_out", False)])
def test_deploy_mark_when_the_record_cannot_be_read(tmp_path, case, bad):
    """12-29: 읽지 못한 것을 «정상» 으로 보이던 것 · 다른 대상의 기록에 밀린 결과를 «모름» 으로 보이던 것."""
    spec = importlib.util.spec_from_file_location("sl_deploy2", Path(__file__).resolve().parents[1] / "statusline_context.py")
    s = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(s)
    log, lst = tmp_path / ".claude" / "logs" / "merge-to-target-runs.jsonl", tmp_path / ".claude" / "state" / "merge-targets.txt"
    log.parent.mkdir(parents=True)
    lst.parent.mkdir()
    row = lambda t: json.dumps({"target": t, "status": "ok", "rc": 0, "head": "c1"}) + "\n"
    (lst.mkdir() if case == "list_unreadable" else lst.write_text("A\nB\n", encoding="utf-8"))      # 폴더 = 열 수 없음
    if case == "log_unreadable":
        log.mkdir()
    elif case != "no_log":
        log.write_text(row("A") + row("B") * 600, encoding="utf-8")
    assert s._deploy_troubled(str(tmp_path)) is bad
