"""R375 7eeb42a1 잔여 «커밋 시점 자동 연결 + 누락률 기록» — PostToolUse 훅 decision_commit_link.

실제 훅 함수(run(ctx)) 경로로 호출 · log-decision 은 실제 모듈 + 임시 DB · 임시 git 저장소에서 실제 커밋.
운영 DB(.claude/state/orca.db)·운영 저장소는 건드리지 않는다.
"""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOKS = ROOT / ".claude" / "hooks"
SCRIPT = ROOT / ".claude" / "scripts" / "log-decision.py"
S1 = "11111111-2222-3333-4444-555555555555"
S2 = "99999999-8888-7777-6666-555555555555"


def _ld(tmp_path):
    spec = importlib.util.spec_from_file_location("ld_autolink_t", str(SCRIPT))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.DB_PATH = tmp_path / "state" / "orca.db"
    return m


def _hook(monkeypatch, ld):
    monkeypatch.syspath_prepend(str(HOOKS / "prompt"))
    spec = importlib.util.spec_from_file_location("tool_decision_commit_link_t", str(HOOKS / "tool" / "decision_commit_link.py"))
    h = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(h)
    monkeypatch.setattr(h, "load_script", lambda name: ld if name == "log-decision" else None)
    return h


def _git(repo, *args):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}
    hooks = Path(repo) / ".nohooks"
    hooks.mkdir(exist_ok=True)
    return subprocess.run(["git", "-c", "core.hooksPath=" + str(hooks), "-c", "commit.gpgsign=false", *args], cwd=str(repo),
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-q").returncode == 0
    return repo


def _commit(repo, name):
    (repo / name).write_text(name, encoding="utf-8")
    _git(repo, "add", name)
    cp = _git(repo, "commit", "-m", "c " + name)
    assert cp.returncode == 0, cp.stderr
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    return head, cp.stdout


def _ctx(payload):
    sys.path.insert(0, str(HOOKS / "prompt"))
    from _common import Ctx
    return Ctx(json.dumps(payload))


def _payload(sid, repo, out, cmd="git commit -m x"):
    p = {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": cmd},
         "tool_response": {"stdout": out, "stderr": "", "interrupted": False}, "cwd": str(repo), "tool_use_id": "tu1"}
    if sid:
        p["session_id"] = sid
    return p


def _log_rows(ld):
    p = Path(ld.DB_PATH).parent / "decision-commit-link.jsonl"
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def _replay(ld, did):
    c = sqlite3.connect(str(ld.DB_PATH))
    try:
        return json.loads(c.execute("SELECT replay_json FROM decisions WHERE id=?", (did,)).fetchone()[0])
    finally:
        c.close()


def test_commit_links_latest_decision_of_same_session(tmp_path, monkeypatch):
    ld = _ld(tmp_path)
    old = ld.log("이전 지시", "claude", 0, {"rationale": "a", "session_id": S1})["decision_id"]
    did = ld.log("이번 지시", "claude", 0, {"rationale": "b", "session_id": S1})["decision_id"]
    other = ld.log("다른 세션", "claude", 0, {"rationale": "c", "session_id": S2})["decision_id"]
    assert _replay(ld, did)["session_id"] == S1                   # 1. 세션 ID 저장
    h = _hook(monkeypatch, ld)
    repo = _repo(tmp_path)
    head, out = _commit(repo, "a.txt")
    assert h.run(_ctx(_payload(S1, repo, out))) is None           # 비차단 (출력 없음)
    assert _replay(ld, did)["result_sha"] == head                 # 같은 세션 최근 결정에 연결
    assert "result_sha" not in _replay(ld, old) and "result_sha" not in _replay(ld, other)
    rows = _log_rows(ld)
    assert len(rows) == 1 and rows[0]["outcome"] == "linked" and rows[0]["decision_id"] == did and rows[0]["sha"] == head


def test_session_mismatch_not_linked_and_recorded(tmp_path, monkeypatch):
    ld = _ld(tmp_path)
    did = ld.log("지시", "claude", 0, {"rationale": "b", "session_id": S1})["decision_id"]
    h = _hook(monkeypatch, ld)
    repo = _repo(tmp_path)
    head, out = _commit(repo, "a.txt")
    h.run(_ctx(_payload(S2, repo, out)))
    assert "result_sha" not in _replay(ld, did)
    h.run(_ctx(_payload("", repo, out)))                           # 세션 ID 없음
    assert "result_sha" not in _replay(ld, did)
    rows = _log_rows(ld)
    assert [(r["outcome"], r["reason"]) for r in rows] == [("missed", "no_decision"), ("missed", "no_session")]
    assert all(r["sha"] == head for r in rows)


def test_second_commit_same_prompt_already_linked(tmp_path, monkeypatch):
    ld = _ld(tmp_path)
    did = ld.log("지시", "claude", 0, {"rationale": "b", "session_id": S1})["decision_id"]
    h = _hook(monkeypatch, ld)
    repo = _repo(tmp_path)
    first, out1 = _commit(repo, "a.txt")
    h.run(_ctx(_payload(S1, repo, out1)))
    h.run(_ctx(_payload(S1, repo, out1)))                          # 같은 커밋 재관측 = 같은 값 멱등
    second, out2 = _commit(repo, "b.txt")
    h.run(_ctx(_payload(S1, repo, out2)))
    assert _replay(ld, did)["result_sha"] == first                 # write-once: 첫 커밋 유지
    rows = _log_rows(ld)
    assert [(r["outcome"], r["reason"]) for r in rows] == [("linked", ""), ("already_linked", "same_sha"),
                                                            ("already_linked", "other_sha")]
    assert rows[2]["sha"] == second and rows[2]["existing"] == first


def test_head_failure_and_stale_head_not_linked(tmp_path, monkeypatch):
    ld = _ld(tmp_path)
    did = ld.log("지시", "claude", 0, {"rationale": "b", "session_id": S1})["decision_id"]
    h = _hook(monkeypatch, ld)
    nogit = tmp_path / "nogit"
    nogit.mkdir()
    h.run(_ctx(_payload(S1, nogit, "[main abc1234] x")))           # git 저장소 아님 → HEAD 조회 실패
    repo = _repo(tmp_path)
    head, out = _commit(repo, "a.txt")
    h.run(_ctx(_payload(S1, repo, "[main 0000000] other")))        # 출력 SHA ≠ HEAD
    monkeypatch.setattr(h, "FRESH_SEC", -1)
    h.run(_ctx(_payload(S1, repo, "nothing to commit, working tree clean")))   # 커밋 실패 (출력 SHA 없음 · 오래된 HEAD)
    assert "result_sha" not in _replay(ld, did)
    assert [(r["outcome"], r["reason"]) for r in _log_rows(ld)] == [
        ("missed", "head_fail"), ("missed", "head_mismatch"), ("missed", "not_new_commit")]


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_unrelated_commands_pass_without_work(tmp_path, monkeypatch):
    ld = _ld(tmp_path)
    h = _hook(monkeypatch, ld)

    def boom(*_a, **_k):
        raise AssertionError("무관 명령에서 로드·git 호출 금지")
    monkeypatch.setattr(h, "load_script", boom)
    monkeypatch.setattr(h.subprocess, "run", boom)
    for cmd in ("git status", "echo commit", "git commit-tree abc", "grep -n commit x.py", "git commit --dry-run -m x",
                "git log --grep commit"):
        t0 = time.perf_counter()
        assert h.run(_ctx(_payload(S1, tmp_path, "", cmd))) is None, cmd
        assert time.perf_counter() - t0 < 0.5
    edit = {"tool_name": "Edit", "tool_input": {"file_path": "a.py"}, "session_id": S1}
    assert h.run(_ctx(edit)) is None
    assert not (Path(ld.DB_PATH).parent / "decision-commit-link.jsonl").exists()
    for cmd in ("git commit -m x", "cd sub && git commit -am y", "git -c user.name=a commit -m z", "git -C ../r commit"):
        assert h.is_commit_command(cmd), cmd


def test_legacy_rows_and_old_calls_unchanged(tmp_path, monkeypatch):
    ld = _ld(tmp_path)
    legacy = ld.log("옛 호출")["decision_id"]                           # replay_json NULL
    nosid = ld.log("세션 없는 replay", "claude", 0, {"rationale": "x"})["decision_id"]
    bad = ld.log("형식 밖 세션", "claude", 0, {"rationale": "x", "session_id": "a b;c"})["decision_id"]
    assert "session_id" not in _replay(ld, nosid) and "session_id" not in _replay(ld, bad)
    c = sqlite3.connect(str(ld.DB_PATH))
    c.execute("INSERT INTO decisions (user_msg, replay_json) VALUES ('손상', '{깨짐 " + S1 + "')")
    c.commit()
    c.close()
    assert ld.latest_for_session(S1, db_path=ld.DB_PATH)["reason"] == "no_decision"   # 손상 행 때문에 실패 X
    assert ld.replay(legacy)["verdict"] == "legacy"


def test_summary_miss_rate_and_dispatcher_registration(tmp_path, monkeypatch):
    ld = _ld(tmp_path)
    h = _hook(monkeypatch, ld)
    p = tmp_path / "x.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in (
        {"outcome": "linked"}, {"outcome": "already_linked"}, {"outcome": "missed", "reason": "no_session"},
        {"outcome": "missed", "reason": "no_decision"})) + "\n깨진 줄\n", encoding="utf-8")
    s = h.summary(p)
    assert s["commits"] == 4 and s["linked"] == 1 and s["missed"] == 2 and s["miss_rate"] == 0.5
    assert s["by_reason"] == {"no_session": 1, "no_decision": 1}
    src = (HOOKS / "tool-dispatch.py").read_text(encoding="utf-8")
    post = src.split("POST = [", 1)[1].split("]\n", 1)[0]
    assert '("decision-commit-link", "decision_commit_link", "Bash|PowerShell", 5, None)' in post
    assert "decision_commit_link" not in src.split("POST = [", 1)[0]


