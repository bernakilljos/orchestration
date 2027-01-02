"""R375 f9a2bb9b·a3137f0e: 계정별 설정 폴더(CLAUDE_CONFIG_DIR) — 설정·기억·이력·컨텍스트가 지금 계정을 보고, 기본 폴더 자료도 잃지 않음."""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.invariant   # 12-22: 저장소 전체 불변식 — 게이트가 항상 먼저 돌림 (independent_verifier.invariant_tests)

SCRIPTS = Path(__file__).resolve().parents[1]
SLUG = "C--x-" + SCRIPTS.parents[1].name.replace("_", "-")


def _load(rel):
    spec = importlib.util.spec_from_file_location("cd_" + Path(rel).stem.replace("-", "_"), SCRIPTS / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _sub(rel, expr):
    """불러올 때 표준 출력을 다시 감싸는 스크립트는 별도 프로세스에서 (시험 출력 수집과 충돌)."""
    code = ("import importlib.util as u,json,sys;s=u.spec_from_file_location('m',sys.argv[1]);m=u.module_from_spec(s);"
            f"s.loader.exec_module(m);print(json.dumps({expr}))")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(SCRIPTS / rel)], capture_output=True, text=True,
                       encoding="utf-8", timeout=60)
    return json.loads(r.stdout.strip().splitlines()[-1])


@pytest.fixture
def two(tmp_path, monkeypatch):
    """기본 폴더(home/.claude) 와 지금 계정 폴더(acct)."""
    home, acct = tmp_path / "home", tmp_path / "acct"
    for d in (home / ".claude", acct):
        (d / "projects" / SLUG / "memory").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(acct))
    return home / ".claude", acct


def test_dirs_active_first_without_duplicates(two, monkeypatch):
    m = _load("lib/claude_env.py")
    base, acct = two
    assert m.config_dir() == acct and m.config_dirs() == [acct, base]
    for v in ("", "  ", str(base)):
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", v)
        assert m.config_dirs() == [base]


def test_user_setting_comes_from_active_account(two, tmp_path, monkeypatch):
    """실제 CLI 2.1.341 대조 결과와 같은 값 — 사용자 설정은 CLAUDE_CONFIG_DIR · 프로젝트가 있으면 프로젝트 우선."""
    base, acct = two
    (base / "settings.json").write_text(json.dumps({"outputStyle": "Other"}), encoding="utf-8")
    (acct / "settings.json").write_text(json.dumps({"outputStyle": "Explanatory"}), encoding="utf-8")
    m = _load("standing-requirements.py")
    pj = tmp_path / "pj"
    (pj / ".claude").mkdir(parents=True)
    monkeypatch.setattr(m, "ROOT", pj)
    monkeypatch.setenv("ORCH_MANAGED_SETTINGS", str(tmp_path / "none.json"))
    r = m.resolve_setting("outputStyle")
    assert (r["value"], r["scope"]) == ("Explanatory", "user")
    (pj / ".claude" / "settings.json").write_text(json.dumps({"outputStyle": "Learning"}), encoding="utf-8")
    assert m.resolve_setting("outputStyle")["value"] == "Learning"


def test_memory_recall_reads_both_and_active_wins(two):
    base, acct = two
    mem = "---\nname: {0}\ndescription: 배포순서 {0}\n---\n본문"
    for d, names in ((base, ("feedback_old", "feedback_same")), (acct, ("feedback_new", "feedback_same"))):
        for n in names:
            (d / "projects" / SLUG / "memory" / f"{n}.md").write_text(mem.format(n + "_" + d.name.strip(".")), encoding="utf-8")
    got = {x["file"]: x["name"] for x in _load("recall-memory.py")._recall_long_term({"배포순서"}, 10)}
    assert set(got) == {"feedback_old.md", "feedback_new.md", "feedback_same.md"}
    assert got["feedback_same.md"] == "feedback_same_acct"
    roots = _sub("lookup-rule.py", "[str(t[1]) for t in m.TARGETS if t[0] == 'memory']")
    assert roots == [str(acct / "projects"), str(base / "projects")]


