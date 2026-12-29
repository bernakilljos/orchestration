"""R375 a79db046 (사용자 «왜 다른 건 개발 안 해»): 독립 개발 실행 보장·작업 기아 방지.
원인 실측: independent_next 는 안내 문장만 내고 실제 배정 기록이 없으며, hold-next 는 횟수 제한 없이 같은 후보를 계속 미룰 수 있었다
(이 세션 hold-next 9회 · 실제 서브에이전트 배정 0 → 보완만 반복). 운영 원장·state 는 건드리지 않는다 (경로 전부 tmp 로 주입)."""
import importlib.util
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "request-ledger.py"


@pytest.fixture()
def rl(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rl_a79d", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    (tmp_path / ".claude" / "config").mkdir(parents=True)
    (tmp_path / ".claude" / "config" / "sandbox-policy.json").write_text(json.dumps({"starvation_hold_max": 2}), encoding="utf-8")
    (tmp_path / ".ai-collab").mkdir()
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "dispatch-log.jsonl")
    monkeypatch.setattr(m, "_auto_file", lambda sid: tmp_path / f"auto-{sid}.json")
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "sess-test-a79d")
    m._real_memory_state, m._real_usage_state = m._memory_state, m._usage_state      # 3분류 함수 자체 시험용
    monkeypatch.setattr(m, "_memory_state", lambda: "normal")
    monkeypatch.setattr(m, "_usage_state", lambda: "normal")
    _res(m, monkeypatch, "high")     # 이 파일의 «부하·자원» 보류 사유 = 실제로 자원이 높은 상황 (12-22 실측 대조 · 기대값 그대로)
    return m


def _res(m, monkeypatch, state):
    """자원 실측 주입 — 12-22 R375: 보류 사유의 자원(CPU·메모리·사용량) 주장은 실측과 대조된다 (request-ledger._hold_measure_*).
    시험이 실제 PC 부하에 좌우되지 않게 측정을 주입 · 계약 의미(실제로 자원이 높으면 보류 유지)는 그대로."""
    for k in ("usage", "memory", "cpu", "disk"):   # 12-29: 디스크가 빠져 여유 10GB 근처 PC 에서 결과가 바뀜
        monkeypatch.setattr(m, f"_hold_measure_{k}", lambda k=k: {"state": state, "text": f"{k} {state} (주입)"})


def _tok(rl, cid):
    """가장 최근 그 후보 start 의 generation token (dispatch-start 출력과 같은 값)."""
    g = ""
    for ln in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines():
        e = json.loads(ln)
        if e.get("cid") == cid and e.get("event") == "start":
            g = e.get("gen") or ""
    return g


def test_hold_cap_forces_dispatch_or_blocked(rl):
    cid = "R375@aaaaaaaaaaaaaaaa"
    assert rl.cmd_hold_next(cid, "게이트 부하 간섭 사유") == 0
    assert rl.cmd_hold_next(cid, "게이트 부하 간섭 사유") == 0
    assert rl.cmd_hold_next(cid, "게이트 부하 간섭 사유") == 3                   # 세 번째 보류 = 기아 방지 거부
    assert rl.cmd_hold_next(cid, "사용자 결정 필요 · 재평가: 사용자 답변 뒤", blocked=True) == 0   # 명시 BLOCKED 는 허용
    ev = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()]
    assert [e["event"] for e in ev] == ["hold", "hold", "blocked"]


def test_dispatch_start_dedup_beat_end(rl):
    cid = "R375@bbbbbbbbbbbbbbbb"
    assert rl.cmd_dispatch("start", cid, agent="") == 2                          # 실행 주체 없음 = 거부
    assert rl.cmd_dispatch("start", cid, agent="subagent:fuzz", lane="dev") == 0
    assert rl.cmd_dispatch("start", cid, agent="subagent:other") == 3            # 중복 배정 거부
    assert rl.cmd_dispatch("beat", cid) == 2                                     # 735d8a39-1: token 필수
    assert rl.cmd_dispatch("beat", cid, token=_tok(rl, cid)) == 0
    assert cid in rl.dispatch_running()
    assert rl.cmd_dispatch("end", cid, result="done", evidence="짧음") == 2        # 근거 8자 미만 거부
    tk = _tok(rl, cid)
    assert rl.cmd_dispatch("end", cid, result="done", evidence="시험 12 pass · 증거 문서", token=tk) == 0
    assert cid not in rl.dispatch_running()
    assert rl.cmd_dispatch("beat", cid, token=tk) == 3                           # 끝난 배정에 heartbeat 거부


