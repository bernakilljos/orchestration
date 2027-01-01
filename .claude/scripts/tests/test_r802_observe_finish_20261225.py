"""R802#1 (12-25): verify-improvement finish 를 부르는 곳이 0곳 → 개선 관찰(OBSERVING) 5건이 10~11월부터 판정 없음.
고침: observe() — 관찰 기간이 지난 OBSERVING 마다 같은 규칙의 재발 수를 시작 전·후 같은 길이 구간으로 세어 판정 ·
recurrence-tracker record 가 재발을 기록할 때마다 부른다.
반례: 기간 안(아직) · 개선(10% 이상 · 표본 5+) · 악화 · 표본 부족 · 다시 고르지 않음 · 다른 규칙 재발은 세지 않음.
옛 판 역검증: VI_PATH 로 옛 판 파일."""
import pytest
import importlib.util
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
VI = Path(os.environ.get("VI_PATH") or (ROOT / ".claude" / "scripts" / "verify-improvement.py"))


def _vi(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("_vi_r802", VI)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _db(tmp_path) -> str:
    db = tmp_path / "t.db"
    c = sqlite3.connect(db)
    c.executescript("""
      CREATE TABLE recurrence_events (id INTEGER PRIMARY KEY, rule_id TEXT, session_id TEXT, user_prompt_snippet TEXT,
        detected_at TEXT DEFAULT CURRENT_TIMESTAMP, root_cause TEXT, auto_fix_status TEXT, improvement_id INTEGER);
      CREATE TABLE recurrence_improvements (improvement_id INTEGER PRIMARY KEY, rule_id TEXT, category TEXT, problem_summary TEXT,
        root_cause TEXT, improvement_plan TEXT, pre_metric REAL, post_metric REAL, pre_sample_size INTEGER, post_sample_size INTEGER,
        pre_measured_at TEXT, post_measured_at TEXT, verified INTEGER DEFAULT 0, status TEXT, ts_created TEXT, ts_updated TEXT);
    """)
    c.commit()
    c.close()
    return str(db)


def _start(db, rule, started: datetime, pre_total=40):
    with sqlite3.connect(db) as c:
        return c.execute("INSERT INTO recurrence_improvements (rule_id, problem_summary, pre_metric, pre_sample_size, pre_measured_at, "
                         "status) VALUES (?, 'metric=재발률|direction=descending|측정 전', ?, ?, ?, 'OBSERVING')",
                         (rule, pre_total, pre_total, started.isoformat(timespec="seconds"))).lastrowid


def _events(db, rule, at: datetime, n: int):
    utc = at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(db) as c:
        for _ in range(n):
            c.execute("INSERT INTO recurrence_events (rule_id, detected_at) VALUES (?, ?)", (rule, utc))


def _row(db, imp):
    with sqlite3.connect(db) as c:
        return c.execute("SELECT status, verified, pre_metric, post_metric, problem_summary FROM recurrence_improvements "
                         "WHERE improvement_id=?", (imp,)).fetchone()


def test_observe_judges_expired_windows(tmp_path, monkeypatch):
    vi = _vi(tmp_path, monkeypatch)
    db = _db(tmp_path)
    now = datetime(2026, 12, 25, 12, 0, 0)
    s = now - timedelta(days=10)
    better = _start(db, "R_better", s)
    worse = _start(db, "R_worse", s)
    small = _start(db, "R_small", s)
    young = _start(db, "R_young", now - timedelta(days=2))
    _events(db, "R_better", s - timedelta(days=3), 10)     # 시작 전 7일: 10
    _events(db, "R_better", s + timedelta(days=3), 5)      # 시작 후 7일: 5 → 50% 개선
    _events(db, "R_worse", s - timedelta(days=3), 5)
    _events(db, "R_worse", s + timedelta(days=3), 8)       # 악화
    _events(db, "R_small", s - timedelta(days=3), 3)
    _events(db, "R_small", s + timedelta(days=3), 1)       # 개선이지만 표본 부족
    _events(db, "R_other", s + timedelta(days=3), 50)      # 다른 규칙은 세지 않음
    _events(db, "R_better", s + timedelta(days=9), 30)     # 관찰 구간(7일) 밖은 세지 않음
    done = vi.observe(days=7, now=now, db=db)
    assert {d["id"] for d in done} == {better, worse, small}
    b = _row(db, better)
    assert b[0] == "VERIFIED" and b[1] == 1 and b[2] == 10 and b[3] == 5, b
    assert "pre_total=40" in b[4]                           # 종전 누적 총계는 버리지 않고 남김
    assert _row(db, worse)[0] == "REJECTED"
    assert _row(db, small)[0] == "OBSERVING" and _row(db, small)[3] is None   # 표본 부족 = 아직 적지 않고 더 긴 구간으로 다시
    assert [d["status"] for d in done if d["id"] == small] == ["WAIT"]
    assert _row(db, young)[3] is None                        # 관찰 기간 안 = 아직 판정 안 함
    assert [d["id"] for d in vi.observe(days=7, now=now, db=db)] == [small]   # post 를 적은 것은 다시 고르지 않음


def _one(tmp_path, monkeypatch, pre_n, post_n, age_days=10, days=7, **kw):
    vi = _vi(tmp_path, monkeypatch)
    db = _db(tmp_path)
    now = datetime(2026, 12, 25, 12, 0, 0)
    s = now - timedelta(days=age_days)
    imp = _start(db, "R", s, **kw)
    if pre_n:
        _events(db, "R", s - timedelta(days=1), pre_n)
    if post_n:
        _events(db, "R", s + timedelta(days=1), post_n)
    done = vi.observe(days=days, now=now, db=db)
    return vi, db, imp, done, now


def test_zero_recurrence_after_start_is_verified(tmp_path, monkeypatch):
    """설계 검증 O1: 재발 0 = 가장 좋은 결과인데 표본 부족으로 OBSERVING 영구 고정됐다."""
    _, db, imp, _, _ = _one(tmp_path, monkeypatch, 10, 0)
    assert _row(db, imp)[0] == "VERIFIED"


def test_small_sample_worse_is_not_rejected(tmp_path, monkeypatch):
    """O2: 시작 후 재발 2건(표본 5 미만)으로 REJECTED 가 났다 → 판정 보류(post 미기록)."""
    _, db, imp, done, _ = _one(tmp_path, monkeypatch, 1, 2)
    assert _row(db, imp)[0] == "OBSERVING" and _row(db, imp)[3] is None, _row(db, imp)


def test_from_zero_to_many_is_rejected(tmp_path, monkeypatch):
    """O3: 시작 전 0 → 시작 후 8 악화가 OBSERVING 에 고정됐다."""
    _, db, imp, _, _ = _one(tmp_path, monkeypatch, 0, 8)
    assert _row(db, imp)[0] == "REJECTED"


def test_non_recurrence_metric_untouched(tmp_path, monkeypatch):
    """O4: 직접 start 한 다른 지표(coverage · ascending)를 재발 건수로 덮어썼다."""
    vi = _vi(tmp_path, monkeypatch)
    db = _db(tmp_path)
    now = datetime(2026, 12, 25, 12, 0, 0)
    with sqlite3.connect(db) as c:
        imp = c.execute("INSERT INTO recurrence_improvements (rule_id, problem_summary, pre_metric, pre_sample_size, "
                        "pre_measured_at, status) VALUES ('R', 'metric=coverage|direction=ascending|측정 전', 70, 20, ?, "
                        "'OBSERVING')", ((now - timedelta(days=30)).isoformat(timespec="seconds"),)).lastrowid
    _events(db, "R", now - timedelta(days=29), 9)
    assert vi.observe(days=7, now=now, db=db) == []
    assert _row(db, imp)[:4] == ("OBSERVING", 0, 70, None)


def test_bad_window_env_falls_back_to_default(tmp_path, monkeypatch):
    """O5: 관찰 기간 0·음수면 시작 직후 0/0 으로 영구 고정됐다 → 기본 7일."""
    for bad in ("0", "-3", "nan"):
        monkeypatch.setenv("VERIFY_IMPROVEMENT_WINDOW_DAYS", bad)
        vi = _vi(tmp_path, monkeypatch)
        assert vi._observe_days(None) == 7.0, bad


def test_post_measured_at_uses_given_now(tmp_path, monkeypatch):
    """O7: 판정 시각이 인자 now 가 아니라 실제 현재 시각이었다."""
    _, db, imp, _, now = _one(tmp_path, monkeypatch, 10, 0)
    with sqlite3.connect(db) as c:
        got = c.execute("SELECT post_measured_at FROM recurrence_improvements WHERE improvement_id=?", (imp,)).fetchone()[0]
    assert got == now.isoformat(timespec="seconds")


def test_overlapping_improvements_do_not_double_count(tmp_path, monkeypatch):
    """O8: 같은 규칙 OBSERVING 2개가 같은 재발을 둘 다 셌다 → 앞 행의 시작 후 구간은 뒤 행 시작에서 끊는다."""
    vi = _vi(tmp_path, monkeypatch)
    db = _db(tmp_path)
    now = datetime(2026, 12, 25, 12, 0, 0)
    a = _start(db, "R", now - timedelta(days=20))
    b = _start(db, "R", now - timedelta(days=17))
    _events(db, "R", now - timedelta(days=21), 10)
    _events(db, "R", now - timedelta(days=15), 6)          # b 시작 뒤 = a 의 시작 후 구간이 아님
    vi.observe(days=7, now=now, db=db)
    with sqlite3.connect(db) as c:
        pa = c.execute("SELECT post_metric FROM recurrence_improvements WHERE improvement_id=?", (a,)).fetchone()[0]
    assert pa == 0, pa


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def _expired(tmp_path, monkeypatch):
    vi, db, now = _vi(tmp_path, monkeypatch), _db(tmp_path), datetime(2026, 12, 25, 12, 0, 0)
    imp = _start(db, "R", now - timedelta(days=10))
    _events(db, "R", now - timedelta(days=12), 10)
    _events(db, "R", now - timedelta(days=8), 2)
    return vi, db, now, imp


def test_concurrent_judgement_is_not_overwritten(tmp_path, monkeypatch):
    """R802 반례(2027-01-01): 읽은 뒤 다른 세션이 먼저 판정했으면 그 판정을 덮지 않고, 처리했다고도 하지 않는다."""
    vi, db, now, imp = _expired(tmp_path, monkeypatch)
    real = vi._count_verdict

    def other_session_first(a, b):
        with sqlite3.connect(db) as c:
            c.execute("UPDATE recurrence_improvements SET status='REJECTED', post_metric=99, post_measured_at='먼저' WHERE improvement_id=?", (imp,))
        return real(a, b)
    monkeypatch.setattr(vi, "_count_verdict", other_session_first)
    assert vi.observe(days=7, now=now, db=db) == []
    assert (_row(db, imp)[0], _row(db, imp)[3]) == ("REJECTED", 99)


def test_judged_on_next_call_after_lock_is_released(tmp_path, monkeypatch):
    """R802 반례: 잠겨 있으면 아무것도 바꾸지 않고, 풀린 뒤 다음 호출에서 판정한다."""
    vi, db, now, imp = _expired(tmp_path, monkeypatch)
    lock = sqlite3.connect(db, isolation_level=None)
    lock.execute("BEGIN EXCLUSIVE")
    with pytest.raises(sqlite3.OperationalError):
        vi.observe(days=7, now=now, db=db, busy_timeout=0.1)
    lock.execute("ROLLBACK")
    lock.close()
    assert _row(db, imp)[0] == "OBSERVING"
    assert [d["status"] for d in vi.observe(days=7, now=now, db=db)] == ["VERIFIED"] and _row(db, imp)[0] == "VERIFIED"


def test_failure_in_the_middle_leaves_every_row_unjudged(tmp_path, monkeypatch):
    """R802 반례(원자 갱신): 두 건을 판정하다 중간에 죽으면 앞 건도 남기지 않는다."""
    vi, db, now, imp = _expired(tmp_path, monkeypatch)
    second = _start(db, "S", now - timedelta(days=9))
    real, calls = vi._count_verdict, []

    def dies_on_second(a, b):
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError("중단")
        return real(a, b)
    monkeypatch.setattr(vi, "_count_verdict", dies_on_second)
    with pytest.raises(RuntimeError):
        vi.observe(days=7, now=now, db=db)
    assert _row(db, imp)[0] == _row(db, second)[0] == "OBSERVING"


def test_locked_db_gives_up_quickly(tmp_path, monkeypatch):
    """O6: 프롬프트 훅 경로에서 잠긴 DB 를 5~7초 기다렸다 → busy_timeout 인자로 짧게."""
    import time
    vi = _vi(tmp_path, monkeypatch)
    db = _db(tmp_path)
    lk = sqlite3.connect(db)
    lk.execute("BEGIN EXCLUSIVE")
    t = time.monotonic()
    try:
        vi.observe(days=7, db=db, busy_timeout=0.3)
    except sqlite3.OperationalError:
        pass
    finally:
        lk.rollback()
        lk.close()
    assert time.monotonic() - t < 2.0


def test_record_calls_observe_and_survives_observe_failure(tmp_path, monkeypatch):
    """O9: record()→observe 연결에 시험이 없었다. 기록 한 번이면 기간 지난 OBSERVING 이 판정되고,
    observe 가 실패해도 기록은 성공하며 로그에 남는다."""
    import shutil
    import sys as _sys
    root = tmp_path / "proj"
    (root / ".claude" / "scripts" / "lib").mkdir(parents=True)
    (root / ".claude" / "logs").mkdir(parents=True)
    shutil.copy(VI, root / ".claude" / "scripts" / "verify-improvement.py")
    for n in ("orch_names.py",):
        shutil.copy(ROOT / ".claude" / "scripts" / "lib" / n, root / ".claude" / "scripts" / "lib" / n)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(root))
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(root))
    _sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    try:
        spec = importlib.util.spec_from_file_location("_rt_o9", os.environ.get("RT_PATH") or ROOT / ".claude" / "scripts" / "recurrence-tracker.py")
        rt = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rt)
    finally:
        _sys.path.remove(str(ROOT / ".claude" / "scripts" / "lib"))
    db = str(rt.DB)
    rt.ensure_schema()
    s = datetime.now() - timedelta(days=10)
    imp = _start(db, "R_o9", s)
    _events(db, "R_o9", s - timedelta(days=1), 10)
    rt.record("R_other_o9", "misc", "x")
    assert _row(db, imp)[0] == "VERIFIED"                    # 기록 한 번에 판정됨 (시작 후 0건 = 개선)
    (root / ".claude" / "scripts" / "verify-improvement.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")
    out = rt.record("R_other_o9", "misc", "y")
    assert out["total"] == 2                                  # observe 실패와 무관하게 기록 성공
    assert "observe ERR" in (root / ".claude" / "logs" / "recurrence-trigger.log").read_text(encoding="utf-8")


