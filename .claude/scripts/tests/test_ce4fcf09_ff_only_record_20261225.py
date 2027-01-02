"""R375@ce4fcf09 유형 3 남은 세 가지 (12-25).

1. apply_merge(main) 의 일반 병합(--no-ff) 대체 경로 — ff 불가여도 충돌만 없으면 시험하지 않은 병합 커밋을 main 에 만들었다
   → ff 불가면 병합하지 않고 실패 · main 그대로.
2. _git(check=…) 인자 무시 — check=True 여도 실패에 예외가 없었다 → check=True 면 CalledProcessError · 기본은 종전대로 반환.
3. supervisor._apply_goal_sandbox 가 last_test 에 «supervisor_verified · exit 0» 을 고정 기록 → 실제 검증 결과로 기록
   (검증 실패가 섞이면 exit 1 · apply 거부).

실제 kit 저장소를 건드리지 않도록 자식 프로세스에서 임시 저장소로 돌린다.
옛 판 역검증: REPAIR_SANDBOX_LIB 환경 변수로 옛 판 lib 폴더를 가리킨다.
"""
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIB = Path(os.environ.get("REPAIR_SANDBOX_LIB") or (ROOT / ".claude" / "scripts" / "lib"))


def _git(repo, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a],
                          cwd=str(repo), capture_output=True, text=True)