@pytest.fixture
def short_root():
    """12-23 gate122: 프로젝트 폴더를 pytest tmp_path 아래에 두면 계정 폴더 안 projects/<경로 slug> 가 tmp_path 를 두 번 담아
    격리 게이트의 긴 TEMP(orch-gate-<저장소>-<트리>.tmp\\pytest-of-…) 에서 301자 > Windows 260 → FileNotFoundError (기준선도 실패).
    운영 경로가 아니라 시험 배치 문제 → 프로젝트 폴더만 TEMP 바로 아래 짧은 이름으로 (기대값·검사 대상 코드 불변)."""
    import shutil
    import tempfile
    d = Path(tempfile.mkdtemp(prefix="c"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


def test_context_and_history_find_active_account_session(two, short_root):
    base, acct = two
    pj = short_root / "pj"
    (pj / ".claude" / "state").mkdir(parents=True)
    import re
    tr = acct / "projects" / re.sub(r"[^a-zA-Z0-9]", "-", str(pj)) / "s-acct.jsonl"
    tr.parent.mkdir(parents=True)
    row = {"type": "assistant", "sessionId": "s-acct", "timestamp": "2026-12-10T00:00:00Z", "cwd": str(pj),
           "message": {"role": "assistant", "model": "m", "content": [{"type": "text", "text": "x"}],
                       "usage": {"input_tokens": 400000, "output_tokens": 1}}}
    tr.write_text(json.dumps(row, separators=(",", ":")) + "\n", encoding="utf-8")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(pj)}
    env.pop("CLAUDE_TRANSCRIPT_PATH", None)
    out = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "context-usage-pct.py")], env=env, cwd=pj,
                         capture_output=True, text=True, encoding="utf-8", timeout=60).stdout.strip()
    assert float(out) > 0
    assert _sub("session-history-db.py", "[str(d) for d in m.PROJECTS_DIRS]") == [str(acct / "projects"), str(base / "projects")]
    assert _load("lib/conversation_logger.py")._transcript_exists("s-acct")


_NUM = [("lib/usage_offload.py", "USAGE_OFFLOAD_GEMINI_PCT", "GEMINI_PCT", 95.0), ("own-cleanup.py", "OWN_CLEANUP_BUDGET_SEC", "BUDGET_SEC", 6.0),
        ("own-cleanup.py", "OWN_CLEANUP_RECENT_WRITE_SEC", "RECENT_WRITE_SEC", 3600),
        ("../hooks/tool-dispatch.py", "TOOL_DISPATCH_SPAWN_MIN_SEC", "SPAWN_MIN_SEC", 0.0),
        ("ai-collab-report.py", "AI_COLLAB_REPLAN_STALE_SEC", "REPLAN_STALE_SEC", 21600.0)]


@pytest.mark.parametrize("rel,name,attr,default", _NUM)
def test_ebd8_bad_number_setting_never_breaks_the_control(monkeypatch, rel, name, attr, default):
    """ebd8c22f: 잘못된 값·경계(빈 값·글자·NaN·무한·음수) = 안전 기본값 · 종전엔 불러오기 예외로 훅 전체가 죽어 검사 없이 통과."""
    for bad in ("abc", "", " ", "nan", "inf", "-5"):
        monkeypatch.setenv(name, bad)
        assert getattr(_load(rel), attr) == default, bad


def test_promoted_memory_goes_to_folder_claude_reads(two, short_root, monkeypatch):
    """승인한 기억 후보는 Claude 가 실제로 읽는 폴더 이름('_' 도 '-')·지금 계정 폴더에 저장 (종전: 아무도 안 읽는 폴더)."""
    _, acct = two
    pj = short_root / "my_proj"
    (pj / ".claude" / "state" / "memory-candidates").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(pj))
    m = _load("memory-candidate.py")
    (m.CAND_DIR / "c1.md").write_text("---\nname: c1\n---\n본문\n", encoding="utf-8")
    assert m.promote("c1", "feedback")["ok"] is True
    got = list((acct / "projects").rglob("feedback_c1.md"))
    assert len(got) == 1 and got[0].parent.parent.name.endswith("my-proj") and "_" not in got[0].parent.parent.name


