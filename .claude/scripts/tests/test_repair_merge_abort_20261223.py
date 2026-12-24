"""repair_sandbox.apply_merge — 일반 병합(--no-ff) 충돌 시 merge --abort (12-23 설계 검토 7번째 · 19eceadb).

재현 [확인] (임시 저장소): ff 불가 + 충돌 → {'ok': False} 반환 뒤 MERGE_HEAD·충돌 표지가 main 작업 트리에 남음.
고침: 실패하면 merge --abort 로 병합 전 상태 복구. 실제 kit 저장소를 건드리지 않도록 자식 프로세스에서 임시 저장소로 돌린다.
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

CHILD = textwrap.dedent(r'''
    import json, subprocess, sys
    from pathlib import Path
    repo = Path(sys.argv[2])
    sys.path.insert(0, sys.argv[1])
    import repair_sandbox as sb
    assert str(sb.ROOT.resolve()).lower() == str(repo.resolve()).lower(), (sb.ROOT, repo)
    sb._save_state({"c1": {"branch": "repair/c1", "last_test": {"exit_code": 0}, "status": "tested"}})
    r = sb.apply_merge("c1")
    g = lambda *a: subprocess.run(["git", *a], cwd=str(repo), capture_output=True, text=True)
    out = {"ok": r.get("ok"), "merge_head": (repo / ".git" / "MERGE_HEAD").exists(),
           "status": g("status", "--porcelain", "--untracked-files=no").stdout.strip(),
           "a": (repo / "a.txt").read_text(encoding="utf-8"),
           "branch": g("branch", "--show-current").stdout.strip()}
    print("RESULT " + json.dumps(out, ensure_ascii=False))
''')


def _git(repo, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a],
                          cwd=str(repo), capture_output=True, text=True)


def test_conflicting_merge_is_aborted(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-q", "-b", "main", ".").returncode == 0
    (repo / "a.txt").write_text("base\n", encoding="utf-8")
    _git(repo, "add", "a.txt")
    assert _git(repo, "commit", "-q", "--no-verify", "-m", "base").returncode == 0
    _git(repo, "checkout", "-q", "-b", "repair/c1")
    (repo / "a.txt").write_text("sandbox\n", encoding="utf-8")
    assert _git(repo, "commit", "-q", "--no-verify", "-am", "sb").returncode == 0
    _git(repo, "checkout", "-q", "main")
    (repo / "a.txt").write_text("main\n", encoding="utf-8")
    assert _git(repo, "commit", "-q", "--no-verify", "-am", "mn").returncode == 0
    child = tmp_path / "child.py"
    child.write_text(CHILD, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "REPAIR_SANDBOX"))}
    env.update({"CLAUDE_PROJECT_DIR": str(repo), "ORCHESTRATION_ROOT": str(repo),
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    r = subprocess.run([sys.executable, "-X", "utf8", str(child), str(LIB), str(repo)], cwd=str(repo), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")]
    assert line, r.stdout[-3000:] + r.stderr[-3000:]
    out = json.loads(line[0][7:])
    assert out["ok"] is False, out
    assert not out["merge_head"], out
    assert out["status"] == "" and out["a"] == "main\n" and out["branch"] == "main", out
