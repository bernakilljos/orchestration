"""R375@0b0df31f — 승인·자기 정리 반례 시험 (2026-12-20 · 시험만 추가, 생산 코드 수정 없음).

반례 5묶음
  (a) 자기 산출물 정리 = 임시 폴더 안만 · `..` 탈출·정션 대상·변조된 등록 목록은 대상 아님
  (b) 승인어 «승인어» = 질문·부정·인용·붙여 넣기·AI 예약·다른 세션 요청은 승인 아님
  (c) 승인 뒤 스크립트 내용·HEAD 가 바뀌면 같은 토큰 재사용 불가 (재승인)
  (d) 소비된 승인은 실패·중단 뒤에도 재사용 불가
  (e) 부모/자식 세션 id 가 다르면 승인 공유 없음 (승인어·자연어·transcript 대조)
격리: ORCHESTRATION_ROOT·CLAUDE_PROJECT_DIR·TEMP 전부 tmp_path 아래 · 운영 orca.db·승인 DB 미접촉.
역검증: 각 묶음에 «핵심 조건을 깬 임시 사본(exec)» 이 반대로 동작하는지 확인 (실제 파일 수정 없음).
«해당 기능 없음»: 부모→자식 세션 승인 상속(코드에 없음 · 세션 id 불일치 = 거부 쪽만 있음) · /approve <번호> 는 번호 지정 승인이라 세션 대조 없음(사람 입력 근거만 대조).
"""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import types
from datetime import datetime, timezone
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "prompt"))
sys.path.insert(0, str(KIT / ".claude" / "hooks" / "tool"))
import _common  # noqa: E402
import user_approval as ua  # noqa: E402
import approval_gate_detect as agd  # noqa: E402

GATE_PATH = KIT / ".claude" / "scripts" / "approval-gate.py"
OC_PATH = KIT / ".claude" / "scripts" / "own-cleanup.py"
UA_PATH = KIT / ".claude" / "hooks" / "prompt" / "user_approval.py"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _load_patched(name, path: Path, old: str, new: str):
    """역검증용 임시 사본 — 원본 파일은 건드리지 않고 메모리에서만 조건을 깬다."""
    src = path.read_text(encoding="utf-8")
    assert old in src, f"역검증 대상 문구가 원본에서 사라짐 (시험 갱신 필요): {old!r}"
    mod = types.ModuleType(name)
    mod.__file__ = str(path)
    sys.modules[name] = mod
    exec(compile(src.replace(old, new, 1), str(path), "exec"), mod.__dict__)
    return mod


gate = _load("gate_0b0d", GATE_PATH)
oc = _load("oc_0b0d", OC_PATH)

SID = "aaaaaaaa-1111-2222-3333-444444444444"
CHILD = "bbbbbbbb-1111-2222-3333-444444444444"
WORD = "가짜" + "승인어" + "Q7"   # 합성 승인어 (e108e6c0)


@pytest.fixture(autouse=True)
def _synthetic_approval_word(monkeypatch):
    """12-22 e108e6c0: 실제 승인어를 시험에 복제하지 않는다 — 합성 승인어의 해시로 대조."""
    import hashlib
    monkeypatch.setenv("ORCH_APPROVAL_WORD_SHA256", hashlib.sha256(WORD.encode("utf-8")).hexdigest())


@pytest.fixture
def env(tmp_path, monkeypatch):
    temp = tmp_path / "T"
    proj = tmp_path / "proj"
    for p in (temp, proj / ".claude" / "state", proj / ".claude" / "logs", proj / "plugins", proj / ".claude" / "scripts"):
        p.mkdir(parents=True)
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    monkeypatch.setenv("TEMP", str(temp))
    monkeypatch.setenv("TMP", str(temp))
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(proj))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    for n, rel in (("ROOT", ""), ("STATE", ".claude/state/own-cleanup.json"), ("REG", ".claude/state/own-artifacts.json"),
                   ("LOG", ".claude/logs/own-cleanup.log"), ("PROG", ".claude/state/own-cleanup-progress.json")):
        monkeypatch.setattr(oc, n, proj / rel if rel else proj)
    monkeypatch.setattr(oc, "_gate", lambda: gate)
    monkeypatch.setattr(oc, "_birth", lambda p: time.time() + 86400)
    monkeypatch.setattr(oc, "BUDGET_SEC", 120.0)
    with sqlite3.connect(proj / ".claude/state/orca.db") as c:
        c.execute("CREATE TABLE tasks (task_id TEXT PRIMARY KEY, task_file TEXT NOT NULL, status TEXT NOT NULL, "
                  "created_at INTEGER NOT NULL, completed_at INTEGER, approval_state TEXT DEFAULT 'not_required', "
                  "risk_category TEXT, risk_detail TEXT, approved_at INTEGER, approved_by TEXT)")
    assert str(gate.get_db_path()).startswith(str(proj))      # 운영 DB 가 아님을 확인
    return temp, proj