def test_expired_dispatch_is_not_running_and_can_restart(rl):
    cid = "R375@cccccccccccccccc"
    old = (datetime.now(timezone.utc) - timedelta(minutes=rl.BG_MAX_MIN + 5)).isoformat(timespec="seconds")
    rl.DISPATCH_LOG.write_text(json.dumps({"at": old, "event": "start", "cid": cid, "agent": "x"}) + "\n{broken\n", encoding="utf-8")
    assert cid not in rl.dispatch_running()                                      # 만료 = 복구 대상 · 깨진 줄은 건너뜀
    assert rl.cmd_dispatch("start", cid, agent="subagent:retry") == 4            # 331d576a-1: 손상 줄 = 열린 배정 UNKNOWN → 신규 거부
    rl.DISPATCH_LOG.write_text(json.dumps({"at": old, "event": "start", "cid": cid, "agent": "x"}) + "\n", encoding="utf-8")
    assert rl.cmd_dispatch("start", cid, agent="subagent:retry") == 0            # 만료 = 재배정 가능


def test_lanes_counts_and_waits(rl, tmp_path):
    now = datetime.now(timezone.utc)
    keys = ["1111111111111111", "2222222222222222", "3333333333333333"]
    st = {"runnable": [{"id": f"R375@{k}"} for k in keys],
          "review_items_seen": {k: {"first_at": (now - timedelta(hours=h)).isoformat(), "owner": "claude"} for k, h in zip(keys, (1, 5, 30))}}
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    rl.cmd_dispatch("start", f"R375@{keys[0]}", agent="subagent:a")
    rl.cmd_hold_next(f"R375@{keys[1]}", "자원 간섭 사유 기록")
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        assert rl.cmd_lanes() == 0
    out = json.loads(buf.getvalue())
    assert out["counts"] == {"running": 1, "review_wait": 0, "blocked": 0, "held": 1, "runnable": 1}
    assert out["runnable_wait_hours"]["n"] == 1 and out["runnable_wait_hours"]["max"] >= 29


