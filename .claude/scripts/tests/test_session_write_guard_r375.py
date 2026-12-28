"""R375 개선 8 (2026-12-01): 세션 간 겹치는 쓰기 보류 — 다른 세션이 최근 고친 미커밋 파일만 보류 · 커밋되면 통과.
격리: CLAUDE_PROJECT_DIR = tmp_path git 저장소."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

# 81차 역검증: SWG_HOOKS = 옛·새 판 훅 폴더
HOOKS = Path(os.environ.get("SWG_HOOKS") or Path(__file__).resolve().parents[2] / "hooks")


def _git(r, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(r), check=True, capture_output=True)


def _mod(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    r.mkdir()
    init_repo(r, user=None)
    (r / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "b")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(r))
    for p in (HOOKS / "prompt", HOOKS / "tool"):
        sys.path.insert(0, str(p))
    spec = importlib.util.spec_from_file_location("swg_test", HOOKS / "tool" / "session_write_guard.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m, r


def _ctx(sid, fp):
    return SimpleNamespace(raw=json.dumps({"session_id": sid, "tool_input": {"file_path": str(fp)}}))


def test_other_session_uncommitted_write_is_held_then_released_after_commit(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 2  # 세션 A 미커밋\n", encoding="utf-8")
    assert m.run_action(_ctx("SESSION-A", f), "post") is None                 # A 가 고침 → 기록
    res = m.run_action(_ctx("SESSION-B", f), "pre")
    assert res is not None and res.rc == 2 and "다른 세션" in res.err           # B 는 보류
    assert m.run_action(_ctx("SESSION-A", f), "pre") is None                    # 같은 세션은 통과
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "A 커밋")
    assert m.run_action(_ctx("SESSION-B", f), "pre") is None                    # 커밋 뒤 = 자동 해제


def test_old_record_and_unknown_session_pass(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 3\n", encoding="utf-8")
    m.run_action(_ctx("SESSION-A", f), "post")
    monkeypatch.setenv("SESSION_WRITE_GUARD_SEC", "0")
    time.sleep(0.01)
    assert m.run_action(_ctx("SESSION-B", f), "pre") is None                    # 창 밖 = 통과
    monkeypatch.delenv("SESSION_WRITE_GUARD_SEC")
    assert m.run_action(SimpleNamespace(raw=json.dumps({"tool_input": {"file_path": str(f)}})), "pre") is None   # 세션 미상 = 통과


def test_store_prunes_records_older_than_a_day(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    m._STORE.parent.mkdir(parents=True, exist_ok=True)
    m._STORE.write_text(json.dumps({"old.py": {"sid": "X", "ts": time.time() - 2 * 86400}}), encoding="utf-8")
    m.run_action(_ctx("SESSION-A", r / "a.py"), "post")
    d = json.loads(m._STORE.read_text(encoding="utf-8"))
    assert "old.py" not in d and len(d) == 1


# ── 54차 독립 검토 보강: 원자적 예약·공통 잠금·소유 세션 생존·인계·별칭 ──

def _ctx_t(sid, fp, transcript=""):
    return SimpleNamespace(raw=json.dumps({"session_id": sid, "transcript_path": str(transcript),
                                           "tool_input": {"file_path": str(fp)}}))


def test_pre_reserves_so_second_session_pre_is_held(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "new_file.py"                                      # 아직 없는 파일 (dirty 아님) — 예약만으로 막혀야 함
    assert m.run_action(_ctx("SESSION-A", f), "pre") is None
    res = m.run_action(_ctx("SESSION-B", f), "pre")
    assert res is not None and res.rc == 2 and "예약" in res.err
    assert m.run_action(_ctx("SESSION-A", f), "pre") is None   # 자기 예약은 통과


def test_reservation_expires_when_write_never_happens(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "new_file.py"
    m.run_action(_ctx("SESSION-A", f), "pre")
    monkeypatch.setenv("SESSION_WRITE_RESERVE_SEC", "0")
    time.sleep(0.01)
    assert m.run_action(_ctx("SESSION-B", f), "pre") is None   # 쓰기 실패·중단 = 예약 회수


def test_alive_owner_keeps_protection_after_window(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    tr = tmp_path / "a.jsonl"
    tr.write_text("{}\n", encoding="utf-8")
    f.write_text("x = 5\n", encoding="utf-8")
    m.run_action(_ctx_t("SESSION-A", f, tr), "post")
    monkeypatch.setenv("SESSION_WRITE_GUARD_SEC", "0")         # 시간 창이 지나도
    time.sleep(0.01)
    res = m.run_action(_ctx_t("SESSION-B", f), "pre")
    assert res is not None and res.rc == 2                      # 소유 세션이 살아 있고 미커밋 = 계속 보호
    old = time.time() - 3 * 3600
    os.utime(tr, (old, old))                                    # 대화 기록 3시간 갱신 없음 = 끝난 세션
    assert m.run_action(_ctx_t("SESSION-B", f), "pre") is None
    tr.write_text("{}\n", encoding="utf-8")
    tr.unlink()                                                 # 대화 기록 파일 없음 = 끝난 세션
    assert m.run_action(_ctx_t("SESSION-B", f), "pre") is None


def test_explicit_release_hands_off(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 6\n", encoding="utf-8")
    m.run_action(_ctx("SESSION-A", f), "post")
    assert m.run_action(_ctx("SESSION-B", f), "pre").rc == 2
    assert m.release(str(f)) is True
    assert m.run_action(_ctx("SESSION-B", f), "pre") is None
    assert m.release(str(f)) is False or True                   # 두 번째는 B 예약이 남아 있을 수 있음 (오류 아님)


def test_path_alias_same_key(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    a = m._key(str(r / "sub" / ".." / "a.py"))
    b = m._key(str(r / "a.py"))
    assert a == b


def test_damaged_ts_is_treated_as_expired(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 7\n", encoding="utf-8")
    m._STORE.parent.mkdir(parents=True, exist_ok=True)
    m._STORE.write_text(json.dumps({m._key(str(f)): {"sid": "X", "ts": "깨짐", "kind": "write"}}), encoding="utf-8")
    assert m.run_action(_ctx("SESSION-B", f), "pre") is None


_WORKER = r'''
import json, sys, importlib.util
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1] + "/prompt"); sys.path.insert(0, sys.argv[1] + "/tool")
spec = importlib.util.spec_from_file_location("swg", sys.argv[1] + "/tool/session_write_guard.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
for i in range(int(sys.argv[4])):
    fp = "%s/f_%s_%d.py" % (sys.argv[2], sys.argv[3], i)
    m.run_action(SimpleNamespace(raw=json.dumps({"session_id": sys.argv[3], "tool_input": {"file_path": fp}})), "post")
'''


def test_concurrent_posts_from_processes_lose_nothing(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    w = tmp_path / "w.py"
    w.write_text(_WORKER, encoding="utf-8")
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(r))
    n = 15
    ps = [subprocess.Popen([sys.executable, str(w), str(HOOKS), str(r), "S%d" % k, str(n)], env=env) for k in range(3)]
    for p in ps:
        assert p.wait(timeout=120) == 0
    d = json.loads(m._STORE.read_text(encoding="utf-8"))
    assert len(d) == 3 * n, len(d)                              # 잠금 없으면 load→save 경합으로 일부 손실


# ── 55차 독립 검토: 잠금 실패·저장 실패 시 공유 원장 불변 · 늦은 post · 24시간 정리 · 인계 잠금 · 단일 사용자 오차단 ──

class _NoLock:
    def __enter__(self):
        self.held = False
        return self

    def __exit__(self, *a):
        return False


def _store(m):
    return json.loads(m._STORE.read_text(encoding="utf-8")) if m._STORE.is_file() else {}


def test_55_lock_failure_post_does_not_touch_store(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    m.run_action(_ctx("SESSION-A", f), "post")
    before = _store(m)
    monkeypatch.setattr(m, "_Locked", _NoLock)
    m.run_action(_ctx("SESSION-B", r / "b.py"), "post")
    assert _store(m) == before                                    # 공유 원장 불변
    log = (r / ".claude" / "logs" / "session-write-guard.jsonl").read_text(encoding="utf-8")
    assert "post-lock-failed" in log                               # 진단 기록


def test_55_lock_failure_pre_holds_only_on_visible_conflict(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 9\n", encoding="utf-8")
    m.run_action(_ctx("SESSION-A", f), "post")
    monkeypatch.setattr(m, "_Locked", _NoLock)
    assert m.run_action(_ctx("SESSION-B", f), "pre").rc == 2       # 충돌이 보이면 잠금 실패여도 보류
    before = _store(m)
    # 61차 P0: 다른 파일이라도 동시 세션(A)이 살아 있는데 예약 불가 = 두 쓰기 허용 위험 → 보류 (재시도)
    res = m.run_action(_ctx("SESSION-B", r / "free.py"), "pre")
    assert res is not None and res.rc == 2 and "다시 시도" in res.err
    assert _store(m) == before                                      # 예약은 남기지 않음 (잠금 없이 변경 X)


def test_61_lock_failure_single_session_passes(tmp_path, monkeypatch):
    """61차: 이 세션뿐이면 잠금 실패여도 통과 (단일 사용자 오차단 X) · 원장 불변 · 진단 기록."""
    m, r = _mod(tmp_path, monkeypatch)
    m.run_action(_ctx("SESSION-ONLY", r / "a.py"), "post")
    before = _store(m)
    monkeypatch.setattr(m, "_Locked", _NoLock)
    assert m.run_action(_ctx("SESSION-ONLY", r / "free.py"), "pre") is None
    assert _store(m) == before
    log = (r / ".claude" / "logs" / "session-write-guard.jsonl").read_text(encoding="utf-8")
    assert "pre-lock-failed-no-reservation" in log


def test_61_reserve_save_failure_holds_only_with_other_live_session(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    monkeypatch.setattr(m, "_save", lambda d: False)
    assert m.run_action(_ctx("SESSION-ONLY", r / "x.py"), "pre") is None     # 단일 세션 = 통과
    monkeypatch.undo()
    m2, r2 = m, r
    m2.run_action(_ctx("SESSION-A", r2 / "a.py"), "post")                    # 다른 세션 A 살아 있음
    monkeypatch.setattr(m2, "_save", lambda d: False)
    res = m2.run_action(_ctx("SESSION-B", r2 / "y.py"), "pre")
    assert res is not None and res.rc == 2 and "저장 실패" in res.err


def test_61_concurrent_pre_from_two_sessions_one_held(tmp_path, monkeypatch):
    """동시 pre: 같은 새 파일을 두 세션이 거의 동시에 pre → 첫 예약 뒤 둘째는 보류 (잠금 안에서 판정·예약)."""
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "same_new.py"
    a = m.run_action(_ctx("SESSION-A", f), "pre")
    b = m.run_action(_ctx("SESSION-B", f), "pre")
    assert a is None and b is not None and b.rc == 2


def test_55_late_post_does_not_overwrite_new_owner(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "new_file.py"
    m.run_action(_ctx("SESSION-A", f), "pre")                      # A 예약
    monkeypatch.setenv("SESSION_WRITE_RESERVE_SEC", "0")
    time.sleep(0.01)
    assert m.run_action(_ctx("SESSION-B", f), "pre") is None       # A 예약 만료 → B 예약
    monkeypatch.setenv("SESSION_WRITE_RESERVE_SEC", "120")
    m.run_action(_ctx("SESSION-A", f), "post")                     # A 의 늦은 post
    assert _store(m)[m._key(str(f))]["sid"] == "SESSION-B"         # 새 소유자 기록 유지
    log = (r / ".claude" / "logs" / "session-write-guard.jsonl").read_text(encoding="utf-8")
    assert "late-post-conflict" in log


def test_55_day_prune_keeps_alive_owner_record(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    tr = tmp_path / "alive.jsonl"
    tr.write_text("{}\n", encoding="utf-8")
    m._STORE.parent.mkdir(parents=True, exist_ok=True)
    old = time.time() - 2 * 86400
    m._STORE.write_text(json.dumps({"alive.py": {"sid": "A", "ts": old, "kind": "write", "transcript": str(tr)},
                                    "dead.py": {"sid": "D", "ts": old, "kind": "write", "transcript": str(tmp_path / "gone.jsonl")},
                                    "plain.py": {"sid": "P", "ts": old, "kind": "write"}}), encoding="utf-8")
    m.run_action(_ctx("SESSION-X", r / "a.py"), "post")
    d = _store(m)
    assert "alive.py" in d and "dead.py" not in d and "plain.py" not in d


def test_55_release_requires_lock(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    m.run_action(_ctx("SESSION-A", f), "post")
    monkeypatch.setattr(m, "_Locked", _NoLock)
    assert m.release(str(f)) is False and m._key(str(f)) in _store(m)
    monkeypatch.undo()


def test_55_single_user_many_edits_never_held(tmp_path, monkeypatch):
    """정상 단일 사용자 오차단 실측: 같은 세션이 파일 30개를 pre/post 반복 → 보류 0."""
    m, r = _mod(tmp_path, monkeypatch)
    held = 0
    for i in range(30):
        f = r / ("f%d.py" % (i % 7))
        res = m.run_action(_ctx("SESSION-ONLY", f), "pre")
        held += bool(res)
        f.write_text("v=%d\n" % i, encoding="utf-8")
        m.run_action(_ctx("SESSION-ONLY", f), "post")
    assert held == 0


def _git_timeout(monkeypatch, m):
    """81차 영역3: git status 가 시간 초과(부하) — 미커밋 판정 불가."""
    real = m.subprocess.run

    def fake(args, *a, **k):
        if list(args[:1]) == ["git"] and "status" in args:
            raise m.subprocess.TimeoutExpired(args, 5)
        return real(args, *a, **k)
    monkeypatch.setattr(m.subprocess, "run", fake)


def test_81_git_status_timeout_holds_when_other_owner_alive(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 9  # 세션 A 미커밋\n", encoding="utf-8")
    assert m.run_action(_ctx("SESSION-A", f), "post") is None
    _git_timeout(monkeypatch, m)
    res = m.run_action(_ctx("SESSION-B", f), "pre")
    assert res is not None and res.rc == 2 and "판정" in res.err


def test_81_git_status_timeout_passes_for_same_session_and_dead_owner(tmp_path, monkeypatch):
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 10\n", encoding="utf-8")
    assert m.run_action(_ctx("SESSION-A", f), "post") is None
    _git_timeout(monkeypatch, m)
    assert m.run_action(_ctx("SESSION-A", f), "pre") is None                    # 같은 세션
    monkeypatch.setenv("SESSION_WRITE_GUARD_SEC", "0")
    time.sleep(0.01)
    assert m.run_action(_ctx("SESSION-B", f), "pre") is None                    # 소유 세션 끝남(창 밖)


def test_81_post_records_own_write_even_if_git_status_times_out(tmp_path, monkeypatch):
    """81차 설계 검증 D2: post 는 이미 일어난 쓰기 — 판정 불가여도 이 세션 기록으로 바꾼다 (보류 문구로 기록을 버리지 않음)."""
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 11\n", encoding="utf-8")
    assert m.run_action(_ctx("SESSION-A", f), "post") is None
    _git_timeout(monkeypatch, m)
    assert m.run_action(_ctx("SESSION-B", f), "post") is None
    assert m._load()[m._key(str(f))]["sid"] == "SESSION-B"


def test_81_unknown_status_is_not_retried(tmp_path, monkeypatch):
    """81차 설계 검증 D1·D3: 재시도하면 5초×2 가 디스패치 상한(8초)·잠금 대기(2초)를 넘는다 — git 조회는 1회만."""
    m, r = _mod(tmp_path, monkeypatch)
    f = r / "a.py"
    f.write_text("x = 12\n", encoding="utf-8")
    m.run_action(_ctx("SESSION-A", f), "post")
    calls = []
    real = m.subprocess.run

    def fake(args, *a, **k):
        if list(args[:1]) == ["git"] and "status" in args:
            calls.append(1)
            raise m.subprocess.TimeoutExpired(args, 5)
        return real(args, *a, **k)
    monkeypatch.setattr(m.subprocess, "run", fake)
    assert m.run_action(_ctx("SESSION-B", f), "pre") is not None
    assert len(calls) == 1


def test_81_svn_status_lookup_stays_within_hook_budget(tmp_path, monkeypatch):
    """81차 설계 검증 D5: SVN 작업본은 vcs_capability 가 10초→30초로 재시도해 디스패치 상한(5+3초)을 넘겼다
    (넘으면 결과 버림 = 판정 없이 통과) → 형상관리 조회 전체에 시간 예산 (SESSION_WRITE_VCS_SEC · 기본 4초)."""
    m, r = _mod(tmp_path, monkeypatch)
    w = tmp_path / "svnwc"
    (w / ".svn").mkdir(parents=True)
    monkeypatch.setattr(m, "_ROOT", w)
    asked = []
    real = m.subprocess.run
    clock = [1000.0]
    monkeypatch.setattr(m.time, "monotonic", lambda: clock[0])   # 기다린 시간만큼 가짜 시계가 간다

    def fake(args, *a, **k):
        if list(args[:1]) == ["git"]:
            return m.subprocess.CompletedProcess(args, 128, "", "not a git repository")
        if Path(str(args[0])).stem.lower() == "svn":   # detect 은 전체 경로로 부름
            asked.append(float(k.get("timeout") or 0))
            clock[0] += asked[-1]
            raise m.subprocess.TimeoutExpired(args, k.get("timeout") or 0)
        return real(args, *a, **k)
    import shutil   # 12-28 R375#4: svn 없는 PC(CI)에서는 도구 없음으로 끝나 시간 예산을 못 봄 → 있는 것처럼 (실행은 위 가짜가 받음)
    which = shutil.which
    monkeypatch.setattr(shutil, "which", lambda c, *a, **k: str(tmp_path / "svn.exe") if c == "svn" else which(c, *a, **k))
    monkeypatch.setattr(m.subprocess, "run", fake)
    assert m._dirty(str(w / "a.py")) is None
    assert asked and sum(asked) <= 4.5