def _mk(p: Path, files=("a.txt", "sub/b.txt")):
    for f in files:
        q = p / f
        q.parent.mkdir(parents=True, exist_ok=True)
        q.write_text("x", encoding="utf-8")
    return p


def _old(p: Path, age: float):
    t = time.time() - age
    for base, dirs, files in os.walk(p):
        for n in dirs + files:
            os.utime(os.path.join(base, n), (t, t))
    os.utime(p, (t, t))


def _link(link: Path, target: Path):
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        if subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True).returncode:
            pytest.skip("링크·정션 생성 불가")


def _req(cmd, cat="data_loss", session="", artifacts=None, scope=None):
    return gate.new_request(cmd, cat, "d", artifacts, "base", scope or "scope-" + str(time.time_ns()), session=session)


def _approve_user(tid):
    r = gate.approve(tid, gate.USER_APPROVER)
    assert r.get("state") == "approved", r
    return r


def _ctx(prompt, sid=SID, transcript="", project_dir=None):
    c = _common.Ctx(json.dumps({"prompt": prompt, "session_id": sid, "transcript_path": transcript}))
    c.project_dir = str(project_dir or KIT)       # approval-gate.py 원본을 불러오되 DB 는 ORCHESTRATION_ROOT(임시)
    return c


def _transcript(tmp_path, lines=()):
    p = tmp_path / "t.jsonl"
    p.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in (lines or [{"type": "system"}])), encoding="utf-8")
    return str(p)


def _state(tid):
    return (gate.status(tid) or {}).get("approval_state")


# ════════════════════════════════════════════════════════════════════
# (a) 임시 폴더 안 자기 생성물만 정리 · 밖·탈출·정션 대상은 아님
# ════════════════════════════════════════════════════════════════════
def test_a_dotdot_escape_is_outside_temp(env, tmp_path):
    temp, _ = env
    outside = _mk(tmp_path / "precious")
    esc = temp / "claude" / ".." / ".." / "precious"           # 임시 폴더 안에서 시작해 ..로 밖으로 나감
    assert oc.safe_target(esc) == "임시 폴더 밖"
    assert "error" in oc.register(str(esc), SID)
    assert oc._registered() == []
    assert oc.safe_target(temp / "claude" / "x") is None        # 정상 안쪽 경로는 대상 (대조군)
    assert (outside / "a.txt").exists()


def test_a_junction_inside_temp_pointing_outside_is_not_target(env, tmp_path):
    temp, _ = env
    outside = _mk(tmp_path / "precious")
    lnk = temp / "my-repro-lnk"
    _link(lnk, outside)
    assert oc.safe_target(lnk) == "임시 폴더 밖"                # 실경로가 밖
    assert "error" in oc.register(str(lnk), SID)
    oc.run(SID)
    assert (outside / "a.txt").exists() and (outside / "sub" / "b.txt").exists()


def test_a_tampered_registry_entry_outside_temp_not_deleted(env, tmp_path):
    temp, proj = env
    outside = _mk(tmp_path / "precious2")
    _old(outside, 5 * 86400)
    oc.REG.write_text(json.dumps([{"path": str(outside), "session": SID, "registered_at": 1}]), encoding="utf-8")
    oc.run(SID)
    assert (outside / "a.txt").exists() and (outside / "sub" / "b.txt").exists()


def test_a_registered_dotdot_and_project_root_kept(env, tmp_path):
    temp, proj = env
    inside = _mk(temp / "my-repro-ok")
    assert "registered" in oc.register(str(inside), SID)
    assert "error" in oc.register(str(proj), SID)                  # 프로젝트 = 임시 밖
    assert "error" in oc.register(str(temp), SID)                  # 임시 폴더 자체
    _old(inside, 3600)
    oc.run(SID)
    assert not inside.exists()                                      # 안쪽 자기 생성물만 정리됨
    assert proj.exists()