def test_session_db_upgrade_is_atomic_under_concurrent_first_open(tmp_path):
    """DB 변경 관리(12-10): 옛 구조 DB 를 여러 프로세스가 동시에 처음 열어도 실패 0 · 열 빠짐 0 · 기존 행 보존 · 다시 열어도 같음."""
    import sqlite3
    db = tmp_path / "sessions.db"
    code = ("import importlib.util as u,sys,time,pathlib;s=u.spec_from_file_location('m',sys.argv[1]);m=u.module_from_spec(s);"
            "s.loader.exec_module(m);m.DB_PATH=pathlib.Path(sys.argv[2])\nwhile time.time()<float(sys.argv[3]): pass\nm.connect().close()")
    argv = [sys.executable, "-X", "utf8", "-c", code, str(SCRIPTS / "session-history-db.py"), str(db)]
    assert subprocess.run([*argv, "0"], capture_output=True).returncode == 0
    c = sqlite3.connect(db)
    cols = [("turns", "agent_id"), ("tool_calls", "agent_id"), ("prompts", "agent_id"), ("sessions", "n_sub_turns"), ("sessions", "n_sub_agents")]
    for t, col in cols:
        for (ix,) in c.execute("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql LIKE ?", (t, f"%{col}%")).fetchall():
            c.execute(f"DROP INDEX {ix}")
        c.execute(f"ALTER TABLE {t} DROP COLUMN {col}")
    c.execute("INSERT INTO sessions(session_id) VALUES('keep')")
    c.commit()
    c.close()
    import time
    ps = [subprocess.Popen([*argv, str(time.time() + 2)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) for _ in range(6)]
    errs = [p.communicate(timeout=60)[1].decode("utf-8", "replace")[-200:] for p in ps]
    assert [p.returncode for p in ps] == [0] * 6, errs
    c = sqlite3.connect(db)
    assert all(col in [r[1] for r in c.execute(f"PRAGMA table_info({t})")] for t, col in cols)
    assert c.execute("SELECT COUNT(*) FROM sessions WHERE session_id='keep'").fetchone()[0] == 1
    c.close()


def test_rule_lookup_indexes_only_this_projects_memory(two, monkeypatch):
    """11c50bb8: 다른 프로젝트 기억은 색인하지 않음 — 이 프로젝트는 두 계정 폴더 모두 읽음."""
    import re
    base, acct = two
    # 12-23: lookup-rule 의 프로젝트 = CLAUDE_PROJECT_DIR 없으면 작업 폴더 → .claude/scripts 에서 손으로 돌리면 기억 폴더 이름이 달라 0건
    #   (게이트는 값을 넣어 통과 · 셸은 없음) → 이 시험이 보는 «이 프로젝트 기억만» 계약과 무관한 환경 차이라 프로젝트를 명시
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(SCRIPTS.parents[1]))
    mine = re.sub(r"[^a-zA-Z0-9]", "-", str(SCRIPTS.parents[1]))
    for d, proj, name in ((base, mine, "mine-base"), (acct, mine, "mine-acct"), (base, "C--other-proj", "secret-other"), (acct, mine + "-2", "secret-near")):
        m = d / "projects" / proj / "memory"
        m.mkdir(parents=True, exist_ok=True)
        (m / f"{name}.md").write_text("---\nname: x\ndescription: y\n---\n본문", encoding="utf-8")
    got = set(_sub("lookup-rule.py", "[e['id'] for e in m.build_index() if e['type'] == 'memory']"))
    assert got == {"mine-base", "mine-acct"}


