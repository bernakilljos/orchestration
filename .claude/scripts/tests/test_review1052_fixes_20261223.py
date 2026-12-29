"""review1052 1회차 결함 6·7·8 역검증 (12-23 · 근거 .ai-collab/evidence/R375/review1052_uncommitted_20261223.md).

결함 4·5(msys 훅)는 test_msys_pathconv_fix_20261223.py 에 있다.
- S1(결함 6): supervisor sandbox 시험이 메모리 admission 에 의존 → commit 87.5%↑ 면 KeyError 'path'.
  여기서는 자식에 «commit 99%» 를 강제 주입해도 그 시험의 CHILD 가 끝까지 도는지 본다 (메모리 상태와 무관하게 결정적).
- L1(결함 7): 상태줄 회귀 게이트 skip(시험 안 돎) 을 «신규실패 0» 으로 표시.
- L2(결함 8): request-ledger 상태 쓰기 명령 일부가 _MUTATING(종료 코드 3 규칙) 밖.
역검증용 경로 교체: REVIEW1052_SV_TEST · REVIEW1052_STATUSLINE · REVIEW1052_LEDGER (없으면 저장소 현재 판).
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / ".claude" / "scripts"
LIB = SCRIPTS / "lib"


def _load(name, env_key, default):
    path = Path(os.environ.get(env_key) or default)
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(SCRIPTS))
    sys.path.insert(0, str(LIB))
    spec.loader.exec_module(mod)
    return mod


# ── 결함 6 (S1) ──────────────────────────────────────────────────────────────

# 실측 형식 그대로(commit_memory 반환 키) 99% 로 강제 → memory_gate 가 blocked(deferred) 를 낸다 (12-23 실측)
_FORCE_BLOCKED = r'''
import sys
sys.path.insert(0, sys.argv[1])
import repair_sandbox as _sb
_real_cm = _sb.commit_memory
def _forced():
    cm = dict(_real_cm() or {})
    lim = float(cm.get("limit_gb") or 25.0)
    cm.update(measured=True, limit_gb=lim, used_gb=round(lim * 0.99, 2), free_gb=round(lim * 0.01, 2), percent=99.0)
    return cm
_sb.commit_memory = _forced
assert _sb.memory_gate() is not None, "강제 99% 인데 memory_gate 가 통과 — 시험 전제 깨짐"
'''


def _git(repo, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *a],
                          cwd=str(repo), capture_output=True, text=True)


def test_s1_supervisor_child_deterministic_under_high_commit(tmp_path):
    mod = _load("sv_apply_test_mod", "REVIEW1052_SV_TEST",
                SCRIPTS / "tests" / "test_supervisor_sandbox_apply_20261223.py")
    repo = tmp_path / "repo"
    repo.mkdir()
    assert _git(repo, "init", "-q", "-b", "main", ".").returncode == 0
    (repo / "a.txt").write_text("base", encoding="utf-8")
    _git(repo, "add", "a.txt")
    assert _git(repo, "commit", "-q", "--no-verify", "-m", "base").returncode == 0
    child = tmp_path / "child.py"
    child.write_text(_FORCE_BLOCKED + mod.CHILD, encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "REPAIR_SANDBOX"))}
    env.update({"CLAUDE_PROJECT_DIR": str(repo), "ORCHESTRATION_ROOT": str(repo), "REPAIR_SANDBOX_MIN_FREE_GB": "1",      # 실제 디스크 여유와 무관하게
                "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})
    r = subprocess.run([sys.executable, "-X", "utf8", str(child), str(LIB), str(repo)], cwd=str(repo), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=540)
    line = [ln for ln in r.stdout.splitlines() if ln.startswith("RESULT ")]
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    out = json.loads(line[0][7:])
    assert out["first_ok"] and out["second_ok"] and out["same_path"], out


# ── 결함 7 (L1) ──────────────────────────────────────────────────────────────

def test_l1_gate_skip_is_unmeasured_not_green():
    slc = _load("slc_review1052", "REVIEW1052_STATUSLINE", SCRIPTS / "statusline_context.py")
    t = slc._gate_regress_text({"status": "skip", "new_failures": []})
    assert "신규실패" not in t and "미측정(skip)" in t and "\x1b[36m" in t, t
    # 측정이 끝난 상태는 그대로 개수 표시 (레이아웃 동결 · 값 판정만 변경)
    assert slc._gate_regress_text({"status": "pass", "new_failures": []}) == "\x1b[1;32m신규실패 0\x1b[0m"


# ── 결함 8 (L2) ──────────────────────────────────────────────────────────────

import pytest  # noqa: E402

_STATE_WRITERS = ("hold-next", "dispatch-start", "dispatch-beat", "dispatch-end", "closure-submitted")
_ARGV = {"hold-next": ["R1@abc", "--reason", "x"], "dispatch-start": ["R1@abc"], "dispatch-beat": ["R1@abc"],
         "dispatch-end": ["R1@abc"], "closure-submitted": ["R1", "--evidence", "e"]}
_HANDLER = {"hold-next": "cmd_hold_next", "dispatch-start": "cmd_dispatch", "dispatch-beat": "cmd_dispatch",
            "dispatch-end": "cmd_dispatch", "closure-submitted": "closure_keys"}

_RUNNER = r'''
import contextlib, sys
src_path, op, handler = sys.argv[1], sys.argv[2], sys.argv[3]
src = open(src_path, encoding="utf-8").read()
head, sep, tail = src.partition('\nif __name__ == "__main__":')
assert sep, "main 블록 없음"
ns = {"__name__": "rl_review1052", "__file__": src_path}
exec(compile(head, src_path, "exec"), ns)
def boom(*a, **k):
    raise KeyError("review1052-injected")
ns[handler] = boom
ns["_Lock"] = contextlib.nullcontext          # 운영 잠금 파일을 건드리지 않게
ns["record_closure_submitted"] = boom
ns["_load"] = lambda: {"requests": []}
import pathlib, os as _os
if _os.environ.get("REVIEW1052_FAKE_ROOT"):
    ns["ROOT"] = pathlib.Path(_os.environ["REVIEW1052_FAKE_ROOT"])   # closure-submitted 보고서·state 읽기 (운영 파일 X)
sys.argv = [src_path, op] + sys.argv[4:]
exec(compile("if True:" + tail, src_path, "exec"), ns)
'''


@pytest.mark.parametrize("op", _STATE_WRITERS)
def test_l2_state_writer_crash_exits_3(op, tmp_path):
    """상태를 쓰는 명령이 예외로 죽으면 종료 코드 3 (기록 안 됨을 숨기지 않음 · 종전 0)."""
    src = os.environ.get("REVIEW1052_LEDGER") or str(SCRIPTS / "request-ledger.py")
    runner = tmp_path / "runner.py"
    runner.write_text(_RUNNER, encoding="utf-8")
    fake = tmp_path / "root"
    (fake / ".ai-collab" / "reports").mkdir(parents=True)
    (fake / ".ai-collab" / "reports" / "R1.md").write_text("x", encoding="utf-8")
    (fake / ".ai-collab" / "state.json").write_text("{}", encoding="utf-8")
    env = dict(os.environ, CLAUDE_CODE_SESSION_ID="review1052-test", REVIEW1052_FAKE_ROOT=str(fake))
    r = subprocess.run([sys.executable, "-X", "utf8", str(runner), src, op, _HANDLER[op], *_ARGV[op]],
                       cwd=str(SCRIPTS), capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, timeout=120)
    assert "review1052-injected" in r.stderr, r.stderr[-1500:]
    assert r.returncode == 3, (r.returncode, r.stderr[-800:])
