"""두 차선 검토 #3 (12-24 · P3): 원격 main 갱신은 코드 커밋마다 전체 게이트 통과 기록이 있어야 한다 — commit 훅을 건너뛴
merge --ff-only·update-ref 경로도 pre-push 에서 막는다. 문서만 바꾼 커밋은 지금처럼 허용 · skip(시험 0건)은 근거 아님."""
import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
import sys as _sys_be  # noqa: E402
_sys_be.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402  12-27 94차: 정본 재사용 (R346 후속 8 · System32 WSL bash 회피)

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("gi_p3", ROOT / ".claude" / "scripts" / "gate-isolated.py")
gi = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gi)
Z = "0" * 40


def _g(r, *a, check=True):
    p = subprocess.run(["git", "-C", str(r), "-c", "user.email=t@example.invalid", "-c", "user.name=t", *a],
                       capture_output=True, text=True)
    if check and p.returncode:
        raise AssertionError(p.stderr)
    return p


def _repo(tmp_path):
    r = tmp_path / "kit"
    r.mkdir()
    _g(r, "init", "-q", "-b", "main")
    (r / "a.py").write_text("x = 1\n", encoding="utf-8")
    _g(r, "add", "a.py")
    _g(r, "commit", "-qm", "base")
    return r, _g(r, "rev-parse", "HEAD").stdout.strip()


def _commit(r, path, body):
    (r / path).parent.mkdir(parents=True, exist_ok=True)
    (r / path).write_text(body, encoding="utf-8")
    _g(r, "add", path)
    _g(r, "commit", "-qm", path)
    return _g(r, "rev-parse", "HEAD").stdout.strip()


def _passed(r, sha, status="pass"):
    tree = _g(r, "rev-parse", sha + "^{tree}").stdout.strip()
    st = r / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    (st / f"regression-gate.{tree[:12]}.json").write_text(json.dumps({"tree": tree, "status": status}), encoding="utf-8")


def _line(local, remote):
    return [f"refs/heads/main {local} refs/heads/main {remote}"]


def test_code_commit_without_gate_record_refused(tmp_path):
    r, base = _repo(tmp_path)
    c = _commit(r, "a.py", "x = 2\n")
    ok, why = gi.push_check(r, _line(c, base))
    assert ok is False and "게이트 결과 없음" in why


def test_code_commit_with_pass_allowed_then_docs_on_top_allowed(tmp_path):
    r, base = _repo(tmp_path)
    c = _commit(r, "a.py", "x = 2\n")
    _passed(r, c)
    d = _commit(r, ".ai-collab/reports/R1.md", "보고\n")
    assert gi.push_check(r, _line(d, base)) == (True, "")


def test_docs_only_allowed_without_gate(tmp_path):
    r, base = _repo(tmp_path)
    d = _commit(r, "docs/x.md", "문서\n")
    assert gi.push_check(r, _line(d, base))[0] is True


def test_skip_status_is_not_evidence_for_code(tmp_path):
    r, base = _repo(tmp_path)
    c = _commit(r, "a.py", "x = 3\n")
    _passed(r, c, status="skip")
    ok, why = gi.push_check(r, _line(c, base))
    assert ok is False and "skip" in why


def _code_fp_of(r, sha):
    """커밋 트리의 코드 지문 = 커밋 훅·게시가 쓰는 code_fingerprint 와 같은 계산 (ls-files -s 형식 · 코드 파일만)."""
    return gi._commit_code_fp(r, sha)


def test_same_code_fingerprint_result_accepted_when_tree_differs_by_docs(tmp_path):
    """12-24 실측(722fb4d1 push 거부): 게이트는 트리 T1 로 돌았고 게이트 중 문서 커밋이 main 에 들어와 커밋 트리가 T2 —
    커밋 훅은 코드 지문이 같아 통과시켰는데 push 검사는 트리만 찾아 거부. 코드 지문이 같은 통과 결과면 허용."""
    r, base = _repo(tmp_path)
    c1 = _commit(r, "a.py", "x = 5\n")
    t1 = _g(r, "rev-parse", c1 + "^{tree}").stdout.strip()
    st = r / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    (st / f"regression-gate.{t1[:12]}.json").write_text(json.dumps(
        {"tree": t1, "status": "preexisting", "code_tree": _code_fp_of(r, c1)}), encoding="utf-8")
    _g(r, "reset", "-q", "--soft", base)                                   # 같은 코드 + 문서 하나 더 = 다른 트리의 커밋
    (r / "docs").mkdir(exist_ok=True)
    (r / "docs" / "n.md").write_text("문서\n", encoding="utf-8")
    _g(r, "add", "docs/n.md")
    _g(r, "commit", "-qm", "code+doc")
    c2 = _g(r, "rev-parse", "HEAD").stdout.strip()
    assert _g(r, "rev-parse", c2 + "^{tree}").stdout.strip() != t1
    assert gi.push_check(r, _line(c2, base)) == (True, "")