def test_mcp_registration_is_read_from_the_active_account(tmp_path, monkeypatch):
    """12-11 실측: MCP 등록을 홈의 .claude.json 으로 고정해 읽어, CLAUDE_CONFIG_DIR 계정에서는 직접 실행 전환이 한 번도 안 됐다 ·
    계정별로 따로 읽고 백업·하루 1번 표시도 섞이지 않음 · 홈 고정 경로가 다시 생기면 실패."""
    import json
    import subprocess
    S = Path(__file__).resolve().parents[1]
    home, acct = tmp_path / "home", tmp_path / "acct"
    home.mkdir()
    acct.mkdir()
    srv = lambda pkg: {"command": "cmd", "args": ["/c", "npx", "-y", pkg]}
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"one": srv("pkg-home")}}), encoding="utf-8")
    (acct / ".claude.json").write_text(json.dumps({"mcpServers": {"two": srv("pkg-acct")}}), encoding="utf-8")

    def load(cfg):
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.setenv("USERPROFILE", str(home))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", cfg) if cfg else monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
        spec = importlib.util.spec_from_file_location("mdl_acct", S / "mcp-direct-launch.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return [x[1] for x in m.plan()], m.BACKUP.name, m.MARK.name
    a, b = load(""), load(str(acct))
    assert a == (["one"], "mcp-direct-backup.json", "mcp-direct-last.txt")                 # 기본 계정 = 종전 이름 그대로
    assert b[0] == ["two"] and b[1] != a[1] and b[2] != a[2]
    kit = S.parents[1]
    hits = subprocess.run(["git", "-C", str(kit), "grep", "-nE", r"(home\(\)|expanduser\('~'\)|home) ?[/,)] ?.*\.claude\.json", "--", "*.py", "*.sh",
                           ":!*/tests/*"], capture_output=True, text=True, encoding="utf-8").stdout.splitlines()
    bad = [h for h in hits if "CLAUDE_CONFIG_DIR" not in h and "claude_env.py" not in h and "mcp-direct-launch.py" not in h]
    assert not bad, bad


def test_f9a2_verify_missing_vs_inaccessible(tmp_path, monkeypatch):
    """f9a2bb9b 잔여 (12-13): _verify 가 Path.exists() 로 접근 거부도 «없음(FAIL)» 으로, 읽기 실패도 FAIL 로 셌다 →
    없음 = FAIL · 접근/읽기 실패 = UNKNOWN (PASS·FAIL 로 세지 않음) · 있음 = 기존대로 PASS/FAIL."""
    m = _load("standing-requirements.py")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    (tmp_path / "t.md").write_text("규칙 문구", encoding="utf-8")
    r = {"verify_target": "t.md", "verify_pattern": "규칙"}
    assert m._verify(r) == "PASS"
    assert m._verify({**r, "verify_pattern": "없는 문구"}) == "FAIL"
    assert m._verify({**r, "verify_target": "none.md"}) == "FAIL"              # 실제로 없음
    real_stat = m.Path.stat

    def denied(self, *a, **k):
        if self.name == "t.md":
            raise PermissionError(13, "접근 거부 (주입)")
        return real_stat(self, *a, **k)
    monkeypatch.setattr(m.Path, "stat", denied)
    assert m._verify(r) == "UNKNOWN"                                           # 종전 FAIL
    monkeypatch.setattr(m.Path, "stat", real_stat)
    monkeypatch.setattr(m.Path, "read_text", lambda self, *a, **k: (_ for _ in ()).throw(OSError(5, "읽기 실패")))
    assert m._verify(r) == "UNKNOWN"                                           # 종전 FAIL


def test_f9a2_resolve_setting_declares_unsupported_sources(tmp_path, monkeypatch):
    """f9a2bb9b 잔여: 파일 사슬 밖 출처(CLI·환경·관리형 비파일)·병합 규칙 미지원을 결과에 명시."""
    m = _load("standing-requirements.py")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setenv("ORCH_MANAGED_SETTINGS", str(tmp_path / "none.json"))
    u = " ".join(m.resolve_setting("outputStyle")["unsupported"])
    assert all(w in u for w in ("CLI", "환경 변수", "관리형", "병합"))


def test_r375_verify_invalid_utf8_returns_unknown(tmp_path, monkeypatch):
    """R375 f9a2bb9b (12-14): _verify 에서 strict UTF-8 디코딩 · UnicodeDecodeError → UNKNOWN
    (손상 바이트를 errors='ignore' 로 조용히 삭제하지 않음)."""
    m = _load("standing-requirements.py")
    monkeypatch.setattr(m, "ROOT", tmp_path)

    # 유효한 UTF-8 파일
    (tmp_path / "valid.md").write_text("규칙 문구", encoding="utf-8")
    r = {"verify_target": "valid.md", "verify_pattern": "규칙"}
    assert m._verify(r) == "PASS"

    # 손상된 UTF-8 바이트 파일 (BOM 없는 latin-1 또는 손상된 UTF-8 시퀀스)
    invalid_path = tmp_path / "invalid.md"
    invalid_path.write_bytes(b"invalid \xff\xfe bytes")  # 손상된 UTF-8 시퀀스
    r = {"verify_target": "invalid.md", "verify_pattern": "규칙"}
    assert m._verify(r) == "UNKNOWN"  # errors="ignore" 로 조용히 하지 않음


def test_r375_resolve_setting_invalid_utf8_in_json(tmp_path, monkeypatch):
    """R375 f9a2bb9b (12-14): resolve_setting 에서 JSON 파일이 손상된 UTF-8 → chain 에 error 기록
    그 아래 값도 불확정 처리."""
    m = _load("standing-requirements.py")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setenv("ORCH_MANAGED_SETTINGS", str(tmp_path / "none.json"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "user"))

    # 프로젝트 설정 파일이 손상된 UTF-8
    proj = tmp_path / ".claude"
    proj.mkdir()
    (proj / "settings.json").write_bytes(b'{"key": "\xff\xfe invalid"}')

    # 사용자 설정 파일은 유효한 JSON (있으면 사용해야 하는데, 위 손상이 있으면 불확정)
    user = tmp_path / "user"
    user.mkdir()
    (user / "settings.json").write_text(json.dumps({"key": "user-value"}), encoding="utf-8")

    r = m.resolve_setting("key")
    # 프로젝트 파일이 손상되었으므로 그 아래 값(사용자)을 쓰면서도 error 기록
    assert len(r["errors"]) > 0
    # chain 에서 project 항목은 invalid 상태
    assert any(c.get("status") == "invalid" and c.get("scope") == "project" for c in r["chain"])
    # error 메시지에 UnicodeDecodeError 명시
    assert any("UnicodeDecodeError" in e for e in r["errors"])


@pytest.mark.parametrize("broken", ["busy_once", "busy_always", "half_file"])
def test_unreadable_standing_store_keeps_user_rules(tmp_path, monkeypatch, broken):
    """등록부를 못 읽었을 때 seed 만으로 다시 써서 사용자가 등록·해제한 기준이 사라지던 것 (Stop 때마다 저장)."""
    m = _load("standing-requirements.py")
    store = tmp_path / "standing-requirements.json"
    body = json.dumps({"USER-1": {"type": "STANDING_REQUIREMENT", "status": "ACTIVE", "rule": "사용자 기준"}}, ensure_ascii=False)
    store.write_text(body[:-9] if broken == "half_file" else body, encoding="utf-8")
    before = store.read_bytes()
    monkeypatch.setattr(m, "STORE", store)
    real, left = Path.read_text, [{"busy_once": 1, "busy_always": 999, "half_file": 0}[broken]]

    def busy(self, *a, **k):
        if self == store and left[0]:
            left[0] -= 1
            raise PermissionError(13, "in use")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", busy)
    rc = m.cmd_add("NEW-1", "STANDING_REQUIREMENT", "새 기준")
    monkeypatch.setattr(Path, "read_text", real)
    if broken == "busy_once":
        assert (rc, {"USER-1", "NEW-1"} <= set(json.loads(store.read_text(encoding="utf-8")))) == (0, True)
    else:
        assert (rc, store.read_bytes()) == (1, before)      # 못 읽으면 쓰지 않고 실패로 알림
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("op", [["stats"], ["list"], ["resolve", "U1"], ["disable", "U1"]])
def test_unreadable_standing_store_is_not_answered_as_absent(tmp_path, op):
    """등록부를 못 읽었는데 기본 기준만 세어 «전체 N건»·«not found» 로 답하던 것 (상태줄·상태 점검이 정상 수치로 보임)."""
    store = tmp_path / ".claude" / "state" / "standing-requirements.json"
    store.parent.mkdir(parents=True)
    store.write_text('{"U1": {"status": "ACT', encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "standing-requirements.py"), *op], capture_output=True, text=True,
                       encoding="utf-8", env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)}, timeout=30)
    assert (r.returncode, r.stdout, "읽지 못했습니다" in r.stderr) == (1, "", True), r.stderr