def test_planner_records_session_id(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(HOOKS / "prompt"))
    sys.modules.pop("user_prompt_auto_planner", None)
    import user_prompt_auto_planner as up
    ld = _ld(tmp_path)

    class _Cls:
        @staticmethod
        def classify(_m):
            return {"ai": "claude", "task_type": "bugfix", "reason": "r", "matched_pattern": "고쳐"}

    class _Rec:
        @staticmethod
        def recall(_m):
            return [{"file": "x.md", "description": "d"}]

    fakes = {"classify-task": _Cls, "recall-memory": _Rec, "log-decision": ld}
    monkeypatch.setattr(up, "load_script", lambda name: fakes.get(name))
    monkeypatch.setenv("AUTO_GOAL_REGISTER", "0")
    monkeypatch.setenv("ORCH_ADAPTIVE_SHADOW", "0")

    class _Ctx:
        root = tmp_path
        payload = {"prompt": "이 함수 버그 고쳐줘", "session_id": S1}

        def mark(self, _n):
            pass

    up.run(_Ctx())
    found = ld.latest_for_session(S1, db_path=ld.DB_PATH)
    assert found["ok"] and found["result_sha"] is None
    assert _replay(ld, found["decision_id"])["session_id"] == S1


def test_failed_commit_without_sha_does_not_link_recent_old_head(tmp_path, monkeypatch):
    """리뷰 3b4e4a5c: 출력에 SHA 없는 실패 커밋(변경 없음 등)이 300초 안 기존 HEAD 를 «방금 만든 커밋» 으로 보고
    새 결정에 잘못 연결하던 것 → 이미 관측한 HEAD 와 같으면 새 커밋 아님"""
    ld = _ld(tmp_path)
    d1 = ld.log("앞 지시", "claude", 0, {"rationale": "a", "session_id": S1})["decision_id"]
    h = _hook(monkeypatch, ld)
    repo = _repo(tmp_path)
    head, out = _commit(repo, "a.txt")
    h.run(_ctx(_payload(S1, repo, out)))
    d2 = ld.log("새 지시", "claude", 0, {"rationale": "b", "session_id": S1})["decision_id"]
    h.run(_ctx(_payload(S1, repo, "nothing to commit, working tree clean")))
    rows = _log_rows(ld)
    assert ("result_sha" in _replay(ld, d2), _replay(ld, d1)["result_sha"] == head,
            [(r["outcome"], r["reason"]) for r in rows]) == (False, True, [("linked", ""), ("missed", "not_new_commit")])