def test_a_temp_only_delete_rejects_escape_outside_and_mixed(env, tmp_path):
    temp, _ = env
    t = str(temp).replace("\\", "/")
    outside = str(tmp_path / "precious").replace("\\", "/")
    assert oc.temp_only_delete(f'rm -rf "{t}/a"') is True
    assert oc.temp_only_delete(f'rm -rf "{t}/../precious"') is False         # .. 탈출
    assert oc.temp_only_delete(f'rm -rf "{outside}"') is False
    assert oc.temp_only_delete(f'rm -rf "{t}/a" "{outside}"') is False       # 일부만 안쪽
    assert oc.temp_only_delete('rm -rf $HOME/x') is False
    assert oc.temp_only_delete(f'echo "{t}/a"') is False                      # 삭제 명령 아님
    _mk(tmp_path / "precious")
    lnk = temp / "lnk2"
    _link(lnk, tmp_path / "precious")
    assert oc.temp_only_delete(f'rm -rf "{str(lnk).replace(chr(92), "/")}"') is False   # 정션 실경로가 밖


def test_a_review_approvals_never_withdraws_outside_or_junction(env, tmp_path):
    temp, _ = env
    t = str(temp).replace("\\", "/")
    _mk(tmp_path / "precious")
    lnk = temp / "lnk3"
    _link(lnk, tmp_path / "precious")
    esc = _req(f'rm -rf "{t}/../precious"')
    via = _req(f'rm -rf "{str(lnk).replace(chr(92), "/")}"')
    r = oc.review_approvals(False)
    assert esc not in r["withdrawn"] and via not in r["withdrawn"]
    assert _state(esc) == "waiting" and _state(via) == "waiting"


def test_a_reverse_without_inside_check_outside_becomes_target(env, tmp_path):
    temp, _ = env
    bad = _load_patched("oc_0b0d_rev", OC_PATH, 'if not _inside(rp, tmp):\n        return "임시 폴더 밖"', "if False:\n        return 'x'")
    outside = tmp_path / "precious"
    assert oc.safe_target(outside) == "임시 폴더 밖"
    assert bad.safe_target(outside) is None                   # 조건을 깨면 밖이 대상이 됨 = 시험이 실제로 그 조건을 감시


# ════════════════════════════════════════════════════════════════════
# (b) 승인어 — 승인 아닌 형태 · 전체 일치만
# ════════════════════════════════════════════════════════════════════
NOT_WORD = [
    f"{WORD}?", f"{WORD}？", f"{WORD} 하지 마", f"{WORD} 말고", f"\"{WORD}\"", f"«{WORD}»", f"'{WORD}'", f"`{WORD}`",
    f"{WORD} 맞아?", f"승인어는 {WORD} 입니다", f"{WORD} {WORD}", f"{WORD}\n다른 글", f"앞글\n{WORD}",
    f"<pasted_content id='1'>{WORD}</pasted_content id='1'>", f"{WORD}했어", f"안 {WORD}", "", "   ", "백금", "루비",
    f"{WORD}​", f"{WORD}{WORD}x",
]


@pytest.mark.parametrize("text", NOT_WORD)
def test_b_word_not_approval_unless_exact_alone(text):
    assert ua.is_approval_word(text) is False, repr(text)


@pytest.mark.parametrize("text", [WORD, f"  {WORD}  ", f"{WORD}!", f"{WORD}.", f"~{WORD}~"])
def test_b_word_exact_alone_is_approval(text):
    assert ua.is_approval_word(text) is True


@pytest.mark.parametrize("text", [f"{WORD}?", f"{WORD} 하지 마", f"\"{WORD}\"", f"앞글\n{WORD}",
                                  f"<pasted_content id='z'>\n{WORD}\n</pasted_content id='z'>"])
def test_b_run_does_not_approve_for_non_exact_prompts(env, tmp_path, text):
    tid = _req("rm -rf x", session=SID)
    out = ua.run(_ctx(text, transcript=_transcript(tmp_path)))
    assert _state(tid) == "waiting", out