def test_standing_gate_keeps_changes_made_while_checking(tmp_path, monkeypatch):
    """검사하는 동안 다른 세션이 등록·해제한 기준을 앞서 읽은 내용으로 덮던 것."""
    m = _load("standing-requirements.py")
    store = tmp_path / "standing-requirements.json"
    rule = {"type": "STANDING_REQUIREMENT", "status": "ACTIVE", "rule": "기준"}
    store.write_text(json.dumps({"U1": rule, "U2": rule}, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(m, "STORE", store)
    monkeypatch.setattr(m, "SEED", tmp_path / "none.json")
    monkeypatch.setattr(m, "_stop_hook_active", lambda: False)

    def verify(r):
        if "U3" not in json.loads(store.read_text(encoding="utf-8")):
            store.write_text(json.dumps({"U1": rule, "U2": {**rule, "status": "RESOLVED"}, "U3": rule}, ensure_ascii=False), encoding="utf-8")
        return "PASS"
    monkeypatch.setattr(m, "_verify", verify)
    assert m.cmd_gate() == 0
    got = json.loads(store.read_text(encoding="utf-8"))
    assert {k: v["status"] for k, v in got.items()} == {"U1": "ACTIVE", "U2": "RESOLVED", "U3": "ACTIVE"}
    assert got["U1"]["last_verified_at"]


@pytest.mark.parametrize("body", ['{"U1": {"status": "ACT', "[]", "null"])
def test_standing_gate_does_not_pass_when_store_is_unreadable(tmp_path, body):
    """등록부를 못 읽어 사용자 기준을 하나도 검사하지 못했는데 통과(0)로 끝내지 않는다 · 반복 Stop 은 통과."""
    store = tmp_path / ".claude" / "state" / "standing-requirements.json"
    store.parent.mkdir(parents=True)
    store.write_text(body, encoding="utf-8")
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)}

    def gate(stdin):
        return subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "standing-requirements.py"), "gate"],
                              input=stdin, capture_output=True, text=True,
                              encoding="utf-8", env=env, timeout=30)
    first, again, manual = (gate(s) for s in ('{"stop_hook_active": false}', '{"stop_hook_active": true}', ""))
    assert (first.returncode, "읽지 못해" in first.stderr, again.returncode, manual.returncode) == (2, True, 0, 2), first.stderr
    assert store.read_text(encoding="utf-8") == body


def _adaptive(tmp_path, rows=(), log=None, standing=None, db=True, rules=None, enc="utf-8"):
    """임시 저장소에서 adaptive-measure.py 를 돌린 JSON 과 보고서 글."""
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir()
    if standing is not None:
        (st / "standing-requirements.json").write_text(json.dumps(standing), encoding=enc)
    if log is not None:
        (tmp_path / ".claude" / "logs" / "lookup-rule.log").write_text(log, encoding="utf-8")
    if db:
        c = sqlite3.connect(st / "orca.db")
        if rows is not None:                                                 # None = 표가 없는 DB
            c.execute("CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY, hit_count INTEGER, last_hit_ts TEXT)")
            c.executemany("INSERT INTO problem_solutions (hit_count, last_hit_ts) VALUES (1, ?)", [(r,) for r in rows])
        if rules is not None:
            c.execute("CREATE TABLE recurrence_rules (description TEXT)")
            c.executemany("INSERT INTO recurrence_rules VALUES (?)", [(r,) for r in rules])
        c.commit()
        c.close()
    script = Path(os.environ.get("AM_SRC") or Path(__file__).resolve().parents[1] / "adaptive-measure.py")
    out = [subprocess.run([sys.executable, "-X", "utf8", str(script), cmd], env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)},
                          capture_output=True, text=True, encoding="utf-8", timeout=60).stdout for cmd in ("json", "md")]
    return json.loads(out[0]), out[1]