def _pre(monkeypatch, ld, payload):
    """실제 PreToolUse 기록 훅 실행 (옛 판에는 기록 함수가 없음 = 기록 없음)."""
    monkeypatch.syspath_prepend(str(HOOKS / "prompt"))
    spec = importlib.util.spec_from_file_location("tool_commit_head_before_t", str(HOOKS / "tool" / "commit_head_before.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "load_script", lambda name: ld if name == "log-decision" else None)
    assert m.run(_ctx(payload)) is None


def _one(tmp_path, monkeypatch, during, out="", pre=True, seed=True, cmd="git commit -q -m 'c mine.txt'"):
    """전 기록 → 명령 중 일어난 일(during) → 연결 훅 → (연결된 SHA, 결과, 사유, HEAD)."""
    ld = _ld(tmp_path)
    did = ld.log("지시", "claude", 0, {"rationale": "a", "session_id": S1})["decision_id"]
    h = _hook(monkeypatch, ld)
    repo = _repo(tmp_path)
    if seed:
        _commit(repo, "seed.txt")
    p = _payload(S1, repo, out, cmd)          # 명령의 메시지 = during 이 실제로 만드는 커밋 제목
    if pre:
        _pre(monkeypatch, ld, p)
    during(repo)
    h.run(_ctx(p))
    r = _log_rows(ld)[-1]
    return _replay(ld, did).get("result_sha"), r["outcome"], r["reason"], _git(repo, "rev-parse", "HEAD").stdout.strip()


@pytest.mark.parametrize("out", ["", "nothing to commit, working tree clean", "hook rejected"])
def test_failed_commit_does_not_link_other_sessions_fresh_head(tmp_path, monkeypatch, out):
    """a3f9da7d: 다른 세션이 300초 안에 만든 커밋(훅 기록 없음) 뒤 내 커밋이 실패 → 연결하지 않음."""
    assert _one(tmp_path, monkeypatch, lambda r: None, out)[:3] == (None, "missed", "not_new_commit")


def test_quiet_commit_links_when_head_moved(tmp_path, monkeypatch):
    sha, outcome, _r, head = _one(tmp_path, monkeypatch, lambda r: _commit(r, "mine.txt"))
    assert (sha, outcome) == (head, "linked")


def test_quiet_first_commit_of_empty_repo_links(tmp_path, monkeypatch):
    sha, outcome, _r, head = _one(tmp_path, monkeypatch, lambda r: _commit(r, "first.txt"), seed=False, cmd="git commit -q -m 'c first.txt'")
    assert (sha, outcome) == (head, "linked")


def test_unknown_before_head_is_missed(tmp_path, monkeypatch):
    assert _one(tmp_path, monkeypatch, lambda r: _commit(r, "mine.txt"), pre=False)[:3] == (None, "missed", "before_unknown")


def test_head_moved_by_other_action_is_missed(tmp_path, monkeypatch):
    """같은 명령의 앞부분(pull·merge 등)이 HEAD 를 옮기고 커밋은 실패."""
    def during(r):
        base = _git(r, "rev-parse", "HEAD").stdout.strip()
        new, _o = _commit(r, "b.txt")
        assert _git(r, "reset", "-q", "--soft", base).returncode == 0
        assert _git(r, "merge", "-q", "--ff-only", new).returncode == 0 or _git(r, "reset", "-q", "--soft", new).returncode == 0
        assert _git(r, "rev-parse", "HEAD").stdout.strip() == new
    assert _one(tmp_path, monkeypatch, during)[:3] == (None, "missed", "not_new_commit")


def test_before_record_registered_and_torn_line_ignored(tmp_path, monkeypatch):
    src = (HOOKS / "tool-dispatch.py").read_text(encoding="utf-8")
    assert '("commit-head-before", "commit_head_before", "Bash|PowerShell", 5, None)' in src.split("POST = [", 1)[0]
    h = _hook(monkeypatch, _ld(tmp_path))
    f = tmp_path / "b.jsonl"
    f.write_text(json.dumps({"tool_use_id": "tu1", "repo": h._repo_key("r"), "head": "a" * 40})
                 + '\n{"tool_use_id": "tu1", "hea', encoding="utf-8")
    assert (h._before_head(f, "tu1", "r"), h._before_head(f, "tu1", "other"), h._before_head(f, "tu2", "r")) == ("a" * 40, None, None)



if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))