def _run_child(tmp_path, repo, body):
    child = tmp_path / "child.py"
    child.write_text(textwrap.dedent(body), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "REPAIR_SANDBOX", "CLAUDE_CODE_SESSION"))}
    env.update({"CLAUDE_PROJECT_DIR": str(repo), "ORCHESTRATION_ROOT": str(repo),
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    r = subprocess.run([sys.executable, "-X", "utf8", str(child), str(LIB), str(repo)], cwd=str(repo), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")]
    assert line, r.stdout[-3000:] + r.stderr[-3000:]
    return json.loads(line[0][7:])


def _repo(tmp_path, conflict: bool):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-q", "-b", "main", ".").returncode == 0
    (repo / "a.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    assert _git(repo, "commit", "-q", "--no-verify", "-m", "base").returncode == 0
    _git(repo, "checkout", "-q", "-b", "repair/c1")
    (repo / "b.txt").write_text("sandbox\n", encoding="utf-8")
    _git(repo, "add", "b.txt")
    assert _git(repo, "commit", "-q", "--no-verify", "-m", "sb").returncode == 0
    _git(repo, "checkout", "-q", "main")
    (repo / ("b.txt" if conflict else "c.txt")).write_text("main\n", encoding="utf-8")
    _git(repo, "add", "-A")
    assert _git(repo, "commit", "-q", "--no-verify", "-m", "mn").returncode == 0
    return repo


MERGE_CHILD = r'''
    import json, subprocess, sys
    from pathlib import Path
    repo = Path(sys.argv[2])
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    assert str(sb.ROOT.resolve()).lower() == str(repo.resolve()).lower(), (sb.ROOT, repo)
    g = lambda *a: subprocess.run(["git", *a], cwd=str(repo), capture_output=True, text=True).stdout.strip()
    before = g("rev-parse", "main")
    sb._save_state({"c1": {"branch": "repair/c1", "last_test": {"exit_code": 0}, "status": "tested"}})
    r = sb.apply_merge("c1")
    out = {"ok": r.get("ok"), "main_moved": g("rev-parse", "main") != before,
           "merge_head": (repo / ".git" / "MERGE_HEAD").exists(), "branch": g("branch", "--show-current"),
           "status": g("status", "--porcelain", "--untracked-files=no"),
           "state": sb._load_state().get("c1", {}).get("status")}
    print("RESULT " + json.dumps(out, ensure_ascii=False))
'''


def test_divergent_without_conflict_is_not_merged(tmp_path):
    """ff 불가 + 충돌 없음 = 종전엔 --no-ff 병합 커밋 생성 (시험 안 한 결과) → 이제 병합 안 함."""
    out = _run_child(tmp_path, _repo(tmp_path, conflict=False), MERGE_CHILD)
    assert out["ok"] is False, out
    assert out["main_moved"] is False, out
    assert out["merge_head"] is False and out["status"] == "" and out["branch"] == "main", out
    assert out["state"] == "tested", out


def test_fast_forward_still_merges(tmp_path):
    """정상 경로(ff 가능)는 그대로 반영 — 반례가 아니라 회귀 방지."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main", ".")
    (repo / "a.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "--no-verify", "-m", "base")
    _git(repo, "checkout", "-q", "-b", "repair/c1")
    (repo / "b.txt").write_text("sb\n", encoding="utf-8")
    _git(repo, "add", "b.txt")
    _git(repo, "commit", "-q", "--no-verify", "-m", "sb")
    _git(repo, "checkout", "-q", "main")
    out = _run_child(tmp_path, repo, MERGE_CHILD)
    assert out["ok"] is True and out["main_moved"] is True and out["state"] == "applied", out


GIT_CHECK_CHILD = r'''
    import json, subprocess, sys
    from pathlib import Path
    repo = Path(sys.argv[2])
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    out = {}
    r = sb._git("rev-parse", "--verify", "-q", "refs/heads/없는가지", cwd=repo)
    out["default_rc"] = r.returncode
    try:
        sb._git("rev-parse", "--verify", "-q", "refs/heads/없는가지", cwd=repo, check=True)
        out["raised"] = False
    except subprocess.CalledProcessError as e:
        out["raised"] = True
        out["exc_rc"] = e.returncode
    ok = sb._git("rev-parse", "HEAD", cwd=repo, check=True)
    out["ok_rc"] = ok.returncode
    print("RESULT " + json.dumps(out))
'''


def test_git_check_true_raises_default_returns(tmp_path):
    out = _run_child(tmp_path, _repo(tmp_path, conflict=False), GIT_CHECK_CHILD)
    assert out["default_rc"] != 0, out          # 기본: 종전처럼 예외 없이 반환
    assert out["raised"] is True and out["exc_rc"] != 0, out
    assert out["ok_rc"] == 0, out


RECORD_CHILD = r'''
    import json, sys
    from pathlib import Path
    repo = Path(sys.argv[2])
    sys.path.insert(0, sys.argv[1])
    import supervisor as sv

    class FakeSb:
        def __init__(self):
            self.state = {}
            self.applied = []
        def commit_changes(self, key, msg):
            return {"ok": True, "committed": True, "commit": "abc"}
        def _load_state(self):
            return self.state
        def _save_state(self, st):
            self.state = st
        def _update_entry(self, key, values, base=None):
            self.state.setdefault(key, base).update(values)
        def apply_merge(self, key, target_branch="main"):
            lt = self.state.get(key, {}).get("last_test") or {}
            if lt.get("exit_code") != 0:
                return {"ok": False, "reason": "테스트 미통과"}
            self.applied.append(key)
            return {"ok": True, "merged_to": target_branch}
        def _git(self, *a, **k):
            class R: returncode = 0
            return R()

    out = {}
    good = {"executed": 2, "verified": 2, "failed": 0, "details": [
        {"task_id": 1, "cmd": "make", "exit_code": 0, "verified": True, "verify_cmd": "pytest -q t1"},
        {"task_id": 2, "cmd": "make2", "exit_code": 0, "verified": True, "verify_cmd": "pytest -q t2"}]}
    bad = {"executed": 2, "verified": 2, "failed": 0, "details": [
        {"task_id": 1, "cmd": "make", "exit_code": 0, "verified": True, "verify_cmd": "pytest -q t1"},
        {"task_id": 2, "cmd": "make2", "exit_code": 1, "verified": False, "verify_cmd": "pytest -q t2"}]}
    for name, res, note in (("good", good, "verified=2/2"), ("bad", bad, "verified=2/2")):
        sb = FakeSb()
        try:
            r = sv._apply_goal_sandbox(sb, "g1-safe", note, results=res)
        except TypeError as e:
            r = {"ok": None, "reason": "TypeError " + str(e)}
        lt = sb.state.get("g1-safe", {}).get("last_test") or {}
        out[name] = {"ok": r.get("ok"), "cmd": lt.get("cmd"), "exit": lt.get("exit_code"), "applied": sb.applied}
    sb = FakeSb()
    r = sv._apply_goal_sandbox(sb, "g1-safe", "verified=1/2")
    lt = sb.state.get("g1-safe", {}).get("last_test") or {}
    out["note_partial"] = {"ok": r.get("ok"), "exit": lt.get("exit_code"), "applied": sb.applied}
    print("RESULT " + json.dumps(out, ensure_ascii=False))
'''


def test_supervisor_records_actual_verification(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    out = _run_child(tmp_path, repo, RECORD_CHILD)
    g = out["good"]
    assert g["ok"] is True and g["exit"] == 0 and g["applied"] == ["g1-safe"], out
    assert g["cmd"] != "supervisor_verified" and "pytest -q t1" in g["cmd"] and "pytest -q t2" in g["cmd"], out
    b = out["bad"]
    assert b["exit"] == 1 and b["ok"] is False and b["applied"] == [], out
    n = out["note_partial"]
    assert n["exit"] == 1 and n["ok"] is False and n["applied"] == [], out
