"""Phase 17 회귀 (2026-11-02 · 24h 운영 보고서 결함 4건) — 실 DB·실 ledger·실 Agent·유료 API 사용 X.

1. commit(가상 메모리) 부족 → 신규 sandbox·Agent 시작 보류 (retryable) · 10분 루프는 WinError 1455 로 죽지 않고 단계 실패로 기록
2. 10분 루프 subprocess 출력 utf-8 디코딩 (cp949 UnicodeDecodeError 144회) · 하위 명령 실패를 0 으로 숨기지 않음
3. 사용량 미측정 = cost NULL(UNKNOWN) · 측정된 0 비용은 0 · 예전 0/0/0 행은 DB 수정 없이 집계에서만 미측정
4. approval_required(사용자 승인 대기) 는 Stop 을 막지 않음 · stop_hook_active 무한 차단 해소 · 실제 미완료는 계속 차단
"""
import ast
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))
import repair_sandbox as sb  # noqa: E402
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

LOW = {"measured": True, "used_gb": 19.5, "limit_gb": 19.7, "free_gb": 0.2, "percent": 99.0}
OK = {"measured": True, "used_gb": 10.0, "limit_gb": 20.0, "free_gb": 10.0, "percent": 50.0}
POL = {"min_commit_free_gb": 2, "max_commit_percent": 90}


# ---------- 1. commit 메모리 ----------

def test_commit_memory_measures_real_machine():
    cm = sb.commit_memory()
    if not cm.get("measured"):
        pytest.skip(f"commit 측정 불가 환경: {cm}")
    assert 0 < cm["used_gb"] <= cm["limit_gb"] and 0 <= cm["percent"] <= 100


def test_memory_gate_low_ok_unknown():
    low = sb.memory_gate(POL, LOW)
    assert low and low["ok"] is False and low["retryable"] and low["deferred"] and "commit" in low["reason"]
    assert sb.memory_gate(POL, OK) is None
    assert sb.memory_gate(POL, {"measured": False, "reason": "x"}) is None   # 측정 불가 = 막지 않음


def test_sandbox_create_deferred_on_low_commit(monkeypatch):
    sb.use_test_root()
    monkeypatch.setattr(sb, "commit_memory", lambda: LOW)
    gid = f"p17-mem-{time.time_ns()}"
    r = sb.create(gid)
    assert r["ok"] is False and r["retryable"] and r.get("deferred")
    assert not (sb.SANDBOX_ROOT / gid).exists()      # worktree 를 만들지 않았다


def test_agent_dispatch_deferred_without_launch(monkeypatch):
    import real_repair_chain as rc
    monkeypatch.setattr(sb, "commit_memory", lambda: LOW)

    def boom(*a, **k):
        raise AssertionError("commit 부족인데 Agent 프로세스를 띄웠다")
    monkeypatch.setattr(rc.subprocess, "run", boom)
    r = rc.dispatch_agent("x", str(ROOT), "haiku", ["Read"], role="p17")
    assert r["ok"] is False and r["deferred"] and r["retryable"]


def test_dag_deferred_is_skipped_not_failed():
    import agent_registry as ar
    deferred = lambda *a, **k: {"ok": False, "deferred": True, "retryable": True, "error": "commit 부족"}
    out = ar.run_dag([{"id": "t1", "needs": ["read"], "prompt": "p"}], str(ROOT), max_parallel=1, dispatch=deferred)
    assert out["results"]["t1"]["status"] == "skipped" and out["results"]["t1"]["deferred"]
    assert out["metrics"]["failed"] == 0 and out["metrics"]["deferred"] == 1


# ---------- 1·2. 10분 루프 ----------

def _load_loop(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("orca_loop_p17", ROOT / ".claude" / "scripts" / "orca-10min-loop.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "LOG_FILE", tmp_path / "loop.log")
    monkeypatch.setattr(m, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(m, "STATE_DIR", tmp_path)
    monkeypatch.setattr(m, "DRY_RUN", False)
    monkeypatch.setattr(m, "optimize_orca_db", lambda: True)
    monkeypatch.setattr(m, "run_cleanup_pollution", lambda: True)
    monkeypatch.setattr(m, "detect_idle_sessions", lambda: [])
    # 12-22 gate108 실측: 실제 PC RAM(psutil)이 경고선(80%) 이상이면 «RAM HIGH» 로 ingest 단계가 건너뛰어져
    #   전체 실행 부하에서만 실패(표적 재시험 통과) → 시험 입력의 RAM·세션 수는 고정 (자원 경고 분기는 각 시험이 명시 주입)
    _real = m.get_system_metrics
    monkeypatch.setattr(m, "get_system_metrics", lambda: {**_real(), "ram_percent": 10.0, "claude_procs": 1})
    return m


def test_loop_survives_winerror_1455_and_reports_failure(tmp_path, monkeypatch):
    m = _load_loop(tmp_path, monkeypatch)
    calls = []

    def reap():
        raise OSError(22, "페이징 파일이 너무 작습니다", None, 1455)
    monkeypatch.setattr(m, "reap_stuck_orphans", reap)
    monkeypatch.setattr(m.subprocess, "run",
                        lambda argv, **k: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "ok", ""))
    rc = m.main()
    assert rc == 2                                     # 성공(0)으로 숨기지 않음
    assert len(calls) == 4                             # 이후 단계(to-goals·advance-all·heal-tick·improvement ingest-hooks(12-21 3f))는 계속 실행
    assert any("ingest-hooks" in argv for argv in calls)
    st = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert any("reap_stuck_orphans" in s for s in st["step_failures"])
    assert "commit" in st["metrics"]


def test_loop_substep_nonzero_rc_not_masked(tmp_path, monkeypatch):
    m = _load_loop(tmp_path, monkeypatch)
    monkeypatch.setattr(m, "reap_stuck_orphans", lambda: 0)
    monkeypatch.setattr(m.subprocess, "run",
                        lambda argv, **k: subprocess.CompletedProcess(argv, 3 if {"advance-all", "to-goals"} & set(argv) else 0, "", "Traceback 머리말\n" * 40 + "에러 원문"))
    assert m.main() == 2
    log = (tmp_path / "loop.log").read_text(encoding="utf-8")
    assert all("에러 원문" in log.split(f"{s} FAIL rc=3", 1)[1][:600] for s in ("to-goals", "advance-all"))


def test_loop_logs_sandbox_skip_reason(tmp_path, monkeypatch):
    """01-03 설계 181회차: 성공(0)일 때 출력 앞 200자만 적어, 건너뛴 작업의 사유가 로그에 없었다."""
    m = _load_loop(tmp_path, monkeypatch)
    monkeypatch.setattr(m, "reap_stuck_orphans", lambda: 0)
    monkeypatch.setattr(m.subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(
        argv, 0, "x" * 500, "[supervisor] #7 메모리 부족" if "advance-all" in argv else ""))
    assert (m.main(), "#7 메모리 부족" in (tmp_path / "loop.log").read_text(encoding="utf-8")) == (0, True)


@pytest.mark.parametrize("rc, after", [(0, ""), (1, "\n" + "목표 실패 " * 60)], ids=["ok", "goal_failed"])
def test_loop_keeps_longest_sandbox_skip_line(tmp_path, monkeypatch, rc, after):
    """설계 182·189회차: 목표 3개의 사유가 길거나 다른 목표가 실패하면 끝 400자만 적어 첫 목표의 번호가 잘렸다 (사유 상한 160자)."""
    m = _load_loop(tmp_path, monkeypatch)
    monkeypatch.setattr(m, "reap_stuck_orphans", lambda: 0)
    line = "[supervisor] sandbox 사용 불가로 작업을 건너뜀 (대기로 둠): " + " | ".join(f"#{100000 + i} " + "가" * 160 for i in range(3))
    monkeypatch.setattr(m.subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(
        argv, rc if "advance-all" in argv else 0, "", line + after if "advance-all" in argv else ""))
    m.main()
    assert line in (tmp_path / "loop.log").read_text(encoding="utf-8")


@pytest.mark.parametrize("step", ["to-goals", "advance-all", "heal-tick"])
def test_loop_substep_timeout_is_counted_as_failure(tmp_path, monkeypatch, step):
    """01-02 설계 점검 136회차: 단계가 시간 초과로 끊기면 경고 한 줄만 남고 단계 실패로 세지 않아 종료 코드 0 이었다."""
    m = _load_loop(tmp_path, monkeypatch)
    monkeypatch.setattr(m, "reap_stuck_orphans", lambda: 0)

    def run(argv, **k):
        if step in argv:
            raise m.subprocess.TimeoutExpired(argv, 1)
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(m.subprocess, "run", run)
    assert m.main() == 2


def test_loop_low_commit_alert(tmp_path, monkeypatch):
    m = _load_loop(tmp_path, monkeypatch)
    monkeypatch.setattr(m, "reap_stuck_orphans", lambda: 0)
    monkeypatch.setattr(m.subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(argv, 0, "", ""))
    monkeypatch.setattr(sb, "commit_memory", lambda: LOW)
    monkeypatch.setattr(sb, "_policy", lambda: POL)
    assert m.main() == 0                               # 경고는 실패가 아님
    st = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert any(a.startswith("COMMIT LOW") for a in st["alerts"])


def test_loop_all_subprocess_calls_decode_utf8():
    tree = ast.parse((ROOT / ".claude" / "scripts" / "orca-10min-loop.py").read_text(encoding="utf-8"))
    runs = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "run"
            and getattr(n.func.value, "id", "") == "subprocess"]
    assert len(runs) == 5                              # 12-21 3f improvement ingest-hooks 추가 · 같은 utf-8 계약
    for n in runs:
        kw = {k.arg: k.value for k in n.keywords}
        assert getattr(kw.get("encoding"), "value", None) == "utf-8", f"line {n.lineno}"


def test_loop_improvement_ingest_off_and_skipped_on_alert(tmp_path, monkeypatch):
    """12-21 R375 9bd3cc21 판정 2번 3f · 끄기(ORCH_IMPROVEMENT_AUTO_INGEST=0)·자원 경고 시 건너뜀 · rc≠0 는 단계 실패."""
    monkeypatch.setattr(sb, "_policy", lambda: POL)
    for env, mem, expect_call, expect_rc in (("0", OK, False, 0), ("1", LOW, False, 0), ("1", OK, True, 2)):
        m = _load_loop(tmp_path, monkeypatch)
        monkeypatch.setenv("ORCH_IMPROVEMENT_AUTO_INGEST", env)
        monkeypatch.setattr(m, "reap_stuck_orphans", lambda: 0)
        monkeypatch.setattr(sb, "commit_memory", lambda mem=mem: mem)
        calls = []
        monkeypatch.setattr(m.subprocess, "run",
                            lambda argv, **k: calls.append(argv) or subprocess.CompletedProcess(argv, 4 if "ingest-hooks" in argv else 0, "", "x"))
        assert m.main() == expect_rc, (env, mem)
        assert any("ingest-hooks" in a for a in calls) is expect_call, (env, mem)
        if expect_call:
            st = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
            assert any("ingest-hooks rc=4" in f for f in st["step_failures"])


def test_utf8_decode_keeps_korean_bad_bytes_and_rc():
    child = ("import sys;sys.stdout.buffer.write('한글 ✓ '.encode('utf-8')+b'\\xe2\\x28\\xa1');"
             "sys.stderr.buffer.write('실패 원문'.encode('utf-8'));sys.exit(5)")
    r = subprocess.run([sys.executable, "-c", child], capture_output=True, text=True,
                       encoding="utf-8", errors="backslashreplace", timeout=30)
    assert r.returncode == 5 and "한글 ✓" in r.stdout and "\\xe2" in r.stdout and r.stderr == "실패 원문"


# ---------- 3. 비용 관측 ----------

def _tmp_db(tmp_path):
    env = {**os.environ, "ORCHESTRATION_ROOT": str(tmp_path), "PYTHONUTF8": "1"}
    subprocess.run([sys.executable, "-c", f"import sys;sys.path.insert(0,{str(LIB)!r});import state_db;state_db.init_schema()"],
                   env=env, check=True, timeout=60)
    return env, tmp_path / ".claude" / "state" / "orca.db"


def test_usage_unknown_records_null_and_no_spend(tmp_path):
    env, db = _tmp_db(tmp_path)
    out = subprocess.run([sys.executable, str(LIB / "record_call.py"), "--ai", "claude", "--model", "subagent-x",
                          "--usage-unknown", "--latency-ms", "10", "--success", "1"],
                         env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0 and "cost=UNKNOWN" in out.stdout
    with sqlite3.connect(str(db)) as c:
        assert c.execute("SELECT cost_usd FROM metrics").fetchall() == [(None,)]
        assert c.execute("SELECT today_spent_usd FROM budget").fetchone()[0] in (0, 0.0, None)


def test_ops_metrics_measured_vs_unknown(tmp_path, monkeypatch):
    import ops_metrics
    _, db = _tmp_db(tmp_path)
    now = int(time.time())
    with sqlite3.connect(str(db)) as c:
        rows = [("a", "agent", 100, 50, 0.0, now),     # 측정된 0 비용 (토큰 있음) → 0
                ("b", "agent", 200, 0, 0.25, now),     # 측정
                ("c", "agent", 0, 0, None, now),       # UNKNOWN (NULL)
                ("d", "legacy", 0, 0, 0.0, now)]       # 예전 hook 0/0/0 → 미측정 (DB 는 그대로)
        c.executemany("INSERT INTO metrics (task_id, ai, tokens_in, tokens_out, cost_usd, recorded_at, model_id, "
                      "latency_ms, success, cache_hit) VALUES (?,?,?,?,?,?,'m',1,1,0)", rows)
    monkeypatch.setattr(ops_metrics, "DB", db)
    tc = ops_metrics.report(1)["tokens_cost"]
    assert tc["agent"]["cost_usd"] == 0.25 and tc["agent"]["tokens_in"] == 300
    assert tc["agent"]["measured_calls"] == 2 and tc["agent"]["unmeasured_calls"] == 1
    assert tc["legacy"]["cost_usd"] == "UNKNOWN" and tc["legacy"]["unmeasured_calls"] == 1
    with sqlite3.connect(str(db)) as c:          # 기존 0 기록은 수정하지 않았다
        assert c.execute("SELECT cost_usd FROM metrics WHERE task_id='d'").fetchone()[0] == 0.0


# ---------- 4. Stop gate ----------

def _gate(tmp_path, reqs, payload=None):
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    (st / "request-ledger.json").write_text(json.dumps({"session_id": "s1", "requests": reqs}, ensure_ascii=False),
                                            encoding="utf-8")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, str(ROOT / ".claude" / "scripts" / "request-ledger.py"), "gate"],
                          input=json.dumps(payload) if payload is not None else "", env=env,
                          capture_output=True, text=True, encoding="utf-8", timeout=60)


def _r(rid, status):
    return {"id": rid, "desc": f"{rid} desc", "status": status}


def test_gate_approval_required_does_not_block(tmp_path):
    r = _gate(tmp_path, [_r("R1", "completed"), _r("R2", "approval_required")], {"session_id": "s1"})
    assert r.returncode == 0 and "R2" in r.stderr                  # 알리되 막지 않음
    led = json.loads((tmp_path / ".claude/state/request-ledger.json").read_text(encoding="utf-8"))
    assert led["requests"][1]["status"] == "approval_required"     # 완료 처리하지 않음


def test_gate_still_blocks_real_pending(tmp_path):
    r = _gate(tmp_path, [_r("R1", "pending"), _r("R2", "approval_required")], {"session_id": "s1"})
    assert r.returncode == 2 and "R1" in r.stderr


def test_gate_breaks_stop_hook_active_loop_but_resets_on_progress(tmp_path):
    reqs = [_r("R1", "pending")]
    assert _gate(tmp_path, reqs, {"session_id": "s1", "stop_hook_active": False}).returncode == 2
    assert _gate(tmp_path, reqs, {"session_id": "s1", "stop_hook_active": True}).returncode == 2
    assert _gate(tmp_path, reqs, {"session_id": "s1", "stop_hook_active": True}).returncode == 2
    last = _gate(tmp_path, reqs, {"session_id": "s1", "stop_hook_active": True})
    assert last.returncode == 0 and "loop" in last.stderr          # 진전 없는 4번째 → 통과
    assert (tmp_path / ".claude/logs/stop-gate-loop.log").exists()
    # 진전(상태 변경)이 있으면 카운터 초기화 → 다시 막는다
    assert _gate(tmp_path, [_r("R1", "implemented")], {"session_id": "s1", "stop_hook_active": True}).returncode == 2


def test_r371_c2_released_loop_not_rearmed_next_turn(tmp_path):
    """R364 D6: 반복 해제 뒤 다음 턴(stop_hook_active 없음) 같은 미완료로 다시 3회 막지 않는다 · 진전·새 세션은 다시 막음."""
    reqs = [_r("R1", "pending")]
    assert _gate(tmp_path, reqs, {"session_id": "s1"}).returncode == 2
    for _ in range(2):
        assert _gate(tmp_path, reqs, {"session_id": "s1", "stop_hook_active": True}).returncode == 2
    assert _gate(tmp_path, reqs, {"session_id": "s1", "stop_hook_active": True}).returncode == 0   # 해제
    assert _gate(tmp_path, reqs, {"session_id": "s1"}).returncode == 0                            # 다음 턴: 재차단 X
    assert _gate(tmp_path, [_r("R1", "implemented")], {"session_id": "s1"}).returncode == 2        # 진전 → 다시 막음
    assert _gate(tmp_path, reqs, {"session_id": "s2"}).returncode == 2                            # 새 세션 → 다시 막음


def test_gate_without_stop_hook_active_always_blocks(tmp_path):
    for _ in range(6):
        assert _gate(tmp_path, [_r("R1", "pending")], {"session_id": "s1"}).returncode == 2


def test_six_guards_does_not_rerun_ledger_gate():
    txt = (ROOT / ".claude" / "hooks" / "stop-six-guards.sh").read_text(encoding="utf-8")
    assert "stop-request-ledger-gate.sh" in txt and "</dev/null" in txt
    hook = (ROOT / ".claude" / "hooks" / "stop-request-ledger-gate.sh").read_text(encoding="utf-8")
    assert "gate 2>/dev/null" not in hook


def test_gate_ignores_other_sessions_pending(tmp_path):
    """2026-11-18: 다른 세션이 남긴 옛 미완료로 이 세션 Stop 이 매 회차 막혔다 — 남의 것은 안 막고 자기 것·세션 없는 것은 막는다."""
    other = dict(_r("R1", "pending"), session_id="s-old")
    mine = dict(_r("R2", "pending"), session_id="s1")
    assert _gate(tmp_path, [other, _r("R3", "completed")], {"session_id": "s1"}).returncode == 0
    assert _gate(tmp_path, [other, mine], {"session_id": "s1"}).returncode == 2
    assert _gate(tmp_path, [other], {}).returncode == 2          # 세션 id 를 못 받으면 종전대로 전체


def test_r356_six_guards_golden_runs_in_background_unless_block_flag(tmp_path):
    """R356: 골든 시험(0.8초)+지문(0.4초)+supervisor(0.2초)가 응답마다 Stop 을 동기로 붙잡던 것 (11-23 실측 six-guards ≈1.6초)
    → 골든은 기본이 경고 전용이라 백그라운드 갱신 + 직전 결과로 경고 · 차단 플래그가 있으면 종전대로 동기 실행·차단."""
    import shutil
    import time
    (tmp_path / "plugins").mkdir()
    for d in (".claude/hooks", ".claude/scripts/lib", ".claude/state", ".claude/logs"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / ".claude/hooks/stop-six-guards.sh", tmp_path / ".claude/hooks/stop-six-guards.sh")
    (tmp_path / ".claude/settings.json").write_text('{"x":"stop-request-ledger-gate.sh stop-standing-gate.sh"}', encoding="utf-8")
    # 2026-12-05 (lottoclaude 실측 3회 · 12-04 20:53 · 12-04 · 12-05 10:58 full_only): 가짜 골든 3초·supervisor 2초에 판정 dt<2.5 는
    #   bash+python 기동만으로 부하 때 2.5초를 넘겨 커밋을 막았다(여유 0.5초) → 가짜 지연 9초·7초 · 판정 dt<6 · 차단 플래그 dt>=9 (여유 3초+ · 뜻 동일)
    # R375 리뷰(2d347bf2): 시간 허용치 확대는 증거가 아니다 → 장벽(marker) 기반 — 가짜 골든이 시작 표지를 쓰고 9초 뒤 끝 표지를 쓴다.
    #   훅이 돌아온 순간 «시작됨·안 끝남» 이면 비동기 반환, 차단 플래그 때 «끝남» 이면 동기 실행. dt 는 진단용만.
    started, done = tmp_path / ".claude/state/golden.started", tmp_path / ".claude/state/golden.done"
    (tmp_path / ".claude/scripts/golden-test.py").write_text(
        f"import time,sys,pathlib\npathlib.Path({str(started)!r}).write_text('1')\ntime.sleep(9)\n"
        f"pathlib.Path({str(done)!r}).write_text('1')\nprint('총 1/2 PASS')\n", encoding="utf-8")
    (tmp_path / ".claude/scripts/lib/supervisor.py").write_text("import time\ntime.sleep(7)\n", encoding="utf-8")
    init_repo(tmp_path)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "PYTHONUTF8": "1"}
    bash = shutil.which("bash") or "bash"

    def hook():
        t = time.time()
        r = subprocess.run([bash, str(tmp_path / ".claude/hooks/stop-six-guards.sh")], input="{}", capture_output=True,
                           text=True, encoding="utf-8", env=env, timeout=60, cwd=tmp_path)
        return r, time.time() - t
    r, dt = hook()
    assert r.returncode == 0, (dt, r.stderr)
    for _ in range(40):                                                      # 백그라운드 골든이 시작 표지를 쓸 때까지 (부하 여유)
        if started.exists():
            break
        time.sleep(0.25)
    assert started.exists() and not done.exists(), (dt, r.stderr)           # 장벽: 골든은 시작됐지만 안 끝났는데 훅은 이미 돌아옴 = 비동기
    cache = tmp_path / ".claude/state/six-guards-golden.txt"
    for _ in range(60):
        if cache.exists() and "1/2" in cache.read_text(encoding="utf-8"):
            break
        time.sleep(0.25)
    assert "1/2" in cache.read_text(encoding="utf-8")                       # 백그라운드가 결과를 남김
    r, _ = hook()
    assert r.returncode == 0 and "Golden Test 1/2" in r.stderr               # 직전 결과로 경고 (차단 X)
    (tmp_path / ".claude/state/golden-test.block-on-fail").write_text("", encoding="utf-8")
    cache.unlink()
    done.unlink()
    r, dt = hook()
    assert r.returncode == 2 and "block-on-fail" in r.stderr and done.exists()   # 차단 플래그 = 동기 실행·차단 (훅이 돌아올 때 골든은 이미 끝남)