# ── 12-28 설계 검증 결함 2: 내 커밋이 실패하는 동안 다른 세션이 커밋 ──
def test_other_session_commit_during_my_failed_command_is_missed(tmp_path, monkeypatch):
    assert _one(tmp_path, monkeypatch, lambda r: _commit(r, "other.txt"))[:3] == (None, "missed", "message_unconfirmed")


def test_message_not_in_command_is_missed(tmp_path, monkeypatch):
    assert _one(tmp_path, monkeypatch, lambda r: _commit(r, "mine.txt"), cmd="git commit -q -F msg.txt")[:3] == (None, "missed", "message_unconfirmed")


@pytest.mark.parametrize("prefix", ["", "Set-Location '{r}'; ", "cd {r}; ", "Set-Location '{r}'\n", "cd {r}\r\n", "sl {r}; ", "Push-Location '{r}'; "])
def test_powershell_commit_is_linked(tmp_path, monkeypatch, prefix):
    """PowerShell 도구로 한 커밋은 전 HEAD 기록도 연결도 없던 것 (2027-01-01) — 역슬래시 경로 그대로."""
    ld = _ld(tmp_path)
    did = ld.log("지시", "claude", 0, {"rationale": "a", "session_id": S1})["decision_id"]
    h = _hook(monkeypatch, ld)
    repo = _repo(tmp_path)
    _commit(repo, "seed.txt")
    p = _payload(S1, repo if not prefix else tmp_path, "", prefix.format(r=repo) + "git commit -q -m 'c mine.txt'")
    p["tool_name"] = "PowerShell"
    _pre(monkeypatch, ld, p)
    head, _out = _commit(repo, "mine.txt")
    h.run(_ctx(p))
    assert (_replay(ld, did).get("result_sha"), [r["outcome"] for r in _log_rows(ld)]) == (head, ["linked"])