def test_b_run_exact_word_approves_only_own_session_request(env, tmp_path):
    mine = _req("rm -rf a", session=SID)
    other = _req("rm -rf b", session="cccccccc-0000-0000-0000-000000000000")
    legacy = _req("rm -rf c", session="")
    out = ua.run(_ctx(WORD, transcript=_transcript(tmp_path)))
    assert "승인 기록됨" in out
    assert _state(mine) == "approved" and gate.status(mine)["approved_by"] == gate.USER_APPROVER
    assert _state(other) == "waiting" and _state(legacy) == "waiting"


def test_b_word_without_any_waiting_approves_nothing_and_not_future(env, tmp_path):
    out = ua.run(_ctx(WORD, transcript=_transcript(tmp_path)))
    assert "승인한 것이 없음" in out
    tid = _req("rm -rf late", session=SID)                      # 단어를 먼저 입력한 뒤 생긴 요청
    assert _state(tid) == "waiting"


def test_b_word_older_than_30min_request_not_approved(env, tmp_path):
    tid = _req("rm -rf old", session=SID)
    with sqlite3.connect(gate.get_db_path()) as c:
        c.execute("UPDATE tasks SET created_at=? WHERE task_id=?", (int(time.time()) - 1900, tid))
    ua.run(_ctx(WORD, transcript=_transcript(tmp_path)))
    assert _state(tid) == "waiting"


def test_b_agent_scheduled_word_refused(env, tmp_path):
    tid = _req("rm -rf s", session=SID)
    sched = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "ScheduleWakeup", "input": {"prompt": WORD}}]}}
    out = ua.run(_ctx(WORD, transcript=_transcript(tmp_path, [sched])))
    assert _state(tid) == "waiting" and "처리 안 됨" in out
    # 기록 경로 없음·읽기 불가 = fail closed
    assert _state(tid) == "waiting"
    out2 = ua.run(_ctx(WORD, transcript=""))
    assert _state(tid) == "waiting" and "처리 안 됨" in out2
    out3 = ua.run(_ctx(WORD, transcript=str(tmp_path / "없는기록.jsonl")))
    assert _state(tid) == "waiting" and "처리 안 됨" in out3


def test_b_no_session_id_refuses(env, tmp_path):
    tid = _req("rm -rf n", session=SID)
    out = ua.run(_ctx(WORD, sid="", transcript=_transcript(tmp_path)))
    assert _state(tid) == "waiting" and "처리 안 됨" in out


def test_b_reverse_substring_match_would_approve_question(env):
    # 12-22 e108e6c0: 원문 정규식 대신 해시 대조 — 역검증은 «글 전체 일치» 를 «낱말 검색» 으로 깨는 같은 의미의 변형
    bad = _load_patched("ua_0b0d_rev", UA_PATH,
                        'return hmac.compare_digest(hashlib.sha256(core.encode("utf-8")).hexdigest(), target)',
                        'return any(hmac.compare_digest(hashlib.sha256(t.encode("utf-8")).hexdigest(), target) '
                        'for t in re.split(r"[\\s.!~,。?]+", text))')
    assert ua.is_approval_word(f"{WORD}?") is False
    # 역검증: 전체 일치를 검색으로 깨면 글이 섞여도 통과
    assert bad.is_approval_word(f"안 {WORD} 하지마") is True
    assert ua.is_approval_word(f"안 {WORD} 하지마") is False


# ════════════════════════════════════════════════════════════════════
# (c) 승인 뒤 스크립트 내용·HEAD 가 바뀌면 재승인
# ════════════════════════════════════════════════════════════════════
def test_c_script_hash_change_after_approval_needs_reapproval(env):
    arts = {"script:a.py": "h1"}
    tid = _req("python a.py", cat="irreversible", artifacts=arts, scope=gate.scope_key("base", arts))
    _approve_user(tid)
    assert gate.consume_approval(tid, artifacts={"script:a.py": "h2"}) == "changed"
    assert _state(tid) == "expired"
    assert gate.status(tid)["risk_detail"]["expire_reason"] == "script_changed"
    assert gate.consume_approval(tid, artifacts=arts) == "none"           # 원래 내용으로 되돌려도 그 토큰은 이미 죽음