@pytest.mark.timing   # R824: 성능 비교(시간 측정) 시험 — 병렬 기능 시험과 분리해 직렬 격리 실행 (12-14 게이트 4회 병렬 12 부하에서만 실패)
def test_r356_standing_gate_parallel_checks_and_shell_path_parse(tmp_path):
    """R356: gate·lang-check 동시 실행(종료 코드·출력 순서 종전과 같음) · transcript_path 를 python 없이 셸로 추출
    (공백·백슬래시 든 Windows 경로가 그대로 전달돼야 함)."""
    import shutil
    import time
    (tmp_path / "plugins").mkdir()
    (tmp_path / ".claude/hooks").mkdir(parents=True)
    (tmp_path / ".claude/scripts").mkdir()
    shutil.copy(ROOT / ".claude/hooks/stop-standing-gate.sh", tmp_path / ".claude/hooks/stop-standing-gate.sh")
    rec = tmp_path / "qsc.txt"
    (tmp_path / ".claude/scripts/standing-requirements.py").write_text(
        "import sys,time,os\nop=sys.argv[1]\nsys.stdin.read()\ntime.sleep(5)\n"
        "print(op+'-out')\nprint(op+'-err',file=sys.stderr)\n"
        "sys.exit(int(os.environ.get('RC_'+op.replace('-','_').upper(),'0')))\n", encoding="utf-8")
    (tmp_path / ".claude/scripts/quality-self-check.py").write_text(
        # b20 게이트: open('w') 가 빈 파일을 먼저 만들어 부하가 높을 때 아래 대기가 빈 내용('')을 읽었다 → 임시 파일에 다 쓴 뒤 이름 바꾸기
        f"import sys,os\nt=r'{rec}'+'.tmp'\nopen(t,'w',encoding='utf-8').write(sys.argv[2])\nos.replace(t,r'{rec}')\n", encoding="utf-8")
    bash = shutil.which("bash") or "bash"
    path = r"C:\Users\u x\.claude\projects\p q\s.jsonl"

    def hook(**rc):
        env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "PYTHONUTF8": "1", **rc}
        t = time.time()
        r = subprocess.run([bash, str(tmp_path / ".claude/hooks/stop-standing-gate.sh")],
                           input=json.dumps({"transcript_path": path, "stop_hook_active": False}),
                           capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
        return r, time.time() - t
    r, dt = hook()
    # 12-11: 3초 검사·5.0초 기준이 전체 회귀 부하에서 흔들려 커밋 차단 → 5초 검사·8.5초 기준 (순차면 10초+ · 부하 여유 3.5초)
    assert r.returncode == 0 and dt < 8.5, dt                                      # 3초 검사 2개가 동시에 (순차면 6초+ · 부하 여유 1초+)
    assert r.stdout.split() == ["gate-out", "lang-check-out"] and r.stderr.split() == ["gate-err", "lang-check-err"]
    for _ in range(150):
        if rec.exists():
            break
        time.sleep(0.1)
    assert rec.read_text(encoding="utf-8") == path                                 # 셸 추출 경로 = 원래 경로
    assert hook(RC_GATE="2")[0].returncode == 2                                    # gate 차단 그대로
    assert hook(RC_LANG_CHECK="1")[0].returncode == 2                              # 언어 검사 실패 = 2 (종전 계약)


# ---------- R357: Edit 마다 뜨던 훅 프로세스 줄이기 (판정·기록은 같게) ----------
def _tool_mod(name, monkeypatch, proj):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    # 12-24: state_db.get_db_path 는 ORCHESTRATION_ROOT 를 먼저 본다 — 격리 게이트가 이 값을 게이트 폴더로 두면 훅은 그 DB 에 쓰고
    #   시험은 임시 폴더 DB 를 찾아 «skip:DB 없음» (게이트 안에서만 실패하던 원인) → 시험 프로젝트로 함께 맞춤 (기대값 불변)
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(proj))
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    spec = importlib.util.spec_from_file_location("r357_" + name, ROOT / ".claude" / "hooks" / "tool" / (name + ".py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    from _common import Ctx
    return m, Ctx


@pytest.mark.parametrize("path,smoke,index", [
    (r"C:\x\.claude\rules\a.md", False, True),          # 역슬래시 경로 (index-rule-on-edit 시험과 같은 사례 · 입력은 json.dumps)
    (r"C:\x\\.claude\rules\a.md", False, True),         # 연속 구분자 → 하나로
    ("C:/x/.claude/rules/a.md", False, True),
    ("C:/x/CLAUDE.md", False, True),
    ("C:/u/memory/m.md", False, True),
    (r"C:\x\guide.txt", False, False),
    ("C:/app/UserController.java", True, False),
    ("C:/app/api/router_v1.py", True, False),
    ("C:/app/page.vue", True, False),
    ("C:/app/Page.VUE", False, False),                             # 원본 case 는 대소문자 구분
    ("C:/app/util.py", False, False),
])
def test_r357_post_edit_bg_same_filters_and_detaches(tmp_path, monkeypatch, path, smoke, index):
    """R357: auto-smoke-test.sh · index-rule-on-edit.sh (Edit 마다 bash 2벌) → 디스패처 안 판정 · 대상일 때만 분리 실행."""
    (tmp_path / "plugins").mkdir()
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir()
    (tmp_path / ".claude" / "state").mkdir()
    mi, ms = tmp_path / "rebuilt.txt", tmp_path / "smoked.txt"
    (tmp_path / ".claude" / "scripts" / "lookup-rule.py").write_text(
        "import pathlib,os\npathlib.Path(%r).write_text(os.environ.get('RULE_INDEX_ACTIVE',''))\n" % str(mi), encoding="utf-8")
    (tmp_path / ".claude" / "scripts" / "smoke-test-screen.sh").write_text(
        '#!/usr/bin/env bash\nprintf "%%s|%%s" "$1" "$SMOKE_TEST_ACTIVE" > "%s"\n' % ms.as_posix(), encoding="utf-8")
    (tmp_path / ".claude" / "state" / "python-path.txt").write_text(sys.executable, encoding="utf-8")
    monkeypatch.delenv("RULE_INDEX_ACTIVE", raising=False)
    monkeypatch.delenv("SMOKE_TEST_ACTIVE", raising=False)
    m, Ctx = _tool_mod("post_edit_bg", monkeypatch, tmp_path)
    ctx = Ctx(json.dumps({"tool_name": "Edit", "tool_input": {"file_path": path}}))
    assert m.run(ctx) is None                                      # 결과는 로그 전용 — 디스패처 출력 없음
    for _ in range(80):
        if mi.exists() == index and ms.exists() == smoke:
            break
        time.sleep(0.1)
    time.sleep(0.3)
    assert mi.exists() == index and ms.exists() == smoke
    if index:
        assert mi.read_text() == "1"                               # 재귀 가드 환경 변수 전달
    if smoke:
        assert ms.read_text().endswith("|1") and "\\" not in ms.read_text()   # 경로 / 정규화 · 가드 전달


def test_r357_post_edit_bg_respects_recursion_guard(tmp_path, monkeypatch):
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    mi = tmp_path / "rebuilt.txt"
    (tmp_path / ".claude" / "scripts" / "lookup-rule.py").write_text(
        "import pathlib\npathlib.Path(%r).write_text('x')\n" % str(mi), encoding="utf-8")
    monkeypatch.setenv("RULE_INDEX_ACTIVE", "1")
    m, Ctx = _tool_mod("post_edit_bg", monkeypatch, tmp_path)
    m.run(Ctx('{"tool_name":"Edit","tool_input":{"file_path":"C:/x/.claude/rules/a.md"}}'))
    time.sleep(1.0)
    assert not mi.exists()


def test_r357_post_edit_ping_pong_in_process_keeps_korean(tmp_path, monkeypatch):
    """R357: post-edit-ping-pong.sh (동기 · bash 1 + python 3) → 디스패처 안 record · 종전 셸 경로는 한국어 미리보기를 깨뜨려 저장했다."""
    import shutil
    (tmp_path / "plugins").mkdir()
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    (tmp_path / ".claude" / "state").mkdir()
    (tmp_path / ".claude" / "logs").mkdir()
    shutil.copy(ROOT / ".claude" / "scripts" / "anti-ping-pong.py", tmp_path / ".claude" / "scripts" / "anti-ping-pong.py")
    monkeypatch.setenv("CLAUDE_SESSION_ID", "sess-r357")
    m, Ctx = _tool_mod("post_edit_ping_pong", monkeypatch, tmp_path)
    pl = {"tool_name": "Edit", "tool_input": {"file_path": "C:/x/a.py", "new_string": "한글 수정\n" + "x" * 300}}
    assert m.run(Ctx(json.dumps(pl, ensure_ascii=False))) is None
    assert m.run(Ctx(json.dumps(pl, ensure_ascii=False))) is None
    # R375 9f49ffab CI 검토: 느린 러너에서 둘째 기록이 0.5초 예산을 넘으면 내구 스풀로 보관된다(정상 설계) → 스풀 소비 뒤 정확히 2행
    #   (기대값 완화 아님 · 유실·중복 0 과 한글 보존을 함께 단언)
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import state_db as _sdb
    db = tmp_path / ".claude" / "state" / "orca.db"
    drained = _sdb.spool_drain(db, budget=30)
    assert drained["status"] in ("empty", "drained"), drained
    c = sqlite3.connect(str(db))
    rows = c.execute("select path, session_id, diff_preview from ping_pong_tracker").fetchall()
    c.close()
    assert len(rows) == 2 and rows[0] == ("C:/x/a.py", "sess-r357", ("한글 수정\n" + "x" * 300)[:200]) and rows[0] == rows[1]
    assert m.run(Ctx('{"tool_name":"Edit","tool_input":{}}')) is None   # 경로 없음 = 기록 안 함


def test_r357_post_impl_verify_skips_unrelated_edit_and_batches(tmp_path):
    """R357: post-impl-verify.sh 가 Edit 마다 변경 파일 전체를 다시 검사 (kit 실측 3.7초) →
    검사 대상 종류가 아닌 파일 수정이면 바로 끝 · 대상이면 종전과 같은 문구·순서 (파일마다 띄우던 python·file·grep 은 한 번씩)."""
    sh = ROOT / "plugins" / "review_qa" / "hooks" / "post-impl-verify.sh"
    r = tmp_path / "repo"
    r.mkdir()
    g = lambda *a: subprocess.run(["git", *a], cwd=r, capture_output=True)   # noqa: E731
    init_repo(r)
    (r / "base.py").write_text("x=1\n"); g("add", "."); g("commit", "-qm", "i")
    (r / "base.py").write_text("x=2\n"); g("commit", "-qam", "c")
    (r / "good.py").write_text("ok=1\n")
    (r / "bad.py").write_text("def (:\n")
    (r / "sp ace.py").write_text("def (:\n")
    (r / "u16.md").write_bytes("한글".encode("utf-16"))
    (r / "fine.md").write_text("fine\n")
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    from _common import bash_exe  # noqa: E402

    def run(inp):
        p = subprocess.run([bash_exe(), str(sh)], input=inp.encode(), cwd=r, capture_output=True, timeout=120)
        return p.returncode, (p.stdout + p.stderr).decode("utf-8", "replace")
    rc, out = run('{"tool_input":{"file_path":"C:\\x\\a.json"}}')
    assert (rc, out) == (0, "")                                    # 대상 아님 = 바로 끝
    want = ["[VERIFY FAIL] Python syntax error: bad.py", "[VERIFY FAIL] Python syntax error: sp ace.py",
            "[VERIFY FAIL] Wrong encoding (not UTF-8): u16.md", "[VERIFY] 3 errors found — task NOT complete"]
    for inp in ('{"tool_input":{"file_path":"C:\\x\\a.PY"}}', "{}", ""):
        rc, out = run(inp)
        assert rc == 2 and [l for l in out.splitlines() if l.strip()] == want, (inp, out)


def test_r357_settings_edit_hooks_folded_into_dispatcher():
    s = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    cmds = [h["command"] for ev in s["hooks"].values() for g in ev for h in g["hooks"]]
    for gone in ("post-edit-ping-pong.sh", "auto-smoke-test.sh", "index-rule-on-edit.sh"):
        assert not any(gone in c for c in cmds), gone
    assert not any("verify-after-edit-logger" in c and "bash -c" in c for c in cmds)   # bash 한 겹 제거
    src = (ROOT / ".claude" / "hooks" / "tool-dispatch.py").read_text(encoding="utf-8")
    assert '"post_edit_ping_pong", "Edit|Write|MultiEdit"' in src and '"post_edit_bg", "Edit|Write"' in src


def _mdl():
    spec = importlib.util.spec_from_file_location("mdl_r357", ROOT / ".claude" / "scripts" / "mcp-direct-launch.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_r357_mcp_direct_parse_and_entry(tmp_path):
    """R357: cmd /c npx -y <패키지> 등록 → 패키지·나머지 인자 해석 · package.json bin 으로 진입 파일 (npx 캐시 해시 폴더는 쓰지 않음)."""
    m = _mdl()
    P = m.parse_npx
    assert P({"command": "cmd", "args": ["/c", "npx", "-y", "@playwright/mcp"]}) == ("@playwright/mcp", "@playwright/mcp", [])
    assert P({"command": "cmd", "args": ["/c", "npx", "-y", "@canva/cli@latest", "mcp"]}) == ("@canva/cli@latest", "@canva/cli", ["mcp"])
    assert P({"command": "cmd", "args": ["/c", "npx", "pkg-a@1.2", "C:/x", "C:/y"]}) == ("pkg-a@1.2", "pkg-a", ["C:/x", "C:/y"])
    assert P({"command": "npx", "args": ["--yes", "mermaid-mcp-server"]}) == ("mermaid-mcp-server", "mermaid-mcp-server", [])
    for not_npx in ({"command": "uvx", "args": ["mcp-server-fetch"]}, {"command": "node", "args": ["x.js"]},
                    {"command": "cmd", "args": ["/c", "npx", "-y"]}, {"command": "cmd", "args": ["/c", "npx", "--flag"]}):
        assert P(not_npx) is None
    b = tmp_path / "orca-mcp"
    d = b / "node_modules" / "@canva" / "cli"
    d.mkdir(parents=True)
    (d / "cli.js").write_text("//")
    (d / "package.json").write_text('{"bin": {"canva": "./cli.js"}}')
    assert m.entry_file(b, "@canva/cli") == (d / "cli.js").resolve()
    d2 = b / "node_modules" / "mermaid-mcp-server"
    (d2 / "build").mkdir(parents=True)
    (d2 / "build" / "index.js").write_text("//")
    (d2 / "package.json").write_text('{"bin": "build/index.js"}')
    assert m.entry_file(b, "mermaid-mcp-server") == (d2 / "build" / "index.js").resolve()
    assert m.entry_file(b, "none-pkg") is None


def test_r357_mcp_direct_plan_user_and_local_scope(tmp_path, monkeypatch):
    m = _mdl()
    proj = tmp_path / "proj"
    proj.mkdir()
    cfg = {"mcpServers": {"a": {"command": "cmd", "args": ["/c", "npx", "-y", "pkg-a"]},
                          "f": {"command": "uvx", "args": ["mcp-server-fetch"]},
                          "done": {"command": "node", "args": ["C:/orca-mcp/x.js"]}},
           "projects": {str(proj).replace("\\", "/"): {"mcpServers": {"fs": {"command": "cmd", "args": ["/c", "npx", "pkg-fs", "C:/d"]}}},
                        "C:/other": {"mcpServers": {"o": {"command": "cmd", "args": ["/c", "npx", "pkg-o"]}}}}}
    (tmp_path / ".claude.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(m.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    got = sorted((s, n, spec, rest) for s, n, _e, spec, _p, rest in m.plan())
    assert got == [("local", "fs", "pkg-fs", ["C:/d"]), ("user", "a", "pkg-a", [])]   # uvx·이미 node·다른 프로젝트 = 제외


@pytest.mark.skipif(os.name != "nt", reason="Windows cmd 중계 손자 프로세스 재현")
def test_cfe0_mcp_launch_timeout_kills_grandchild_tree(tmp_path):
    """R375 cfe06603 (12-11): npm.cmd 처럼 cmd.exe 가 손자(node)를 띄워 출력 통로를 쥐고 있으면 subprocess.run(timeout) 은
    직계만 죽이고 기한 없이 다시 기다렸다 → _run_tree 는 기한에 트리째 종료하고 TimeoutExpired 를 올린다 (손자도 남지 않음)."""
    import subprocess
    import time
    m = _mdl()
    marker = "-n %d 127.0.0.9" % (40 + os.getpid() % 50)                # 손자 ping 명령줄에만 있는 고유 값
    fake = tmp_path / "fake-npm.cmd"
    fake.write_text("@echo off" + chr(13) + chr(10) + "ping %s > nul" % marker + chr(13) + chr(10), encoding="utf-8")
    t0 = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        m._run_tree([str(fake)], 2)
    assert time.monotonic() - t0 < 20                                   # 종전: ping 이 끝날 때까지(40초+) 대기
    time.sleep(1)
    left = subprocess.run(["powershell", "-NoProfile", "-Command",
                           "@(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*%s*' -and $_.Name -ne 'powershell.exe' }).Count" % marker],
                          capture_output=True, text=True).stdout.strip()
    assert left in ("0", ""), left                                     # cmd 와 손자 ping 모두 정리
    ok = m._run_tree(["cmd", "/c", "echo hi"], 10)
    assert ok.returncode == 0 and "hi" in ok.stdout                    # 정상 경로는 그대로 (출력·종료 코드)
    src = (ROOT / ".claude" / "scripts" / "mcp-direct-launch.py").read_text(encoding="utf-8")
    assert src.count("subprocess.run([npm") == 0 and "_run_tree([cli" in src and "_run_tree([n," in src


def test_0faec58a_direct_entries_retarget_to_real_node(tmp_path, monkeypatch):
    """0faec58a: PATH 의 node 가 중계 프로그램(Volta)이면 서버마다 중계 node → cmd → 실제 node 3개 → 등록 명령을 실제 node 로.
    대상 = 진입 파일이 orca-mcp 안이고 명령이 실제 node 가 아닌 것만 · 이미 실제 node·orca-mcp 밖·uvx 는 제외 · 명령 파일이 사라지면 즉시 재조정."""
    m = _mdl()
    base = tmp_path / "orca-mcp"
    (base / "node_modules" / "p").mkdir(parents=True)
    real = tmp_path / "image" / "node.exe"
    real.parent.mkdir()
    real.write_text("")
    ent = str(base / "node_modules" / "p" / "x.js")
    cfg = {"mcpServers": {"shim": {"command": "node", "args": [ent]},
                          "ok": {"command": str(real), "args": [ent]},
                          "outside": {"command": "node", "args": [str(tmp_path / "elsewhere.js")]},
                          "f": {"command": "uvx", "args": ["mcp-server-fetch"]}}}
    (tmp_path / ".claude.json").write_text(json.dumps(cfg), encoding="utf-8")
    monkeypatch.setattr(m.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setenv("ORCH_MCP_DIR", str(base))
    assert [n for _s, n, _e in m.retarget_plan(str(real))] == ["shim"]
    assert m.retarget_plan(None) == []
    assert m._missing_command() is False
    cfg["mcpServers"]["gone"] = {"command": str(tmp_path / "old" / "node.exe"), "args": [ent]}   # node 버전 바뀌어 옛 경로 사라짐
    (tmp_path / ".claude.json").write_text(json.dumps(cfg), encoding="utf-8")
    assert m._missing_command() is True
    assert sorted(n for _s, n, _e in m.retarget_plan(str(real))) == ["gone", "shim"]
    real_node = m.real_node()                        # 이 PC 의 실제 node — 있으면 실행 가능한 파일 (중계면 다른 경로)
    assert real_node is None or os.path.isfile(real_node)


def _stop_kit(tmp_path):
    import shutil
    w = tmp_path / "kit"
    (w / ".claude" / "hooks").mkdir(parents=True)
    shutil.copy(ROOT / ".claude" / "hooks" / "tool-dispatch.py", w / ".claude" / "hooks" / "tool-dispatch.py")
    shutil.copytree(ROOT / ".claude" / "hooks" / "prompt", w / ".claude" / "hooks" / "prompt",
                    ignore=shutil.ignore_patterns("__pycache__"))
    (w / ".claude" / "logs").mkdir()
    (w / "plugins").mkdir()
    spec = importlib.util.spec_from_file_location("td_r363", w / ".claude" / "hooks" / "tool-dispatch.py")
    sys.path.insert(0, str(w / ".claude" / "hooks" / "prompt"))
    td = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(td)
    return w, td


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_r363_stop_dispatcher_blocks_runs_async_and_kills_timeout(tmp_path):
    """R363: Stop 훅 18개(각각 Git 실행기+bash+conhost) → tool-dispatch stop 1개 · 동기 3개 차단 사유(exit 2·JSON block) 설정 순서로 보존 ·
    비동기 15개는 분리 실행기가 병렬 실행(응답 안 붙잡음 · 환경 변수·인자 전달) · timeout 넘으면 종료."""
    w, td = _stop_kit(tmp_path)
    m = (tmp_path / "marks")
    m.mkdir()
    M = m.as_posix()

    def put(rel, body):
        p = w.joinpath(*rel.split("/"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8", newline="\n")
    for name, interp, rel, args, tmo, env in td.STOP_ASYNC:
        if interp == "python":
            put(rel, "import sys\nd=sys.stdin.read()\nopen(r'%s/%s','w').write('ok:'+str(len(d)))\n" % (M, name))
        elif name == "auto-compact-check":
            put(rel, '#!/usr/bin/env bash\ncat >/dev/null\necho s > "%s/%s.start"\nsleep 25\necho d > "%s/%s"\n' % (M, name, M, name))
        else:
            put(rel, '#!/usr/bin/env bash\nd="$(cat)"\nprintf "ok|%%s|%%s|%%s" "${#d}" "${SYNC_IF_CHANGED:-}" "$*" > "%s/%s"\n' % (M, name))
    put(".claude/hooks/stop-request-ledger-gate.sh", '#!/usr/bin/env bash\ncat >/dev/null\necho "LEDGER-BLOCK 미완료" >&2\nexit 2\n')
    put(".claude/hooks/stop-standing-gate.sh", '#!/usr/bin/env bash\ncat >/dev/null\necho \'{"decision":"block","reason":"STANDING-REASON"}\'\n')
    put(".claude/hooks/stop-six-guards.sh", '#!/usr/bin/env bash\ncat >/dev/null\necho "[six-guards] WARN 참고" >&2\nexit 0\n')
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-X", "utf8", str(w / ".claude" / "hooks" / "tool-dispatch.py"), "stop"],
                       input=b'{"hook_event_name":"Stop","stop_hook_active":false}', capture_output=True, timeout=60)
    dt = time.perf_counter() - t0
    err = r.stderr.decode("utf-8", "replace")
    assert r.returncode == 2 and err.index("LEDGER-BLOCK") < err.index("STANDING-REASON") and "WARN 참고" not in err
    assert dt < 8                                                                   # 25초 잠드는 비동기 훅을 기다리지 않음
    names = [e[0] for e in td.STOP_ASYNC if e[0] != "auto-compact-check"]
    for _ in range(100):
        if all((m / n).exists() for n in names):
            break
        time.sleep(0.1)
    assert all((m / n).exists() for n in names), [n for n in names if not (m / n).exists()]
    assert (m / "sync-to-team").read_text().split("|")[2] == "1" and (m / "hook-08-ai-handoff").read_text().endswith("|auto")
    for _ in range(150):
        if "auto-compact-check: TIMEOUT" in ((w / ".claude" / "logs" / "tool-dispatch.log").read_text(encoding="utf-8")
                                             if (w / ".claude" / "logs" / "tool-dispatch.log").exists() else ""):
            break
        time.sleep(0.1)
    assert (m / "auto-compact-check.start").exists() and not (m / "auto-compact-check").exists()
    assert "auto-compact-check: TIMEOUT" in (w / ".claude" / "logs" / "tool-dispatch.log").read_text(encoding="utf-8")


def test_r363_stop_dispatcher_passes_when_no_block(tmp_path):
    w, td = _stop_kit(tmp_path)
    for name, interp, rel, args, tmo, env in td.STOP_SYNC + td.STOP_ASYNC:
        p = w.joinpath(*rel.split("/"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("import sys\nsys.stdin.read()\n" if interp == "python" else "#!/usr/bin/env bash\ncat >/dev/null\nexit 0\n",
                     encoding="utf-8", newline="\n")
    r = subprocess.run([sys.executable, "-X", "utf8", str(w / ".claude" / "hooks" / "tool-dispatch.py"), "stop"],
                       input=b"{}", capture_output=True, timeout=60)
    assert r.returncode == 0 and r.stdout == b"" and r.stderr == b""


def _r375_stop_gate_kit(tmp_path):
    """동기 원장 게이트는 시작 표식을 남기고 해제 파일이 생길 때까지 대기 · 비동기 훅은 **첫 줄**(입력 읽기 전)에서 시작 표식."""
    w, td = _stop_kit(tmp_path)
    m = tmp_path / "marks"
    m.mkdir()
    M = m.as_posix()

    def put(rel, body):
        p = w.joinpath(*rel.split("/"))
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8", newline="\n")
    for name, interp, rel, args, tmo, env in td.STOP_ASYNC:
        if interp == "python":
            put(rel, "open(r'%s/a-%s','w').write('s')\nimport sys\nsys.stdin.read()\n" % (M, name))
        else:
            put(rel, '#!/usr/bin/env bash\necho s > "%s/a-%s"\ncat >/dev/null\n' % (M, name))
    put(".claude/hooks/stop-request-ledger-gate.sh",
        '#!/usr/bin/env bash\ncat >/dev/null\necho s > "%s/s-start"\n'
        'for i in $(seq 1 400); do [ -f "%s/release" ] && break; sleep 0.05; done\necho d > "%s/s-end"\n' % (M, M, M))
    put(".claude/hooks/stop-standing-gate.sh", "#!/usr/bin/env bash\ncat >/dev/null\nexit 0\n")
    put(".claude/hooks/stop-six-guards.sh", "#!/usr/bin/env bash\ncat >/dev/null\nexit 0\n")
    return w, td, m


def _wait_for(pred, sec=30):
    end = time.time() + sec
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def test_r375_stop_async_hooks_wait_for_sync_end(tmp_path):
    """R375 25·26차: 비동기 실행기는 먼저 뜨지만 훅 15개는 동기 판정이 끝나야 시작 (CPU 경합 X) — 시간 판정 없이 순서로 확인 ·
    로그의 훅별 시간 = 그 훅 자신의 실행 시간."""
    w, td, m = _r375_stop_gate_kit(tmp_path)
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(w / ".claude" / "hooks" / "tool-dispatch.py"), "stop"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p.stdin.write(b"{}")
    p.stdin.close()
    p.stdin = None                                             # 3.12 이하 communicate() 는 닫힌 stdin 을 다시 flush 하다 ValueError
    assert _wait_for(lambda: (m / "s-start").exists())
    time.sleep(1.0)                                            # 비동기 훅이 (잘못) 먼저 뜰 여유를 줌
    assert not list(m.glob("a-*")), sorted(x.name for x in m.glob("a-*"))
    (m / "release").write_text("1")
    out, err = p.communicate(timeout=60)
    assert p.returncode == 0, err
    names = [e[0] for e in td.STOP_ASYNC]
    assert _wait_for(lambda: all((m / ("a-" + n)).exists() for n in names)), [n for n in names if not (m / ("a-" + n)).exists()]
    line = [ln for ln in (w / ".claude" / "logs" / "tool-dispatch.log").read_text(encoding="utf-8").splitlines()
            if "] stop total=" in ln][-1]
    ms = dict(re.findall(r" ([\w-]+)=(\d+)", line))
    assert int(ms["stop-standing-gate"]) < int(ms["stop-request-ledger-gate"]), line


def test_r375_stop_async_runs_even_if_dispatcher_killed_during_sync(tmp_path):
    """R375 26차 장애 주입: 동기 판정 도중 디스패처가 강제 종료돼도(상위 Stop timeout 등) 비동기 훅 15개는 실행됨
    (실행기는 이미 떠 있고 입력 파이프가 OS 에 의해 닫혀 진행)."""
    w, td, m = _r375_stop_gate_kit(tmp_path)
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(w / ".claude" / "hooks" / "tool-dispatch.py"), "stop"],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p.stdin.write(b"{}")
    p.stdin.close()
    p.stdin = None                                             # 3.12 이하 communicate() 는 닫힌 stdin 을 다시 flush 하다 ValueError
    assert _wait_for(lambda: (m / "s-start").exists())
    assert not list(m.glob("a-*"))
    p.kill()
    p.communicate(timeout=30)
    names = [e[0] for e in td.STOP_ASYNC]
    ok = _wait_for(lambda: all((m / ("a-" + n)).exists() for n in names), 40)
    (m / "release").write_text("1")                           # 남은 동기 게이트 정리
    assert ok, [n for n in names if not (m / ("a-" + n)).exists()]


def test_r375_stop_async_incomplete_input_skips_hooks_and_logs(tmp_path):
    """R375 27차: 길이 머리보다 짧은 본문(부모가 쓰다 끊김) → 비동기 훅을 부분 입력으로 돌리지 않고 기록만 (무조건 재실행 X)."""
    w, td, m = _r375_stop_gate_kit(tmp_path)
    r = subprocess.run([sys.executable, "-X", "utf8", str(w / ".claude" / "hooks" / "tool-dispatch.py"), "stop-async"],
                       input=b"100\n{\"a\":1}", capture_output=True, timeout=60)
    assert r.returncode == 0
    log = (w / ".claude" / "logs" / "tool-dispatch.log").read_text(encoding="utf-8")
    assert "stop-async skipped" in log and "입력 불완전" in log, log
    time.sleep(0.5)
    assert not list(m.glob("a-*"))


def test_r375_stop_async_gate_exceeds_settings_stop_timeout():
    """비동기 실행기 대기 상한은 안전 상한 — 실제 settings Stop timeout 과 동기 훅 timeout 보다 커야 정상 경로(EOF)가 먼저 온다."""
    s = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    stop_tmo = max(float(h.get("timeout") or 60) for g in s["hooks"]["Stop"] for h in g["hooks"])
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    spec = importlib.util.spec_from_file_location("td_r375gate", ROOT / ".claude" / "hooks" / "tool-dispatch.py")
    td = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(td)
    assert td.STOP_ASYNC_GATE_SEC > stop_tmo
    assert td.STOP_ASYNC_GATE_SEC > max(float(e[4]) for e in td.STOP_SYNC)


def _weekly_mod():
    import logging
    root_log = logging.getLogger()
    before = list(root_log.handlers)
    spec = importlib.util.spec_from_file_location("weekly_audit_r375", ROOT / ".claude" / "scripts" / "weekly-audit.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for h in list(root_log.handlers):                # 불러올 때 basicConfig 가 붙인 실제 운영 로그 핸들러 제거 (시험이 운영 로그에 안 씀)
        if h not in before:
            root_log.removeHandler(h)
            h.close()
    return m


def _weekly_tree(tmp_path, seed):
    import random
    rnd = random.Random(seed)
    stems = ["report", "repor", "reports", "audit-log", "audit_log", "auditlog2", "config", "konfig", "cfg", "x", "xy",
             "statusline-context", "statusline_context", "statusline-contexts", "a" * 40, "a" * 39 + "b"]
    for k in range(120):
        d = tmp_path / ("d%d" % rnd.randrange(6))
        d.mkdir(exist_ok=True)
        s = rnd.choice(stems) + ("" if rnd.random() < 0.5 else str(rnd.randrange(30)))
        (d / (s + rnd.choice([".py", ".md", ".txt", ""]))).write_text(str(k))


def test_r375_weekly_similar_scan_matches_bruteforce(tmp_path):
    """R375 SESSION-01: 주간 감사 유사 이름 탐색이 모든 쌍 비교(4.4만 파일 = 28시간) 대신 상한 거르기로 바뀌어도
    상위 10쌍의 비율 값은 원래 전수 비교와 같다 (같은 비율 사이 순서만 다를 수 있음)."""
    m = _weekly_mod()
    for seed in (1, 2, 3):
        root = tmp_path / ("t%d" % seed)
        root.mkdir()
        _weekly_tree(root, seed)
        files = [p for p in root.rglob("*") if p.is_file()]
        brute = []
        for i, f1 in enumerate(files):
            for f2 in files[i + 1:]:
                r = m.levenshtein_ratio(f1.name, f2.name)
                if 0.8 <= r < 1.0:
                    brute.append(r)
        brute = sorted(brute, reverse=True)[:10]
        got = [r for _a, _b, r in m.scan_similar_files(root)]
        assert [round(x, 9) for x in got] == [round(x, 9) for x in brute], (seed, got, brute)


def test_r375_weekly_similar_scan_time_limit_marks_partial(tmp_path, monkeypatch, caplog):
    """시간 상한을 넘으면 멈추고 partial 을 로그에 남김 (조용한 생략 X)."""
    m = _weekly_mod()
    _weekly_tree(tmp_path, 7)
    monkeypatch.setenv("WEEKLY_AUDIT_SIMILAR_SEC", "0")
    import logging
    with caplog.at_level(logging.INFO):
        m.scan_similar_files(tmp_path)
    assert "similar scan partial" in caplog.text


def test_r363_settings_stop_is_single_dispatcher_and_retired_for_targets():
    s = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    cmds = [h["command"] for g in s["hooks"]["Stop"] for h in g["hooks"]]
    assert cmds == ['python -X utf8 "$CLAUDE_PROJECT_DIR/.claude/hooks/tool-dispatch.py" stop']
    t = json.loads((ROOT / "setup" / "templates" / "settings.template.json").read_text(encoding="utf-8"))
    assert [h["command"] for g in t["hooks"]["Stop"] for h in g["hooks"]] == cmds
    ret = json.loads((ROOT / ".claude" / "scripts" / "retired-hooks.json").read_text(encoding="utf-8"))["Stop"]
    gone = set().union(*[set(x.get("hooks") or []) for x in (ret if isinstance(ret, list) else [ret])])
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    spec = importlib.util.spec_from_file_location("td_r363c", ROOT / ".claude" / "hooks" / "tool-dispatch.py")
    td = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(td)
    # 대상에서도 옛 18개 제거 · 12-25: settings Stop 에 직접 등록된 적 없는 새 항목은 퇴역 대상이 아님
    #   (merge-to-target.py 를 퇴역 목록에 넣으면 대상 3방향 병합이 건너뛰어짐 — merge-to-target.py `_retired_names` 소비처)
    never_direct = {"merge-to-target.py"}
    assert {e[2].rsplit("/", 1)[-1] for e in td.STOP_SYNC + td.STOP_ASYNC} - never_direct <= gone
    assert never_direct.isdisjoint(gone)


def test_r363_child_creationflags_inherits_console_when_present():
    """R363: 콘솔이 붙은 부모 = 0 (자식이 숨은 콘솔 상속 → conhost 안 생김) · 콘솔 없는 부모 = CREATE_NO_WINDOW (창 안 뜸)."""
    if os.name != "nt":
        pytest.skip("Windows 전용")
    code = ("import sys;sys.path.insert(0,sys.argv[1]);import _common as c;print(c.child_creationflags())")
    pdir = str(ROOT / ".claude" / "hooks" / "prompt")
    no_console = subprocess.run([sys.executable, "-c", code, pdir], capture_output=True, text=True,
                                creationflags=0x08000000 | 0x00000008).stdout.strip()      # DETACHED = 콘솔 없음
    with_console = subprocess.run([sys.executable, "-c", code, pdir], capture_output=True, text=True,
                                  creationflags=0x08000000).stdout.strip()                 # 숨은 새 콘솔
    assert no_console == str(0x08000000) and with_console == "0"


_R375_FLAG_NAMES = {"DETACHED_PROCESS": 0x8, "CREATE_NEW_CONSOLE": 0x10, "CREATE_NO_WINDOW": 0x08000000,
                    "CREATE_NEW_PROCESS_GROUP": 0x200, "CREATE_BREAKAWAY_FROM_JOB": 0x01000000}
_R375_HELPERS = {"child_creationflags", "_child_creationflags"}
_R375_BAD_BITS = 0x8 | 0x10                                   # DETACHED_PROCESS · CREATE_NEW_CONSOLE (창·콘솔 새로 생김)


def _r375_flag_offenders(src: str, allow=()):
    """creationflags 로 쓰이는 값을 호출 지점마다 AST 로 추적해 DETACHED_PROCESS·CREATE_NEW_CONSOLE 비트가 서는 곳 → [(줄, 사유)].
    R375 32차 후속 P0: 출처는 그 호출을 감싼 함수 범위 → 모듈 범위 순으로만 찾는다 (함수 인자 = 출처 불명) ·
    같은 이름의 대입이 여럿(재대입·분기·|=)이면 모든 후보를 평가해 하나라도 위험 비트면 위반 ·
    출처 불명은 파일 어딘가의 헬퍼 사용과 무관하게 '미해결' (종전: 모듈이 헬퍼를 한 번만 불러도 통과) ·
    allow = 승인된 예외 함수 이름 집합 (미해결만 면제 · 위험 비트는 면제 X). 파싱 실패는 SyntaxError 그대로."""
    import ast as _ast
    tree = _ast.parse(src)
    parent = {}
    for p in _ast.walk(tree):
        for c in _ast.iter_child_nodes(p):
            parent[c] = p
    _FN = (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.Lambda)

    def scope_of(n):
        while n in parent:
            n = parent[n]
            if isinstance(n, _FN):
                return n
        return None

    assigns, params = {}, {}
    for n in _ast.walk(tree):
        if isinstance(n, _FN):
            a = n.args
            params[n] = {x.arg for x in a.posonlyargs + a.args + a.kwonlyargs} | \
                {x.arg for x in (a.vararg, a.kwarg) if x is not None}
        tgt = val = None
        if isinstance(n, _ast.Assign):
            for t in n.targets:
                if isinstance(t, _ast.Name):
                    assigns.setdefault((scope_of(n), t.id), []).append(n.value)
        elif isinstance(n, (_ast.AnnAssign, _ast.AugAssign)) and isinstance(n.target, _ast.Name) and n.value is not None:
            tgt, val = n.target.id, n.value                  # x |= v → 후보에 v 추가 (위험 비트는 OR 로 남으므로 보수적)
        elif isinstance(n, _ast.NamedExpr):
            tgt, val = n.target.id, n.value
        elif isinstance(n, (_ast.For, _ast.AsyncFor)) and isinstance(n.target, _ast.Name):
            # for flags in (a, b) / (a, b) if c else (d,) → 원소 각각이 후보 · 그 밖의 반복 대상 = 출처 불명
            its = [n.iter.body, n.iter.orelse] if isinstance(n.iter, _ast.IfExp) else [n.iter]
            elts = []
            for it in its:
                if isinstance(it, (_ast.Tuple, _ast.List)):
                    elts += it.elts
                else:
                    elts.append(_ast.Constant(value=None))   # 계산 불가 표식 → 출처 불명
            assigns.setdefault((scope_of(n), n.target.id), []).extend(elts)
        if tgt:
            assigns.setdefault((scope_of(n), tgt), []).append(val)

    # R375 36차 검토: 모듈 안에서 헬퍼 이름을 직접 정의(가림)하면 그 정의의 return 값으로 평가 (이름만 보고 정상 처리 X)
    local_defs = {n.name: n for n in tree.body if isinstance(n, (_ast.FunctionDef, _ast.AsyncFunctionDef))}

    def lookup(name, sc):
        while True:
            if (sc, name) in assigns:
                if sc is not None and name in params.get(sc, ()):
                    # R375 36차 검토: 인자에 조건부로 대입하면 대입 안 된 갈래로 인자가 그대로 흐른다 → 출처 불명 후보 추가
                    return assigns[(sc, name)] + [_ast.Constant(value=None)]
                return assigns[(sc, name)]
            if sc is not None and name in params.get(sc, ()):
                return None                                  # 함수 인자 — 호출자마다 다름 = 출처 불명
            if sc is None:
                return None
            sc = scope_of(sc)

    def merge(vs):
        if any(isinstance(v, int) and v & _R375_BAD_BITS for v in vs):
            return next(v for v in vs if isinstance(v, int) and v & _R375_BAD_BITS)
        if any(v is None for v in vs) or not vs:
            return None
        if all(isinstance(v, int) for v in vs):
            out = 0
            for v in vs:
                out |= v
            return out
        return "helper"                                      # 헬퍼 또는 위험 비트 없는 정수뿐

    def ev(x, sc, depth=0):
        if depth > 12:
            return None
        if isinstance(x, _ast.Constant) and isinstance(x.value, int) and not isinstance(x.value, bool):
            return x.value
        if isinstance(x, _ast.Attribute) and x.attr in _R375_FLAG_NAMES:
            return _R375_FLAG_NAMES[x.attr]
        if isinstance(x, _ast.Name):
            if x.id in _R375_FLAG_NAMES:
                return _R375_FLAG_NAMES[x.id]
            cands = lookup(x.id, sc)
            if not cands:
                return None
            vs = []
            for c in cands:
                vs.append(ev(c, scope_of(c) if c in parent else sc, depth + 1))
            return merge(vs)
        if isinstance(x, _ast.BinOp) and isinstance(x.op, _ast.BitOr):
            a, b = ev(x.left, sc, depth + 1), ev(x.right, sc, depth + 1)
            if isinstance(a, int) and isinstance(b, int):
                return a | b
            return merge([a, b])
        if isinstance(x, _ast.Call):
            fn = x.func.attr if isinstance(x.func, _ast.Attribute) else getattr(x.func, "id", "")
            if fn == "getattr" and len(x.args) >= 2 and isinstance(x.args[1], _ast.Constant) \
                    and x.args[1].value in _R375_FLAG_NAMES:
                return _R375_FLAG_NAMES[x.args[1].value]      # getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if fn in _R375_HELPERS and isinstance(x.func, _ast.Name) and fn in local_defs:
                rets = [r.value for r in _ast.walk(local_defs[fn]) if isinstance(r, _ast.Return) and r.value is not None]
                return merge([ev(r, local_defs[fn], depth + 1) for r in rets]) if rets else None
            return "helper" if fn in _R375_HELPERS else None
        if isinstance(x, _ast.IfExp):
            return merge([ev(x.body, sc, depth + 1), ev(x.orelse, sc, depth + 1)])
        return None

    vals = []
    for n in _ast.walk(tree):
        if isinstance(n, _ast.Call):
            vals += [(k.value, n) for k in n.keywords if k.arg == "creationflags"]
            fa = n.func.attr if isinstance(n.func, _ast.Attribute) else ""
            # R375 36차 검토: kw.setdefault('creationflags', v)
            if fa == "setdefault" and len(n.args) >= 2 and isinstance(n.args[0], _ast.Constant) \
                    and n.args[0].value == "creationflags":
                vals.append((n.args[1], n))
            # R375 36차 검토: 함수의 **kwargs 를 subprocess 호출에 그대로 넘기면 호출자가 위험 비트를 넣을 수 있다 → 출처 불명
            if fa in ("Popen", "run", "call", "check_call", "check_output"):
                sc0 = scope_of(n)
                kwn = sc0.args.kwarg.arg if isinstance(sc0, _FN) and sc0.args.kwarg is not None else ""
                if kwn and any(k.arg is None and isinstance(k.value, _ast.Name) and k.value.id == kwn
                               for k in n.keywords):
                    vals.append((_ast.Constant(value=None), n))
        elif isinstance(n, _ast.Dict):
            vals += [(v, n) for k, v in zip(n.keys, n.values)
                     if isinstance(k, _ast.Constant) and k.value == "creationflags"]
        elif isinstance(n, _ast.Assign):
            for t in n.targets:
                if isinstance(t, _ast.Subscript) and isinstance(t.slice, _ast.Constant) and t.slice.value == "creationflags":
                    vals.append((n.value, n))
    out = []
    for expr, node in vals:
        sc = scope_of(node)
        v = ev(expr, sc)
        if isinstance(v, int) and v & _R375_BAD_BITS:
            out.append((node.lineno, f"creationflags={hex(v)} (DETACHED/NEW_CONSOLE)"))
        elif v is None and getattr(sc, "name", "<module>") not in allow:
            out.append((node.lineno, f"creationflags 값 출처 불명 ({getattr(sc, 'name', '<module>')})"))
    return out


R375_GATE_BAD = {
    "변수 경유": "import subprocess\nflags = 8\nsubprocess.Popen(['x'], creationflags=flags)\n",
    "여러 줄 0x0008": "import subprocess\nsubprocess.Popen(\n  ['x'],\n  creationflags=0x0008,\n)\n",
    "kw 대입": "import subprocess\nkw = {}\nkw['creationflags'] = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS\n",
    "별칭": "import subprocess as sp\nsp.Popen(['x'], creationflags=sp.CREATE_NEW_CONSOLE)\n",
    "dict 리터럴": "import subprocess\nkw = {'creationflags': 0x08000008}\n",
    "미해결 동적": "import subprocess\ndef f(v):\n  subprocess.Popen(['x'], creationflags=v)\n",
    # 32차 후속 P0: 호출 지점 provenance
    "무관 헬퍼 + 동적 인자": ("from _common import child_creationflags\nimport subprocess\n"
                       "def a():\n  subprocess.Popen(['x'], creationflags=child_creationflags())\n"
                       "def b(v):\n  subprocess.Popen(['y'], creationflags=v)\n"),
    "함수 범위가 모듈 헬퍼를 가림": ("from _common import child_creationflags\nimport subprocess\nf = child_creationflags()\n"
                          "def g():\n  f = 0x8\n  subprocess.Popen(['x'], creationflags=f)\n"),
    "재대입": ("from _common import child_creationflags\nimport subprocess\n"
            "def g():\n  f = child_creationflags()\n  f = 0x10\n  subprocess.Popen(['x'], creationflags=f)\n"),
    "분기 한쪽 위험": ("from _common import child_creationflags\nimport subprocess, os\n"
                "def g():\n  if os.name == 'nt':\n    f = child_creationflags()\n  else:\n    f = 8\n"
                "  subprocess.Popen(['x'], creationflags=f)\n"),
    "|= 로 위험 비트 추가": ("from _common import child_creationflags\nimport subprocess\n"
                      "def g():\n  f = child_creationflags()\n  f |= subprocess.DETACHED_PROCESS\n"
                      "  subprocess.Popen(['x'], creationflags=f)\n"),
    "**kw 전달 dict": ("import subprocess\ndef g():\n  kw = dict(creationflags=0x08000008)\n"
                    "  subprocess.Popen(['x'], **kw)\n"),
    "반복문 원소 한쪽 위험": ("from _common import child_creationflags\nimport subprocess\n"
                     "def g():\n  b = child_creationflags()\n  for f in (b, b | 8):\n"
                     "    subprocess.Popen(['x'], creationflags=f)\n"),
    "반복 대상 계산 불가": ("import subprocess\ndef g(xs):\n  for f in xs:\n    subprocess.Popen(['x'], creationflags=f)\n"),
    # R375 36차 검토 표적 검증에서 입증된 결함 4
    "인자에 조건부 헬퍼 대입": ("from _common import child_creationflags\nimport subprocess, os\n"
                       "def g(f):\n  if os.name == 'nt':\n    f = child_creationflags()\n"
                       "  subprocess.Popen(['x'], creationflags=f)\n"),
    "헬퍼 이름 가림(위험 반환)": ("import subprocess\ndef child_creationflags():\n  return 0x8\n"
                         "subprocess.Popen(['x'], creationflags=child_creationflags())\n"),
    "**kwargs 그대로 전달": "import subprocess\ndef g(**kw):\n  subprocess.Popen(['x'], **kw)\n",
    "setdefault 위험": ("import subprocess\ndef g():\n  kw = {}\n  kw.setdefault('creationflags', 8)\n"
                      "  subprocess.Popen(['x'], **kw)\n"),
}
R375_GATE_GOOD = {
    "헬퍼": "from _common import child_creationflags\nimport subprocess\nsubprocess.Popen(['x'], creationflags=child_creationflags())\n",
    "헬퍼 조합": "from _common import child_creationflags\nb = child_creationflags()\nkw = {'creationflags': b | 0x01000000}\n",
    "무관 참조": "import subprocess\nNAMES = ['DETACHED_PROCESS']\nX = subprocess.DETACHED_PROCESS\n",
    "숨김 그룹": "import subprocess\nsubprocess.Popen(['x'], creationflags=0x08000000 | 0x00000200)\n",
    "함수 안 헬퍼 변수": ("from _common import child_creationflags\nimport subprocess, os\n"
                   "def g():\n  base = child_creationflags() if os.name == 'nt' else 0\n"
                   "  subprocess.Popen(['x'], creationflags=base)\n"),
    "반복문 헬퍼·BREAKAWAY": ("from _common import child_creationflags\nimport subprocess, os\n"
                         "def g():\n  base = child_creationflags()\n"
                         "  for flags in ((base | 0x01000000, base) if os.name == 'nt' else (0,)):\n"
                         "    kw = {'creationflags': flags}\n    subprocess.Popen(['x'], **kw)\n"),
    "getattr 숨김": "import subprocess\nsubprocess.run(['x'], creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))\n",
    "모듈 헬퍼 변수": ("from _common import child_creationflags\nimport subprocess\nNOWIN = child_creationflags()\n"
                 "def g():\n  subprocess.Popen(['x'], creationflags=NOWIN)\n"),
    "헬퍼 이름 가림(안전 반환)": ("import subprocess\ndef child_creationflags():\n  return 0x08000000\n"
                         "subprocess.Popen(['x'], creationflags=child_creationflags())\n"),
    "kwargs 있어도 고정 dict 전달": ("import subprocess\ndef g(**opts):\n  kw = {'creationflags': 0x08000000}\n"
                             "  subprocess.Popen(['x'], **kw)\n"),
}


def test_r375_flag_gate_fixtures():
    """R375 31차: AST 게이트 위반/정상 예제 — 직전 토큰 검사가 놓치던 경우(별도 변수·여러 줄·0x0008·kw 대입·별칭)와
    무관 참조·헬퍼 사용은 통과.
    R375 32차 후속 P0: 호출 지점 provenance — 같은 파일의 무관한 헬퍼 호출이 위험 호출을 통과시키지 않음 ·
    함수 범위 가림·재대입·분기·|=·**kw 전달·반복문 원소 · getattr 숨김 상수 정상 (31차 판은 위반 3 놓침·정상 1 오탐)."""
    for k, s in R375_GATE_BAD.items():
        assert _r375_flag_offenders(s), k
    for k, s in R375_GATE_GOOD.items():
        assert _r375_flag_offenders(s) == [], (k, _r375_flag_offenders(s))
    assert _r375_flag_offenders("import subprocess\ndef g(v):\n  subprocess.Popen(['x'], creationflags=v)\n",
                                allow={"g"}) == []                     # 승인된 예외 함수 = 출처 불명만 면제
    assert _r375_flag_offenders("import subprocess\ndef g():\n  subprocess.Popen(['x'], creationflags=8)\n",
                                allow={"g"})                           # 위험 비트는 면제 X
    with pytest.raises(SyntaxError):
        _r375_flag_offenders("def (:\n")


def test_r376_no_detached_process_spawn_in_hooks_and_scripts():
    """R376 (2026-11-29): CREATE_NO_WINDOW | DETACHED_PROCESS 조합 금지 — MS 문서: NO_WINDOW 는 DETACHED 와 함께면 무시된다 →
    분리 프로세스에 콘솔이 없어 자식(git·bash)마다 콘솔 창이 보였다 (ai-collab refresh 1회차 = git 약 30회 = 창 30개 · 실측 재현 1창/호출).
    hooks·scripts 전수 (시험 파일 제외) 에 그 조합이 없고, 두 스크립트의 헬퍼가 DETACHED 비트를 내지 않는지."""
    import re as _re
    offenders = []
    for base in (ROOT / ".claude" / "hooks", ROOT / ".claude" / "scripts"):
        for f in base.rglob("*.py"):
            if "tests" in f.parts or "__pycache__" in f.parts:
                continue
            for i, line in enumerate(f.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                code = line.split("#", 1)[0]
                if _re.search(r"0x0*8000000\s*\|\s*0x0*8\b|0x0*8\s*\|\s*0x0*8000000|0x08000008", code):
                    offenders.append(f"{f.relative_to(ROOT)}:{i}")
    assert offenders == [], offenders
    # R375 29차(리뷰 P0 재발 방지 게이트): plugins/ 까지 · 이름 상수(DETACHED_PROCESS·CREATE_NEW_CONSOLE) 와 16진 0x8·0x10 비트를
    #   코드 토큰에서만 탐지 (문서 문자열·주석 제외) — 공통 헬퍼(child_creationflags) 를 우회하는 새 호출부를 CI 에서 잡는다
    # R375 31차 검토: 같은 줄 문자열 조건이라 flags=8 뒤 creationflags=flags·여러 줄·0x0008 이 빠지고 무관 참조는 잡히던 것 →
    #   AST 로 creationflags 값(키워드·dict·kw[...] 대입)을 계산(상수·별칭·모듈 단순 대입·| 조합) · 파싱 실패도 실패로 보고
    sym, unparsed = [], []
    for base in (ROOT / ".claude" / "hooks", ROOT / ".claude" / "scripts", ROOT / "plugins"):
        for f in base.rglob("*.py"):
            if "tests" in f.parts or "__pycache__" in f.parts:
                continue
            try:
                found = _r375_flag_offenders(f.read_text(encoding="utf-8", errors="replace"))
            except SyntaxError as e:
                unparsed.append(f"{f.relative_to(ROOT)}: {e.msg}")
                continue
            sym += [f"{f.relative_to(ROOT)}:{ln} {why}" for ln, why in found]
    assert unparsed == [], unparsed
    assert sym == [], sym
    for rel, fn in ((".claude/scripts/ai-collab-report.py", "_child_creationflags"),
                    (".claude/scripts/statusline_context.py", "_child_creationflags")):
        spec = importlib.util.spec_from_file_location("_r376_" + fn + str(len(rel)), ROOT / rel)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        flags = getattr(mod, fn)()
        assert flags & 0x00000008 == 0, (rel, hex(flags))
        if os.name == "nt":
            assert flags in (0, 0x08000000), (rel, hex(flags))


def test_r376_detached_child_opens_no_console_window(tmp_path):
    """R376 실행 축 (Windows): 정본 플래그로 띄운 분리 자식이 git 을 불러도 보이는 콘솔 창 0개 (종전 조합은 호출마다 1개)."""
    if os.name != "nt":
        pytest.skip("Windows 전용")
    import ctypes
    from ctypes import wintypes
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    from _common import child_creationflags
    child = tmp_path / "child.py"
    child.write_text("import subprocess\nfor _ in range(3):\n    subprocess.run(['git', '--version'], capture_output=True, timeout=30)\n",
                     encoding="utf-8")
    user32 = ctypes.windll.user32
    proc_t = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

    def visible_consoles() -> int:
        n = [0]

        def cb(h, _l):
            if user32.IsWindowVisible(h):
                cls = ctypes.create_unicode_buffer(64)
                user32.GetClassNameW(h, cls, 64)
                if cls.value in ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS"):
                    n[0] += 1
            return True
        user32.EnumWindows(proc_t(cb), 0)
        return n[0]

    def peak_new_windows(flags: int) -> int:
        base = visible_consoles()
        p = subprocess.Popen([sys.executable, "-X", "utf8", str(child)], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags)
        peak, t0 = base, time.time()
        while p.poll() is None and time.time() - t0 < 30:
            peak = max(peak, visible_consoles())
            time.sleep(0.03)
        return peak - base

    assert peak_new_windows(child_creationflags()) == 0
    assert peak_new_windows(0x08000000) == 0            # CREATE_NO_WINDOW 단독 = 숨은 콘솔 상속


def test_r375_edit_logger_and_teaching_folded_into_dispatcher(tmp_path, monkeypatch):
    """R375 Hook 경량화: Edit 마다 따로 뜨던 python 2개 → tool-dispatch in-process (5차 검토: logger 는 POST·시간 제한)."""
    for f in (ROOT / ".claude" / "settings.json", ROOT / "setup" / "templates" / "settings.template.json"):
        s = json.loads(f.read_text(encoding="utf-8"))
        cmds = [h["command"] for ev in s["hooks"].values() for g in ev for h in g["hooks"]]
        assert not any("verify-after-edit-logger" in c or "verify-teaching-doc-sections" in c for c in cmds), f
        assert any("post-impl-verify.sh" in c for c in cmds)                    # async 무거운 검사는 그대로
    src = (ROOT / ".claude" / "hooks" / "tool-dispatch.py").read_text(encoding="utf-8")
    pre, post = src.split("POST = [", 1)[0], src.split("POST = [", 1)[1].split("]\n", 1)[0]
    assert "verify_after_edit_logger" not in pre and '"verify_after_edit_logger", "Edit|Write"' in post   # 성공한 Edit 만
    assert '"post_edit_checks", "Edit|Write"' in post
    ret = json.loads((ROOT / ".claude" / "scripts" / "retired-hooks.json").read_text(encoding="utf-8"))
    flat = [h for ev in ("PreToolUse", "PostToolUse") for spec in ret[ev] for h in spec.get("hooks", [])]
    assert "verify-after-edit-logger.py" in flat and "verify-teaching-doc-sections.py" in flat


def _logger_script():
    spec = importlib.util.spec_from_file_location("veal_r375", ROOT / ".claude" / "scripts" / "verify-after-edit-logger.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_r375_record_edit_bounded_utc_normalized(tmp_path, monkeypatch):
    import re
    import sqlite3
    m = _logger_script()
    db = tmp_path / "orca.db"
    sqlite3.connect(db).close()
    # R375 abd6da1a CI 검토: 즉시 기록·재생 계약은 그 단계에만 충분한 예산을 명시해 결정적으로
    #   (느린 러너에서 0.5초를 본 기록이 다 써 'spooled'·재생 생략) · 잠금 단계는 기본 예산 그대로
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "5")
    a1, a2 = ("C:\\X\\a.py", "c:/x/./a.py") if os.name == "nt" else ("/x/a.py", "/x/./a.py")   # 플랫폼별 동등 표기
    assert m.record_edit(a1, db_path=db) == "ok"
    assert m.record_edit(a2, db_path=db) == "ok"                             # 같은 파일 다른 표기 → 같은 경로로 셈
    if os.name != "nt":
        assert m.normalize_path("/X/A\\b.py") == "/X/A\\b.py"              # POSIX: 대소문자·역슬래시 유지 (파일명 글자)
    rows = sqlite3.connect(db).execute("SELECT ts, file_path, edit_count, requery_pattern, reason FROM "
                                       "verify_after_edit_patterns ORDER BY id").fetchall()
    assert [r[2] for r in rows] == [1, 2] and len({r[1] for r in rows}) == 1
    assert all(r[3] is None for r in rows)                                    # 반복 수정만으로 재질의 단정 X
    assert rows[1][4] == "repeat_edit_1h" and re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", rows[0][0])   # UTC 한 형식
    monkeypatch.delenv("ORCH_HOOK_DB_TIMEOUT", raising=False)                # 잠금 단계 = 기본 예산 0.5초
    lock = sqlite3.connect(db, isolation_level=None)
    lock.execute("BEGIN EXCLUSIVE")                                           # 다른 쪽이 DB 를 잠금
    try:
        t0 = time.time()
        r = m.record_edit("C:/x/b.py", db_path=db)
        assert r == "spooled" and time.time() - t0 < 2.0                     # 응답 경로를 오래 붙잡지 않음 · 버리지 않고 스풀
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "5")                         # 재생 계약 단계 = 충분한 예산
    # 12-05 P0-4: verify_after_edit_patterns = 순서 의존 흐름 → c.py 는 남은 b.py 뒤에 줄 서고(바로 commit 하면 순서 뒤집힘)
    #   재생이 b → c 순으로 둘 다 반영 · c 자신의 commit 이 확인됐으므로 ok(ACK) · 재생 수 2
    assert m.record_edit("C:/x/c.py", db_path=db) == "ok+replay2"
    got = [r[0] for r in sqlite3.connect(db).execute("SELECT file_path FROM verify_after_edit_patterns ORDER BY id").fetchall()]
    assert [g.lower().replace("\\", "/")[-4:] for g in got[-2:]] == ["b.py", "c.py"]
    assert not (tmp_path / "hook-db-spool.jsonl").exists()
    assert m.record_edit("", db_path=db) == "skip:경로 없음"
    assert m.record_edit("C:/x/a.py", db_path=tmp_path / "none.db") == "skip:DB 없음"


def test_r375_doc_section_check_bounded_and_delivered(tmp_path, monkeypatch):
    m, Ctx = _tool_mod("post_edit_checks", monkeypatch, tmp_path)
    d = tmp_path / "docs"
    d.mkdir()

    def ctx_of(p):
        r = m.run(Ctx(json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(p)}})))
        return None if r is None else json.loads(r.out)["hookSpecificOutput"]["additionalContext"]
    g = d / "guide.md"
    g.write_text("# 제목\n본문에 흐름 강점 약점 확인 단계 같은 단어만 있음\n", encoding="utf-8")
    msg = ctx_of(g)
    assert msg and "8개" in msg                                                # 본문 키워드는 섹션으로 안 침 (제목·표만)
    g.write_text("# 핵심 한 줄\n| a | b |\n## 흐름\n## 강점\n## 약점\n## 강추\n## 우리 시스템\n## 점검\n", encoding="utf-8")
    assert ctx_of(g) is None
    big = d / "big_guide.md"
    big.write_bytes(b"# x\n" + b"a" * (2 * 1024 * 1024 + 10))
    assert "UNKNOWN" in ctx_of(big) and "상한" in ctx_of(big)                 # 큰 문서 = 미검사 진단
    dx = d / "guide.docx"
    dx.write_bytes(b"PK")
    assert "UNKNOWN" in ctx_of(dx)                                             # docx·pdf 는 응답 경로에서 추출 안 함
    assert ctx_of(d / "missing_guide.md") is not None and "읽기 실패" in ctx_of(d / "missing_guide.md")
    other = tmp_path / "src" / "a.md"
    other.parent.mkdir()
    other.write_text("x", encoding="utf-8")
    assert ctx_of(other) is None                                               # 교재 경로 아님 = 건너뜀


def test_r375_dispatcher_delivers_doc_context_end_to_end(tmp_path):
    """디스패처 실제 실행: 비차단 안내가 stdout JSON additionalContext 로 나간다 (예전 exit 1 stderr 는 Claude 에 안 감)."""
    d = tmp_path / "docs"
    d.mkdir()
    g = d / "guide.md"
    g.write_text("# 제목\n", encoding="utf-8")
    payload = json.dumps({"session_id": "t", "hook_event_name": "PostToolUse", "tool_name": "Edit",
                          "tool_input": {"file_path": str(g)}, "tool_response": {"success": True}})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "ORCHESTRATION_ROOT": str(tmp_path)}  # R802 Q12: 상태 DB 도 임시 폴더 (운영 file_audit 에 pytest 경로 행이 남던 것)
    t0 = time.time()
    r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude" / "hooks" / "tool-dispatch.py"), "post"],
                       input=payload.encode(), capture_output=True, env=env, timeout=60)
    assert r.returncode == 0
    out = json.loads(r.stdout.decode("utf-8"))
    assert "[teaching-doc]" in out["hookSpecificOutput"]["additionalContext"]
    assert time.time() - t0 < 30


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_r375_hook_db_writes_bounded_under_lock(tmp_path, monkeypatch):
    """R375 실측: orca.db 잠금 시 enforce-file-naming·post-edit-ping-pong 이 각 약 7.5초 응답 경로를 붙잡았다
    (sqlite 기본 5초 × 여러 문장) → 기록 전용 연결 대기 ORCH_HOOK_DB_TIMEOUT(기본 0.5초) · 못 잡으면 생략."""
    import importlib
    db = tmp_path / "orca.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE file_audit(ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP,session_id,action,path,size,hash,actor,reason)")  # 실제 스키마
    c.commit()
    c.close()
    out = {}
    for name in ("audit_file_write", "anti-ping-pong"):
        spec = importlib.util.spec_from_file_location("r375db_" + name.replace("-", "_"), ROOT / ".claude" / "scripts" / (name + ".py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        assert m._DB_TIMEOUT == 0.5 and hasattr(m, "_sdb")
        monkeypatch.setattr(m, "DB", db)
        out[name] = m
    lock = sqlite3.connect(db, isolation_level=None)
    lock.execute("BEGIN EXCLUSIVE")
    try:
        t0 = time.time()
        out["audit_file_write"].log_action("write", str(tmp_path / "x.py"), "t")     # 실패는 stderr 기록만
        try:
            out["anti-ping-pong"].record(str(tmp_path / "x.py"), "d", None, "s")
        except Exception:  # noqa: BLE001 — 훅 모듈이 예외를 삼키는 경로 (post_edit_ping_pong)
            pass
        assert time.time() - t0 < 3.0
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "5")                         # abd6da1a CI 검토: 재생 계약 단계만 충분한 예산 (잠금 단계는 기본)
    out["audit_file_write"].log_action("write", str(tmp_path / "x.py"), "t")
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM file_audit").fetchone()[0] == 2   # 잠금 중 1건은 스풀 → 이번에 함께 반영 (유실 0)


def test_r375_audit_file_write_bootstraps_empty_db_and_replays_spool(tmp_path, monkeypatch):
    """R375 T3: 정본 DDL이 없는 빈 DB에서도 file_audit 생성 및 잠금 스풀 재생이 된다."""
    import importlib.util

    db = tmp_path / "orca.db"
    sqlite3.connect(db).close()
    spec = importlib.util.spec_from_file_location("r375db_empty_audit", ROOT / ".claude" / "scripts" / "audit_file_write.py")
    audit = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(audit)
    monkeypatch.setattr(audit, "DB", db)
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "0.5")
    lock = sqlite3.connect(db, timeout=0, isolation_level=None)
    lock.execute("BEGIN EXCLUSIVE")
    try:
        assert audit.log_action("write", str(tmp_path / "first.py"), "first") == "spooled"
    finally:
        lock.execute("ROLLBACK")
        lock.close()

    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "5")
    audit.log_action("write", str(tmp_path / "second.py"), "second")
    rows = sqlite3.connect(db).execute("SELECT path FROM file_audit ORDER BY id").fetchall()
    assert [Path(r[0]).name for r in rows] == ["first.py", "second.py"]


def _sdb_mod():
    spec = importlib.util.spec_from_file_location("sdb_r375", ROOT / ".claude" / "scripts" / "lib" / "state_db.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _sdb_mod_replay():
    """R375 271936d2·abd6da1a CI 검토: 스풀 재생·이관 «의미» 시험 전용 — 느린 러너에서 기본 0.5초를 본 기록이 다 써 재생이 생략되면
    시간 문제로 의미 시험이 실패했다 → 이 적재본만 기본 예산 5초 (환경 변수가 있으면 그대로 · 전역·정본 기본값 불변 ·
    시간·기아 계약 시험(_sdb_mod · 명시 budget)은 그대로)."""
    m = _sdb_mod()
    m.HOOK_DB_BUDGET_DEFAULT = 5.0
    return m


@pytest.mark.parametrize("raw,want", [("abc", 0.5), ("nan", 0.5), ("-1", 0.5), ("inf", 0.5), ("99", 0.5),
                                      ("0.01", 0.5), ("1.5", 1.5), ("", 0.5)])
def test_r375_hook_db_budget_env_validated(monkeypatch, raw, want):
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", raw)
    assert _sdb_mod().hook_db_budget() == want


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_r375_bounded_session_total_deadline_and_spool_integrity(tmp_path):
    """문장마다 busy_timeout 을 새로 주지 않고 전체 마감 하나 · 스풀 손상 줄은 보존 · INSERT/CREATE 만 재생."""
    m = _sdb_mod()
    db = tmp_path / "orca.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE t(x)")
    c.commit()
    c.close()
    lock = sqlite3.connect(db, isolation_level=None)
    lock.execute("BEGIN EXCLUSIVE")
    try:
        t0 = time.time()
        r = m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [i]) for i in range(5)], budget=0.3)
        assert r == "spooled" and time.time() - t0 < 0.45                  # 5문장이어도 0.3초 마감 하나 (예전: 문장마다·단계마다 대기 2~2.7배)
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    d = m.spool_dir(db)
    assert len(list(d.glob("*.json"))) == 1                                # 이벤트 1건 = 파일 1개
    (d / "00000000000000000001-x.json").write_text("{broken", encoding="utf-8")
    (d / "00000000000000000002-x.json").write_text(json.dumps(
        {"id": "e2", "ops": [["DELETE FROM t", []]]}), encoding="utf-8")   # 재생 허용 안 됨
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [99])], budget=5).startswith("ok+replay1")   # abd6da1a CI 검토: 재생 계약 = 충분한 예산 명시
    assert sqlite3.connect(db).execute("SELECT COUNT(*) FROM t").fetchone()[0] == 6
    held = sorted(x.name for x in (d / "held").iterdir())
    assert len(held) == 2 and not list(d.glob("*.json"))                    # 손상·비허용은 지우지 않고 held/ 보존 (앞을 막지 않음)
    assert m.bounded_insert(tmp_path / "none.db", "t", []) == "skip:DB 없음"


