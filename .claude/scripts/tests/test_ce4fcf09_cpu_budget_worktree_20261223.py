"""R375 ce4fcf09 잔여 대조 (12-23) — repair_sandbox 쪽 «CPU 예산 이중 차감 · 작업 트리 복귀» 실행 확인.

배경: 검토(reviews/R375.md 5453행)의 «gate113 CPU 예산 이중 차감 · 재시험 작업트리 복귀» 는 independent_verifier.py 결함이고
  c28ab2a2 로 이미 고쳐졌다 (test_ce4fcf09_gate_budget_20261222.py · 고치기 전 판 5 fail → 15 pass). 이 파일은 같은 종류가
  repair_sandbox.py 에도 있는지 본 결과다.
A. CPU 축 (agent_counts_by_memory · cpu_cap): 여유 상한을 한 번만 적용하는지 — 이중 차감 없음 (옛 판·새 판 모두 통과 · 계약 고정용).
B. apply_merge(main) 뒤 작업 트리:
   - 원래 가지(main 아님)로 복귀 — 성공·충돌 모두 복귀 (옛 판·새 판 모두 통과).
   - [결함 재현] main 으로 못 넘어가면(미커밋 변경이 겹침) 전환 실패를 확인하지 않아 **지금 가지에 병합** 하고
     {'ok': True, 'merged_to': 'main'} 을 돌려줬다 (main 에는 반영 없음) → 전환 실패 = 병합하지 않고 ok False.
   - [결함 재현] 가지 없는 HEAD(detached)에서 부르면 main 에 남고 원래 커밋으로 돌아오지 않았다 → 원래 커밋으로 복귀.
실제 kit 저장소를 건드리지 않도록 자식 프로세스에서 임시 저장소로 돌린다 (운영 state 미접촉).
옛 판 역검증: REPAIR_SANDBOX_LIB 환경 변수로 옛 판 lib 폴더를 가리킨다 (B 의 결함 2건 fail → 새 판 pass).
"""
import importlib.util
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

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
    g = lambda *a: subprocess.run(["git", *a], cwd=str(repo), capture_output=True, text=True).stdout.strip()
    subjects = lambda ref: g("log", "--format=%s", ref).splitlines()
    out = {"ok": r.get("ok"), "merged_to": r.get("merged_to"), "reason": r.get("reason") or "",
           "branch": g("branch", "--show-current"), "head": g("rev-parse", "HEAD"),
           "merge_head": (repo / ".git" / "MERGE_HEAD").exists(),
           "status": g("status", "--porcelain", "--untracked-files=no"),
           "main_has_sb": "sb" in subjects("main"), "head_has_sb": "sb" in subjects("HEAD"),
           "state": sb._load_state().get("c1", {}).get("status")}
    print("RESULT " + json.dumps(out, ensure_ascii=False))