def test_c_head_appearing_or_removed_counts_as_change(env):
    tid = _req("git push", cat="irreversible", artifacts={}, scope="s-c1")
    _approve_user(tid)
    assert gate.consume_approval(tid, artifacts={"git:HEAD": "abc"}) == "changed"      # 승인 때 없던 HEAD 가 생김
    arts = {"git:HEAD": "abc"}
    t2 = _req("git push", cat="irreversible", artifacts=arts, scope="s-c2")
    _approve_user(t2)
    assert gate.consume_approval(t2, artifacts={}) == "changed"                          # 승인 때 있던 HEAD 가 사라짐
    assert gate.consume_approval(t2, artifacts=None) == "none"


def test_c_new_head_gets_new_request_not_old_token(env):
    a1, a2 = {"git:HEAD": "aaa"}, {"git:HEAD": "bbb"}
    s1, s2 = gate.scope_key("base", a1), gate.scope_key("base", a2)
    assert s1 != s2
    t1 = _req("git push", cat="irreversible", artifacts=a1, scope=s1)
    _approve_user(t1)
    assert gate.find_request("scope", s1, ("approved",)) == t1
    assert gate.find_request("scope", s2, ("approved",)) is None                         # 새 HEAD 범위에는 승인된 행 없음
    t2 = _req("git push", cat="irreversible", artifacts=a2, scope=s2)
    assert t2 != t1 and _state(t2) == "waiting"


def test_c_scope_key_depends_on_every_artifact_and_base():
    k = gate.scope_key
    assert k("b", {"x": "1"}) != k("b", {"x": "2"}) != k("b", {"y": "2"})
    assert k("b1", {"x": "1"}) != k("b2", {"x": "1"})
    assert k("b", {"x": "1", "y": "2"}) == k("b", {"y": "2", "x": "1"})                  # 순서 무관 (흔들림 없음)
    assert k("b", None) == k("b", {})


def test_c_ttl_expired_approval_not_reusable(env):
    tid = _req("rm -rf t", session=SID)
    _approve_user(tid)
    with sqlite3.connect(gate.get_db_path()) as c:
        c.execute("UPDATE tasks SET approved_at=? WHERE task_id=?", (int(time.time()) - gate.APPROVAL_TTL_SEC - 5, tid))
    assert gate.consume_approval(tid) == "none"
    assert gate.status(tid)["risk_detail"]["expire_reason"] == "ttl_expired"


def test_c_non_user_approver_not_consumable(env):
    tid = _req("rm -rf w", session=SID)
    gate.approve(tid, "claude")                                                          # 사용자 프롬프트가 아닌 승인자
    assert gate.consume_approval(tid) == "none"
    assert gate.status(tid)["risk_detail"]["expire_reason"] == "wrong_approver"


def test_c_reverse_ignoring_artifact_change_would_consume(env):
    bad = _load_patched("gate_0b0d_rev_c", GATE_PATH, "if approved_arts != (artifacts or {}):", "if False:")
    arts = {"script:a.py": "h1"}
    tid = _req("python a.py", cat="irreversible", artifacts=arts, scope="s-c-rev")
    _approve_user(tid)
    assert bad.consume_approval(tid, artifacts={"script:a.py": "h2"}) == "consumed"      # 비교를 깨면 바뀐 스크립트가 통과
    t2 = _req("python b.py", cat="irreversible", artifacts=arts, scope="s-c-rev2")
    _approve_user(t2)
    assert gate.consume_approval(t2, artifacts={"script:a.py": "h2"}) == "changed"       # 원본은 막음


# ════════════════════════════════════════════════════════════════════
# (d) 실패 후 재개 — 이미 소비된 승인 재사용 불가
# ════════════════════════════════════════════════════════════════════
def test_d_consumed_then_error_or_interrupt_cannot_be_reused(env):
    for outcome in ("error", "interrupted", "finished"):
        tid = _req("rm -rf d-" + outcome, session=SID)
        _approve_user(tid)
        assert gate.consume_approval(tid) == "consumed"
        assert gate.record_result(tid, outcome) is True
        assert _state(tid) == "executed"
        assert gate.consume_approval(tid) == "none", outcome


def test_d_consumed_without_result_still_not_reusable_and_not_reset_within_wait(env):
    tid = _req("rm -rf d2", session=SID)
    _approve_user(tid)
    assert gate.consume_approval(tid) == "consumed"
    assert gate.consume_approval(tid) == "none"                                          # 결과 미확인 상태에서 두 번째 = 거부
    r = gate.request_approval(tid, "rm -rf d2", "data_loss", "again")
    assert r["state"] == "consumed" and _state(tid) == "consumed"                        # 660초 안에는 덮지 않음
    assert gate.consume_approval(tid) == "none"