def test_r375_audit_hash_capped_and_stat_safe(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("afw_r375", ROOT / ".claude" / "scripts" / "audit_file_write.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "HASH_MAX_BYTES", 100)
    big = tmp_path / "big.bin"
    big.write_bytes(b"x" * 1000)
    assert m._sha16(big) == "skip:size"                                     # 전체 파일 무제한 읽기 X · 실제 해시 아님을 값으로
    small = tmp_path / "s.bin"
    small.write_bytes(b"abc")
    assert len(m._sha16(small)) == 16
    monkeypatch.setattr(m, "DB", tmp_path / "none.db")
    assert m.log_action("write", str(tmp_path / "gone.py"), "t") == "skip:DB 없음"   # 없는 파일·DB 에도 예외 없음


def test_r375_doc_read_capped_even_if_file_grows(tmp_path, monkeypatch):
    m, Ctx = _tool_mod("post_edit_checks", monkeypatch, tmp_path)
    d = tmp_path / "docs"
    d.mkdir()
    g = d / "grow_guide.md"
    g.write_text("# x\n", encoding="utf-8")
    real_open = open
    reads = []

    class Grow:
        def __init__(self, *a, **k):
            self.f = real_open(*a, **k)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.f.close()

        def read(self, n=-1):
            reads.append(n)
            return b"#" * (n if n > 0 else 10)                             # stat 뒤 파일이 커진 상황

        def fileno(self):
            return self.f.fileno()
    monkeypatch.setattr(m, "open", Grow, raising=False)
    r = m.run(Ctx(json.dumps({"tool_input": {"file_path": str(g)}})))
    msg = json.loads(r.out)["hookSpecificOutput"]["additionalContext"]
    assert reads == [2 * 1024 * 1024 + 1] and "초과" in msg                  # 읽기량 = 상한+1 바이트로 묶임
    r2 = m.run(Ctx(json.dumps({"tool_input": {"file_path": "//server/share/docs/guide.md"}})))
    assert "네트워크" in json.loads(r2.out)["hookSpecificOutput"]["additionalContext"]


def _t_db(tmp_path):
    db = tmp_path / "orca.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE t(x)")
    c.commit()
    c.close()
    return db


def _t_rows(db):
    return [r[0] for r in sqlite3.connect(db).execute("SELECT x FROM t ORDER BY rowid")]


def _t_spool_one(m, db, x):
    assert m.spool_append(db, "t", [["INSERT INTO t VALUES(?)", [x]]], "test") == "spooled"


def _t_db26(tmp_path):
    (tmp_path / "state").mkdir()
    db = tmp_path / "state" / "orca.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE t(x)")
    c.commit()
    c.close()
    return db, tmp_path / "logs" / "hook-db-spool.log"