@pytest.mark.parametrize("enc", ["utf-8", "utf-8-sig"])
def test_adaptive_measure_counts_standing_requirements(tmp_path, enc):
    """2027-01-02: 등록부({번호: 기준})에서 «requirements» 키를 찾아 기준이 몇 건이든 0건으로 셌다."""
    got, _ = _adaptive(tmp_path, standing={
        "U1": {"status": "ACTIVE", "verify_pattern": "x"}, "U2": {"status": "ACTIVE"}, "U3": {"status": "DISABLED"}}, enc=enc)
    assert got["standing"] == {"total": 3, "active": 2, "verify_pattern_set": 1}


def test_adaptive_measure_recent_hits_accept_both_time_formats(tmp_path):
    """2027-01-02: «날짜 시각»(UTC)으로 적힌 재사용이 경계일이면 최근 30일에서 빠졌다 (실제 DB 41건 ← 60건)."""
    from datetime import datetime, timedelta, timezone
    day = timedelta(days=30)
    def utc(d):
        return (datetime.now(timezone.utc) - d).strftime("%Y-%m-%d %H:%M:%S")
    def local(d):
        return (datetime.now() - d).isoformat(timespec="seconds")
    near, far = day - timedelta(minutes=5), day + timedelta(minutes=5)      # 30일 경계의 5분 안쪽·바깥쪽
    got, _ = _adaptive(tmp_path, rows=[utc(near), local(near), utc(far), local(far), None])
    assert got["reuse"]["recent_30d_hit"] == 2


def test_adaptive_measure_reads_the_log_that_records_searches(tmp_path):
    """2027-01-02: 오류만 적히는 lookup-history.log 를 읽어 검색 적중률을 늘 «0% 실패» 로 판정했다."""
    (tmp_path / "a").mkdir()
    got, md = _adaptive(tmp_path / "a", log="".join(
        f"2027-01-02T00:00:00 | [{tag}] | query='{q}' | n=1\n" for tag, q in (("search", "q1"), ("hit", "q1"), ("search", "[hit] q2"), ("miss", "[hit] q2"))))
    assert (got["search"]["searches"], got["search"]["hits"], got["search"]["hit_rate_pct"]) == (2, 1, 50.0)
    (tmp_path / "b").mkdir()
    got, md = _adaptive(tmp_path / "b", log="")                     # 기록이 없으면 0% 가 아니라 미측정
    assert got["search"]["hit_rate_pct"] is None and "적중률 **측정 불가**" in md and "적중률 0%" not in md


@pytest.mark.parametrize("case", [{"db": False}, {"rows": None}])
def test_adaptive_measure_report_says_unmeasured_without_db_or_table(tmp_path, case):
    """2027-01-02: DB 나 표가 없어 못 잰 것을 보고서가 «총 0건 · 재사용률 0% 실패» 로 적었다."""
    _, md = _adaptive(tmp_path, **case)
    assert "측정 불가" in md and "총 solution" not in md and "재사용률 0%" not in md and "검증률 0%" not in md


def test_adaptive_measure_report_does_not_judge_empty_tables_or_missing_parts(tmp_path):
    """2027-01-02: 잴 것이 0건인 표를 «0% 실패», 못 읽은 표를 «-1건», 없는 파일을 «0/0» 으로 적었다."""
    got, md = _adaptive(tmp_path)                                            # problem_solutions 0행 · 나머지 표와 파일 없음
    assert got["reuse"]["ever_hit_rate_pct"] is None
    assert "재사용률 **측정 불가**" in md
    assert not [w for w in ("재사용률 0%", "(0%)", "| -1 |", "-1건", "0/0", "총 0건 ·") if w in md]


def test_adaptive_audit_does_not_report_a_drop_when_nothing_was_measured(monkeypatch):
    """2027-01-02: 현재 값을 못 쟀는데 «38.7→0 (Δ -38.7)» 처럼 나빠진 것으로 적었다."""
    import importlib.util
    script = os.environ.get("AA_SRC") or Path(__file__).resolve().parents[1] / "adaptive-audit.py"
    spec = importlib.util.spec_from_file_location("adaptive_audit_t", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "_run", lambda *a, **k: (0, '{"error": "orca.db 없음"}', ""))
    got = mod.axis4_before_after()
    assert got["comparison"] and all(r["current"] is None for r in got["comparison"]) and "측정 완료" not in got["status"]