def test_d_after_wait_window_rerequest_resets_to_waiting_needing_new_approval(env):
    tid = _req("rm -rf d3", session=SID)
    _approve_user(tid)
    assert gate.consume_approval(tid) == "consumed"
    with sqlite3.connect(gate.get_db_path()) as c:
        d = json.loads(c.execute("SELECT risk_detail FROM tasks WHERE task_id=?", (tid,)).fetchone()[0])
        d["consumed_at"] = int(time.time()) - gate.CONSUMED_RESULT_WAIT_SEC - 5
        c.execute("UPDATE tasks SET risk_detail=? WHERE task_id=?", (json.dumps(d), tid))
    assert gate.request_approval(tid, "rm -rf d3", "data_loss", "retry")["state"] == "waiting_approval"
    assert gate.consume_approval(tid) == "waiting"                                       # 옛 승인 아님 · 다시 승인 필요
    assert gate.consume_approval(tid) != "consumed"


def test_d_record_result_ignores_non_consumed_rows(env):
    tid = _req("rm -rf d4", session=SID)
    assert gate.record_result(tid, "finished") is False                                  # 대기 행에 결과 위조 불가
    _approve_user(tid)
    assert gate.record_result(tid, "finished") is False                                  # 승인만 된 행도 불가
    assert _state(tid) == "approved"


def test_d_expired_and_rejected_rows_not_consumable(env):
    t1 = _req("rm -rf d5", session=SID)
    gate.reject(t1, gate.USER_APPROVER, "no")
    assert gate.consume_approval(t1) == "none"
    t2 = _req("rm -rf d6", session=SID)
    assert gate.withdraw(t2, "취소")["state"] == "expired"
    assert gate.consume_approval(t2) == "none"
    assert gate.approve(t2, gate.USER_APPROVER).get("error")                             # 만료된 행은 다시 승인 불가
    assert gate.consume_approval("appr-doesnotexist") == "none"


def test_d_double_consume_race_only_one_wins(env):
    tid = _req("rm -rf d7", session=SID)
    _approve_user(tid)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(6) as ex:
        res = list(ex.map(lambda _: gate.consume_approval(tid), range(6)))
    assert res.count("consumed") == 1, res


def test_d_reverse_consume_not_marking_consumed_would_allow_reuse(env):
    bad = _load_patched("gate_0b0d_rev_d", GATE_PATH, "SET approval_state = 'consumed', status = 'running', risk_detail = ? \" + gen",
                        "SET approval_state = 'approved', status = 'running', risk_detail = ? \" + gen")
    tid = _req("rm -rf d8", session=SID)
    _approve_user(tid)
    assert bad.consume_approval(tid) == "consumed"
    assert bad.consume_approval(tid) == "consumed"                                        # 상태 전이를 깨면 두 번 통과 = 원본 시험이 감시하는 지점


# ════════════════════════════════════════════════════════════════════
# (e) 부모/자식 세션 id 가 다르면 승인 공유 없음
# ════════════════════════════════════════════════════════════════════
def test_e_list_waiting_carries_session_and_word_in_child_approves_nothing_of_parent(env, tmp_path):
    parent = _req("rm -rf p", session=SID)
    assert [w["session"] for w in gate.list_waiting() if w["task_id"] == parent] == [SID]
    out = ua.run(_ctx(WORD, sid=CHILD, transcript=_transcript(tmp_path)))                 # 자식 세션이 승인어
    assert "승인한 것이 없음" in out and _state(parent) == "waiting"
    out2 = ua.run(_ctx(WORD, sid=SID, transcript=_transcript(tmp_path)))                  # 부모 세션이 입력 = 부모 것만
    assert "승인 기록됨" in out2 and _state(parent) == "approved"


def test_e_child_request_not_approved_by_parent_word(env, tmp_path):
    child_req = _req("rm -rf c", session=CHILD)
    ua.run(_ctx(WORD, sid=SID, transcript=_transcript(tmp_path)))
    assert _state(child_req) == "waiting"