def test_r375_spool_replay_cursor_no_fixed_prefix_starvation(tmp_path):
    """R375 26차: 재생 1회 훑기 상한(2000)을 처리 못 하는 앞쪽 항목(젊은 임시 파일 2001개 · 이름순 맨 앞)이 다 차지해도
    다음 회차는 커서 뒤부터 훑어 뒤 이벤트가 반영됨 (예전 판 = 매 회차 같은 앞부분만 훑어 영영 미반영 · NTFS 이름순)."""
    m = _sdb_mod()
    db, _log = _t_db26(tmp_path)
    d = m.spool_dir(db)
    d.mkdir(parents=True, exist_ok=True)
    for i in range(m.SPOOL_SCAN_MAX + 1):
        (d / (".tmp-%06d" % i)).write_text("{")
    _t_spool_one(m, db, 5)
    for x in (100, 101, 102):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [x])], budget=5)   # abd6da1a CI 검토: 재생 계약 = 충분한 예산 명시 (느린 러너에서 재생 생략 → 5 미반영)
    assert 5 in _t_rows(db), _t_rows(db)
    assert len(list(d.glob(".tmp-*"))) == m.SPOOL_SCAN_MAX + 1          # 젊은 임시 파일은 그대로 (지우지 않음)


def _t_replay(m, db, budget=5.0):
    s = m.BoundedSession(db, budget)
    try:
        return m.spool_replay(s, db)
    finally:
        s.close()