# ── 2027-01-01: 따옴표·heredoc 안의 글자를 커밋으로 세어 누락률이 부풀던 것 (운영 기록 13:05·13:13 두 줄) ──
@pytest.mark.parametrize("cmd,ps,want", [
    ('grep -rhoE "PowerShell\\(git commit[^)]*|git commit" a.txt', False, False),
    ("python - <<'E'\nx = 'git commit 도 기록'\n git commit 도 연결\nE\necho ok", False, False),
    ("echo 'run git commit now'", False, False),
    ("@'\nit's git commit\n'@ | Out-File a.txt", True, False),
    ("# don't stop\ngit commit -m 'x'", False, True),
    ("python - <<'E'\ngit commit\nE\ngit commit -m x", False, True),
    ("git commit -m \"$(cat <<'EOF'\nfix --dry-run\nEOF\n)\"", False, True),
    ('out="$(git commit -m x)"', False, True),
    ('bash -c "git commit -m x"', False, True),
    ("bash <<'E'\ngit commit -m x\nE", False, True),
    ('git -C "C:/a b" commit -m x', False, True),
    ("git.exe commit -m x", True, True),
    ('cd "C:\\a\\"; git commit -m "x"', True, True),
    ("git add a # it's\ngit commit -m 'x'", False, True),      # 줄 끝 주석의 따옴표가 다음 줄 커밋을 가리던 것
    ("git add a # it's\ngit commit -m 'x'", True, True),
    ('ls # say "hi\ngit commit -m "x"', False, True),
    ("echo it\\'s; git commit -m 'x'", False, True),
    ("<# it's #>\ngit commit -m 'x'", True, True),
    ("ls # git commit", False, False),
    ('grep "git commit" x.sh; bash y.sh', False, False),
    ("git push --dry-run && git commit -m x", False, True),
    ("git commit -m x && git push --dry-run", False, True),
    ("git commit -m 'x' --dry-run", False, False),
    ("git \\\n  commit -m x", False, True),
    ("git `\n  commit -m x", True, True),
])
def test_commit_words_inside_text_are_not_commits(tmp_path, monkeypatch, cmd, ps, want):
    h = _hook(monkeypatch, _ld(tmp_path))
    args = (cmd, True) if ps else (cmd,)
    assert h.is_commit_command(*args) is want


@pytest.mark.parametrize("cmd,ps,want", [
    ("cd sub && git commit -m 'see git -C other x'", False, "sub"),
    ('git -C "a b" commit -m x', False, "a b"),
    ("git -C other status && git commit -m x", False, "."),
    ("cd -LiteralPath 'sub'; git commit -m x", True, "sub"),
])
def test_repo_dir_uses_the_commit_itself(tmp_path, monkeypatch, cmd, ps, want):
    h = _hook(monkeypatch, _ld(tmp_path))
    assert Path(h._repo_dir(cmd, str(tmp_path), ps)) == tmp_path / want