def test_adaptive_measure_missing_events_table_keeps_the_rules_result(tmp_path):
    """2027-01-02: recurrence_events 표만 없으면 «-1건» 으로 적었다 — 잰 규칙 값은 남기고 못 잰 쪽만 측정 불가."""
    got, md = _adaptive(tmp_path, rules=["원인을 스무 글자보다 길게 적은 재발 규칙 설명입니다"])
    assert got["root_cause"]["rules_rich_rate_pct"] == 100.0 and got["root_cause"]["events_total"] is None
    assert "recurrence_events: 측정 불가" in md and "✅ root_cause 저장률 100.0%" in md


@pytest.mark.parametrize("db", [False, None, True])
def test_learning_report_says_unmeasured_instead_of_zero_percent(tmp_path, db):
    """2027-01-02: DB·표·행·검색 기록이 없어 못 잰 것을 학습 보고서가 «재사용 0% · root_cause 0% · 적중률 0%» 로 적었다."""
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir()
    (tmp_path / ".claude" / "logs" / "lookup-rule.log").write_text("", encoding="utf-8")
    if db is not False:                                                      # None = 표가 없는 DB · True = 행이 0건인 표
        c = sqlite3.connect(st / "orca.db")
        if db:
            c.execute("CREATE TABLE problem_solutions (problem TEXT, hit_count INTEGER, reusable_score REAL, verified INTEGER)")
            c.execute("CREATE TABLE recurrence_events (root_cause TEXT)")
            c.execute("CREATE TABLE recurrence_rules (rule_id TEXT, category TEXT, total_occurrences INTEGER, promoted_level TEXT, archived INTEGER)")
        c.commit()
        c.close()
    script = Path(os.environ.get("LR_SRC") or Path(__file__).resolve().parents[1] / "learning-report.py")
    md, short = (subprocess.run([sys.executable, "-X", "utf8", str(script), cmd], env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)},
                                capture_output=True, text=True, encoding="utf-8", timeout=60).stdout for cmd in ("md", "short"))
    assert "적중률 **미측정**" in md and short.startswith("재사용 미측정 · root_cause 미측정") and "0%" not in md + short
    assert md.count("측정 불가 (") == (1 if db else 3) and "`problem_solutions`: -1" not in md


def test_learning_report_tells_why_recurrence_is_missing(tmp_path):
    """2027-01-02 설계 점검 112회차: 재발률 집계가 실패해 사유만 남은 기록이면 «E. 재발률 추세» 가 아무 말 없이 빈칸이었다."""
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "rule-adherence.json").write_text(json.dumps({"recurrence_error": "집계 실패 사유"}), encoding="utf-8")
    script = Path(os.environ.get("LR_SRC") or Path(__file__).resolve().parents[1] / "learning-report.py")
    md = subprocess.run([sys.executable, "-X", "utf8", str(script), "md"], env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)},
                        capture_output=True, text=True, encoding="utf-8", timeout=60).stdout
    assert md.split("## E. 재발률 추세")[1].split("## F.")[0].strip() == "- 미측정 (집계 실패 사유)"


def test_learning_report_counts_only_the_tag_column(tmp_path):
    """2027-01-02: 검색어에 «[hit]» 가 들어 있으면 못 찾은 검색도 적중으로 셌다."""
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    (tmp_path / ".claude" / "logs" / "lookup-rule.log").write_text(
        "t | [search] | query='[hit] q'\nt | [miss] | query='[hit] q'\n", encoding="utf-8")
    script = Path(os.environ.get("LR_SRC") or Path(__file__).resolve().parents[1] / "learning-report.py")
    out = subprocess.run([sys.executable, "-X", "utf8", str(script), "json"], env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)},
                         capture_output=True, text=True, encoding="utf-8", timeout=60).stdout
    got = json.loads(out)["search_metrics"]
    assert (got["searches"], got["hits"], got["misses"], got["hit_rate_pct"]) == (1, 0, 1, 0.0)