def test_r375_spool_list_cut_advances_cursor(tmp_path, monkeypatch):
    """R375 27차: 이름 나열이 상한에 끊겨도 커서가 처음으로 돌아가지 않고 전진 → 앞쪽 젊은 임시 파일 뒤 이벤트가 반영됨
    (26차 판 = 끊김을 '다 훑음' 으로 보고 커서 초기화 → 같은 앞부분만 반복)."""
    m = _sdb_mod()
    db, _log = _t_db26(tmp_path)
    d = m.spool_dir(db)
    d.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(m, "SPOOL_LIST_MAX", 50)
    for i in range(120):
        (d / (".tmp-%06d" % i)).write_text("{")
    _t_spool_one(m, db, 5)
    for _ in range(8):
        _t_replay(m, db)
        if 5 in _t_rows(db):
            break
    assert 5 in _t_rows(db)
    assert len(list(d.glob(".tmp-*"))) == 120


def test_r375_spool_cursor_does_not_skip_unprocessed(tmp_path, monkeypatch):
    """R375 27차: 검사했지만 이번 회차에 손대지 못한 이벤트(회차당 20건 상한)는 커서가 넘어가지 않음 → 다음 회차가 이어서 처리
    (26차 판 = 처리 전에 커서를 마지막 검사 이름으로 옮겨 21~30번이 뒤로 밀림)."""
    m = _sdb_mod()
    db, _log = _t_db26(tmp_path)
    monkeypatch.setattr(m, "SPOOL_SCAN_MAX", 30)
    for x in range(1, 61):
        _t_spool_one(m, db, x)
    assert _t_replay(m, db) == 20
    assert _t_replay(m, db) == 20
    assert set(range(1, 41)) <= set(_t_rows(db)), sorted(_t_rows(db))


def test_r375_spool_replay_locked_keeps_cursor(tmp_path):
    """동시 재생: 다른 재생이 잠금을 쥐고 있으면 이 회차는 아무것도 안 하고 커서도 그대로."""
    m = _sdb_mod()
    db, _log = _t_db26(tmp_path)
    _t_spool_one(m, db, 1)
    d = m.spool_dir(db)
    cur = Path(str(d) + ".cursor")
    cur.write_text("keep", encoding="utf-8")
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import proc_lock as pl
    fd = pl.try_lock(str(d) + ".lock")
    assert fd is not None
    try:
        assert _t_replay(m, db) == 0
    finally:
        pl.release(fd)
    assert cur.read_text(encoding="utf-8") == "keep" and _t_rows(db) == []


def test_r375_spool_writer_scan_deadline_preserves_event(tmp_path, monkeypatch):
    """R375 26차: writer 상한 확인 탐색은 시간 상한 안에서만 · 다 못 세면 유실 대신 보존(spooled) + 진단."""
    m = _sdb_mod()
    db, log = _t_db26(tmp_path)
    d = m.spool_dir(db)
    d.mkdir(parents=True, exist_ok=True)
    for i in range(300):
        (d / ("%020d-1-x.json" % i)).write_text("{}")
    monkeypatch.setattr(m, "SPOOL_WRITE_SCAN_SEC", 0.0)
    assert m.spool_append(db, "t", [["INSERT INTO t VALUES(?)", [1]]], "test") == "spooled"
    assert "상한 확인 시간 초과" in log.read_text(encoding="utf-8")
    assert len(list(d.glob("*.json"))) == 301


def test_r375_spool_writer_slow_fsync_recorded_not_skipped(tmp_path, monkeypatch):
    """R375 26차: fsync 는 생략하지 않고(호출됨) 예산 밖 지연은 진단에 따로 남김."""
    m = _sdb_mod()
    db, log = _t_db26(tmp_path)
    real, calls = m.os.fsync, []

    def slow(fd):
        calls.append(fd)
        time.sleep(0.05)
        return real(fd)
    monkeypatch.setattr(m.os, "fsync", slow)
    monkeypatch.setattr(m, "SPOOL_FSYNC_WARN_SEC", 0.01)
    assert m.spool_append(db, "t", [["INSERT INTO t VALUES(?)", [1]]], "test") == "spooled"
    assert calls and "fsync 지연" in log.read_text(encoding="utf-8")
    assert len(list(m.spool_dir(db).glob("*.json"))) == 1


def test_r375_spool_permanent_error_does_not_block_queue(tmp_path):
    """영구 오류 이벤트(테이블 없음 등)가 맨 앞에 있어도 뒤 이벤트는 반영 · 그 이벤트는 failed/ 보관 (삭제 X · 진단)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    assert m.spool_append(db, "x", [["INSERT INTO no_such_table VALUES(?)", [1]]], "test") == "spooled"
    _t_spool_one(m, db, 7)
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [8])]) == "ok+replay1"
    assert sorted(_t_rows(db)) == [7, 8]
    d = m.spool_dir(db)
    assert not list(d.glob("*.json"))
    assert "no_such_table" in next((d / "failed").iterdir()).read_text(encoding="utf-8")


def test_r375_spool_append_during_replay_not_lost(tmp_path, monkeypatch):
    """7차 검토 P0-1 반례: 재생 도중(점유·삭제 직전) 다른 writer 가 스풀 → 예전 판은 그 기록이 사라짐(DB=[9,1]·스풀 없음)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    _t_spool_one(m, db, 1)
    real_replace, real_unlink, fired = m.os.replace, m.os.unlink, []

    def rep(a, b):
        if str(b).endswith(".inflight") and "claim" not in fired:
            fired.append("claim")
            _t_spool_one(m, db, 2)                                          # 점유 직전 끼어든 기록
        return real_replace(a, b)

    def unl(x):
        if str(x).endswith(".inflight") and "ack" not in fired:
            fired.append("ack")
            _t_spool_one(m, db, 3)                                          # 반영 후 삭제 직전 끼어든 기록
        return real_unlink(x)
    monkeypatch.setattr(m.os, "replace", rep)
    monkeypatch.setattr(m.os, "unlink", unl)
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [9])])
    monkeypatch.setattr(m.os, "replace", real_replace)
    monkeypatch.setattr(m.os, "unlink", real_unlink)
    for _ in range(3):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [10])])
    rows = _t_rows(db)
    assert sorted(x for x in rows if x < 9) == [1, 2, 3]                    # 끼어든 기록 유실 0 · 중복 0
    assert not list(m.spool_dir(db).glob("*.json"))


@pytest.mark.parametrize("done_fails", [False, True])
def test_r375_spool_ack_failure_no_duplicate(tmp_path, monkeypatch, done_fails):
    """7차 검토 P0-2 반례: DB commit 뒤 스풀 정리 실패 → 예전 판은 다음 회차에 같은 기록 재반영(DB=[9,1,10,1])."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    _t_spool_one(m, db, 1)
    real_replace, real_unlink = m.os.replace, m.os.unlink

    def unl(x):
        if str(x).endswith(".inflight"):
            raise OSError("injected")
        return real_unlink(x)

    def rep(a, b):
        if done_fails and str(b).endswith(".done"):
            raise OSError("injected")
        return real_replace(a, b)
    monkeypatch.setattr(m.os, "unlink", unl)
    monkeypatch.setattr(m.os, "replace", rep)
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [9])]) == "ok+replay1"
    monkeypatch.setattr(m.os, "unlink", real_unlink)
    monkeypatch.setattr(m.os, "replace", real_replace)
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [10])]) == "ok"
    assert _t_rows(db) == [9, 1, 10]                                       # 중복 반영 없음
    d = m.spool_dir(db)
    assert not list(d.glob("*.done")) and not list(d.glob("*.inflight"))
    assert not (d / "unknown").exists()                                  # 남은 점유 파일은 반영 증거로 정리 (재생 X · 불명 처리 X)


def test_r375_spool_event_prevalidated_no_partial_commit(tmp_path):
    """7차 검토 P0-3 반례: 한 이벤트에 INSERT(1)+DELETE → 예전 판은 앞 INSERT 까지 커밋(DB=[9,1,2])."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    d = m.spool_dir(db)
    d.mkdir()
    (d / "00000000000000000001-a.json").write_text(json.dumps(
        {"id": "a", "ops": [["INSERT INTO t VALUES(?)", [1]], ["DELETE FROM t", []]]}), encoding="utf-8")
    (d / "00000000000000000002-b.json").write_text(json.dumps(
        {"id": "b", "ops": [["INSERT INTO t VALUES(?); DELETE FROM t", [2]]]}), encoding="utf-8")
    _t_spool_one(m, db, 3)
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [9])]) == "ok+replay1"
    assert _t_rows(db) == [9, 3]                                           # 비허용 이벤트는 한 문장도 실행 안 함
    assert len(list((d / "held").iterdir())) == 2