# 12-25 설계 검증 #1·#9 반례 (옛 판 실패 → 새 판 통과)
def test_dv_later_start_shrinks_post_window_false_verified(tmp_path, monkeypatch):
    """반례 O8: 같은 규칙에 1분 뒤 개선 2가 시작되면 개선 1의 시작 후 구간이 1분으로 잘려 재발이 계속돼도 VERIFIED."""
    vi = _vi(tmp_path, monkeypatch); db = _db(tmp_path)
    now = datetime.now().replace(microsecond=0); t0 = now - timedelta(days=8)
    _events(db, "R1", t0 - timedelta(days=3), 6)          # 시작 전 6건
    a = _start(db, "R1", t0); _start(db, "R1", t0 + timedelta(minutes=1))
    _events(db, "R1", t0 + timedelta(days=2), 8)          # 시작 후에도 8건 (악화)
    vi.observe(days=7, now=now, db=db)
    st = _row(db, a)
    assert st[0] != "VERIFIED", st

def test_dv_same_counts_label(tmp_path, monkeypatch):
    """반례 O2 표시: 표본 충분(10→10)인데 «표본 부족» 으로 적힘."""
    vi = _vi(tmp_path, monkeypatch); db = _db(tmp_path)
    now = datetime.now().replace(microsecond=0); t0 = now - timedelta(days=29)
    _events(db, "R2", t0 - timedelta(days=3), 10); a = _start(db, "R2", t0); _events(db, "R2", t0 + timedelta(days=3), 10)
    vi.observe(days=7, now=now, db=db)
    st = _row(db, a)
    assert "표본 부족" not in st[4], st