def test_e_natural_language_needs_same_session(env):
    tid = _req("rm -rf build.log", session=SID)
    waiting = gate.list_waiting()
    assert ua.natural_approval_target("build.log 지워", waiting, SID) == tid                # 같은 세션 (대조군)
    assert ua.natural_approval_target("build.log 지워", waiting, CHILD) is None
    assert ua.natural_approval_target("build.log 지워", waiting, "") is None                # 세션 모름 = 승인 안 함
    legacy = _req("rm -rf other.log", session="")
    assert ua.natural_approval_target("other.log 지워", [w for w in gate.list_waiting() if w["task_id"] == legacy], SID) is None


def _entry(text, sid, ts=None, kind="human"):
    return {"type": "user", "origin": {"kind": kind}, "sessionId": sid,
            "timestamp": (ts or datetime.now(timezone.utc)).isoformat(), "message": {"content": text}}


def _seen(tmp_path, tid, entries, hook_sid):
    p = tmp_path / "seen.jsonl"
    p.write_text("".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries), encoding="utf-8")
    return agd.human_approval_seen({"transcript_path": str(p), "session_id": hook_sid}, tid, gate.status(tid))


def test_e_human_approval_seen_word_requires_same_session_and_after_request(env, tmp_path):
    tid = _req("rm -rf e1", session=SID)
    _approve_user(tid)
    ok = _entry(WORD, SID)
    assert _seen(tmp_path, tid, [ok], SID) is True                                         # 대조군
    assert _seen(tmp_path, tid, [_entry(WORD, CHILD)], SID) is False                       # 기록 항목 세션이 다름
    assert _seen(tmp_path, tid, [ok], CHILD) is False                                      # 훅 세션(자식)이 요청 세션과 다름
    assert _seen(tmp_path, tid, [ok], "") is False                                         # 세션 모름
    early = datetime.fromtimestamp(time.time() - 600, timezone.utc)
    assert _seen(tmp_path, tid, [_entry(WORD, SID, early)], SID) is False                  # 요청 전에 미리 친 것 (사전 승인 X)
    assert _seen(tmp_path, tid, [_entry(WORD, SID, kind="agent")], SID) is False           # 사람 입력 아님
    assert _seen(tmp_path, tid, [_entry(f"{WORD}?", SID)], SID) is False
    assert _seen(tmp_path, tid, [_entry(f"<pasted_content id='1'>{WORD}</pasted_content id='1'>", SID)], SID) is False


def test_e_human_approval_seen_slash_id_ignores_other_session_entry(env, tmp_path):
    tid = _req("rm -rf e2", cat="irreversible", session=SID)
    _approve_user(tid)
    assert _seen(tmp_path, tid, [_entry(f"/approve {tid}", SID)], SID) is True
    assert _seen(tmp_path, tid, [_entry(f"/approve {tid}", CHILD)], SID) is False          # 다른 세션 입력 줄은 근거 아님
    assert _seen(tmp_path, tid, [_entry(f"/approve appr-other000000", SID)], SID) is False  # 번호가 다름
    assert _seen(tmp_path, tid, [], SID) is False                                          # 기록 없음 = 실행 안 함
    assert agd.human_approval_seen({"transcript_path": str(tmp_path / "없음.jsonl"), "session_id": SID}, tid, gate.status(tid)) is False


def test_e_no_parent_to_child_inheritance_feature_exists():
    """«해당 기능 없음» 확인 — 승인 판정 코드 어디에도 부모 세션 상속·parent_session 개념이 없다 (있으면 이 시험이 알림)."""
    for p in (GATE_PATH, UA_PATH, KIT / ".claude" / "hooks" / "tool" / "approval_gate_detect.py"):
        src = p.read_text(encoding="utf-8")
        for w in ("parent_session", "parentSession", "inherit_approval", "parent_sid"):
            assert w not in src, (p.name, w)


def test_e_reverse_ignoring_session_in_word_approval_would_cross_sessions(env, tmp_path):
    bad = _load_patched("ua_0b0d_rev_e", UA_PATH, 'if w.get("session") == sid and 0 <=', "if True and 0 <=")
    parent = _req("rm -rf rev", session=SID)
    ctx = _ctx(WORD, sid=CHILD, transcript=_transcript(tmp_path))
    out = bad._approve_by_word(ctx, WORD)
    assert "승인 기록됨" in out and _state(parent) == "approved"                           # 세션 조건을 깨면 자식이 부모 요청을 승인