def test_r375_spool_legacy_file_migrated_once(tmp_path):
    """예전 단일 파일 스풀(JSON 줄)은 이벤트 파일로 1회 이관 후 반영 · 손상 줄은 held/ 보존."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    m.spool_path(db).write_text(json.dumps({"kind": "t", "ops": [["INSERT INTO t VALUES(?)", [5]]]}) + "\n{bad\n",
                                encoding="utf-8")
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [9])]) == "ok+replay1"
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [10])]) == "ok"
    assert _t_rows(db) == [9, 5, 10] and not m.spool_path(db).exists()
    held = sorted(x.name for x in (m.spool_dir(db) / "held").iterdir())   # 손상 줄 1 + 원본(손상 줄이 있어 삭제 X · 19차 검토)
    assert len(held) == 2 and any(x.startswith("hook-db-spool.jsonl.migrating.") for x in held)   # 원본 = 세대 붙은 이름


def test_r375_ping_pong_spool_keeps_event_time_and_schema(tmp_path, monkeypatch):
    """스풀 재생 때 발생 시각 보존(DEFAULT CURRENT_TIMESTAMP 아님) · 표 생성문 동봉 · 미확인은 None(실제 0 과 구분)."""
    spec = importlib.util.spec_from_file_location("app_r375", ROOT / ".claude" / "scripts" / "anti-ping-pong.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    db = tmp_path / "orca.db"
    sqlite3.connect(db).close()                                             # 표 없음
    monkeypatch.setattr(m, "DB", db)
    # 9c7a7961 Windows 필수 CI 간헐 실패(둘째 record → None): 느린 러너에서 기본 기록 예산 0.5초 안에 재생+삽입을 못 끝내면 스풀 →
    #   이 시험은 «재생 때 발생 시각 보존» 의미 시험이라 c50b7dfd(_sdb_mod_replay)와 같이 이 적재본만 예산 5초 (정본 기본값 불변 · 시험 뒤 원복)
    monkeypatch.setattr(m._sdb, "HOOK_DB_BUDGET_DEFAULT", 5.0)
    lock = sqlite3.connect(db, isolation_level=None)
    lock.execute("BEGIN EXCLUSIVE")
    try:
        assert m.record("a.py", "d", None, "s") is None                    # 미확인 (예전 판: 0)
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    ev = json.loads(next(m._sdb.spool_dir(db).glob("*.json")).read_text(encoding="utf-8"))
    ts = ev["ops"][0][1][0]
    assert ev["setup"] and len(ts) == 19
    time.sleep(1.1)
    from datetime import datetime as _dt, timezone as _tz
    t_before = _dt.now(_tz.utc).replace(microsecond=0)
    n = m.record("b.py", "d", None, "s")
    t_after = _dt.now(_tz.utc).replace(microsecond=0)
    # 8b0cb3e1 P1: 완화로 회귀를 숨기지 않게 — 반환값과 별도로 독립 DB 조회로 행·발생 시각·스키마·최종 횟수를 정확히 검사
    #   (0.5초 운영 예산·스풀 ACK 계약은 별도 시험 그대로: test_r375_hook_db_budget_env_validated · test_r375_spool_ack_failure_no_duplicate ·
    #    test_r375_80_spool_starves_under_tight_hook_budget_and_drain_completes)
    c = sqlite3.connect(db)
    try:
        cols = [r[1] for r in c.execute("PRAGMA table_info(ping_pong_tracker)")]
        rows = c.execute("SELECT path, ts, hunk_hash, session_id FROM ping_pong_tracker ORDER BY path").fetchall()
        hb = next(r[2] for r in rows if r[0] == "b.py")
        cnt_b = c.execute("SELECT COUNT(*) FROM ping_pong_tracker WHERE path='b.py' AND hunk_hash=?", (hb,)).fetchone()[0]
    finally:
        c.close()
    assert {"ts", "path", "hunk_hash", "goal_id", "session_id", "diff_preview"} <= set(cols)   # 스키마 (setup 동봉 재생)
    assert [r[0] for r in rows] == ["a.py", "b.py"] and all(r[3] == "s" for r in rows)    # 정확히 2행 · 중복 재생 0
    assert rows[0][1] == ts and len(rows[1][1]) == 19                                      # 재생돼도 발생 시각 그대로
    # 8fedc1cd 보류(86202371): b.py 는 길이만 보던 것 → 실제 발생 시각 창 [record 호출 직전, 직후] 안 UTC 인지 정확 대조
    #   (재생 시각·DB 기본 CURRENT_TIMESTAMP 로 바뀌면 창 밖 · 첫 행 a.py 보다 늦어야 함)
    tb = _dt.strptime(rows[1][1], "%Y-%m-%d %H:%M:%S").replace(tzinfo=_tz.utc)
    assert t_before <= tb <= t_after, (t_before, tb, t_after)
    assert rows[1][1] > rows[0][1]
    assert cnt_b == 1 and n in (cnt_b, None)  # 반환값 = 실제 횟수(1) · 훅 지연 상한 0.2초 초과의 미확인(None)만 허용 (0·2+ = 결함)


def _t_inflight(m, db, x, eid, gen=True):
    d = m.spool_dir(db)
    d.mkdir(exist_ok=True)
    rec = {"id": eid, "ops": [["INSERT INTO t VALUES(?)", [x]]]}
    if gen:
        rec["gen"] = m.SPOOL_GEN
    (d / f"{eid}.inflight").write_text(json.dumps(rec), encoding="utf-8")


def test_r375_spool_crash_after_claim_is_replayed(tmp_path):
    """18차 검토 P0: 점유 직후·commit 직전 종료로 남은 .inflight → 반영 증거 없음 = commit 안 됨 → 재생 (영구 미반영 X)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    _t_inflight(m, db, 1, "00000000000000000001-claim")
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [9])]) == "ok+replay1"
    assert _t_rows(db) == [9, 1]
    assert not list(m.spool_dir(db).iterdir()) or not list(m.spool_dir(db).glob("*.*"))


def test_r375_spool_crash_after_commit_not_replayed(tmp_path):
    """commit 직후·삭제 전 종료 → 증거 있음 → 정리만 (재생 X · 중복 X)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    c = sqlite3.connect(db)
    c.execute(m.SPOOL_APPLIED_DDL)
    c.execute("INSERT INTO t VALUES(1)")
    c.execute("INSERT INTO hook_spool_applied VALUES('00000000000000000001-done', 't', 'x')")   # 같은 트랜잭션으로 반영된 상태
    c.commit()
    c.close()
    _t_inflight(m, db, 1, "00000000000000000001-done")
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [9])]) == "ok"
    assert _t_rows(db) == [1, 9]
    assert not list(m.spool_dir(db).glob("*.inflight"))


def test_r375_spool_crash_mid_transaction_rolls_back_and_replays(tmp_path, monkeypatch):
    """SQL 실행 뒤 commit 직전 종료 → 증거·데이터 모두 rollback (원자성) → 다음 회차 재생 1회."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    _t_spool_one(m, db, 1)

    class Crash(BaseException):
        pass
    real = m.BoundedSession.commit
    calls = []

    def boom(self):
        calls.append(1)
        if len(calls) == 2:                                                 # 1번째 = 본 기록 · 2번째 = 스풀 재생 commit
            raise Crash()
        return real(self)
    monkeypatch.setattr(m.BoundedSession, "commit", boom)
    try:
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [9])])
    except Crash:
        pass
    monkeypatch.setattr(m.BoundedSession, "commit", real)
    assert _t_rows(db) == [9] and list(m.spool_dir(db).glob("*.inflight"))    # 프로세스 종료 흉내 · 점유 파일 남음
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [10])]) == "ok+replay1"
    assert _t_rows(db) == [9, 10, 1]


def test_r375_spool_concurrent_consumers_no_duplicate(tmp_path):
    """동시 소비자 여러 개 → OS 잠금 + 반영 증거로 이벤트당 정확히 1회."""
    import threading
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    for x in range(1, 31):
        _t_spool_one(m, db, x)
    errs = []

    def worker(k):
        try:
            for j in range(4):
                m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [1000 + k * 10 + j])], budget=2.0)
        except Exception as e:  # noqa: BLE001
            errs.append(e)
    ts = [threading.Thread(target=worker, args=(k,)) for k in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    for _ in range(5):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [5000])], budget=2.0)
    rows = [x for x in _t_rows(db) if x < 1000]
    assert not errs and sorted(rows) == list(range(1, 31))                 # 유실 0 · 중복 0


def test_r375_spool_legacy_migration_interrupted_no_duplicate(tmp_path, monkeypatch):
    """18차 검토 P0: 이관 도중 실패 → 그 회차는 소비 안 함 · 재시작해도 같은 이벤트 1회만 (결정적 id + 반영 증거)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    lines = [json.dumps({"kind": "t", "ts": i, "ops": [["INSERT INTO t VALUES(?)", [i]]]}) for i in range(1, 6)]
    m.spool_path(db).write_text("\n".join(lines) + "\n", encoding="utf-8")
    real = m.os.replace
    n = []

    def flaky(a, b):
        if ".tmp-" in str(a) and "legacy" in str(a):
            n.append(1)
            if len(n) == 3:
                raise OSError("injected")                                   # 3번째 이벤트 생성 중 실패
        return real(a, b)
    monkeypatch.setattr(m.os, "replace", flaky)
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [9])]) == "ok"   # 이관 실패 회차 = 소비 안 함
    monkeypatch.setattr(m.os, "replace", real)
    assert _t_rows(db) == [9]
    for _ in range(3):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [10])])
    assert sorted(x for x in _t_rows(db) if x < 9) == [1, 2, 3, 4, 5]
    assert not m.spool_path(db).with_name("hook-db-spool.jsonl.migrating").exists()


def test_r375_spool_legacy_migration_bounded_batches(tmp_path, monkeypatch):
    """큰 예전 스풀은 SPOOL_MIGRATE_BATCH 줄씩 · 진행 위치 기록 후 다음 회차 이어서 (한 회차 전체 읽기·쓰기 X)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    monkeypatch.setattr(m, "SPOOL_MIGRATE_BATCH", 3)
    lines = [json.dumps({"kind": "t", "ts": i, "ops": [["INSERT INTO t VALUES(?)", [i]]]}) for i in range(1, 8)]
    m.spool_path(db).write_text("\n".join(lines) + "\n", encoding="utf-8")
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert len([x for x in _t_rows(db) if x < 100]) == 3
    assert m.spool_path(db).with_name("hook-db-spool.jsonl.migrating.pos").exists()
    for _ in range(4):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == list(range(1, 8))


def _t_legacy(m, db, xs):
    m.spool_path(db).write_text("".join(json.dumps({"kind": "t", "ts": 1, "ops": [["INSERT INTO t VALUES(?)", [x]]]}) + "\n"
                                        for x in xs), encoding="utf-8")


def test_r375_spool_upgrade_old_inflight_not_replayed(tmp_path):
    """19차 검토 P0: 이전 판(세대 없음)이 commit 뒤 정리 실패로 남긴 .inflight → 증거 없어도 재생 X · unknown/ 보존."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    c = sqlite3.connect(db)
    c.execute("INSERT INTO t VALUES(1)")                                    # 이전 판이 이미 반영한 상태
    c.commit()
    c.close()
    _t_inflight(m, db, 1, "00000000000000000001-old", gen=False)
    assert m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [9])]) == "ok"
    assert _t_rows(db) == [1, 9]                                            # 중복 반영 X
    assert [x.name for x in (m.spool_dir(db) / "unknown").iterdir()] == ["00000000000000000001-old.inflight"]


def test_r375_spool_new_events_carry_generation(tmp_path):
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    assert m.spool_append(db, "t", [("INSERT INTO t VALUES(?)", [1])], "x") == "spooled"
    rec = json.loads(next(m.spool_dir(db).glob("*.json")).read_text(encoding="utf-8"))
    assert rec["gen"] == m.SPOOL_GEN


def test_r375_spool_stale_checkpoint_not_reused_for_new_file(tmp_path):
    """19차 검토 P0: 이전 이관의 진행 파일이 남은 채 새 예전 스풀 파일이 오면 → 새 세대로 처음부터 (건너뛰기·원본 삭제 X)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    pos_f = m.spool_path(db).with_name("hook-db-spool.jsonl.migrating.pos")
    pos_f.write_text("200 5", encoding="ascii")                           # 직전 판 형식 진행 파일이 정리 실패로 남음
    _t_legacy(m, db, [1, 2, 3])
    for _ in range(3):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 2, 3]


def test_r375_spool_same_content_separate_files_both_applied(tmp_path):
    """같은 내용의 별도 예전 스풀 파일 2개 → 세대가 달라 각각 반영 (내용 해시 id 충돌로 두 번째가 사라지지 않음)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    for _ in range(2):
        _t_legacy(m, db, [1, 2])
        for _ in range(2):
            m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 1, 2, 2]


def test_r375_spool_checkpoint_size_mismatch_preserves_original(tmp_path):
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    mig = m.spool_path(db).with_name("hook-db-spool.jsonl.migrating")
    mig.write_text(json.dumps({"kind": "t", "ops": [["INSERT INTO t VALUES(?)", [1]]]}) + "\n", encoding="utf-8")
    mig.with_name(mig.name + ".pos").write_text(json.dumps({"gen": "bbbbbbbbbbbb", "pos": 0, "idx": 0, "size": 5, "held": 0}),
                                                 encoding="ascii")
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert _t_rows(db) == [100]
    kept = [x.name for x in (m.spool_dir(db) / "unknown").iterdir()]
    assert any(x.startswith(mig.name + ".") and not x.startswith(mig.name + ".pos") for x in kept)   # 원본 보존 (삭제 X)
    assert any(x.startswith(mig.name + ".pos.") for x in kept)             # 체크포인트도 함께 보존


def test_r375_spool_oversize_legacy_line_keeps_original(tmp_path, monkeypatch):
    """상한 초과 줄은 읽기량 묶음 · 나머지 줄은 이관 · 원본은 끝나도 held/ 보존."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    monkeypatch.setattr(m, "SPOOL_EVENT_MAX_BYTES", 200)
    big = json.dumps({"kind": "t", "ops": [["INSERT INTO t VALUES(?)", ["x" * 1000]]]})
    ok = [json.dumps({"kind": "t", "ops": [["INSERT INTO t VALUES(?)", [i]]]}) for i in (1, 2)]
    m.spool_path(db).write_text(ok[0] + "\n" + big + "\n" + ok[1] + "\n", encoding="utf-8")
    for _ in range(2):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if isinstance(x, int) and x < 100) == [1, 2]
    assert any(x.name.startswith("hook-db-spool.jsonl.migrating.") for x in (m.spool_dir(db) / "held").iterdir())


def test_r375_spool_old_format_checkpoint_resumes_idempotently(tmp_path, monkeypatch):
    """19차 판(1cc2334b)이 남긴 'pos idx' 체크포인트 → 같은 id(파일 해시)로 이어 감 · 이미 만든 이벤트와 중복 X."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    monkeypatch.setattr(m, "SPOOL_MIGRATE_BATCH", 2)
    _t_legacy(m, db, [1, 2, 3, 4])
    sp = m.spool_path(db)
    mig = sp.with_name(sp.name + ".migrating")
    import hashlib
    os.replace(sp, mig)
    raw = mig.read_bytes()
    fid = hashlib.sha1(raw).hexdigest()[:12]
    first = raw.split(b"\n")[0].decode("utf-8").rstrip("\r")              # Windows write_text = CRLF
    d = m.spool_dir(db)
    d.mkdir()
    name = f"00000000000000000000-legacy-{fid}-000000-{hashlib.sha1(first.encode('utf-8')).hexdigest()[:8]}"
    (d / f"{name}.json").write_text(json.dumps({"id": name, "kind": "t", "ops": [["INSERT INTO t VALUES(?)", [1]]]}),
                                    encoding="utf-8")                   # 19차 판이 만든 첫 이벤트
    mig.with_name(mig.name + ".pos").write_text("0 0", encoding="ascii")  # 진행 기록 전에 끊긴 상태
    for _ in range(4):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 2, 3, 4]



def _t_mig(m, db):
    sp = m.spool_path(db)
    return sp.with_name(sp.name + ".migrating"), sp.with_name(sp.name + ".migrating.pos")


def _t_lines(m, db, xs, bad=False):
    rows = [json.dumps({"kind": "t", "ts": 1, "ops": [["INSERT INTO t VALUES(?)", [x]]]}) for x in xs]
    if bad:
        rows.append("{bad")
    m.spool_path(db).write_text(chr(10).join(rows) + chr(10), encoding="utf-8")


def test_r375_spool_two_damaged_batches_both_preserved(tmp_path):
    """20차 검토 P0: 손상 줄이 있는 예전 스풀 배치 2개를 차례로 이관 → 원본 2개 모두 보존 (같은 이름 덮어쓰기 X)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    for xs in ([1], [2]):
        _t_lines(m, db, xs, bad=True)
        for _ in range(2):
            m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    held = [x.name for x in (m.spool_dir(db) / "held").iterdir() if x.name.startswith("hook-db-spool.jsonl.migrating")]
    assert len(held) == 2
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 2]


def test_r375_spool_park_failure_keeps_checkpoint(tmp_path, monkeypatch):
    """보존 이동이 실패하면 체크포인트를 지우지 않고 '이관 끝' 로그도 남기지 않음 → 다음 회차 재시도."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    _t_lines(m, db, [1], bad=True)
    mig, pos_f = _t_mig(m, db)
    real = m.os.replace

    def flaky(a, b):
        if str(a).endswith(".migrating") and "held" in str(b):
            raise OSError("injected")
        return real(a, b)
    monkeypatch.setattr(m.os, "replace", flaky)
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert mig.exists() and pos_f.exists()
    log = tmp_path / "logs" / "hook-db-spool.log"
    assert "이관 끝" not in (log.read_text(encoding="utf-8") if log.exists() else "")
    monkeypatch.setattr(m.os, "replace", real)
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert not mig.exists() and not pos_f.exists()
    assert any(x.name.startswith(mig.name + ".") for x in (m.spool_dir(db) / "held").iterdir())
    assert sorted(x for x in _t_rows(db) if x < 100) == [1]


def test_r375_spool_corrupt_checkpoint_preserved_not_reidentified(tmp_path, monkeypatch):
    """20차 검토 P0: 세대 id 로 일부 이벤트를 만든 뒤 체크포인트가 손상 → 파일 해시 id 로 다시 만들지 않음 · 원본·체크포인트 unknown/ 보존."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    monkeypatch.setattr(m, "SPOOL_MIGRATE_BATCH", 2)
    _t_lines(m, db, [1, 2, 3, 4])
    mig, pos_f = _t_mig(m, db)
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 2] and mig.exists()
    pos_f.write_text("{garbage", encoding="ascii")
    for _ in range(3):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 2]          # 1·2 재생성(중복) X · 3·4 는 보존 대기
    kept = [x.name for x in (m.spool_dir(db) / "unknown").iterdir()]
    assert any(x.startswith(mig.name + ".2") for x in kept) and any(x.startswith(pos_f.name + ".") for x in kept)


def test_r375_spool_negative_offset_checkpoint_preserved(tmp_path):
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    mig, pos_f = _t_mig(m, db)
    mig.write_text(json.dumps({"kind": "t", "ops": [["INSERT INTO t VALUES(?)", [1]]]}) + chr(10), encoding="utf-8")
    pos_f.write_text(json.dumps({"gen": "cccccccccccc", "pos": -5, "idx": 0, "size": mig.stat().st_size, "held": 0}),
                     encoding="ascii")
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert _t_rows(db) == [100] and not mig.exists()
    assert len(list((m.spool_dir(db) / "unknown").iterdir())) == 2


def test_r375_spool_same_size_swapped_file_preserved(tmp_path, monkeypatch):
    """이관 중 크기가 같은 다른 파일로 바뀜 → 앞부분 해시 불일치 → 원본 보존 · 이어 붙이기 X."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    monkeypatch.setattr(m, "SPOOL_MIGRATE_BATCH", 2)
    _t_lines(m, db, [1, 2, 3, 4])
    mig, pos_f = _t_mig(m, db)
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    raw = mig.read_bytes()
    mig.write_bytes(raw.replace(b"[1]", b"[7]"))                           # 같은 크기 · 다른 내용
    for _ in range(3):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 2]
    assert any(x.name.startswith(mig.name + ".2") for x in (m.spool_dir(db) / "unknown").iterdir())


def test_r375_spool_missing_checkpoint_with_v1_events_preserved(tmp_path):
    """체크포인트 없는 이관 + 901fbe1a 판 이관 이벤트(다른 id 규칙) 잔존 → 근거 부족 · 자동 이관 X · 보존."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    mig, pos_f = _t_mig(m, db)
    mig.write_text(json.dumps({"kind": "t", "ops": [["INSERT INTO t VALUES(?)", [1]]]}) + chr(10), encoding="utf-8")
    d = m.spool_dir(db)
    d.mkdir()
    v1 = "00000000000000000000-legacy-000000-0123456789ab"
    (d / f"{v1}.json").write_text(json.dumps({"id": v1, "ops": [["INSERT INTO t VALUES(?)", [1]]]}), encoding="utf-8")
    for _ in range(2):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1]                # v1 이벤트 1회만 · 원본 재이관 X
    assert any(x.name.startswith(mig.name + ".") for x in (d / "unknown").iterdir())


def test_r375_spool_checkpoint_deleted_after_batch_not_reapplied(tmp_path, monkeypatch):
    """21차 검토 P0: 새 세대 첫 배치 적용 뒤 체크포인트만 사라짐 → 파일 해시 id 로 재생성(중복) X · 원본 unknown/ 보존."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    monkeypatch.setattr(m, "SPOOL_MIGRATE_BATCH", 2)
    _t_lines(m, db, [1, 2, 3, 4])
    mig, pos_f = _t_mig(m, db)
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])       # 첫 배치 이벤트 생성·반영 끝 (진행 기록 pos>0)
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 2] and mig.exists()
    pos_f.unlink()
    for _ in range(3):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 2]           # 직전 판: [1,1,2,2,3,4]
    assert any(x.name.startswith(mig.name + ".") for x in (m.spool_dir(db) / "unknown").iterdir())


def test_r375_spool_tail_changed_same_head_preserved(tmp_path, monkeypatch):
    """21차 검토 P0: 앞 64KB 같고 뒤만 바뀐 같은 크기 파일 → 파일 identity(수정 시각) 불일치로 보존 · 이어 붙이기 X."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    monkeypatch.setattr(m, "SPOOL_MIGRATE_BATCH", 2)
    import hashlib
    monkeypatch.setattr(m, "_head_sig", lambda p: hashlib.sha1(open(p, "rb").read(32)).hexdigest()[:16])   # 앞부분 해시 범위를 첫 줄 안으로 (줄 상한은 그대로)
    _t_lines(m, db, [1, 2, 3, 4])
    mig, pos_f = _t_mig(m, db)
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    raw = mig.read_bytes()
    st = mig.stat()
    mig.write_bytes(raw.replace(b"[4]", b"[8]"))                           # 같은 크기 · 앞부분 동일 · 뒤만 다름
    os.utime(mig, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))   # 거친 시각 해상도에서도 차이 보장
    for _ in range(3):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert 8 not in _t_rows(db) and 4 not in _t_rows(db)
    assert any(x.name.startswith(mig.name + ".2") for x in (m.spool_dir(db) / "unknown").iterdir())