def test_different_code_fingerprint_still_refused(tmp_path):
    r, base = _repo(tmp_path)
    c1 = _commit(r, "a.py", "x = 6\n")
    t1 = _g(r, "rev-parse", c1 + "^{tree}").stdout.strip()
    st = r / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    (st / f"regression-gate.{t1[:12]}.json").write_text(json.dumps(
        {"tree": t1, "status": "pass", "code_tree": _code_fp_of(r, c1)}), encoding="utf-8")
    c2 = _commit(r, "a.py", "x = 7\n")                                    # 코드가 바뀐 다음 커밋
    ok, why = gi.push_check(r, _line(c2, c1))
    assert ok is False and "게이트 결과 없음" in why


def test_other_refs_untouched(tmp_path):
    r, base = _repo(tmp_path)
    c = _commit(r, "a.py", "x = 4\n")
    assert gi.push_check(r, [f"refs/heads/wip/2026-12-24 {c} refs/heads/wip/2026-12-24 {Z}"]) == (True, "")


def _ff_merge_push(tmp_path, kit_markers: str):
    """wip 에 코드 커밋 → main 에서 merge --ff-only → 설치기가 만든 실제 pre-push 로 git push origin main."""
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    r, base = _repo(tmp_path)
    (r / ".claude" / "scripts").mkdir(parents=True)
    for f in ("gate-isolated.py", "doc-publish.py"):
        shutil.copy(ROOT / ".claude" / "scripts" / f, r / ".claude" / "scripts" / f)
    # 전파 대상에도 복사되는 표지(plugins/exec_orch · .claude-plugin/plugin.json)는 늘 둔다 — 그것만으로 kit 로 보면 안 됨
    (r / "plugins" / "exec_orch").mkdir(parents=True)
    (r / ".claude-plugin").mkdir()
    (r / ".claude-plugin" / "plugin.json").write_text("{}\n", encoding="utf-8")
    if kit_markers == "kit":          # kit 에만 있는 표지
        (r / "setup" / "modules").mkdir(parents=True)
    elif kit_markers == "target":     # 전파 대상 = kit 표지 복사본 + 전파 기록
        (r / "setup" / "modules").mkdir(parents=True)
        (r / ".claude" / "state").mkdir(parents=True, exist_ok=True)
        (r / ".claude" / "state" / "kit-merge-manifest.json").write_text("{}\n", encoding="utf-8")
    _g(r, "remote", "add", "origin", str(bare))
    _g(r, "push", "-q", "origin", "main")
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "ORCHESTRATION_ROOT")}
    env["CLAUDE_PROJECT_DIR"] = str(r)
    subprocess.run([bash_exe(), str(ROOT / ".claude" / "scripts" / "install-git-hooks.sh")], cwd=str(r), env=env, capture_output=True)
    assert "push-check-kit" in (r / ".git" / "hooks" / "pre-push").read_text(encoding="utf-8")
    _g(r, "checkout", "-qb", "wip/2026-12-24")
    _commit(r, "a.py", "x = 9\n")
    _g(r, "checkout", "-q", "main")
    _g(r, "merge", "-q", "--ff-only", "wip/2026-12-24")
    return _g(r, "push", "origin", "main", check=False)


@pytest.mark.skipif(bash_exe() == "bash", reason="bash 필요 (설치 스크립트)")
def test_non_kit_repo_main_push_is_not_gated(tmp_path):
    """B3 게이트 실측: 이 설치기로 훅을 받은 kit 아닌 저장소의 main push 까지 «판정 도구 없음» 으로 막혔다 → kit 저장소만 검사."""
    p = _ff_merge_push(tmp_path, kit_markers="none")
    assert p.returncode == 0, p.stderr


@pytest.mark.skipif(bash_exe() == "bash", reason="bash 필요 (설치 스크립트)")
def test_propagated_target_repo_main_push_is_not_gated(tmp_path):
    """12-24 설계 검증 반례: 전파 대상에도 plugins/exec_orch·.claude-plugin·gate-isolated.py 가 복사됨 → 전파 기록이 있으면 kit 아님."""
    p = _ff_merge_push(tmp_path, kit_markers="target")
    assert p.returncode == 0, p.stderr


@pytest.mark.skipif(bash_exe() == "bash", reason="bash 필요 (설치 스크립트)")
def test_real_push_after_ff_merge_of_wip_is_rejected(tmp_path):
    """실제 경로: wip 에 코드 커밋 → main 에서 merge --ff-only → git push origin main 이 pre-push 에서 거부."""
    p = _ff_merge_push(tmp_path, kit_markers="kit")
    assert p.returncode != 0 and "main 갱신 거부" in p.stderr