def _talk(db, at: datetime, n: int, text="고쳐줘", tags=None):
    utc = at.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE IF NOT EXISTS conversations (id INTEGER PRIMARY KEY, role TEXT, content TEXT, ts TEXT, tags TEXT)")
        c.executemany("INSERT INTO conversations (role, content, ts, tags) VALUES ('user', ?, ?, ?)", [(text, utc, tags)] * n)


@pytest.mark.parametrize("pre_n,post_n,pre_use,post_use,status,note", [
    (10, 10, 50, 50, "OBSERVING", "차이 작음"),        # 사용량이 같으면 종전 판정 그대로
    (10, 12, 50, 200, "VERIFIED", ""),                 # 4배 쓰고 12건 = 줄었다 (종전: 악화)
    (10, 9, 200, 50, "REJECTED", ""),                  # 4분의 1만 쓰고 9건 = 늘었다 (종전: 개선)
    (10, 0, 200, 4, "OBSERVING", "사용량 부족"),       # 거의 안 쓴 구간의 0건 (종전: 개선)
    (10, 0, 0, 50, "VERIFIED", "미측정"),              # 시작 전 대화 기록 없음 = 잴 수 없음 → 건수 비교
])
def test_r802_counts_are_compared_at_equal_usage(tmp_path, monkeypatch, pre_n, post_n, pre_use, post_use, status, note):
    vi, db, now = _vi(tmp_path, monkeypatch), _db(tmp_path), datetime(2026, 12, 25, 12)
    t0 = now - timedelta(days=40)
    imp = _start(db, "r", t0)
    for at, n, use in ((t0 - timedelta(days=2), pre_n, pre_use), (t0 + timedelta(days=2), post_n, post_use)):
        _events(db, "r", at, n)
        _talk(db, at, use)
    vi.observe(now=now, db=db)
    row = _row(db, imp)
    assert row[0] == status and note in row[4], row


@pytest.mark.parametrize("text,tags", [("[10분 주기 결함 점검] 실행", None), ("<task-notification> 끝남", None), ("고쳐줘", "meta")])
def test_r802_automatic_prompts_are_not_usage(tmp_path, monkeypatch, text, tags):
    """예약 프롬프트·알림이 늘어난 것은 사용량이 아니다 — 세면 그대로인 재발이 «감소» 가 된다."""
    vi, db, now = _vi(tmp_path, monkeypatch), _db(tmp_path), datetime(2026, 12, 25, 12)
    t0 = now - timedelta(days=40)
    imp = _start(db, "r", t0)
    for d in (-2, 2):
        _events(db, "r", t0 + timedelta(days=d), 10)
        _talk(db, t0 + timedelta(days=d), 50)
    _talk(db, t0 + timedelta(days=2), 500, text, tags)
    vi.observe(now=now, db=db)
    row = _row(db, imp)
    assert row[0] == "OBSERVING" and "사용량=50→50" in row[4], row