def test_r375_spool_oversize_checkpoint_rejected(tmp_path):
    """체크포인트 읽기는 4KB 상한 — 정상 JSON 뒤에 4KB 를 넘는 꼬리가 붙으면 잘라 읽고 통과시키지 않음 (형식 밖 → 보존)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    mig, pos_f = _t_mig(m, db)
    mig.write_text(json.dumps({"kind": "t", "ops": [["INSERT INTO t VALUES(?)", [1]]]}) + chr(10), encoding="utf-8")
    pos_f.write_text(json.dumps({"gen": "dddddddddddd", "pos": 0, "idx": 0, "size": -1, "held": 0}) + " " * 5000,
                     encoding="ascii")
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert _t_rows(db) == [100] and not mig.exists()
    assert len(list((m.spool_dir(db) / "unknown").iterdir())) == 2


def test_r375_spool_stale_checkpoint_preserved_before_new_batch(tmp_path):
    """원본 없이 남은 체크포인트(보존 이동 실패 잔존 등) → 새 배치 시작 전 unknown/ 으로 보존 (새 세대가 덮어쓰지 않음)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    mig, pos_f = _t_mig(m, db)
    old = json.dumps({"gen": "eeeeeeeeeeee", "pos": 7, "idx": 1, "size": 30, "head": "", "held": 0})
    pos_f.write_text(old, encoding="ascii")
    _t_lines(m, db, [1, 2])
    for _ in range(2):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 2]
    kept = [x for x in (m.spool_dir(db) / "unknown").iterdir() if x.name.startswith(pos_f.name + ".")]
    assert len(kept) == 1 and kept[0].read_text(encoding="ascii") == old


def test_r375_spool_stale_checkpoint_park_failure_blocks_new_batch(tmp_path, monkeypatch):
    """남은 체크포인트 보존 이동이 실패하면 새 배치를 시작하지 않음 → 증거 내용 그대로 · 원본 이름 바꾸기 X · 다음 회차 재시도."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    mig, pos_f = _t_mig(m, db)
    old = json.dumps({"gen": "ffffffffffff", "pos": 7, "idx": 1, "size": 30, "head": "", "held": 0})
    pos_f.write_text(old, encoding="ascii")
    _t_lines(m, db, [1])
    real = m.os.replace

    def flaky(a, b):
        if str(a).endswith(".migrating.pos") and "unknown" in str(b):
            raise OSError("injected")
        return real(a, b)
    monkeypatch.setattr(m.os, "replace", flaky)
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert pos_f.read_text(encoding="ascii") == old and m.spool_path(db).exists() and not mig.exists()
    monkeypatch.setattr(m.os, "replace", real)
    for _ in range(2):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1]


def test_r375_spool_identityless_progress_checkpoint_preserved(tmp_path, monkeypatch):
    """22차 검토 P0: 11b61cbe 판 JSON 진행 체크포인트(size·head 있음 · identity 없음) → 업그레이드 뒤 identity 를 뒤늦게 채워 이어받지 않음 · 원본 unknown/ 보존."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    monkeypatch.setattr(m, "SPOOL_MIGRATE_BATCH", 2)
    import hashlib
    monkeypatch.setattr(m, "_head_sig", lambda p: hashlib.sha1(open(p, "rb").read(32)).hexdigest()[:16])   # 앞부분 해시 범위를 첫 줄 안으로
    _t_lines(m, db, [1, 2, 3, 4])
    mig, pos_f = _t_mig(m, db)
    m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    ck = json.loads(pos_f.read_text(encoding="ascii"))
    assert ck["pos"] > 0
    pos_f.write_text(json.dumps({k: v for k, v in ck.items() if k not in ("ino", "mt")}), encoding="ascii")
    raw = mig.read_bytes()
    mig.write_bytes(raw.replace(b"[4]", b"[8]"))                           # 같은 크기 · 앞부분 동일 · 뒤만 다름
    for _ in range(3):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [1, 2]
    assert any(x.name.startswith(mig.name + ".2") for x in (m.spool_dir(db) / "unknown").iterdir())


class _T_Budget:
    """마감 주입용 — remaining() 을 n 번까지만 넉넉히 주고 그 뒤 0."""
    def __init__(self, n):
        self.n = n

    def remaining(self):
        self.n -= 1
        return 1.0 if self.n >= 0 else 0.0


def _t_big_tail(m, db, monkeypatch, mb):
    monkeypatch.setattr(m, "SPOOL_EVENT_MAX_BYTES", 200)
    ok = json.dumps({"kind": "t", "ops": [["INSERT INTO t VALUES(?)", [1]]]})
    m.spool_path(db).write_bytes(ok.encode() + b"\n" + b"x" * (201 + mb * (1 << 20)))   # EOF 까지 줄바꿈 없는 큰 줄
    d = m.spool_dir(db)
    return d, _t_mig(m, db)


