"""R796 (Q06 Durable Execution) 최종 통합 E2E — 경계별 실제 프로세스 강제 종료 (설계: .ai-collab/evidence/post-R375/Q06_integration_e2e_design_20261224.md).

1차 구현 = 입력 영속 경계(S1)와 완료 기록 경계(S5). 나머지 S2~S4·S6·S7 은 같은 파일에 이어 붙인다.
자식 프로세스가 원장 교체(os.replace) 직전에 os._exit 로 죽는다 (finally·정리 코드 실행 X) → 재시작한 다음 프로세스로 같은 명령을 다시 낸다.
역검증: 같은 자식에서 정본 함수 하나를 끊은 판(멱등 키 무력화)으로 돌리면 시험이 잡아야 한다.
운영 원장은 건드리지 않는다 (CLAUDE_PROJECT_DIR = 임시 폴더 · request-ledger.py:60).
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LEDGER_PY = ROOT / ".claude" / "scripts" / "request-ledger.py"

_PRE = (
    "import importlib.util, os, sys, uuid\n"
    "spec = importlib.util.spec_from_file_location('rlq06', sys.argv[1])\n"
    "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
)
# 원장 교체 직전 죽음 — 정본 _atomic_write(request-ledger.py:376) 가 쓰는 os.replace 를 가로챈다
_DIE_BEFORE_REPLACE = (
    "real = os.replace\n"
    "def die(a, b):\n"
    "    if str(b) == str(m.LEDGER):\n"
    "        os._exit(9)\n"
    "    return real(a, b)\n"
    "os.replace = die\n"
)
# 역검증용: 멱등 키(request-ledger.py:504)를 매번 다른 값으로 → 재시작한 재등록이 중복으로 들어가야 한다
_BREAK_IDEMPOTENCY = "m._idempotency_key = lambda d, s='': uuid.uuid4().hex[:16]\n"


def _env(root: Path) -> dict:
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(root), "PYTHONUTF8": "1"}
    env.pop("ORCH_TEST_MODE", None)
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    return env


def _child(root: Path, code: str):
    return subprocess.run([sys.executable, "-X", "utf8", "-c", _PRE + code, str(LEDGER_PY)], env=_env(root),
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def _ledger(root: Path) -> Path:
    return root / ".claude" / "state" / "request-ledger.json"


def _requests(root: Path) -> list:
    return json.loads(_ledger(root).read_text(encoding="utf-8"))["requests"]


def _seed(root: Path, n: int = 3) -> None:
    p = _ledger(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    reqs = [{"id": f"R{i}", "desc": f"기존 요청 {i}", "status": "completed", "ts": "2026-12-24T00:00:00",
             "evidence": f"증거 {i}", "verification": "PASS"} for i in range(1, n + 1)]
    p.write_text(json.dumps({"session_id": "s", "created_at": "t", "requests": reqs}, ensure_ascii=False), encoding="utf-8")


DESC = "Q06 E2E 입력 영속 경계 시험 요청"


def _s1_flow(root: Path, broken: str = "") -> list:
    """add 가 교체 직전 죽음 → 재시작해 같은 add 2번 (사용자 재전송·훅 재시도 흉내)."""
    _seed(root)
    before = _ledger(root).read_bytes()
    r = _child(root, _DIE_BEFORE_REPLACE + broken + f"m.cmd_add({DESC!r}, session='q06')\n")
    assert r.returncode == 9, (r.returncode, r.stderr[-400:])
    assert _ledger(root).read_bytes() == before            # 죽은 쓰기는 원본을 건드리지 않음
    for _ in range(2):
        r = _child(root, broken + f"sys.exit(m.cmd_add({DESC!r}, session='q06'))\n")
        assert r.returncode == 0, r.stderr[-400:]
    return _requests(root)


def test_s1_add_killed_before_replace_then_retried_once(tmp_path):
    reqs = _s1_flow(tmp_path)
    assert [x["id"] for x in reqs[:3]] == ["R1", "R2", "R3"]      # 기존 기록 그대로
    assert sum(1 for x in reqs if x.get("desc") == DESC) == 1        # 재시작·재전송해도 1건
    # 남은 임시 파일이 있어도 원장은 정상 JSON — 위 _requests 가 원장 전체를 파싱하므로 깨졌으면 여기 오기 전에 실패한다


def test_s1_reverse_broken_idempotency_is_detected(tmp_path):
    reqs = _s1_flow(tmp_path, broken=_BREAK_IDEMPOTENCY)
    assert sum(1 for x in reqs if x.get("desc") == DESC) == 2        # 끊은 판은 중복 → 위 시험의 «1건» 단언이 잡는다


def test_s5_complete_killed_before_replace_then_completed_once(tmp_path):
    _seed(tmp_path)
    r = _child(tmp_path, f"sys.exit(m.cmd_add({DESC!r}, session='q06'))\n")
    assert r.returncode == 0, r.stderr[-400:]
    rid = next(x["id"] for x in _requests(tmp_path) if x.get("desc") == DESC)
    before = _ledger(tmp_path).read_bytes()
    done = f"m.cmd_complete({rid!r}, evidence='Q06 S5 시험 근거', verification='PASS')\n"
    r = _child(tmp_path, _DIE_BEFORE_REPLACE + done)
    assert r.returncode == 9, (r.returncode, r.stderr[-400:])
    assert _ledger(tmp_path).read_bytes() == before                 # 완료 기록 도중 죽음 → 원장은 완료 전 그대로
    assert next(x for x in _requests(tmp_path) if x["id"] == rid)["status"] != "completed"
    r = _child(tmp_path, "sys.exit(" + done.strip() + ")\n")
    assert r.returncode == 0, (r.stdout[-400:], r.stderr[-400:])
    reqs = _requests(tmp_path)
    mine = [x for x in reqs if x["id"] == rid]
    assert len(mine) == 1 and mine[0]["status"] == "completed" and "Q06 S5" in (mine[0].get("evidence") or "")
    assert [x["id"] for x in reqs[:3]] == ["R1", "R2", "R3"]


# ── S2 실행 경계 × kill: A 가 dispatch-start 후 실행 중 죽음 → B 가 이어받기 (request-ledger.py:3201 cmd_dispatch) ──
CID = "R796@q06e2e000000000"


def _dlog(root: Path) -> Path:
    return _ledger(root).with_name("dispatch-log.jsonl")      # request-ledger.py:2367 DISPATCH_LOG


def _disp(root: Path, sess: str, op: str, extra: str = "", die: bool = False, broken: str = "", cid: str = CID):
    code = broken + f"rc = m.cmd_dispatch({op!r}, {cid!r}{extra})\n" + ("os._exit(9)\n" if die else "sys.exit(rc)\n")
    env = {**_env(root), "CLAUDE_CODE_SESSION_ID": sess}
    return subprocess.run([sys.executable, "-X", "utf8", "-c", _PRE + code, str(LEDGER_PY)], env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)


def _age_starts(root: Path, minutes: int) -> None:
    """배정 기한 만료 흉내 — 시작 기록 시각만 과거로 (a79d:76 과 같은 방식)."""
    from datetime import datetime, timedelta, timezone
    old = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat(timespec="seconds")
    rows = [json.loads(x) for x in _dlog(root).read_text(encoding="utf-8").splitlines() if x.strip()]
    for e in rows:
        if e.get("event") == "start":
            e["at"] = old
    _dlog(root).write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in rows), encoding="utf-8")


def _gen_of(root: Path, agent: str) -> str:
    return next(json.loads(x).get("gen") or "" for x in _dlog(root).read_text(encoding="utf-8").splitlines()
                if x.strip() and json.loads(x).get("event") == "start" and json.loads(x).get("agent") == agent)


def _s2_flow(root: Path, broken: str = "") -> dict:
    _seed(root)
    a = _disp(root, "sess-A-q06", "start", ", agent='subagent:A', lane='read'", die=True)
    assert a.returncode == 9, a.stderr[-400:]
    out = {"b_in_lease": _disp(root, "sess-B-q06", "start", ", agent='subagent:B', lane='read'", broken=broken).returncode}
    return out


def test_s2_killed_executor_blocks_until_expiry_then_handover_and_old_token_fenced(tmp_path):
    out = _s2_flow(tmp_path)
    assert out["b_in_lease"] == 3                                      # A 가 죽었어도 기한 안엔 중복 배정 거부
    tok_a = _gen_of(tmp_path, "subagent:A")
    import importlib.util
    sp = importlib.util.spec_from_file_location('rlq06c', LEDGER_PY); mod = importlib.util.module_from_spec(sp); sp.loader.exec_module(mod)
    _age_starts(tmp_path, mod.BG_MAX_MIN + 5)                          # 정본 기한(request-ledger.py:1640 BG_MAX_MIN) + 5분 — 숫자 고정 안 함
    b = _disp(tmp_path, "sess-B-q06", "start", ", agent='subagent:B', lane='read'")
    assert b.returncode == 0, b.stderr[-400:]                          # 기한 지나면 B 가 이어받음
    late = _disp(tmp_path, "sess-A-q06", "end", f", result='done', evidence='늦게 끝난 옛 세대 A 결과', token={tok_a!r}")
    assert late.returncode != 0, late.stderr[-400:]                    # 옛 세대 토큰은 B 의 배정을 닫지 못함
    starts = [json.loads(x)["agent"] for x in _dlog(tmp_path).read_text(encoding="utf-8").splitlines()
              if x.strip() and json.loads(x).get("event") == "start"]
    assert starts == ["subagent:A", "subagent:B"]
    ends = [x for x in _dlog(tmp_path).read_text(encoding="utf-8").splitlines() if x.strip() and json.loads(x).get("event") == "end"]
    assert ends == []                                                  # 거부된 늦은 결과는 기록되지 않음


def test_s2_reverse_ignoring_open_claims_is_detected(tmp_path):
    out = _s2_flow(tmp_path, broken="m.dispatch_running = lambda *a, **k: {}\n")
    assert out["b_in_lease"] == 0                                      # 열린 배정을 못 보는 판 = 중복 배정 → 위 시험의 rc 3 단언이 잡는다


# ── S3·S4·S6 확정(ACK) 경계: poll 로 받은 지시 → 작업 커밋 → (원장 상태) → ack (ai-collab-report.py:4140 cmd_ack · :3244 _request_done) ──
import tests.test_r325_ai_collab as c325  # noqa: E402 — 기존 협업 시험의 저장소·원격 준비(_repo·_origin·_push_file·_merge_origin) 재사용

ACR_PY = ROOT / ".claude" / "scripts" / "ai-collab-report.py"
REQ = ".ai-collab/requests/R7.md"


def _collab(tmp_path, monkeypatch, r7: dict):
    """원장에 R7 을 주어진 상태로 두고, 원격 지시 R7 을 poll 로 받아 병합한 뒤 «R7 처리» 작업 커밋까지."""
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "pytest-q06-e2e")
    r = c325._repo(tmp_path)
    led_p = r / ".claude" / "state" / "request-ledger.json"
    led = json.loads(led_p.read_text(encoding="utf-8"))
    led["requests"].append({"id": "R7", "desc": "Q06 확정 경계 시험", **r7})
    led_p.write_text(json.dumps(led, ensure_ascii=False), encoding="utf-8")
    other = c325._origin(tmp_path, r)
    c325._push_file(other, REQ, '---\nrequest_id: "R7"\n---\n확정 경계 지시\n')
    assert c325._run(r, "poll").returncode == 0
    c325._merge_origin(r, work=False)
    c325._commit(r, "w.txt", "R7 처리")                 # 제목 «R7 처리 (R1)» = 작업 커밋
    return r


def test_s3_incomplete_ledger_refuses_ack_and_keeps_inflight(tmp_path, monkeypatch):
    """취소·미완료(PARTIAL) 로 끝난 지시는 커밋이 있어도 확정 X · 처리 중 유지 (다시 받아 처리 가능)."""
    r = _collab(tmp_path, monkeypatch, {"status": "verified", "verification": "PARTIAL"})
    cid = "R7@q06s3cancel00000"                       # 설계 S3: 실행 배정 → 취소(dispatch-end cancelled) → 배정 해제 확인 뒤 ack
    st0 = _disp(r, "sess-q06-s3", "start", ", agent='subagent:S3', lane='read'", cid=cid)
    assert st0.returncode == 0, st0.stderr[-400:]
    tok = _gen_of(r, "subagent:S3")
    en = _disp(r, "sess-q06-s3", "end", f", result='cancelled', evidence='Q06 S3 취소 시험 근거', token={tok!r}", cid=cid)
    assert en.returncode == 0, en.stderr[-400:]
    again = _disp(r, "sess-q06-s3b", "start", ", agent='subagent:S3b', lane='read'", cid=cid)
    assert again.returncode == 0, again.stderr[-400:]          # 취소 = 배정 해제 → 다른 실행자가 바로 다시 맡을 수 있음
    a = c325._run(r, "ack", "R7")
    assert a.returncode == 2, (a.stdout, a.stderr)
    st = c325._state(r)
    assert REQ in st.get("inflight", {}) and REQ not in st.get("seen", {})


def test_s4_commit_then_killed_before_complete_is_acked_by_commit_evidence(tmp_path, monkeypatch):
    """커밋 뒤·complete 전에 죽은 경우(원장 pending · verification 없음) — 현재 동작 = 커밋을 증거로 확정한다.
    설계서 Q06_integration_e2e_design_20261224.md § 3 결함 후보 · 판정 전이라 지금 동작을 고정만 한다 (바뀌면 이 시험이 알려 준다)."""
    r = _collab(tmp_path, monkeypatch, {"status": "pending"})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(r), "PYTHONUTF8": "1"}
    rs = subprocess.run([sys.executable, "-X", "utf8", str(LEDGER_PY), "resume", "R7"], env=env, capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=120)
    assert rs.returncode == 0, rs.stderr[-400:]
    assert "상태 pending" in rs.stdout and "요청 ID 가 든 커밋" in rs.stdout    # 재개 요약 = «커밋은 있고 완료 기록 전» 위치 (request-ledger.py:1386 resume_text)
    a = c325._run(r, "ack", "R7")
    assert a.returncode == 0 and "커밋" in a.stdout, (a.stdout, a.stderr)


def test_s6_ack_killed_before_state_replace_then_reacked_once(tmp_path, monkeypatch):
    """확정 저장(state.json 교체) 직전 죽음 → 원본 그대로 · 처리 중 유지 → 다시 ack 하면 1번만 확정 · 그 뒤 poll 은 다시 안 냄."""
    r = _collab(tmp_path, monkeypatch, {"status": "completed", "verification": "PASS", "evidence": "Q06 S6 시험 근거"})
    stp = r / ".ai-collab" / "state.json"
    before = stp.read_bytes()
    code = (
        "import importlib.util, os, sys\n"
        "sp = importlib.util.spec_from_file_location('acrq06', sys.argv[1]); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)\n"
        "real = os.replace\n"
        "def die(a, b):\n"
        "    if str(b) == str(m.STATE):\n"
        "        os._exit(9)\n"
        "    return real(a, b)\n"
        "os.replace = die\n"
        "sys.exit(m.cmd_ack('R7'))\n"
    )
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(r), "PYTHONUTF8": "1"}
    k = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ACR_PY)], env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    assert k.returncode == 9, (k.stdout[-400:], k.stderr[-400:])
    assert stp.read_bytes() == before                                   # 죽은 확정은 원장을 바꾸지 않음
    assert REQ in c325._state(r).get("inflight", {})
    a = c325._run(r, "ack", "R7")
    assert a.returncode == 0, (a.stdout, a.stderr)
    st = c325._state(r)
    assert REQ in st.get("seen", {}) and REQ not in st.get("inflight", {})
    c325._age_inflight(r)
    assert c325._run(r, "poll").returncode == 3                        # 확정된 것은 다시 전달 안 함
    again = c325._run(r, "ack", "R7")
    assert again.returncode == 2                                        # 두 번째 확정 = 처리 중 아님 → 거부 (중복 확정 X)


_ACK_CHILD = (
    "import importlib.util, os, sys, time\n"
    "sp = importlib.util.spec_from_file_location('acrq06', sys.argv[1]); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)\n"
    "flag, go, unlocked = sys.argv[2], sys.argv[3], sys.argv[4] == '1'\n"
    "real = os.replace\n"
    "def hold(a, b):\n"
    "    if flag and str(b) == str(m.STATE):\n"
    "        open(flag, 'w').close()\n"
    "        t = time.monotonic() + 60\n"
    "        while not os.path.exists(go) and time.monotonic() < t:\n"
    "            time.sleep(0.05)\n"
    "    return real(a, b)\n"
    "os.replace = hold\n"
    "fn = m.cmd_ack.__wrapped__ if unlocked else m.cmd_ack\n"
    "sys.exit(fn('R7'))\n"
)


def _s7_flow(tmp_path, monkeypatch, unlocked_b: bool) -> tuple:
    """A 가 확정 저장 직전에서 멈춘 동안 B 가 같은 요청을 확정 → (A rc, B rc, B 가 A 보다 먼저 끝났나, 최종 state)."""
    import time
    r = _collab(tmp_path, monkeypatch, {"status": "completed", "verification": "PASS", "evidence": "Q06 S7 시험 근거"})
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(r), "PYTHONUTF8": "1"}
    flag, go = tmp_path / "a_holding", tmp_path / "go"
    kw = dict(env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
    a = subprocess.Popen([sys.executable, "-X", "utf8", "-c", _ACK_CHILD, str(ACR_PY), str(flag), str(go), "0"], **kw)
    t = time.monotonic() + 60
    while not flag.exists() and time.monotonic() < t:
        time.sleep(0.05)
    assert flag.exists(), "A 가 저장 직전 지점에 오지 못함"
    b = subprocess.Popen([sys.executable, "-X", "utf8", "-c", _ACK_CHILD, str(ACR_PY), "", str(go), "1" if unlocked_b else "0"], **kw)
    try:
        b.wait(timeout=8)
        b_first = True
    except subprocess.TimeoutExpired:
        b_first = False                                                 # 잠금 대기 중 (A 가 쥐고 있음)
    go.touch()
    ra = a.wait(timeout=120)
    rb = b.wait(timeout=120)
    return ra, rb, b_first, c325._state(r)


def test_s7_concurrent_ack_waits_for_lock_and_second_is_refused(tmp_path, monkeypatch):
    """동시 2프로세스 ack: B 는 A 가 끝날 때까지 잠금 대기 → A 확정 rc0 · B 는 처리 중 아님 rc2 · seen 1건."""
    ra, rb, b_first, st = _s7_flow(tmp_path, monkeypatch, unlocked_b=False)
    assert not b_first                                                  # B 가 A 저장 전에 끝나지 않음 = 직렬화
    assert (ra, rb) == (0, 2)
    assert REQ in st.get("seen", {}) and REQ not in st.get("inflight", {})


def test_s7_reverse_unlocked_second_ack_double_confirms(tmp_path, monkeypatch):
    """역검증: B 에서 잠금을 벗기면 A 가 저장하기 전에 B 도 확정(rc0) → 둘 다 처리 중으로 보고 확정 시도 (위 시험이 잠금을 실제로 본다는 증거).
    A 는 B 가 같은 고정 임시 파일(state.tmp)을 먼저 교체해 버려 _save_state 교체에서 죽음(rc≠0) = 37차 검토가 잠금으로 막은 경합 그대로."""
    ra, rb, b_first, _ = _s7_flow(tmp_path, monkeypatch, unlocked_b=True)
    assert b_first and rb == 0                                          # 잠금 없으면 B 가 A 를 기다리지 않고 확정
    assert ra != 0                                                      # 같은 임시 파일 경합으로 A 저장 실패


def _ack_with(r: Path, patch: str):
    """ack R7 을 자식 프로세스에서 — patch = 모듈 m 을 불러온 뒤 실행할 코드 (역검증용 망가진 판)."""
    code = (
        "import importlib.util, json, os, sys\n"
        "sp = importlib.util.spec_from_file_location('acrq06', sys.argv[1]); m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)\n"
        + patch +
        "sys.exit(m.cmd_ack('R7'))\n"
    )
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(r), "PYTHONUTF8": "1"}
    return subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ACR_PY)], env=env, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=120)


def test_s3_reverse_ack_ignoring_ledger_confirms_partial(tmp_path, monkeypatch):
    """역검증: 원장을 보지 않는 판(LEDGER 경로를 없는 곳으로) → PARTIAL 인데 작업 커밋만 보고 확정(rc0) = S3 시험이 원장 미완료 거부를 실제로 본다."""
    r = _collab(tmp_path, monkeypatch, {"status": "verified", "verification": "PARTIAL"})
    a = _ack_with(r, "m.LEDGER = m.LEDGER.with_name('없는-원장.json')\n")
    assert a.returncode == 0, (a.stdout[-400:], a.stderr[-400:])
    assert REQ in c325._state(r).get("seen", {})


def test_s6_reverse_non_atomic_save_corrupts_state(tmp_path, monkeypatch):
    """역검증: state.json 을 직접 덮어쓰다 중간에 죽는 판 → 원본이 반쪽으로 깨짐 = S6 시험의 «죽은 확정은 원본 그대로» 가 원자적 교체를 실제로 본다."""
    r = _collab(tmp_path, monkeypatch, {"status": "completed", "verification": "PASS", "evidence": "Q06 S6 역검증 근거"})
    stp = r / ".ai-collab" / "state.json"
    before = stp.read_bytes()
    a = _ack_with(r, (
        "def half(st):\n"
        "    s = json.dumps(st, ensure_ascii=False, indent=2)\n"
        "    with open(m.STATE, 'w', encoding='utf-8') as fh:\n"
        "        fh.write(s[: len(s) // 2]); fh.flush()\n"
        "    os._exit(9)\n"
        "m._save_state = half\n"
    ))
    assert a.returncode == 9, (a.stdout[-400:], a.stderr[-400:])
    assert stp.read_bytes() != before
    try:
        json.loads(stp.read_text(encoding="utf-8"))
        broken = False
    except ValueError:
        broken = True
    assert broken                                                       # 반쪽 JSON = 원장 손상이 드러남


def test_s3_reverse_request_done_constant_confirms_partial(tmp_path, monkeypatch):
    """역검증(설계서 2절 24행 S3 그대로): _request_done 이 늘 완료 증거를 돌려주는 판 → PARTIAL 인데 확정 rc0."""
    r = _collab(tmp_path, monkeypatch, {"status": "verified", "verification": "PARTIAL"})
    a = _ack_with(r, "m._request_done = lambda rid: '커밋 deadbeef'\n")
    assert a.returncode == 0, (a.stdout[-400:], a.stderr[-400:])
    assert REQ in c325._state(r).get("seen", {})
