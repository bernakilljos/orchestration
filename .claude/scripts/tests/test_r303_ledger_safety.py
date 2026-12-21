"""R303 P0 — 요청 원장 데이터 손실 재발 방지 시험 (모두 임시 폴더 · 운영 원장은 해시로 불변 확인만).

재현하는 사고: 시험이 운영 원장을 덮어 292건 → 1건. 구조 원인 4가지 각각을 막는지 본다.
"""
import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LEDGER_PY = ROOT / ".claude" / "scripts" / "request-ledger.py"
HOOK_DIR = ROOT / ".claude" / "hooks" / "prompt"
REAL = ROOT / ".claude" / "state" / "request-ledger.json"


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else "-"


def _env(tmp_path, **extra):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "PYTHONUTF8": "1"}
    env.pop("ORCH_TEST_MODE", None)
    env.update(extra)
    return env


def _run(tmp_path, *args, input=None, **extra):
    return subprocess.run([sys.executable, "-X", "utf8", str(LEDGER_PY), *args], env=_env(tmp_path, **extra),
                          input=input, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)


def _ledger(tmp_path):
    return tmp_path / ".claude" / "state" / "request-ledger.json"


def _seed(tmp_path, n):
    p = _ledger(tmp_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    reqs = [{"id": f"R{i}", "desc": f"요청 {i}", "status": "completed", "ts": "2026-11-18T00:00:00",
             "evidence": f"증거 {i}", "verification": "PASS"} for i in range(1, n + 1)]
    p.write_text(json.dumps({"session_id": "s", "created_at": "t", "requests": reqs}, ensure_ascii=False), encoding="utf-8")
    return p


def _ids(tmp_path):
    return [r["id"] for r in json.loads(_ledger(tmp_path).read_text(encoding="utf-8"))["requests"]]


def _root_in_temp() -> bool:
    import tempfile
    try:
        return ROOT.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    except (OSError, ValueError):
        return False


import pytest  # noqa: E402


@pytest.mark.skipif(_root_in_temp(), reason="격리 사본(TEMP 안) 실행 — 사본 원장 자체가 시험 영역이라 '운영 원장 차단' 전제가 성립하지 않음")
def test_operational_ledger_write_blocked_in_test_process():
    """② 시험 프로세스(ORCH_TEST_MODE)가 CLAUDE_PROJECT_DIR 없이 돌면 운영 원장에 못 쓴다."""
    before = _sha(REAL)
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
    env.update({"ORCH_TEST_MODE": "1", "PYTHONUTF8": "1"})
    r = subprocess.run([sys.executable, "-X", "utf8", str(LEDGER_PY), "add", "R303 시험 — 운영 원장에 들어가면 안 됨"],
                       env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert r.returncode == 3, r.stderr
    assert "운영 원장 쓰기 차단" in r.stderr
    assert _sha(REAL) == before


def test_corrupt_ledger_recovers_from_prev_and_never_shrinks(tmp_path):
    """① 사고 재현: 원장이 반쪽 파일이 된 상태에서 add → 예전에는 빈 원장으로 시작해 1건만 남았다."""
    _seed(tmp_path, 292)
    assert _run(tmp_path, "add", "첫 저장 (직전본 생성)").returncode == 0
    assert (tmp_path / ".claude" / "state" / "request-ledger.prev.json").exists()
    _ledger(tmp_path).write_text('{"requests": [{"id": "R1"', encoding="utf-8")  # 쓰는 도중 끊긴 모양
    r = _run(tmp_path, "add", "깨진 뒤 등록")
    assert r.returncode == 0, r.stderr
    ids = _ids(tmp_path)
    assert len(ids) == 294 and len(set(ids)) == 294
    assert ids[:292] == [f"R{i}" for i in range(1, 293)]


def test_corrupt_without_backup_refuses_instead_of_overwriting(tmp_path):
    p = _ledger(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text("{깨짐", encoding="utf-8")
    r = _run(tmp_path, "add", "덮어쓰면 안 됨")
    assert r.returncode == 3 and "백업 없음" in r.stderr
    assert p.read_text(encoding="utf-8") == "{깨짐"


def test_save_refuses_lost_or_duplicate_ids(tmp_path, monkeypatch):
    """④ 기존 ID 가 사라지는 저장·ID 중복 저장은 거부 (원장 = 추가만)."""
    import importlib.util
    _seed(tmp_path, 5)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    spec = importlib.util.spec_from_file_location("rl303", LEDGER_PY)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    import pytest
    with pytest.raises(m.LedgerError, match="사라짐"):
        m._save({"session_id": "test", "requests": [{"id": "T_R1", "status": "pending"}]})  # 골든 시험이 하던 덮어쓰기
    with pytest.raises(m.LedgerError, match="중복"):
        d = m._load()
        d["requests"].append(dict(d["requests"][0]))
        m._save(d)
    assert len(_ids(tmp_path)) == 5


def test_concurrent_cli_and_hook_writes_lose_nothing(tmp_path):
    """③ 여러 세션 동시: CLI add 12개 + 프롬프트 hook 등록 12개를 동시에 → 24건 전부 · ID 고유."""
    _seed(tmp_path, 10)
    hook_code = (
        "import sys,os; sys.path.insert(0, os.environ['HOOK_DIR']);"
        "import ledger_auto_register as M;"
        "r=M._append_ledger_entry(sys.argv[1], 'sess-'+sys.argv[2], 'execute');"
        "print(r); sys.exit(0 if r.get('status')=='registered' else 1)")

    def cli(i):
        r = _run(tmp_path, "add", f"동시 CLI {i}")
        return r.returncode, (r.stdout + r.stderr)[-300:]

    def hook(i):
        r = subprocess.run([sys.executable, "-X", "utf8", "-c", hook_code, f"동시 hook {i} 해줘", str(i)],
                           env=_env(tmp_path, HOOK_DIR=str(HOOK_DIR)), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=90)
        return r.returncode, (r.stdout + r.stderr)[-300:]

    with ThreadPoolExecutor(max_workers=8) as ex:
        res = list(ex.map(cli, range(12))) + list(ex.map(hook, range(12)))
    assert [rc for rc, _ in res] == [0] * 24, [o for rc, o in res if rc]
    ids = _ids(tmp_path)
    assert len(ids) == 34 and len(set(ids)) == 34
    descs = [r["desc"] for r in json.loads(_ledger(tmp_path).read_text(encoding="utf-8"))["requests"]]
    assert sum(d.startswith("동시 CLI") for d in descs) == 12 and sum(d.startswith("동시 hook") for d in descs) == 12
    assert _lock_free(tmp_path)                       # 모두 끝난 뒤 잠금이 풀려 있음 (잠금 파일은 남겨 둔다 · OS 잠금)


def test_stale_lock_is_reclaimed(tmp_path):
    _seed(tmp_path, 1)
    lock = tmp_path / ".claude" / "state" / "request-ledger.json.lock"
    lock.write_text("99999 0", encoding="utf-8")
    os.utime(lock, (1, 1))  # 죽은 프로세스가 남긴 오래된 잠금
    assert _run(tmp_path, "add", "잠금 회수").returncode == 0
    assert len(_ids(tmp_path)) == 2


def test_clear_archives_instead_of_deleting(tmp_path):
    _seed(tmp_path, 3)
    # 12-15: clear 기본 = 이 세션만 → 실행 셸의 세션 id 가 새지 않게 비움 (세션 id 없음 = 전체 보관 · 세션 범위는 test_r375_1521)
    assert _run(tmp_path, "clear", CLAUDE_CODE_SESSION_ID="").returncode == 0
    kept = list((tmp_path / ".claude" / "state").glob("request-ledger.cleared-*.json"))
    assert len(kept) == 1 and len(json.loads(kept[0].read_text(encoding="utf-8"))["requests"]) == 3


def test_next_id_uses_max_not_count(tmp_path):
    p = _seed(tmp_path, 3)
    d = json.loads(p.read_text(encoding="utf-8"))
    d["requests"][1]["id"] = "R7"  # 번호에 빈칸이 있어도 중복 번호를 만들지 않는다
    p.write_text(json.dumps(d), encoding="utf-8")
    assert _run(tmp_path, "add", "다음 번호").returncode == 0
    assert _ids(tmp_path)[-1] == "R8"


def test_golden_gate_concurrent_does_not_touch_operational_ledger():
    """사고 원래 경로 — golden-test 의 원장 시험 3개 동시 실행 뒤에도 운영 원장 해시 불변."""
    import importlib.util
    def ids():  # 실제 다른 세션이 그 사이 추가할 수는 있다 → 해시 대신 "기존 ID 전부 유지 + 시험 데이터 없음"
        return [r["id"] for r in json.loads(REAL.read_text(encoding="utf-8"))["requests"]] if REAL.exists() else []
    before = ids()
    spec = importlib.util.spec_from_file_location("golden303", ROOT / ".claude" / "scripts" / "golden-test.py")
    g = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(g)
    with ThreadPoolExecutor(max_workers=3) as ex:
        list(ex.map(lambda _: g._run_gate_test(), range(3)))
    after = ids()
    # 기존 ID 전부 유지 · 시험 데이터(T_R1)가 새로 늘지 않음 (옛 결함으로 이미 T_R1 이 든 대상 원장도 있음 — IFRS 실측)
    assert after[:len(before)] == before and after.count("T_R1") == before.count("T_R1")


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_killed_writer_mid_save_recovers_fast_without_loss(tmp_path):
    """강제 종료 재현: 잠금을 쥐고 임시 파일까지 쓴 프로세스를 kill → 다음 저장이 60초 기다리지 않고 성공 · 기존 기록 그대로."""
    import time
    _seed(tmp_path, 50)
    code = (
        "import importlib.util,sys,time,os;"
        "sp=importlib.util.spec_from_file_location('rl',sys.argv[1]);m=importlib.util.module_from_spec(sp);sp.loader.exec_module(m);"
        "lk=m._Lock();lk.__enter__();"
        "open(str(m.LEDGER)+'.%d.tmp'%os.getpid(),'w').write('{\"requests\": [');"   # 쓰는 도중 상태
        "print('locked',flush=True);time.sleep(60)")
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, str(LEDGER_PY)], env=_env(tmp_path),
                         stdout=subprocess.PIPE, text=True, encoding="utf-8")
    assert p.stdout.readline().strip() == "locked"
    lock = tmp_path / ".claude" / "state" / "request-ledger.json.lock"
    assert lock.exists()
    p.kill()
    p.wait(timeout=30)
    t0 = time.time()
    r = _run(tmp_path, "add", "강제 종료 뒤 등록")
    assert r.returncode == 0, r.stderr
    assert time.time() - t0 < 10                      # 죽으면 OS 가 잠금을 바로 풀어 줌 (예전: 60초 지나야 회수 · 대기 한도 초과로 실패)
    ids = _ids(tmp_path)
    assert ids == [f"R{i}" for i in range(1, 52)]      # 기존 50건 + 새 1건 · 반쪽 임시 파일은 원장에 섞이지 않음
    assert _lock_free(tmp_path)


def _lock_mod(tmp_path, wait=None):
    import importlib.util
    os.environ["CLAUDE_PROJECT_DIR"] = str(tmp_path)
    try:
        spec = importlib.util.spec_from_file_location("rl303lk", LEDGER_PY)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    finally:
        os.environ.pop("CLAUDE_PROJECT_DIR", None)
    if wait is not None:
        m.LOCK_WAIT_SEC = wait
    return m


def _lock_free(tmp_path) -> bool:
    m = _lock_mod(tmp_path, wait=0.5)
    try:
        with m._Lock():
            return True
    except m.LedgerError:
        return False


def test_live_lock_owner_is_not_stolen(tmp_path, monkeypatch):
    """살아 있는 프로세스의 잠금은 뺏지 않는다 · 그 프로세스가 죽으면 바로 잡힌다 (R308 경쟁 조건 재발 방지)."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    _seed(tmp_path, 1)
    code = ("import importlib.util,sys,time;sp=importlib.util.spec_from_file_location('rl',sys.argv[1]);"
            "m=importlib.util.module_from_spec(sp);sp.loader.exec_module(m);m._Lock().__enter__();"
            "print('locked',flush=True);time.sleep(60)")
    p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code, str(LEDGER_PY)], env=_env(tmp_path),
                         stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        assert p.stdout.readline().strip() == "locked"
        assert _lock_free(tmp_path) is False          # 살아 있는 동안 못 잡음
    finally:
        p.kill()
        p.wait(timeout=30)
    assert _lock_free(tmp_path) is True               # 죽으면 바로 풀림


def test_test_session_ledger_outside_temp_still_gates(tmp_path, monkeypatch, capsys):
    """R309 fail-open 제거: 옛 골든 결함으로 session_id=test 가 된 운영 원장도 실제 미완료가 있으면 Stop 을 막는다 · 시험 틀 T_R1 은 제외."""
    p = _ledger(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"session_id": "test", "created_at": "t", "requests": [
        {"id": "T_R1", "desc": "test", "status": "pending", "ts": "t"},
        {"id": "R2", "desc": "실제 요청", "status": "pending", "ts": "2026-11-18T09:00:00"}]}, ensure_ascii=False), encoding="utf-8")
    m = _lock_mod(tmp_path)
    monkeypatch.setattr(m, "_stop_hook_payload", lambda: {})
    monkeypatch.setattr(m, "_ledger_in_temp", lambda: False)      # 운영 원장 (TEMP 밖) 상황
    assert m.cmd_gate() == 2 and "R2" in capsys.readouterr().err
    assert m.is_blocking({"id": "T_R1", "status": "pending", "ts": "t"}) is False
    monkeypatch.setattr(m, "_ledger_in_temp", lambda: True)       # 시험 영역 원장은 예전처럼 통과
    assert m.cmd_gate() == 0


def test_unreadable_ledger_blocks_stop_instead_of_passing(tmp_path):
    """R310 fail-closed: 원장이 깨지고 복구본도 없으면 gate 가 0(통과)을 돌려 미완료가 있어도 Stop 이 됐다 → 2(차단).
    정상 입력(전부 완료)은 그대로 통과 — 양방향 확인."""
    p = _seed(tmp_path, 2)
    ok = _run(tmp_path, "gate", input='{"session_id":"x","stop_hook_active":false}')
    assert ok.returncode == 0, ok.stderr
    p.write_text('{"requests":[{"id":"R1",', encoding="utf-8")
    bad = _run(tmp_path, "gate", input='{"session_id":"x","stop_hook_active":false}')
    assert bad.returncode == 2, bad.stderr
    assert "확인 불가" in bad.stderr
    assert p.read_text(encoding="utf-8") == '{"requests":[{"id":"R1",'  # 손상본 보존 (덮어쓰기 X)


def _rl_ledger_only(tmp_path, monkeypatch, name):
    """LEDGER 만 임시 폴더로 바꾼 시험 (test_r338 등 실제 오염 경로와 같은 모양) — CLAUDE_PROJECT_DIR 는 건드리지 않음."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, LEDGER_PY)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "LEDGER", tmp_path / ".claude" / "state" / "request-ledger.json")
    return m


def test_6874944c_ledger_only_patch_keeps_side_files_in_tmp(tmp_path, monkeypatch):
    """6874944c P0 (12-18 14:27·14:31 실측): LEDGER 만 바꾼 시험이 import 때 고정된 운영 경로에 dispatch-log(가짜 pause 73건)·
    prev.json(1건 원장으로 덮임)·auto-continue-s338 을 썼다 → 따로 바꾸지 않은 상태 파일은 현재 LEDGER 폴더를 따른다."""
    m = _rl_ledger_only(tmp_path, monkeypatch, "rl_6874_a")
    st = tmp_path / ".claude" / "state"
    assert m._dlog() == st / "dispatch-log.jsonl" and m._backup() == st / "request-ledger.prev.json"
    assert m._lock().parent == st and m._gate_loop_file("s338").parent == st
    assert m._auto_file("s338").parent == st and m._stop_reentry_file("s338").parent == st
    assert m._review_ts_cache_file().parent == st
    st.mkdir(parents=True)
    before = {p.name: _sha(p) for p in (REAL.with_name("dispatch-log.jsonl"), REAL.with_name("request-ledger.prev.json"))}
    assert m._dispatch_append({"event": "pause", "why": "memory"}) is True
    assert (st / "dispatch-log.jsonl").read_text(encoding="utf-8").count('"pause"') == 1
    assert before == {p.name: _sha(p) for p in (REAL.with_name("dispatch-log.jsonl"), REAL.with_name("request-ledger.prev.json"))}
    monkeypatch.setattr(m, "DISPATCH_LOG", tmp_path / "own.jsonl")      # 시험이 직접 바꾼 값은 그대로 존중
    assert m._dlog() == tmp_path / "own.jsonl"


def test_6874944c_state_write_outside_temp_fails_closed(tmp_path, monkeypatch):
    """시험 프로세스가 TEMP 밖 상태 파일에 쓰려 하면 조용히 쓰지 않고 LedgerError (원장 저장과 같은 기준 · 실패로 드러냄).
    TEMP 기준을 시험 폴더 안 sandbox 로 바꿔 «밖» 경로도 임시 폴더 안에 둔다 — 운영 경로를 건드리지 않고, 격리 게이트(worktree 가
    TEMP 아래)에서도 같은 판정 (12-18 격리 게이트 실측: 운영 상대 경로를 «밖» 으로 쓰면 worktree 에선 TEMP 안이라 통과해 버림)."""
    import pytest
    import tempfile
    m = _rl_ledger_only(tmp_path / "sandbox", monkeypatch, "rl_6874_b")
    monkeypatch.setenv("ORCH_TEST_MODE", "1")
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path / "sandbox"))
    outside = tmp_path / "outside" / "dispatch-log.jsonl"             # sandbox(=TEMP 기준) 밖
    outside.parent.mkdir(parents=True)
    monkeypatch.setattr(m, "DISPATCH_LOG", outside)
    with pytest.raises(m.LedgerError, match="운영 원장 쓰기 차단"):
        m._dispatch_append({"event": "pause", "why": "memory"})
    assert not outside.exists()
    inside = tmp_path / "sandbox" / "x" / "dispatch-log.jsonl"         # 기준 안은 그대로 기록
    inside.parent.mkdir(parents=True)
    monkeypatch.setattr(m, "DISPATCH_LOG", inside)
    assert m._dispatch_append({"event": "pause", "why": "memory"}) is True and inside.exists()