def test_r375_spool_big_line_stall_at_eof_not_finished(tmp_path, monkeypatch):
    """22차 검토 P0: 큰 줄 건너뛰기가 EOF 직전 마감으로 멈추면 읽던 위치 기준 끝 판정으로 원본을 지우던 결함 → 저장 위치 기준 · 원본 유지."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    d, (mig, pos_f) = _t_big_tail(m, db, monkeypatch, 1)
    m._migrate_legacy(db, d, _T_Budget(3))                                 # 첫 줄 · 큰 줄 시작 · 1MB 읽고 마감
    assert mig.exists() and pos_f.exists()                                 # 직전 판: 끝으로 오판 → 원본 삭제 · 큰 줄 유실
    ck = json.loads(pos_f.read_text(encoding="ascii"))
    assert ck["idx"] == 1 and ck["skip"][0] == ck["pos"] and ck["skip"][1] == mig.stat().st_size
    assert m._migrate_legacy(db, d, _T_Budget(100)) is True
    assert not mig.exists()
    assert any(x.name.startswith(mig.name + ".") for x in (d / "held").iterdir())   # 큰 줄 있는 원본은 held/ 보존
    assert len(list((d / "held").glob("*.legacy-line"))) == 1


def test_r375_spool_big_line_skip_progress_resumes(tmp_path, monkeypatch):
    """22차 검토: 회차마다 마감이 짧아도 큰 줄을 처음부터 다시 읽지 않고 지난 도달 위치부터 → 유한 회차 안에 끝남 (기아 X)."""
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    d, (mig, pos_f) = _t_big_tail(m, db, monkeypatch, 4)
    for _ in range(8):
        if m._migrate_legacy(db, d, _T_Budget(3)) and not mig.exists():
            break
    assert not mig.exists() and not pos_f.exists()                         # 직전 판: 매 회차 1MB 만 읽고 처음으로 → 영원히 못 끝냄
    assert any(x.name.startswith(mig.name + ".") for x in (d / "held").iterdir())


def test_r375_spool_big_line_blank_prefix_preserved(tmp_path, monkeypatch):
    """23차 검토 P0: 상한 초과 줄의 앞부분이 공백뿐이면 held 없이 건너뛰어 원본을 지우던 결함 → 큰 줄은 내용과 무관하게 보존 · 뒤 정상 줄은 이관."""
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "5")                       # 80차: 이관 정확성 시험 = 기계 속도와 분리 (느린 CI 는 0.5초 예산을 본 기록이 다 써 재생이 시작 안 됨 · 그 기아는 아래 spool_drain 시험이 따로)
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    monkeypatch.setattr(m, "SPOOL_EVENT_MAX_BYTES", 200)
    ok = json.dumps({"kind": "t", "ops": [["INSERT INTO t VALUES(?)", [2]]]})
    m.spool_path(db).write_bytes(b" " * 300 + b'{"secret":"tail"}\n' + ok.encode() + b"\n")
    mig, pos_f = _t_mig(m, db)
    for _ in range(3):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == [2]
    d = m.spool_dir(db)
    held = list((d / "held").iterdir())
    assert any(x.name.startswith(mig.name + ".") for x in held)            # 직전 판: held 0 → 원본 삭제 · 뒤쪽 내용 유실
    assert b'"secret":"tail"' in next(x for x in held if x.name.startswith(mig.name + ".")).read_bytes()


def _t_forged_ckpt(m, db, ck_fn):
    _t_lines(m, db, [1, 2, 3])
    mig, pos_f = _t_mig(m, db)
    m.os.replace(m.spool_path(db), mig)
    size = mig.stat().st_size
    pos_f.write_text(json.dumps(ck_fn(m, mig, size)), encoding="ascii")
    for _ in range(3):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    return mig


def _t_assert_unknown(m, db, mig):
    assert sorted(x for x in _t_rows(db) if x < 100) == []
    assert not mig.exists()
    assert any(x.name.startswith(mig.name + ".") for x in (m.spool_dir(db) / "unknown").iterdir())


def test_r375_spool_initial_checkpoint_with_progress_preserved(tmp_path, monkeypatch):
    """23차 검토 P0: 초기 상태(size=-1)인데 pos=EOF 인 유효 JSON → identity 를 채우고 끝으로 판정해 원본을 지우던 결함 → 상태 계약 위반 · unknown/ 보존."""
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "5")                       # 80차: 이관 정확성 시험 = 기계 속도와 분리 (느린 CI 는 0.5초 예산을 본 기록이 다 써 재생이 시작 안 됨 · 그 기아는 아래 spool_drain 시험이 따로)
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    mig = _t_forged_ckpt(m, db, lambda m, mig, s: {"gen": "aaaaaaaaaaaa", "pos": s, "idx": 0, "size": -1, "head": "", "held": 0})
    _t_assert_unknown(m, db, mig)


def test_r375_spool_skip_not_at_pos_preserved(tmp_path, monkeypatch):
    """23차 검토: skip[0] 이 저장 위치와 다르면(멈춘 줄 시작이 아님) 진행 증거 불일치 → unknown/ 보존."""
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "5")                       # 80차: 이관 정확성 시험 = 기계 속도와 분리 (느린 CI 는 0.5초 예산을 본 기록이 다 써 재생이 시작 안 됨 · 그 기아는 아래 spool_drain 시험이 따로)
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    mig = _t_forged_ckpt(m, db, lambda m, mig, s: {"gen": "aaaaaaaaaaaa", "pos": 0, "idx": 0, "size": s, "head": m._head_sig(mig),
                                                  "held": 0, "skip": [3, s], **m._file_ident(mig)})
    _t_assert_unknown(m, db, mig)


def test_r375_spool_pos_not_line_boundary_preserved(tmp_path, monkeypatch):
    """23차 검토: 저장 위치가 줄 경계가 아니면(앞 바이트 ≠ 줄바꿈) 진행 증거 불일치 → unknown/ 보존 (줄 중간부터 이관 X)."""
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "5")                       # 80차: 이관 정확성 시험 = 기계 속도와 분리 (느린 CI 는 0.5초 예산을 본 기록이 다 써 재생이 시작 안 됨 · 그 기아는 아래 spool_drain 시험이 따로)
    m = _sdb_mod_replay()
    db = _t_db(tmp_path)
    mig = _t_forged_ckpt(m, db, lambda m, mig, s: {"gen": "aaaaaaaaaaaa", "pos": 3, "idx": 0, "size": s, "head": m._head_sig(mig),
                                                  "held": 0, **m._file_ident(mig)})
    _t_assert_unknown(m, db, mig)


def test_r375_80_spool_starves_under_tight_hook_budget_and_drain_completes(tmp_path, monkeypatch):
    """80차 (CI Windows 실패 원인): 훅 예산이 짧으면(느린 기계) 본 기록 뒤 남은 시간 ≤0.05초라 재생·이관이 시작되지 않아 스풀이 영영 안 비워졌다
    (데이터는 보존) → spool_drain(세션 시작 · 큰 예산)이 이관을 끝내고 큰 줄은 held 에 내용 그대로 · 정상 줄은 정확히 1회."""
    m = _sdb_mod()
    db = _t_db(tmp_path)
    monkeypatch.setattr(m, "SPOOL_EVENT_MAX_BYTES", 200)
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "0.05")                          # 느린 기계 흉내 (예산 하한)
    ok = json.dumps({"kind": "t", "ops": [["INSERT INTO t VALUES(?)", [2]]]})
    m.spool_path(db).write_bytes(b" " * 300 + b'{"secret":"tail"}\n' + ok.encode() + b"\n")
    for _ in range(10):
        m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [100])])
    assert sorted(x for x in _t_rows(db) if x < 100) == []                     # 훅 경로만으로는 진행 0 (기아 재현)
    assert m.spool_path(db).exists() or m.spool_path(db).with_name(m.spool_path(db).name + ".migrating").exists()   # 데이터 보존
    r = m.spool_drain(db, budget=5)
    assert r["status"] == "drained" and r["applied"] >= 1 and r["after"]["pending"] is False
    assert sorted(x for x in _t_rows(db) if x < 100) == [2]
    held = list((m.spool_dir(db) / "held").iterdir())
    assert any(b'"secret":"tail"' in x.read_bytes() for x in held)
    r2 = m.spool_drain(db, budget=5)
    assert r2["status"] == "empty" and r2["applied"] == 0 and sorted(x for x in _t_rows(db) if x < 100) == [2]   # 중복 반영 X
    monkeypatch.setenv("ORCH_SPOOL_DRAIN_SEC", "nan")
    assert m.spool_drain(db)["status"] == "empty"                              # 잘못된 설정값 = 기본 5초
    assert m.spool_drain(tmp_path / "없음.db")["status"].startswith("skip")


def test_r375_81_spool_drain_status_truthful(tmp_path, monkeypatch):
    """81차 P0: 진행 없음·회차 소진·오류를 done 으로 보고하지 않는다 — 잠금 경합 = stalled · rounds=1 잔량 = rounds · 예외 = error ·
    잠금이 풀리면 이어서 drained · 정확히 1회 반영 · 원본 보존."""
    import proc_lock as pl
    m = _sdb_mod()
    db = _t_db(tmp_path)
    for x in range(1, 31):
        _t_spool_one(m, db, x)
    fd = pl.try_lock(str(m.spool_dir(db)) + ".lock")                          # 다른 소비자가 잡고 있음
    assert fd is not None
    try:
        r = m.spool_drain(db, budget=3)
        assert r["status"] == "stalled" and r["applied"] == 0 and r["after"]["events"] == 30
    finally:
        pl.release(fd)
    monkeypatch.setattr(m, "spool_replay", lambda sess, dbp, max_events=20, _r=m.spool_replay: _r(sess, dbp, max_events=5))
    r = m.spool_drain(db, budget=5, rounds=1)
    assert r["status"] == "rounds" and r["applied"] == 5 and r["after"]["events"] == 25   # 회차 상한 · 잔량 보고
    r = m.spool_drain(db, budget=60)   # 12-14: 정확성 판정 drain 은 시간 예산 상한(60초) — 5초는 병렬 회귀 부하에서 «budget» 으로 흔들림 (재현: 회차 2.6초 지연 시 budget·잔량 20)
    assert r["status"] == "drained" and r["applied"] == 25
    assert sorted(_t_rows(db)) == list(range(1, 31))                           # 정확히 1회
    _t_spool_one(m, db, 99)

    def boom(sess, dbp, max_events=20):
        raise OSError("disk")
    monkeypatch.setattr(m, "spool_replay", boom)
    r = m.spool_drain(db, budget=5)
    assert r["status"] == "error:OSError" and r["after"]["events"] == 1        # 오류 = 보고 · 이벤트 보존


def test_r375_81_spool_drain_concurrent_producer_exactly_once(tmp_path):
    """81차 P0: drain 도중 다른 프로세스가 계속 스풀에 쓰는 경우 — 끝난 뒤 남은 것은 다음 drain 이 · 전체 정확히 1회 반영."""
    import subprocess
    import sys as _sys
    m = _sdb_mod()
    db = _t_db(tmp_path)
    for x in range(1, 41):
        _t_spool_one(m, db, x)
    code = ("import importlib.util,sys\nspec=importlib.util.spec_from_file_location('s', sys.argv[1]);m=importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(m)\nfor x in range(41, 81):\n    m.spool_append(sys.argv[2], 't', [['INSERT INTO t VALUES(?)', [x]]], 'test')\n")
    prod = subprocess.Popen([_sys.executable, "-X", "utf8", "-c", code, str(ROOT / ".claude" / "scripts" / "lib" / "state_db.py"), str(db)])
    r1 = m.spool_drain(db, budget=5)
    prod.wait(timeout=60)
    r2 = m.spool_drain(db, budget=60)   # 12-14: 남은 것 소비 확인은 시간 예산 상한 — 5초는 병렬 회귀 부하에서 «budget» 으로 흔들림
    assert r1["status"] in ("drained", "stalled", "budget", "rounds") and r2["status"] in ("drained", "empty")
    assert sorted(_t_rows(db)) == list(range(1, 81))                           # 누락·중복 0


def test_r375_82_spool_drain_periodic_interval_retry_lock(tmp_path, monkeypatch):
    """82차 P1: 주기 drain 정본 — 결과를 본 뒤 기록 · 정상이면 600초 · 남은 것 있으면 120초 뒤 재시도 · 동시 실행 = skip:busy ·
    DB 경로는 인자/ORCHESTRATION_ROOT 존중."""
    import proc_lock as pl
    m = _sdb_mod()
    db = _t_db(tmp_path)
    for x in (1, 2):
        _t_spool_one(m, db, x)
    t0 = 1_000_000.0
    fd = pl.try_lock(str(m.spool_dir(db)) + ".lock")                          # 소비자 잠금 = stalled
    try:
        r = m.spool_drain_periodic(db, now=t0)
    finally:
        pl.release(fd)
    assert r["periodic"] == "ran" and r["status"] == "stalled"
    assert (db.with_name("spool-drain-last")).read_text(encoding="ascii").split() == [str(int(t0)), "stalled"]   # 실행 «뒤» 기록
    assert m.spool_drain_periodic(db, now=t0 + 60)["periodic"] == "skip:interval"          # 재시도 간격 안
    r = m.spool_drain_periodic(db, now=t0 + m.SPOOL_DRAIN_RETRY_SEC + 1)                   # 120초 뒤 재시도 (종전 600초 막힘)
    assert r["periodic"] == "ran" and r["status"] == "drained" and sorted(_t_rows(db)) == [1, 2]
    assert m.spool_drain_periodic(db, now=t0 + m.SPOOL_DRAIN_RETRY_SEC + 200)["periodic"] == "skip:interval"   # 정상 = 600초
    lk = pl.try_lock(str(db.with_name("spool-drain-last")) + ".lock")
    try:
        assert m.spool_drain_periodic(db, now=t0 + 10_000)["periodic"] == "skip:busy"         # 동시 실행
    finally:
        pl.release(lk)
    root = tmp_path / "proj"
    (root / ".claude" / "state").mkdir(parents=True)
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(root))
    sqlite3.connect(root / ".claude" / "state" / "orca.db").close()
    assert m.spool_drain_periodic()["status"] == "empty"                                  # 경로 override = 그 DB
    assert (root / ".claude" / "state" / "spool-drain-last").exists()


def test_r375_82_stop_snapshot_drain_events_and_no_python(tmp_path):
    """82차: 압축 전후만 drain (SessionEnd = 동기 10초 훅이라 제외) · python 없으면 건너뜀 기록 · 두 복제본 동일."""
    import shutil
    import subprocess
    bash = shutil.which("bash")
    if not bash:
        pytest.skip("bash 없음")
    a = (ROOT / ".claude" / "hooks" / "stop-snapshot.sh").read_bytes()
    b = (ROOT / "plugins" / "exec_session_guard" / "hooks" / "stop-snapshot.sh").read_bytes()
    assert a == b
    proj = tmp_path / "p"
    hooks = proj / "plugins" / "exec_session_guard" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy2(ROOT / "plugins" / "exec_session_guard" / "hooks" / "stop-snapshot.sh", hooks / "stop-snapshot.sh")
    (proj / ".claude" / "scripts" / "lib").mkdir(parents=True)
    for f in ("state_db.py", "proc_lock.py", "orch_names.py"):          # orch_names = state_db 가 이름 맵을 받는 곳 (lib 는 통째 전파)
        shutil.copy2(ROOT / ".claude" / "scripts" / "lib" / f, proj / ".claude" / "scripts" / "lib" / f)
    (proj / ".claude" / "state").mkdir(parents=True)
    sqlite3.connect(proj / ".claude" / "state" / "orca.db").close()
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(proj), ORCHESTRATION_ROOT=str(proj))
    log = proj / ".claude" / "context-cache" / "guard.log"
    for ev in ("SessionEnd", "PreCompact"):
        subprocess.run([bash, str(hooks / "stop-snapshot.sh"), ev], cwd=proj, env=env, capture_output=True, timeout=60)
    t = log.read_text(encoding="utf-8")
    assert "[spool-drain SessionEnd]" not in t and "[spool-drain PreCompact]" in t and '"periodic": "ran"' in t
    nopy = dict(env, PATH=str(Path(bash).parent))                                    # python 없는 PATH
    if shutil.which("python", path=nopy["PATH"]) is None and shutil.which("python3", path=nopy["PATH"]) is None:
        subprocess.run([bash, str(hooks / "stop-snapshot.sh"), "PostCompact"], cwd=proj, env=nopy, capture_output=True, timeout=60)
        assert "python 없음" in log.read_text(encoding="utf-8")


def test_r375_83_spool_drain_periodic_stamp_write_failure_reported(tmp_path, monkeypatch):
    """83차 P1: drain 은 성공했는데 간격 기록이 실패하면 결과에 분리 표시 (종전 삼킴) · 데이터는 정확히 1회 · 다음 호출은 다시 돎."""
    m = _sdb_mod()
    db = _t_db(tmp_path)
    _t_spool_one(m, db, 7)
    real = m.os.replace

    def bad_replace(a, b, _r=real):
        if str(b).endswith("spool-drain-last"):
            raise PermissionError("locked")
        return _r(a, b)
    monkeypatch.setattr(m.os, "replace", bad_replace)
    r = m.spool_drain_periodic(db, now=1_000_000.0)
    assert r["status"] == "drained" and r["periodic"] == "ran:stamp-failed" and r["stamp_error"] == "PermissionError"
    assert sorted(_t_rows(db)) == [7]
    monkeypatch.setattr(m.os, "replace", real)
    r2 = m.spool_drain_periodic(db, now=1_000_001.0)
    assert r2["periodic"] == "ran" and r2["status"] == "empty" and sorted(_t_rows(db)) == [7]   # 기록이 없었으니 간격 없이 다시 · 중복 X


def test_r375_92_statusline_every_child_process_sets_creationflags():
    """92차 P0-1 (2026-12-04): 상태줄은 콘솔 없는 부모에서 자주 돈다 → 자식(git 등)마다 creationflags 가 없으면 Windows 가
    새 콘솔 창을 만든다. 종전 _cached_cmd·_git_porcelain 의 subprocess.run 2곳이 누락이었다. 상태줄의 모든 run/Popen/call 호출이
    creationflags 를 직접 주거나 **kw(그 사전에 creationflags 를 넣는 경로)로 넘기는지 AST 로 전수 확인."""
    import ast
    src = (Path(__file__).resolve().parents[1] / "statusline_context.py").read_text(encoding="utf-8")
    missing = []
    for n in ast.walk(ast.parse(src)):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("run", "Popen", "call", "check_call", "check_output"):
            if ast.unparse(n.func.value) not in ("_sp", "subprocess", "_sp_d", "_sp_h"):
                continue
            kws = [k.arg for k in n.keywords]
            if "creationflags" not in kws and None not in kws:
                missing.append(n.lineno)
    assert missing == [], "creationflags 없는 자식 프로세스 호출: %s" % missing


def test_r375_91_consoleless_spawn_is_logged_once_per_caller(tmp_path, monkeypatch):
    """91차 P0 반복 창 계측: 콘솔 없는 부모가 자식을 띄우면(child_creationflags 가 CREATE_NO_WINDOW 반환) 호출 위치를 1번만 기록 ·
    콘솔 있는 부모는 기록 안 함 · 512KB 넘으면 한 번 돌려 씀."""
    import importlib
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
    c = importlib.import_module("_common")
    monkeypatch.setattr(c, "ROOT", tmp_path)
    monkeypatch.setattr(c, "_CONSOLELESS_SEEN", set())
    log = tmp_path / ".claude" / "logs" / "consoleless-spawn.jsonl"

    def caller():
        return c._log_consoleless_probe()
    monkeypatch.setattr(c, "_log_consoleless_probe", lambda: c._log_consoleless(), raising=False)
    caller(); caller()
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1 and rows[0]["pid"] == os.getpid() and ":" in rows[0]["caller"]
    log.write_bytes(b"x" * (512 * 1024 + 1))
    c._CONSOLELESS_SEEN.clear()
    caller()
    assert (tmp_path / ".claude" / "logs" / "consoleless-spawn.jsonl.1").exists() and len(log.read_text(encoding="utf-8").splitlines()) == 1


def test_fc9d_inline_python_records_parent_cmdline(tmp_path, monkeypatch):
    """fc9d6559 (12-11): 실제 기록 12건이 전부 script «-c» · caller «<string>:1» 이라 누가 띄웠는지 알 수 없었다
    → python -c 처럼 호출 위치가 없을 때만 부모 프로세스 이름·명령줄 앞부분(비밀값 가림)을 함께 기록 · 일반 스크립트는 종전 그대로."""
    import importlib
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
    c = importlib.import_module("_common")
    monkeypatch.setattr(c, "ROOT", tmp_path)
    monkeypatch.setattr(c, "_CONSOLELESS_SEEN", set())
    monkeypatch.setattr(c, "_parent_cmdline", lambda: "pwsh.exe: pwsh -File job.ps1")
    log = tmp_path / ".claude" / "logs" / "consoleless-spawn.jsonl"
    monkeypatch.setattr(c.sys, "argv", ["-c"])
    c._log_consoleless()
    monkeypatch.setattr(c.sys, "argv", ["real_script.py"])
    c._CONSOLELESS_SEEN.clear()
    c._log_consoleless()
    rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["script"] == "-c" and rows[0]["parent"] == "pwsh.exe: pwsh -File job.ps1"
    assert rows[1]["script"] == "real_script.py" and "parent" not in rows[1]

def test_r375_gate_loop_state_is_per_session(tmp_path):
    """R375 리뷰 P0 (2026-12-04): 반복 해제 상태가 공유 파일 1개라 세션 B 의 Stop 이 A 의 횟수를 지워 A 가 끝없이 막혔다
    (종전: A 3회 → B 1회 → A 다시 1회부터). 세션별 파일이면 B 가 끼어도 A 는 4번째에 해제 · A 의 통과(reset)가 B 상태를 안 지움."""
    reqs = [_r("R1", "pending")]
    assert _gate(tmp_path, reqs, {"session_id": "sA", "stop_hook_active": False}).returncode == 2
    assert _gate(tmp_path, reqs, {"session_id": "sA", "stop_hook_active": True}).returncode == 2
    assert _gate(tmp_path, reqs, {"session_id": "sA", "stop_hook_active": True}).returncode == 2
    assert _gate(tmp_path, reqs, {"session_id": "sB", "stop_hook_active": False}).returncode == 2   # 다른 세션이 끼어듦
    last = _gate(tmp_path, reqs, {"session_id": "sA", "stop_hook_active": True})
    assert last.returncode == 0 and "loop" in last.stderr, last.stderr
    st = tmp_path / ".claude" / "state"
    fa, fb = list(st.glob("stop-gate-loop-sA-*.json")), list(st.glob("stop-gate-loop-sB-*.json"))
    assert len(fa) == 1 and len(fb) == 1
    assert json.loads(fb[0].read_text(encoding="utf-8"))["count"] == 1
    _gate(tmp_path, [_r("R1", "completed")], {"session_id": "sA"})                       # A 통과 → A 상태만 정리
    assert not fa[0].exists() and fb[0].is_file()
    # R375 리뷰 22:07: 정규화·절단 뒤 같아지는 서로 다른 세션 id 도 다른 파일 (원문 해시)
    long_a, long_b = "x" * 45 + "/1", "x" * 45 + "/2"
    _gate(tmp_path, reqs, {"session_id": long_a, "stop_hook_active": False})
    _gate(tmp_path, reqs, {"session_id": long_b, "stop_hook_active": False})
    assert len(list(st.glob("stop-gate-loop-" + "x" * 40 + "-*.json"))) == 2


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_r375_post_write_quick_tests_timeout_reports_unverified(tmp_path, monkeypatch):
    """R375 리뷰(88f5b2c0 · 전파 솔루션 공통 대기): .py 편집 후 대상의 tools/run_quick_tests.py 를 timeout 없이 기다리던 것 →
    QUICK_TESTS_TIMEOUT_SEC 초과 = 자식 종료·«결과 미확인»(통과 아님) · 도구 호출을 상한 가까이 붙잡지 않음."""
    import time as _t
    import types
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "tool"))
    try:
        spec = importlib.util.spec_from_file_location("pwp_r375", ROOT / ".claude" / "hooks" / "tool" / "post_write_pycheck.py")
        pw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pw)
    finally:
        sys.path.pop(0)
        sys.path.pop(0)
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "run_quick_tests.py").write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    (tmp_path / "tools" / "x.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("QUICK_TESTS_TIMEOUT_SEC", "1")
    raw = json.dumps({"tool_input": {"file_path": os.path.join("tools", "x.py")}})
    ctx = types.SimpleNamespace(raw=raw, raw_bytes=raw.encode("utf-8"))
    t0 = _t.monotonic()
    res = pw.run(ctx)
    took = _t.monotonic() - t0
    out = json.loads(res.out)
    assert took < 10, took                                                   # 30초 시험을 끝까지 기다리지 않음
    assert "시간 초과" in out["systemMessage"] and "[OK] quick_tests" not in out["systemMessage"]
    assert "[OK] py_compile OK" in out["systemMessage"]


def _pwp_mod():
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
    sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "tool"))
    try:
        spec = importlib.util.spec_from_file_location("pwp_r375b", ROOT / ".claude" / "hooks" / "tool" / "post_write_pycheck.py")
        pw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(pw)
        return pw
    finally:
        sys.path.pop(0)
        sys.path.pop(0)


@pytest.mark.parametrize("val,want", [("nan", 20.0), ("inf", 20.0), ("-inf", 20.0), ("1e9", 20.0), ("0", 20.0),
                                      ("-3", 20.0), ("abc", 20.0), ("0.2", 1.0), ("7", 7.0)])
def test_r375_quick_tests_timeout_is_finite_and_bounded(monkeypatch, val, want):
    """R375 f59fda98 검토: NaN·Infinity·과대·음수·형식 오류 설정이 무제한·즉시 시간 초과를 만들지 않게 — 유한 1~25초."""
    monkeypatch.setenv("QUICK_TESTS_TIMEOUT_SEC", val)
    assert _pwp_mod()._quick_timeout() == want


def test_r375_quick_tests_timeout_kills_grandchildren(tmp_path, monkeypatch):
    """시간 초과 때 직계 자식만이 아니라 시험이 띄운 손자 프로세스까지 종료 (종전 subprocess.run timeout = 직계만)."""
    import time as _t
    import types
    pw = _pwp_mod()
    marker = tmp_path / "grandchild-alive.txt"
    (tmp_path / "tools").mkdir()
    (tmp_path / "tools" / "run_quick_tests.py").write_text(
        "import subprocess, sys, time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time,sys; time.sleep(9); open(sys.argv[1],\"w\").write(\"x\")', %r])\n"
        "time.sleep(30)\n" % str(marker), encoding="utf-8")
    (tmp_path / "tools" / "x.py").write_text("x = 1\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    # 12-14 게이트 8f874bbb: 전체 실행 부하에서 1.5초 안에 손자 생성이 끝나지 않아 종료와 생성이 겹침(경합) → 시간 초과 4초 ·
    # 손자 9초 뒤 표시 · 시작부터 11초까지 기다림 (검사 내용 동일: 시간 초과 때 손자까지 종료)
    monkeypatch.setenv("QUICK_TESTS_TIMEOUT_SEC", "4")
    raw = json.dumps({"tool_input": {"file_path": os.path.join("tools", "x.py")}})
    t0 = _t.monotonic()
    res = pw.run(types.SimpleNamespace(raw=raw, raw_bytes=raw.encode("utf-8")))
    assert "시간 초과" in json.loads(res.out)["systemMessage"]
    _t.sleep(max(0.0, 11 - (_t.monotonic() - t0)))
    assert not marker.exists()                                               # 손자도 종료됨


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_r375_ping_pong_locked_db_spools_then_replays_exactly_once(tmp_path, monkeypatch):
    """R375 9f49ffab CI 검토: 잠긴 DB(느린 fsync 모사) → 기록은 응답을 붙잡지 않고 내구 스풀 · 잠금 해제 뒤 소비 = 정확히 2행
    (유실·중복 0 · 한글 보존) · 스풀 실패가 아니면 미저장 로그 없음."""
    import shutil
    import time as _t
    (tmp_path / "plugins").mkdir()
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    (tmp_path / ".claude" / "state").mkdir()
    (tmp_path / ".claude" / "logs").mkdir()
    shutil.copy(ROOT / ".claude" / "scripts" / "anti-ping-pong.py", tmp_path / ".claude" / "scripts" / "anti-ping-pong.py")
    monkeypatch.setenv("CLAUDE_SESSION_ID", "sess-lock")
    monkeypatch.setenv("ORCH_HOOK_DB_TIMEOUT", "0.1")
    m, Ctx = _tool_mod("post_edit_ping_pong", monkeypatch, tmp_path)
    m._MOD = None
    pl = {"tool_name": "Edit", "tool_input": {"file_path": "C:/x/b.py", "new_string": "잠금 중 한글 기록"}}
    assert m.run(Ctx(json.dumps(pl, ensure_ascii=False))) is None            # 첫 기록 = 정상 (표 생성)
    db = tmp_path / ".claude" / "state" / "orca.db"
    hold = sqlite3.connect(str(db), timeout=0)
    hold.execute("BEGIN EXCLUSIVE")                                          # 다른 쓰기 잠금 유지
    t0 = _t.monotonic()
    assert m.run(Ctx(json.dumps(pl, ensure_ascii=False))) is None
    assert _t.monotonic() - t0 < 3                                            # 잠금을 끝까지 기다리지 않음
    hold.rollback()
    hold.close()
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import state_db as _sdb
    assert _sdb.spool_backlog(db)["pending"]                                 # 둘째는 스풀에 보관
    assert _sdb.spool_drain(db, budget=30)["status"] == "drained"
    c = sqlite3.connect(str(db))
    rows = c.execute("select diff_preview from ping_pong_tracker").fetchall()
    c.close()
    assert rows == [("잠금 중 한글 기록",), ("잠금 중 한글 기록",)]
    assert not _sdb.spool_backlog(db)["pending"]
    assert _sdb.spool_drain(db, budget=5)["status"] == "empty"               # 재소비해도 중복 없음
    log = tmp_path / ".claude" / "logs" / "anti-ping-pong.log"
    assert not log.exists() or "미저장" not in log.read_text(encoding="utf-8")


def test_r375_slow_runner_eventual_exactly_once(tmp_path, monkeypatch):
    """R375 abd6da1a CI 검토: 느린 환경 계약 — 기본 예산을 본 기록이 다 써 재생이 생략돼도(최소 예산 0.05초 모사) 명시 소비(spool_drain)
    뒤에는 정확히 한 번 반영 (유실·중복 0 · 값 보존). 즉시 계약(위 시험들)과 분리."""
    m = _sdb_mod()
    db = tmp_path / "orca.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE t(x)")
    c.commit()
    c.close()
    lock = sqlite3.connect(db, isolation_level=None)
    lock.execute("BEGIN EXCLUSIVE")
    try:
        rs = [m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [i])], budget=0.05) for i in range(3)]
    finally:
        lock.execute("ROLLBACK")
        lock.close()
    assert rs == ["spooled"] * 3
    r = m.bounded_insert(db, "t", [("INSERT INTO t VALUES(?)", [9])], budget=0.05)   # 느린 러너: 재생 여유 없음 가능
    assert r.startswith("ok") or r == "spooled", r
    assert m.spool_drain(db, budget=30)["status"] in ("drained", "empty")
    rows = sorted(x[0] for x in sqlite3.connect(db).execute("SELECT x FROM t"))
    assert rows == [0, 1, 2, 9], rows                                         # 정확히 한 번
    assert m.spool_drain(db, budget=5)["status"] == "empty"


def test_r375_kill_tree_reports_unverified_when_child_exited_first(monkeypatch):
    """abd6da1a 검토: taskkill 이 실패(직계가 먼저 끝나 «찾을 수 없음» 포함)하면 손자 생존을 배제 못함 → False(정리 미확인)."""
    import subprocess as sp
    import types
    pw = _pwp_mod()
    done = types.SimpleNamespace(pid=999999, poll=lambda: 0, kill=lambda: None)
    if os.name == "nt":
        monkeypatch.setattr(sp, "run", lambda *a, **k: types.SimpleNamespace(returncode=128))
        assert pw._kill_tree(done) is False
        monkeypatch.setattr(sp, "run", lambda *a, **k: types.SimpleNamespace(returncode=0))
        assert pw._kill_tree(done) is True
    else:
        monkeypatch.setattr(os, "killpg", lambda *a: (_ for _ in ()).throw(ProcessLookupError()))
        assert pw._kill_tree(done) is False


@pytest.mark.skipif(os.name != "nt", reason="taskkill 은 Windows 전용 (POSIX 는 killpg)")
@pytest.mark.parametrize("where", ["post_write_pycheck", "tool-dispatch", "mcp-direct-launch"])
def test_kill_tree_ends_grandchild_even_if_taskkill_is_late(tmp_path, monkeypatch, where):
    """12-28 게이트 3차: 부하로 taskkill 이 제한 시간 안에 못 끝나면 직계만 죽고 손자가 남았다 → taskkill 없이도 손자까지 종료."""
    import subprocess as sp
    import time as _t
    import psutil
    pidf = tmp_path / "grand.pid"
    par = sp.Popen([sys.executable, "-c", "import subprocess,sys,time\n"
                    "g=subprocess.Popen([sys.executable,'-c','import time;time.sleep(120)'])\n"
                    "open(sys.argv[1],'w').write(str(g.pid)+'.')\ntime.sleep(120)", str(pidf)], creationflags=0x08000000)
    for _ in range(600):
        if pidf.exists() and pidf.read_text().endswith("."):
            break
        _t.sleep(0.05)
    grand = psutil.Process(int(pidf.read_text()[:-1]))
    if where != "post_write_pycheck":
        monkeypatch.syspath_prepend(str(ROOT / ".claude" / "hooks" / "prompt"))
        rel = ".claude/hooks/tool-dispatch.py" if where == "tool-dispatch" else ".claude/scripts/mcp-direct-launch.py"
        spec = importlib.util.spec_from_file_location("td_kill", ROOT / rel)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    else:
        mod = _pwp_mod()

    def late(cmd, *a, **k):
        raise sp.TimeoutExpired(cmd, 5)
    monkeypatch.setattr(sp, "run", late)
    try:
        mod._kill_tree(par)
        gone = psutil.wait_procs([grand], timeout=10)[1] == []
    finally:
        for q in (grand, par):
            try:
                q.kill()
            except (psutil.Error, OSError):
                pass
    assert gone


def test_fb80_concurrent_sessions_do_not_clobber_gate_loop_state(tmp_path):
    """fb80600f 동시쓰기재현: 두 세션 Stop 을 실제 동시 프로세스로 4회씩 섞어 실행 → 세션별 파일이 서로 횟수를 지우지 않음 ·
    각 세션은 자기 4번째(=GATE_LOOP_MAX+1)에 반복 해제 · 해제 뒤 같은 세션은 통과, 다른 세션 상태는 그대로."""
    from concurrent.futures import ThreadPoolExecutor
    reqs = [_r("R1", "pending")]
    for i in range(4):
        with ThreadPoolExecutor(max_workers=2) as ex:
            fa = ex.submit(_gate, tmp_path, reqs, {"session_id": "sA", "stop_hook_active": i > 0})
            fb = ex.submit(_gate, tmp_path, reqs, {"session_id": "sB", "stop_hook_active": i > 0})
            ra, rb = fa.result(), fb.result()
        expect = 0 if i == 3 else 2
        assert ra.returncode == expect and rb.returncode == expect, (i, ra.stderr[-300:], rb.stderr[-300:])
    st = tmp_path / ".claude" / "state"
    for s in ("sA", "sB"):
        f = list(st.glob(f"stop-gate-loop-{s}-*.json"))
        assert len(f) == 1 and json.loads(f[0].read_text(encoding="utf-8")).get("released") is True


def test_fb80_release_keeps_item_open_and_blocks_again_on_new_session(tmp_path):
    """fb80600f 잔여작업재개: 반복 해제(Stop 허용) ≠ 완료 — 해제 뒤에도 원장 항목은 pending 그대로(완료 위장 X) · 해제 사유를 stderr 에 밝힘 ·
    새 세션(재개)에서는 같은 미완료로 다시 막아 잔여 작업을 이어 가게 함 · 진전(집합 변경)도 다시 막음."""
    reqs = [_r("R1", "pending")]
    for i in range(3):
        assert _gate(tmp_path, reqs, {"session_id": "sA", "stop_hook_active": i > 0}).returncode == 2
    rel = _gate(tmp_path, reqs, {"session_id": "sA", "stop_hook_active": True})
    assert rel.returncode == 0 and "미완료 유지" in rel.stderr
    led = json.loads((tmp_path / ".claude/state/request-ledger.json").read_text(encoding="utf-8"))
    assert led["requests"][0]["status"] == "pending"                                      # 완료 처리 안 함
    assert _gate(tmp_path, reqs, {"session_id": "sNew", "stop_hook_active": False}).returncode == 2   # 새 세션 = 다시 막음(재개)
    assert _gate(tmp_path, [_r("R1", "pending"), _r("R2", "pending")],
                 {"session_id": "sA", "stop_hook_active": True}).returncode == 2           # 진전·집합 변경 = 다시 막음


def test_8f39_post_edit_bg_python_path_msys_converted(tmp_path, monkeypatch):
    """R375 8f39808f: python-path.txt 의 MSYS 경로(/c/…/python · bash 가 씀)는 Windows Popen 이 못 찾는다 → 변환·존재 확인·대체."""
    m, _ = _tool_mod("post_edit_bg", monkeypatch, tmp_path)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    exe = Path(sys.executable)
    # T11(12-17) CI 실측 IndexError: POSIX 경로엔 드라이브가 없다(exe.drive == "") — MSYS 표기(/c/…)는 Windows 에만 있는 형식이므로
    #   POSIX 에선 bash 가 쓰는 경로 그대로가 입력 (존재 확인·대체 계약은 두 OS 공통으로 아래에서 검증)
    msys = ("/" + exe.drive[0].lower() + exe.as_posix()[2:]) if exe.drive else exe.as_posix()
    (st / "python-path.txt").write_text(msys[:-4] if msys.lower().endswith(".exe") else msys, encoding="utf-8")
    got = m._python(str(tmp_path))
    assert os.path.isfile(got)
    if os.name == "nt":
        assert not got.startswith("/")
    (st / "python-path.txt").write_text("/z/없는/python", encoding="utf-8")
    assert m._python(str(tmp_path)) == sys.executable