def test_independent_next_skips_running_dispatch(rl, tmp_path, monkeypatch):
    """이미 배정·실행 중인 후보는 다시 안내하지 않는다 (중복 배정 방지)."""
    keys = ["4444444444444444", "5555555555555555"]
    st = {"runnable": [{"id": f"R375@{k}", "text": f"작업 {k[:4]}"} for k in keys]}
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    monkeypatch.setattr(rl, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    rl.cmd_dispatch("start", f"R375@{keys[0]}", agent="subagent:a")
    payload = {"session_id": "sess-test-a79d", "hook_event_name": "Stop",
               "background_tasks": [{"status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]}
    msg = rl.independent_next(payload, data={"requests": []})
    assert keys[1][:4] in msg and f"R375@{keys[0]}" not in msg


# ---- 4de34d67 폐루프 반례 (1·2·3·6) ----

def _st_claim(cid, sid_other, at):
    return {"claims": {cid: at}, "claim_owner": {cid: {"sid": sid_other, "at": at, "file": ""}}}


def test_4de3_1_finished_dispatch_releases_claim(rl):
    cid = "R375@dddddddddddddddd"
    at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    st = _st_claim(cid, "other-session-xyz", at)
    assert rl._claimed_by_other(st, cid, "sess-test-a79d") is True           # 최근 claim = 다른 세션 소유
    rl.cmd_dispatch("start", cid, agent="subagent:x")
    rl.cmd_dispatch("end", cid, result="done", evidence="끝난 작업 근거 기록")
    assert rl._claimed_by_other(st, cid, "sess-test-a79d") is True           # 331d576a-2: 다른 세션의 end 는 남의 claim 해제 X


def test_4de3_1_owner_end_releases_claim(rl, monkeypatch):
    cid = "R375@dddddddddddddd01"
    at = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat(timespec="seconds")
    st = _st_claim(cid, "other-session-xyz", at)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "other-session-xyz")      # claim 소유 세션이 시작·종료
    assert rl.cmd_dispatch("start", cid, agent="subagent:x") == 0
    assert rl.cmd_dispatch("end", cid, result="done", evidence="끝난 작업 근거 기록", token=_tok(rl, cid)) == 0
    assert rl._claimed_by_other(st, cid, "sess-test-a79d") is False          # 소유자의 같은 generation 종료 = 후보 복귀


def test_4de3_1_lookup_failure_keeps_ownership(rl, monkeypatch):
    cid = "R375@eeeeeeeeeeeeeeee"
    old = (datetime.now(timezone.utc) - timedelta(hours=7)).isoformat(timespec="seconds")
    st = _st_claim(cid, "other-session-xyz", old)

    class _Boom:
        def last_edit_at(self, *a):
            raise OSError("조회 실패")
    monkeypatch.setattr(rl, "_vcs", lambda: _Boom())
    assert rl._claimed_by_other(st, cid, "sess-test-a79d") is True           # 불확실 = 강제 인수 X (종전 False)


@pytest.mark.parametrize("level,expect", [("blocked", "blocked"), ("normal", "normal"), ("constrained", "normal"),
                                          ("unknown", "unknown"), ("", "unknown"), ("weird", "unknown")])
def test_4de3_2_memory_tri_state(rl, monkeypatch, level, expect):
    import types
    fake = types.SimpleNamespace(memory_admission=lambda: {"level": level})
    monkeypatch.setitem(sys.modules, "repair_sandbox", fake)
    assert rl._real_memory_state() == expect


def test_4de3_2_memory_exception_is_unknown(rl, monkeypatch):
    import types

    def boom():
        raise RuntimeError("x")
    monkeypatch.setitem(sys.modules, "repair_sandbox", types.SimpleNamespace(memory_admission=boom))
    assert rl._real_memory_state() == "unknown" and rl._memory_blocked() is False


def test_4de3_3_usage_stale_or_error_is_unknown(rl, monkeypatch, tmp_path):
    import os as _os
    import types
    cache = tmp_path / "rate.json"
    cache.write_text("{}", encoding="utf-8")
    old = cache.stat().st_mtime - (rl.BG_MAX_MIN + 10) * 60
    _os.utime(cache, (old, old))
    fake = types.SimpleNamespace(RATE_CACHE=cache, read_usage=lambda: {}, level_of=lambda u: (2, ""))
    monkeypatch.setitem(sys.modules, "usage_offload", fake)
    assert rl._real_usage_state() == "unknown"                                    # 오래된 캐시 = 여유 아님 (종전 False=여유)
    _os.utime(cache, None)
    assert rl._real_usage_state() == "exhausted"
    fake.level_of = lambda u: (_ for _ in ()).throw(ValueError("bad"))
    assert rl._real_usage_state() == "unknown"


def test_4de3_2_unknown_resources_restrict_guidance(rl, tmp_path, monkeypatch):
    st = {"runnable": [{"id": "R375@6666666666666666", "text": "작업 6666"}]}
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    monkeypatch.setattr(rl, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(rl, "_memory_state", lambda: "unknown")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    payload = {"session_id": "sess-test-a79d", "hook_event_name": "Stop",
               "background_tasks": [{"status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]}
    msg = rl.independent_next(payload, data={"requests": []})
    assert "자원 미측정" in msg and "고비용 신규 실행" in msg
    monkeypatch.setattr(rl, "_memory_state", lambda: "blocked")
    assert rl.independent_next(payload, data={"requests": []}) == ""


def test_4de3_6_claim_or_heartbeat_only_is_not_progress(rl, tmp_path, monkeypatch):
    """claim·heartbeat 변경만으로는 진척이 아니다 — GATE_LOOP_MAX 뒤 재촉 멈춤 · 배정 완료(end done)는 진척."""
    st = {"runnable": [{"id": "R375@7777777777777777", "text": "작업 7777"}], "claims": {}}
    sf = tmp_path / ".ai-collab" / "state.json"
    monkeypatch.setattr(rl, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    payload = {"session_id": "sess-test-a79d", "hook_event_name": "Stop", "stop_hook_active": True,
               "background_tasks": [{"status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]}
    outs = []
    for i in range(rl.GATE_LOOP_MAX + 1):
        st["claims"] = {"R375@x": f"2026-12-14T00:00:0{i}+00:00"}               # claim 만 계속 바뀜
        sf.write_text(json.dumps(st), encoding="utf-8")
        outs.append(rl.independent_next(payload, data={"requests": []}))
    assert all(outs[:rl.GATE_LOOP_MAX]) and outs[-1] == ""                    # 종전: claim 변경 = 진척 → 무한 재촉
    rl.cmd_dispatch("start", "R375@8888888888888888", agent="subagent:y")
    rl.cmd_dispatch("end", "R375@8888888888888888", result="done", evidence="산물·시험 통과 근거", token=_tok(rl, "R375@8888888888888888"))
    assert rl.independent_next(payload, data={"requests": []})                # 실제 완료 = 진척 → 다시 안내


def test_done_dispatch_after_last_review_is_review_wait_not_reoffered(rl, tmp_path, monkeypatch):
    """끝난 배정(end done)이 그 요청의 마지막 검토 커밋보다 뒤면 판정 대기 — 다시 안내하지 않음 · 새 검토가 오면 다시 후보.
    실측: 0faec 완료 기록 직후 Stop 안내가 같은 0faec 를 다시 지목."""
    keys = ["9999999999999999", "aaaabbbbccccdddd"]
    st = {"runnable": [{"id": f"R375@{k}", "text": f"작업 {k[:4]}"} for k in keys]}
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    monkeypatch.setattr(rl, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    monkeypatch.setattr(rl, "_memory_state", lambda: "normal")
    monkeypatch.setattr(rl, "_usage_state", lambda: "normal")
    rl.cmd_dispatch("start", f"R375@{keys[0]}", agent="main")
    rl.cmd_dispatch("end", f"R375@{keys[0]}", result="done", evidence="실측 증거 게시 완료", token=_tok(rl, f"R375@{keys[0]}"))
    review_ts = {"v": datetime.now(timezone.utc).timestamp() - 3600}
    monkeypatch.setattr(rl, "_review_commit_ts", lambda rid, key="": review_ts["v"])
    payload = {"session_id": "sess-test-a79d", "hook_event_name": "Stop",
               "background_tasks": [{"status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]}
    msg = rl.independent_next(payload, data={"requests": []})
    assert f"R375@{keys[0]}" not in msg and keys[1][:4] in msg
    review_ts["v"] = datetime.now(timezone.utc).timestamp() + 60          # 새 검토 도착 = 다시 후보
    assert f"R375@{keys[0]}" not in rl.dispatch_review_wait()


# ---- 331d576a 판정 1·6 반례 ----

def _start_worker(args):
    path, log, cid, i, q, sid = args
    import importlib.util as iu
    import os
    # T11(12-17) CI 실측 (Linux 3.14 에서만 전원 rc 2 «세션 ID 없음»): 3.14 부터 POSIX 기본 시작 방식이 forkserver —
    #   일꾼은 먼저 떠 있던 forkserver 의 환경을 물려받아 fixture 가 넣은 세션 ID 가 없다 (spawn·fork 는 부모 환경 그대로).
    #   시작 방식에 기대지 않게 세션 ID 를 인자로 넘겨 일꾼 안에서 설정
    os.environ["CLAUDE_CODE_SESSION_ID"] = sid
    spec = iu.spec_from_file_location(f"rl_p{i}", path)
    m = iu.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.DISPATCH_LOG = Path(log)
    q.wait()
    return m.cmd_dispatch("start", cid, agent=f"proc{i}", lane="read")   # 자식 프로세스는 실제 자원 판정 → admission 무관 lane


def test_concurrent_start_only_one_wins(rl, tmp_path):
    """실제 동시 프로세스 barrier — 확인→기록이 원자적이면 rc 0 은 정확히 1개, 나머지 3 (중복 배정)."""
    from multiprocessing import get_context
    mp = get_context("spawn")      # Windows 기본과 같게 — 3.14 Linux 기본 forkserver 는 명령 인자가 길면 BrokenPipeError (3.14.4 NEWS)
    cid = "R375@c0c0c0c0c0c0c0c0"
    with mp.Manager() as mgr:
        bar = mgr.Barrier(6)
        with mp.Pool(6) as pool:
            rcs = pool.map(_start_worker, [(str(SCRIPT), str(rl.DISPATCH_LOG), cid, i, bar, "sess-test-a79d")
                                           for i in range(6)])
    assert sorted(rcs) == [0, 3, 3, 3, 3, 3], rcs
    starts = [json.loads(x) for x in rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()]
    assert len(starts) == 1 and starts[0]["gen"]


def test_stale_and_foreign_end_rejected_token_allows(rl, monkeypatch):
    cid = "R375@5ta1e5ta1e5ta1e0"
    assert rl.cmd_dispatch("end", cid, result="done", evidence="열린 배정 없는 늦은 end") == 3      # stale end
    assert rl.cmd_dispatch("start", cid, agent="main") == 0
    gen = json.loads(rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()[-1])["gen"]
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "intruder-session")
    assert rl.cmd_dispatch("beat", cid) == 2                                      # token 없음 = 거부
    assert rl.cmd_dispatch("end", cid, result="done", evidence="다른 세션 종료 시도") == 2
    assert rl.cmd_dispatch("end", cid, result="done", evidence="token 으로 인수 종료", token=gen) == 0
    assert rl.cmd_dispatch("end", cid, result="done", evidence="중복 end 시도 기록") == 3              # 이미 끝남


def test_append_failure_returns_nonzero(rl, monkeypatch):
    monkeypatch.setattr(rl, "_dispatch_append", lambda ev: False)
    assert rl.cmd_dispatch("start", "R375@fa11fa11fa11fa11", agent="main") == 1


def test_done_count_counts_unique_valid_ends_only(rl):
    ev = [{"event": "start", "cid": "R1@a", "gen": "g1", "sid": "s"},
          {"event": "end", "cid": "R1@a", "gen": "g1", "sid": "s", "result": "done"},
          {"event": "end", "cid": "R1@a", "gen": "g1", "sid": "s", "result": "done"},      # 중복
          {"event": "end", "cid": "R1@a", "gen": "g1", "sid": "x", "result": "done"},      # 무권한
          {"event": "end", "cid": "R1@b", "gen": "", "sid": "s", "result": "done"},        # start 없는 stale
          {"event": "end", "cid": "R1@c", "gen": "zz", "sid": "s", "result": "done"}]      # 모르는 generation
    assert rl._valid_done_count(ev) == 1


@pytest.mark.parametrize("ms,us", [("unknown", "normal"), ("blocked", "normal"), ("normal", "unknown"), ("normal", "exhausted")])
def test_start_admission_blocks_costly_on_unknown(rl, monkeypatch, ms, us):
    """331d576a-3: UNKNOWN·blocked·exhausted = 실제 dispatch-start 거부(rc 5) · 읽기 lane 은 허용."""
    monkeypatch.setattr(rl, "_memory_state", lambda: ms)
    monkeypatch.setattr(rl, "_usage_state", lambda: us)
    assert rl.cmd_dispatch("start", "R375@adad1ss10nadad00", agent="subagent:x") == 5
    assert rl.cmd_dispatch("start", "R375@adad1ss10nadad00", agent="main", lane="read") == 0


def test_hold_count_survives_independent_next_rewrite(rl, tmp_path):
    """사용자 실측 결함: independent_next 가 상태 파일을 mark·count·held 만으로 다시 써 hold_count 유실 → 보류 상한 우회."""
    cid = "R375@h01dc0un7h01dc0"
    st = {"runnable": [{"id": cid, "text": "보류 대상"}, {"id": "R375@0th3r0th3r0th3r", "text": "다른 작업"}]}
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    rl.LEDGER = tmp_path / ".claude" / "state" / "request-ledger.json"
    assert rl.cmd_hold_next(cid, "게이트 부하 간섭 사유") == 0
    assert rl.cmd_hold_next(cid, "게이트 부하 간섭 사유") == 0
    payload = {"session_id": "sess-test-a79d", "hook_event_name": "Stop",
               "background_tasks": [{"status": "running", "command": "python -X utf8 .claude/scripts/gate-isolated.py"}]}
    rl.independent_next(payload, data={"requests": []})
    assert (rl._auto_read("sess-test-a79d").get("hold_count") or {}).get(cid) == 2
    assert rl.cmd_hold_next(cid, "게이트 부하 간섭 사유") == 3                  # 상한 유지 (종전: 유실 → 다시 허용)


# ---- 65deb937 재판정 반례 (1·2·6) ----

def _gen_of(rl):
    return json.loads(rl.DISPATCH_LOG.read_text(encoding="utf-8").splitlines()[-1])["gen"]


def test_65de_1_wrong_token_rejected_even_same_session(rl):
    cid = "R375@65de000000000001"
    assert rl.cmd_dispatch("start", cid, agent="main") == 0
    assert rl.cmd_dispatch("end", cid, result="done", evidence="잘못된 token 종료 시도", token="deadbeef0000") == 3


def test_65de_1_late_end_of_old_generation_cannot_close_new(rl, monkeypatch):
    """재배정(만료 뒤 새 generation) 뒤 옛 token 의 늦은 end 거부."""
    cid = "R375@65de000000000002"
    old = (datetime.now(timezone.utc) - timedelta(minutes=rl.BG_MAX_MIN + 5)).isoformat(timespec="seconds")
    rl.DISPATCH_LOG.write_text(json.dumps({"at": old, "event": "start", "cid": cid, "agent": "x", "gen": "oldgen000001",
                                           "sid": "sess-test-a79d"}) + "\n", encoding="utf-8")
    assert rl.cmd_dispatch("start", cid, agent="main") == 0                       # 만료 → 새 generation
    assert rl.cmd_dispatch("end", cid, result="done", evidence="옛 generation 늦은 end", token="oldgen000001") == 3


def test_65de_1_empty_session_not_owner(rl, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "")
    assert rl.cmd_dispatch("start", "R375@65de000000000003", agent="main") == 2   # 소유 세션 모르는 배정 거부
    cid = "R375@65de000000000004"
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rl.DISPATCH_LOG.write_text(json.dumps({"at": now, "event": "start", "cid": cid, "agent": "x", "gen": "g00000000004",
                                           "sid": ""}) + "\n", encoding="utf-8")
    assert rl.cmd_dispatch("end", cid, result="done", evidence="빈 sid 끼리 소유 주장") == 2


def test_65de_6_replay_first_terminal_only():
    import importlib.util as iu
    spec = iu.spec_from_file_location("rl_65de6", SCRIPT)
    m = iu.module_from_spec(spec)
    spec.loader.exec_module(m)
    ev = [{"event": "start", "cid": "a", "gen": "g1", "sid": "s"},
          {"event": "end", "cid": "a", "gen": "g1", "sid": "s", "result": "failed"},
          {"event": "end", "cid": "a", "gen": "g1", "sid": "s", "result": "done"},        # failed 뒤 done = X
          {"event": "start", "cid": "b", "gen": "g2", "sid": "s"},
          {"event": "start", "cid": "b", "gen": "g3", "sid": "s"},                         # 새 generation
          {"event": "end", "cid": "b", "gen": "g2", "sid": "s", "result": "done"},        # 옛 generation done = X
          {"event": "end", "cid": "b", "gen": "g3", "sid": "other", "result": "done", "by_token": True},   # token 위임 = O
          {"event": "start", "cid": "c", "gen": "g4", "sid": "s"},
          {"event": "end", "cid": "c", "gen": "g4", "sid": "other", "result": "done"}]   # 무권한 = X
    assert m._valid_done_count(ev) == 1


def test_65de_2_same_second_claim_not_released_and_token_end_releases(rl, monkeypatch):
    cid = "R375@65de000000000005"
    at = datetime.now(timezone.utc).replace(microsecond=0)
    st = _st_claim(cid, "owner-sess", at.isoformat())
    rl.DISPATCH_LOG.write_text("\n".join(json.dumps(x) for x in [
        {"at": at.isoformat(), "event": "start", "cid": cid, "gen": "gsame", "sid": "owner-sess"},
        {"at": at.isoformat(), "event": "end", "cid": cid, "gen": "gsame", "sid": "owner-sess", "result": "done"}]) + "\n",
        encoding="utf-8")
    assert rl._claimed_by_other(st, cid, "sess-test-a79d") is True             # 같은 초 = 순서 모름 → 해제 X
    later = (at + timedelta(seconds=2)).isoformat()
    with open(rl.DISPATCH_LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": later, "event": "start", "cid": cid, "gen": "glater", "sid": "owner-sess"}) + "\n")
        fh.write(json.dumps({"at": later, "event": "end", "cid": cid, "gen": "glater", "sid": "helper", "by_token": True,
                             "result": "done"}) + "\n")
    assert rl._claimed_by_other(st, cid, "sess-test-a79d") is False            # token 위임 종료 = 해제


def test_65de_1_review_wait_needs_verdict_line_not_mention(rl, tmp_path):
    """검토 파일에 key 가 단순 언급만 되면 판정 시각 아님 · 판정어와 함께 든 줄을 넣은 커밋만 · git 실패 = UNKNOWN(-1)."""
    import subprocess as sp
    repo = tmp_path / "repo"
    (repo / ".ai-collab" / "reviews").mkdir(parents=True)
    g = lambda *a: sp.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True)  # noqa: E731
    g("init", "-q")
    g("config", "user.email", "t@t")
    g("config", "user.name", "t")
    f = repo / ".ai-collab" / "reviews" / "R9.md"
    f.write_text("메모: abcd1234ffff 참고만\n", encoding="utf-8")
    g("add", ".")
    g("commit", "-q", "-m", "mention")
    rl.ROOT = repo
    assert rl._review_commit_ts("R9", "abcd1234ffff0000") == 0                  # 언급만 = 판정 없음
    f.write_text(f.read_text(encoding="utf-8") + "1. abcd1234 changes_requested: 보완\n", encoding="utf-8")
    g("commit", "-qam", "verdict")
    assert rl._review_commit_ts("R9", "abcd1234ffff0000") > 0
    rl.ROOT = tmp_path / "not-a-repo"
    assert rl._review_commit_ts("R9", "abcd1234ffff0000") == -1                 # 조회 실패 = UNKNOWN


def test_request_item_done_waits_first_review(rl, monkeypatch):
    """aa1fc0d9: 요청 하위 항목(R791#1) 배정 완료 뒤 검토 파일이 없으면 첫 판정 대기 · 검토 조회 실패(-1)는 숨기지 않음."""
    assert rl.cmd_dispatch("start", "R791#1", agent="main") == 0
    assert rl.cmd_dispatch("end", "R791#1", result="done", evidence="Q01 산출물 게시 근거", token=_tok(rl, "R791#1")) == 0
    monkeypatch.setattr(rl, "_review_commit_ts", lambda rid, key="": 0.0)
    assert "R791#1" in rl.dispatch_review_wait()
    monkeypatch.setattr(rl, "_review_commit_ts", lambda rid, key="": -1.0)
    assert "R791#1" not in rl.dispatch_review_wait()


def test_735d_1_same_session_late_end_without_token_cannot_close_new_generation(rl):
    """735d8a39-1: 같은 세션이 재배정(새 generation) 뒤 token 없이 늦은 end → 거부 (종전: 같은 sid 면 통과해 새 배정을 닫음)."""
    cid = "R375@735d000000000001"
    old = (datetime.now(timezone.utc) - timedelta(minutes=rl.BG_MAX_MIN + 5)).isoformat()
    rl.DISPATCH_LOG.write_text(json.dumps({"at": old, "event": "start", "cid": cid, "gen": "g-old", "sid": "sess-test-a79d"}) + "\n",
                               encoding="utf-8")
    assert rl.cmd_dispatch("start", cid, agent="main") == 0                       # 새 generation
    assert rl.cmd_dispatch("end", cid, result="done", evidence="옛 작업의 늦은 종료 시도") == 2
    assert rl.cmd_dispatch("end", cid, result="done", evidence="옛 token 늦은 종료 시도", token="g-old") == 3
    assert cid in rl.dispatch_running()                                           # 새 배정은 열린 채


def test_735d_2_same_second_order_by_microseconds(rl):
    """735d8a39-2: 기록 시각이 마이크로초라 같은 초 안의 claim → start 순서도 구분 · 정상 claim/start 해제 가능."""
    cid = "R375@735d000000000002"
    at = datetime.now(timezone.utc).replace(microsecond=100)
    st = _st_claim(cid, "owner-sess", at.isoformat())
    later = at.replace(microsecond=900).isoformat()
    rl.DISPATCH_LOG.write_text("\n".join(json.dumps(x) for x in [
        {"at": later, "event": "start", "cid": cid, "gen": "gs", "sid": "owner-sess"},
        {"at": later, "event": "end", "cid": cid, "gen": "gs", "sid": "owner-sess", "by_token": False, "result": "done"}]) + "\n",
        encoding="utf-8")
    assert rl._claimed_by_other(st, cid, "sess-test-a79d") is False
    assert "." in json.loads(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="microseconds")}))["at"]


def test_735d_1_review_unknown_reported_in_lanes(rl, tmp_path, monkeypatch, capsys):
    cid = "R375@735d000000000003"
    (tmp_path / ".ai-collab" / "state.json").write_text(json.dumps({"runnable": [{"id": cid}]}), encoding="utf-8")
    assert rl.cmd_dispatch("start", cid, agent="main") == 0
    assert rl.cmd_dispatch("end", cid, result="done", evidence="끝난 작업 근거 기록", token=_tok(rl, cid)) == 0
    monkeypatch.setattr(rl, "_review_commit_ts", lambda rid, key="": -1.0)
    monkeypatch.setattr(rl, "_candidate_open", lambda st, c: True, raising=False)
    capsys.readouterr()
    rl.cmd_lanes()
    out = json.loads(capsys.readouterr().out)
    assert out["review_unknown"] == [cid] and cid in out["lanes"]["runnable"]   # 숨기지 않고 후보 유지 + UNKNOWN 명시


# ── 12-22 R375: 자원 주장 실측 대조 · --blocked 재차단 상한 (대조 케이스) ──
def test_hold_resource_claim_refused_when_measured_low(rl, monkeypatch):
    """같은 사유라도 실측이 낮으면 보류 거부 (rc 4 · 기록 없음) — 높음 주입일 때만 위 시험들의 보류가 성립."""
    _res(rl, monkeypatch, "low")
    cid = "R375@10w10w10w10w10w1"
    assert rl.cmd_hold_next(cid, "게이트 부하 간섭 사유") == 4
    assert rl.cmd_hold_next(cid, "자원 간섭 사유 기록") == 4
    assert cid not in (rl._auto_read("sess-test-a79d").get("held") or {})


def test_blocked_recap_needs_hard_constraint(rl, monkeypatch):
    """T9 (같은 후보 최대 58회 재차단 실측): 보류+차단 합계가 starvation_hold_max × 2 를 넘으면 --blocked 도 거부 (rc 3) —
    승인·외부/사용자 결정·실측으로 받쳐진 자원 제약만 허용. 상한 이내의 명시 BLOCKED 는 종전대로."""
    cid = "R375@b10ckb10ckb10ckb"
    # 12-24 «설계 100개 점검» 2번: 승인 번호·다른 세션·선행 R번호는 실제 기록과 대조 → 유효 사례는 그 기록을 주입
    monkeypatch.setattr(rl, "_hold_waiting_approval_ids", lambda: {"appr-1234", "appr-1234abcd"}, raising=False)
    monkeypatch.setattr(rl, "_hold_other_session_dispatches", lambda: [{"sid": "other", "cid": "R375@x", "files": [".claude/scripts/request-ledger.py"]}], raising=False)
    monkeypatch.setattr(rl, "_hold_open_refs", lambda refs: set(refs), raising=False)
    dep = "선행 의존: R1128 앞 작업 결과 파일이 필요함 · 재평가: 앞 작업 완료 뒤"
    assert rl.cmd_hold_next(cid, dep) == 0
    assert rl.cmd_hold_next(cid, dep) == 0
    assert rl.cmd_hold_next(cid, dep, blocked=True) == 0          # 3회째 · 상한(2×2) 이내 = 명시 BLOCKED 허용
    assert rl.cmd_hold_next(cid, dep, blocked=True) == 0          # 4회째
    assert rl.cmd_hold_next(cid, dep, blocked=True) == 3          # 5회째 = 재차단 상한 → 실제 배정 요구
    assert rl.cmd_hold_next(cid, "실측 조건: spawn p95 전후 비교는 조용한 구간 필요 · 개발 단계 완료: 측정 스크립트", blocked=True) == 3
    assert rl.cmd_hold_next(cid, "사용자 결정 필요 · 재평가: 사용자 답변 뒤", blocked=True) == 0      # 사용자 결정 = 허용
    assert rl.cmd_hold_next(cid, "승인: 유료 호출 비용 승인 대기", blocked=True) == 0                   # 승인 = 허용
    assert rl.cmd_hold_next(cid, "자원(메모리): 물리 RAM 86%", blocked=True) == 0                       # 실측 높음 = 허용
    _res(rl, monkeypatch, "low")
    assert rl.cmd_hold_next(cid, "자원(메모리): 물리 RAM 86%", blocked=True) == 4                       # 실측 낮음 = 사유 자체가 무효