@pytest.mark.parametrize("seed", [True, False])
def test_standing_replay_says_when_user_rules_could_not_be_read(tmp_path, monkeypatch, capsys, seed):
    """2027-01-02: 등록부가 깨져도 세션 시작 때 기본 기준만 «전체» 처럼 넣고 사용자 기준이 빠졌다는 말이 없었다."""
    spec = importlib.util.spec_from_file_location("_sr_replay", SCRIPTS / "standing-requirements.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    store, kit = tmp_path / "standing-requirements.json", tmp_path / "seed.json"
    rule = {"type": "STANDING_REQUIREMENT", "status": "ACTIVE", "rule": "기준"}
    if seed:
        kit.write_text(json.dumps({"requirements": {"K1": rule}}), encoding="utf-8")
    monkeypatch.setattr(m, "STORE", store)
    monkeypatch.setattr(m, "SEED", kit)

    def replay(body):
        store.write_text(body, encoding="utf-8")
        assert m.cmd_replay() == 0
        out = capsys.readouterr().out
        return json.loads(out)["hookSpecificOutput"]["additionalContext"] if out else ""
    broken, good = replay('{"U1": {"status": "ACT'), replay(json.dumps({"U1": rule}))
    assert "읽지 못했습니다" in broken and ("**K1**" in broken) is seed
    assert "**U1**" in good and "읽지 못했습니다" not in good


@pytest.mark.parametrize("body, unread", [
    ('{"U1": null}', True), ('{"U1": {"status": "ACTIVE"}}', False),
    ('{"U1": {"status": "ACTIVE", "version": 2, "grade": 1, "confirmed": 20270102}}', False),
    ('\ufeff{"U1": {"status": "ACTIVE", "type": "T", "rule": "기준"}}', False)])
def test_standing_store_with_bad_entries_or_bom(tmp_path, body, unread):
    """2027-01-02: 항목 모양이 틀리면 재주입이 통째로 빠지고 검사는 통과(0)했다 · BOM 이 붙은 정상 파일은 못 읽었다."""
    store = tmp_path / ".claude" / "state" / "standing-requirements.json"
    store.parent.mkdir(parents=True)
    store.write_text(body, encoding="utf-8")
    replay, gate = (subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "standing-requirements.py"), cmd], input="", capture_output=True,
                                   text=True, encoding="utf-8", env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path)}, timeout=30)
                    for cmd in ("replay", "gate"))
    assert ("읽지 못했습니다" in replay.stdout, "**U1**" in replay.stdout) == (unread, not unread), replay.stderr
    assert gate.returncode == 2 and ("읽지 못해" in gate.stderr, "U1" in gate.stderr) == (unread, not unread), gate.stderr       # BOM 파일은 읽고 나서 «검증 정보 없음» 으로 막는다 · 빈 칸이 있는 항목도 남긴다


@pytest.mark.parametrize("bad", [{"verify_target": 5, "verify_pattern": "x"}, {"verify_target": "a.txt", "verify_pattern": ["x"]},
                                 {"verify_target": "a\x00b", "verify_pattern": "x"}, {"verify_kind": "effective_setting", "setting_key": ["language"]}])
def test_standing_gate_survives_one_malformed_check(tmp_path, bad):
    """2027-01-02: 한 기준의 검사 값 꼴이 틀리면 검사 전체가 오류로 끝나, 입력 없이 부른 점검은 다른 기준의 누락까지 통과(0)로 봤다."""
    store = tmp_path / ".claude" / "state" / "standing-requirements.json"
    store.parent.mkdir(parents=True)
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    store.write_text(json.dumps({"U1": {"status": "ACTIVE", "rule": "기준", "verify_target": "no-such.txt", "verify_pattern": "x"},
                                 "U2": {"status": "ACTIVE", "rule": "기준", **bad}}), encoding="utf-8")
    r = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPTS / "standing-requirements.py"), "gate"], input="", capture_output=True,
                       text=True, encoding="utf-8", timeout=30,
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)})     # 사용자 설정이 없는 CI 와 같게
    assert r.returncode == 2 and "✗ U1" in r.stderr and "U2 (UNKNOWN" in r.stderr, r.stderr


@pytest.mark.parametrize("op", ["add", "lang-check"])
def test_parallel_sessions_keep_each_others_standing_records(tmp_path, op):
    """2027-01-02 재현: 여러 세션이 동시에 등록·검사하면 모두 성공으로 끝나는데 기록은 일부만 남았다."""
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "ORCH_RUN_CONTEXT": "test"}
    cmd = [sys.executable, "-X", "utf8", "-c",
           "import runpy,sys,time\nwhile time.time()<float(sys.argv[1]): time.sleep(.001)\n"
           "sys.argv=sys.argv[2:]\nrunpy.run_path(sys.argv[0], run_name='__main__')",
           str(time.time() + 3), str(SCRIPTS / "standing-requirements.py"), op]
    ps = []
    for i in range(6):
        p = subprocess.Popen(cmd + ([f"k{i}", "PREFERENCE", "rule"] if op == "add" else []), env=env, cwd=tmp_path, text=True, encoding="utf-8",
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.stdin.write(json.dumps({"session_id": f"k{i}", "last_assistant_message": "한국어 보고"}))
        p.stdin.close()
        p.stdin = None
        ps.append(p)
    err = [p.communicate(timeout=60)[1] for p in ps]
    assert [p.returncode for p in ps] == [0] * 6, err
    got = json.loads((st / ("standing-requirements.json" if op == "add" else "lang-check.json")).read_text(encoding="utf-8"))
    assert {f"k{i}" for i in range(6)} <= set(got)