''')


def _git(repo, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a],
                          cwd=str(repo), capture_output=True, text=True)


def _commit(repo, name, text, msg):
    (repo / name).write_text(text, encoding="utf-8")
    _git(repo, "add", name)
    assert _git(repo, "commit", "-q", "--no-verify", "-m", msg).returncode == 0


def _repo(tmp_path, conflict=False):
    """main(base) + repair/c1(sb: a.txt 수정) · conflict=True 면 main 도 a.txt 를 다르게 수정."""
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-q", "-b", "main", ".").returncode == 0
    (repo / "b.txt").write_text("b\n", encoding="utf-8")
    _git(repo, "add", "b.txt")
    _commit(repo, "a.txt", "base\n", "base")
    _git(repo, "checkout", "-q", "-b", "repair/c1")
    _commit(repo, "a.txt", "sandbox\n", "sb")
    _git(repo, "checkout", "-q", "main")
    if conflict:
        _commit(repo, "a.txt", "main\n", "mn")
    return repo


def _apply(tmp_path, repo):
    child = tmp_path / "child.py"
    child.write_text(CHILD, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "REPAIR_SANDBOX"))}
    env.update({"CLAUDE_PROJECT_DIR": str(repo), "ORCHESTRATION_ROOT": str(repo),
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    r = subprocess.run([sys.executable, "-X", "utf8", str(child), str(LIB), str(repo)], cwd=str(repo), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")]
    assert line, r.stdout[-3000:] + r.stderr[-3000:]
    return json.loads(line[0][7:])


# ── B. apply_merge 뒤 작업 트리 ─────────────────────────────────────────────

def test_success_returns_to_original_branch(tmp_path):
    repo = _repo(tmp_path)
    _git(repo, "checkout", "-q", "-b", "work")
    out = _apply(tmp_path, repo)
    assert out["ok"] is True and out["main_has_sb"], out
    assert out["branch"] == "work" and out["status"] == "" and not out["head_has_sb"], out


def test_conflict_returns_to_original_branch_without_merge_state(tmp_path):
    repo = _repo(tmp_path, conflict=True)
    _git(repo, "checkout", "-q", "-b", "work")
    out = _apply(tmp_path, repo)
    assert out["ok"] is False and not out["main_has_sb"], out
    assert out["branch"] == "work" and out["status"] == "" and not out["merge_head"], out


def test_failed_switch_to_main_does_not_merge_into_current_branch(tmp_path):
    """main 으로 못 넘어가는 상태(미커밋 변경이 main 과 겹침) — 지금 가지에 병합하고 성공이라 하면 안 된다."""
    repo = _repo(tmp_path)
    _commit(repo, "b.txt", "main-b\n", "mb")                  # main 의 b.txt
    _git(repo, "checkout", "-q", "-b", "work", "main~1")
    _commit(repo, "b.txt", "work-b\n", "wk")                  # work 의 b.txt (main 과 다름)
    (repo / "b.txt").write_text("dirty\n", encoding="utf-8")  # 미커밋 변경 → checkout main 거부
    assert _git(repo, "checkout", "main").returncode != 0     # 전제 확인: git 이 전환을 거부한다
    out = _apply(tmp_path, repo)
    assert out["branch"] == "work" and not out["head_has_sb"], out   # 지금 가지에 병합되지 않음
    assert not out["main_has_sb"], out
    assert out["ok"] is False and out["merged_to"] is None, out      # main 에 없는데 성공 보고 금지
    assert out["state"] != "applied", out
    assert out["status"] == "M b.txt", out                           # 사용자의 미커밋 변경 보존
    assert (repo / "b.txt").read_text(encoding="utf-8") == "dirty\n"


def test_detached_head_is_restored_after_apply(tmp_path):
    """가지 없는 HEAD 에서 불러도 끝난 뒤 원래 커밋으로 돌아온다 (main 에 남지 않음).
    12-25 ce4fcf09: apply_merge 가 ff 만 허용 → 성공 경로는 ff 가능한 저장소로 (종전엔 main 이 앞서 나가 갈라진 상태를
    --no-ff 병합으로 성공시켰다 · 그 경로는 제거) · 갈라진 상태(ff 불가)도 실패한 뒤 원래 커밋으로 돌아오는지 함께 확인."""
    repo = _repo(tmp_path)
    base = _git(repo, "rev-parse", "main").stdout.strip()
    assert _git(repo, "checkout", "-q", "--detach", base).returncode == 0
    out = _apply(tmp_path, repo)
    assert out["ok"] is True and out["main_has_sb"], out
    assert out["branch"] == "" and out["head"] == base and out["status"] == "", out


def test_detached_head_is_restored_after_refused_apply(tmp_path):
    repo = _repo(tmp_path)
    _commit(repo, "c.txt", "c\n", "c")                         # main 이 한 칸 더 나감 = ff 불가
    base = _git(repo, "rev-parse", "main~1").stdout.strip()
    assert _git(repo, "checkout", "-q", "--detach", base).returncode == 0
    out = _apply(tmp_path, repo)
    assert out["ok"] is False and not out["main_has_sb"], out
    assert out["branch"] == "" and out["head"] == base and out["status"] == "" and not out["merge_head"], out


# ── A. CPU 축: 여유 상한은 한 번만 ──────────────────────────────────────────

@pytest.fixture(scope="module")
def sb(tmp_path_factory):
    old = os.environ.get("REPAIR_SANDBOX_ROOT")
    os.environ["REPAIR_SANDBOX_ROOT"] = str(tmp_path_factory.mktemp("sbroot"))   # 운영 state 경로를 보지 않게
    try:
        spec = importlib.util.spec_from_file_location("_sb_ce4f_cpu", LIB / "repair_sandbox.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
    finally:
        if old is None:
            os.environ.pop("REPAIR_SANDBOX_ROOT", None)
        else:
            os.environ["REPAIR_SANDBOX_ROOT"] = old
    return m


def _kit_policy():
    """정책은 이 저장소 정본에서 읽는다 (옛 판 lib 를 다른 폴더에 두고 역검증해도 같은 정책으로 비교)."""
    return json.loads((ROOT / ".claude" / "config" / "sandbox-policy.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("load", [0, 10, 30, 50, 60, 70, 79, 80, 100])
def test_cpu_headroom_is_applied_exactly_once(sb, load):
    pol = _kit_policy()
    cores = os.cpu_count() or 1
    cm = {"phys_percent": 50.0, "phys_total_gb": 16.0, "phys_used_gb": 8.0}
    ram = sb.agent_counts_by_memory("multiagent", dict(cm), pol)
    got = sb.agent_counts_by_memory("multiagent", dict(cm, cpu_percent=load), pol)
    cap = sb.cpu_cap(load, cores, pol)
    assert ram["measured"] and got["measured"] and cap["state"] == "measured"
    assert cap["cap"] == int(cores * max(0.0, cap["target"] - load) / 100)      # 여유 = 코어 × (목표 − 부하) 한 번
    if ram["max"] > 0:
        assert got["max"] == max(1, min(ram["max"], cap["cap"])), (ram, cap, got)   # RAM 표와 CPU 여유 중 작은 값 (두 번 빼지 않음)


def test_cpu_unmeasured_is_conservative_not_zero(sb):
    pol = _kit_policy()
    cm = {"phys_percent": 50.0, "phys_total_gb": 16.0, "phys_used_gb": 8.0, "cpu_percent": None}
    got = sb.agent_counts_by_memory("multiagent", cm, pol)
    assert got["cpu"]["state"] == "unknown" and got["max"] == got["min"] >= 1, got
