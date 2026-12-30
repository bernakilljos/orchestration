"""doc-publish.py — 게이트 중 문서 게시 한 명령 (12-23 · 손 절차 실수 16건).

임시 git 저장소 2개(bare 원격 + 작업본)에서만 실행 — 실제 저장소의 ref·인덱스는 건드리지 않는다.
역검증(대조 판): 각 시험은 «손 절차의 흔한 실수 판»(_manual)을 같은 판정식에 넣어 그 판정이 실수를 잡아냄을 함께 보인다.
"""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
TOOL = ROOT / ".claude" / "scripts" / "doc-publish.py"
_LOC = ("GIT_INDEX_FILE", "GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")


def _env(**extra):
    e = {k: v for k, v in os.environ.items() if k not in _LOC}
    e.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    e.update(extra)
    return e


def git(cwd, *a, check=True, **env):
    r = subprocess.run(["git", *a], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=_env(**env), stdin=subprocess.DEVNULL)
    if check and r.returncode != 0:
        raise AssertionError(f"git {a}: {r.stderr}")
    return r.stdout.strip()


def tool(work, *a, **env):
    r = subprocess.run([sys.executable, "-X", "utf8", str(TOOL), *a], cwd=str(work), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=_env(**env), stdin=subprocess.DEVNULL, timeout=300)
    lines = [x for x in r.stdout.splitlines() if x.strip()]
    return r.returncode, json.loads(lines[0]) if lines else {}, lines, r.stderr


def write(p: Path, s: str):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s, encoding="utf-8", newline="\n")


@pytest.fixture
def repos(tmp_path):
    remote, work, other = tmp_path / "remote.git", tmp_path / "work", tmp_path / "other"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    git(tmp_path, "init", "-q", "-b", "main", str(work))
    git(work, "config", "core.autocrlf", "false")
    write(work / "docs" / "a.md", "v1\n")
    write(work / ".claude" / "scripts" / "x.py", "x = 1\n")
    write(work / ".ai-collab" / "reviews" / "R1.md", "review v1\n")
    git(work, "add", "-A")
    git(work, "commit", "-q", "-m", "init")
    git(work, "remote", "add", "origin", str(remote))
    git(work, "push", "-q", "origin", "main")
    return remote, work, other


def add_remote_review(remote, other):
    """다른 사람이 원격에 리뷰 커밋을 하나 더 올린 상황."""
    git(other.parent, "-c", "core.autocrlf=false", "clone", "-q", str(remote), str(other))
    git(other, "config", "core.autocrlf", "false")
    write(other / ".ai-collab" / "reviews" / "R1.md", "review v2 (remote)\n")
    git(other, "commit", "-q", "-am", "review")
    git(other, "push", "-q", "origin", "main")


def _manual(work, paths, msg="m", base="HEAD", reset=True):
    """손 절차 재현 — base='HEAD' 는 흔한 실수(원격 대신 로컬 HEAD 기준) · reset=False 는 기본 인덱스 정리 누락."""
    idx = str(work.parent / "manual-index")
    git(work, "read-tree", base, GIT_INDEX_FILE=idx)
    git(work, "add", "--", *paths, GIT_INDEX_FILE=idx)
    tree = git(work, "write-tree", GIT_INDEX_FILE=idx)
    old = git(work, "rev-parse", "main")
    new = git(work, "commit-tree", tree, "-p", git(work, "rev-parse", base), "-m", msg)
    git(work, "update-ref", "refs/heads/main", new, old)
    if reset:
        changed = git(work, "diff", "--name-only", old, new).split()
        if changed:
            git(work, "reset", "-q", "--", *changed)
    os.remove(idx)
    return new


def remote_review_kept(work, commit):
    return git(work, "show", f"{commit}:.ai-collab/reviews/R1.md") == "review v2 (remote)"


# ① 원격에 리뷰 커밋이 하나 더 있어도 게시 후 그 리뷰 파일 보존
def test_remote_review_preserved(repos, tmp_path):
    remote, work, other = repos
    add_remote_review(remote, other)
    write(work / "docs" / "a.md", "v2\n")
    rc, res, lines, err = tool(work, "docs/a.md", "-m", "docs: a v2")
    assert rc == 0, (res, err)
    assert res["status"] == "PUBLISHED" and lines[-1] == "git push origin main"
    new = res["new_commit"]
    assert remote_review_kept(work, new)
    assert git(work, "rev-parse", "main") == new
    assert git(work, "rev-parse", f"{new}^") == git(remote, "rev-parse", "main")   # 부모 = 원격 main
    msg = git(work, "log", "-1", "--format=%B", new)
    assert "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" in msg and "\r" not in msg
    # 원격에서만 바뀐 리뷰 = 작업 폴더도 새 판 (다음 git add 가 되돌리지 않음)
    assert (work / ".ai-collab" / "reviews" / "R1.md").read_text(encoding="utf-8") == "review v2 (remote)\n"
    assert git(work, "status", "--porcelain") == ""
    # 대조 판: read-tree HEAD (흔한 실수) → 원격 리뷰가 되돌아감
    c = tmp_path / "c1"
    git(tmp_path, "-c", "core.autocrlf=false", "clone", "-q", str(remote), str(c))
    git(c, "reset", "-q", "--hard", "HEAD~1")          # 로컬 main 이 원격보다 한 커밋 뒤
    write(c / "docs" / "a.md", "v2\n")
    bad = _manual(c, ["docs/a.md"], base="HEAD")
    assert not remote_review_kept(c, bad)


# ② 기본 인덱스에 코드가 스테이징된 채 게시 → 코드 스테이징 그대로 · 문서 경로만 새 HEAD
def test_code_staging_untouched(repos, tmp_path):
    remote, work, _ = repos
    write(work / ".claude" / "scripts" / "x.py", "x = 2\n")
    git(work, "add", ".claude/scripts/x.py")
    staged_code = git(work, "rev-parse", ":.claude/scripts/x.py")
    write(work / "docs" / "a.md", "v2\n")
    git(work, "add", "docs/a.md")                     # 문서도 기본 인덱스에 옛 스테이징이 있는 상황
    write(work / "docs" / "a.md", "v3\n")
    rc, res, _, err = tool(work, "docs/a.md", "-m", "docs")
    assert rc == 0, (res, err)
    assert git(work, "rev-parse", ":.claude/scripts/x.py") == staged_code
    assert git(work, "rev-parse", ":docs/a.md") == git(work, "rev-parse", "HEAD:docs/a.md")
    assert git(work, "show", "HEAD:docs/a.md") == "v3"
    assert git(work, "show", "HEAD:.claude/scripts/x.py") == "x = 1"   # 코드는 게시되지 않음
    assert git(work, "diff", "--cached", "--name-only") == ".claude/scripts/x.py"
    # 대조 판: reset 누락 → 기본 인덱스 문서가 HEAD 와 달라 다음 코드 커밋이 문서를 되돌림
    c = tmp_path / "c2"
    git(tmp_path, "-c", "core.autocrlf=false", "clone", "-q", str(remote), str(c))
    write(c / "docs" / "a.md", "v2\n")
    git(c, "add", "docs/a.md")
    write(c / "docs" / "a.md", "v3\n")
    _manual(c, ["docs/a.md"], base="HEAD", reset=False)
    assert git(c, "rev-parse", ":docs/a.md") != git(c, "rev-parse", "HEAD:docs/a.md")


# ③ 코드 경로 거부 (인자·실제 바뀐 경로 둘 다)
@pytest.mark.parametrize("arg", [".claude/scripts/x.py", "plugins/p/a.sh", ".ai-collab/__pycache__/a.pyc",
                                 "docs/../.claude/scripts/x.py", "."])
def test_code_path_rejected(repos, arg):
    _, work, _ = repos
    write(work / ".claude" / "scripts" / "x.py", "x = 3\n")
    before = git(work, "rev-parse", "main")
    rc, res, _, _ = tool(work, arg, "-m", "m")
    assert rc == 2 and res["status"] == "REJECTED"
    assert git(work, "rev-parse", "main") == before


def test_code_contrast_manual_publishes_code(repos):
    """대조 판: 손 절차는 경로를 보지 않아 코드가 그대로 게시된다 (회귀 게이트 우회)."""
    _, work, _ = repos
    write(work / ".claude" / "scripts" / "x.py", "x = 3\n")
    new = _manual(work, [".claude/scripts/x.py"])
    assert git(work, "show", f"{new}:.claude/scripts/x.py") == "x = 3"


# ④ 로컬 main 이 원격보다 앞서면 중단
def test_local_ahead_blocked(repos, tmp_path):
    _, work, _ = repos
    write(work / "docs" / "b.md", "local\n")
    git(work, "add", "docs/b.md")
    git(work, "commit", "-q", "-m", "unpushed")
    ahead = git(work, "rev-parse", "main")
    write(work / "docs" / "a.md", "v2\n")
    rc, res, _, _ = tool(work, "docs/a.md", "-m", "m")
    assert rc == 3 and res["status"] == "BLOCKED" and res["unpushed"]
    assert git(work, "rev-parse", "main") == ahead
    # 대조 판: 원격 기준 commit-tree 를 그대로 update-ref → 안 올린 커밋이 main 에서 사라짐
    idx = str(tmp_path / "i")
    git(work, "fetch", "-q", "origin")
    git(work, "read-tree", "origin/main", GIT_INDEX_FILE=idx)
    git(work, "add", "docs/a.md", GIT_INDEX_FILE=idx)
    new = git(work, "commit-tree", git(work, "write-tree", GIT_INDEX_FILE=idx), "-p", "origin/main", "-m", "m")
    git(work, "update-ref", "refs/heads/main", new, ahead)
    assert subprocess.run(["git", "merge-base", "--is-ancestor", ahead, "main"], cwd=str(work), env=_env()).returncode != 0


def test_fetch_failure_blocked(repos):
    _, work, _ = repos
    git(work, "remote", "set-url", "origin", str(work.parent / "missing.git"))
    write(work / "docs" / "a.md", "v2\n")
    rc, res, _, _ = tool(work, "docs/a.md", "-m", "m")
    assert rc == 3 and res["status"] == "BLOCKED"


# ⑤ --dry-run 은 어떤 ref 도 안 바꿈
def _refs(work):
    return git(work, "for-each-ref", "--format=%(refname) %(objectname)")


def test_dry_run_changes_nothing(repos):
    remote, work, other = repos
    add_remote_review(remote, other)
    write(work / "docs" / "a.md", "v2\n")
    before_refs, before_idx = _refs(work), git(work, "ls-files", "-s")
    rc, res, lines, err = tool(work, "docs/a.md", "-m", "m", "--dry-run")
    assert rc == 0 and res["status"] == "DRY_RUN", (res, err)
    assert _refs(work) == before_refs and git(work, "ls-files", "-s") == before_idx
    assert lines[-1] != "git push origin main"
    # 대조 판: 같은 명령을 dry-run 없이 → ref 가 바뀜 (판정식이 변화를 감지함)
    rc, res, _, _ = tool(work, "docs/a.md", "-m", "m")
    assert rc == 0 and _refs(work) != before_refs


# ⑥ 보고서 ↔ state.json report_blob 불일치 거부
def test_report_sync_mismatch_rejected(repos):
    _, work, _ = repos
    write(work / ".ai-collab" / "reports" / "R1.md", "report body\n")
    bad_blob = "0" * 40
    write(work / ".ai-collab" / "state.json", json.dumps({"requests": {"R1": {"report_blob": bad_blob}}}))
    before = git(work, "rev-parse", "main")
    rc, res, _, _ = tool(work, ".ai-collab/reports/R1.md", ".ai-collab/state.json", "-m", "m")
    assert rc == 2 and "REPORT-SYNC" in res["reason"], res
    assert git(work, "rev-parse", "main") == before
    # 일치하면 통과 (같은 검사기가 정상 경우를 막지 않음)
    good = git(work, "hash-object", ".ai-collab/reports/R1.md")
    write(work / ".ai-collab" / "state.json", json.dumps({"requests": {"R1": {"report_blob": good}}}))
    rc, res, _, err = tool(work, ".ai-collab/reports/R1.md", ".ai-collab/state.json", "-m", "m")
    assert rc == 0 and res["status"] == "PUBLISHED", (res, err)


def test_report_sync_contrast_manual_skips_hook(repos):
    """대조 판: commit-tree 는 커밋 훅을 건너뛰어 불일치 보고서가 그대로 게시된다."""
    _, work, _ = repos
    write(work / ".ai-collab" / "reports" / "R1.md", "report body\n")
    write(work / ".ai-collab" / "state.json", json.dumps({"requests": {"R1": {"report_blob": "0" * 40}}}))
    new = _manual(work, [".ai-collab/reports/R1.md", ".ai-collab/state.json"])
    assert git(work, "show", f"{new}:.ai-collab/reports/R1.md") == "report body"


# 추가: 원격 변경을 옛 판 기반으로 덮으면 거부 · 승인어 원문 거부 · CRLF 메시지
def test_clobber_remote_change_rejected(repos):
    remote, work, other = repos
    add_remote_review(remote, other)
    write(work / ".ai-collab" / "reviews" / "R1.md", "review v1 + local edit\n")
    before = git(work, "rev-parse", "main")
    rc, res, _, _ = tool(work, ".ai-collab/reviews/R1.md", "-m", "m")
    assert rc == 2 and res["status"] == "REJECTED"
    assert git(work, "rev-parse", "main") == before


def test_secret_word_rejected_without_echo(repos):
    _, work, _ = repos
    word = "가짜승인낱말"
    write(work / "docs" / "a.md", f"이 문서에 {word} 가 있음\n")
    rc, res, lines, err = tool(work, "docs/a.md", "-m", "m",
                               ORCH_APPROVAL_WORD_SHA256=hashlib.sha256(word.encode()).hexdigest())
    assert rc == 2 and res["status"] == "REJECTED"
    assert word not in "\n".join(lines) + err


def test_unreadable_word_hash_is_blocked_not_skipped(tmp_path, monkeypatch):
    """12-29: 해시 파일이 있는데 못 읽으면 빈 집합이 돼 유출 검사가 조용히 꺼졌다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("dp_hash", TOOL)
    dp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dp)
    monkeypatch.delenv("ORCH_APPROVAL_WORD_SHA256", raising=False)
    assert dp.approval_hashes(tmp_path) == set()                      # 파일 없음 = 승인어 없음
    f = tmp_path / ".claude" / "state" / "approval-word.sha256"
    f.mkdir(parents=True)                                             # 폴더라서 열 수 없음
    with pytest.raises(dp.Stop) as e:
        dp.approval_hashes(tmp_path)
    assert e.value.status == "BLOCKED"


FAKE_KEY = "AKIA" + "Q" * 16                                              # 꼴만 맞춘 가짜 값


def test_secret_in_document_or_message_is_rejected(repos):
    """12-29 설계 검증: 게시는 커밋 훅을 거치지 않아 비밀값이 든 문서가 그대로 커밋됐다."""
    _, work, _ = repos
    head = git(work, "rev-parse", "main")
    write(work / "docs" / "a.md", f"key {FAKE_KEY}\n")
    rc, res, lines, err = tool(work, "docs/a.md", "-m", "m")
    assert (rc, res["status"]) == (2, "REJECTED") and "docs/a.md" in res["reason"] and FAKE_KEY not in "\n".join(lines) + err
    write(work / "docs" / "a.md", "v2\n")
    rc, res, lines, err = tool(work, "docs/a.md", "-m", f"m {FAKE_KEY}")
    assert (rc, res["status"]) == (2, "REJECTED") and FAKE_KEY not in "\n".join(lines) + err
    assert git(work, "rev-parse", "main") == head


def test_message_with_approval_word_is_rejected(repos):
    _, work, _ = repos
    word = "가짜승인낱말"
    write(work / "docs" / "a.md", "v2\n")
    rc, res, lines, err = tool(work, "docs/a.md", "-m", f"제목 {word} 끝", ORCH_APPROVAL_WORD_SHA256=hashlib.sha256(word.encode()).hexdigest())
    assert (rc, res["status"]) == (2, "REJECTED") and "메시지" in res["reason"] and word not in "\n".join(lines) + err


def test_remote_ahead_files_are_not_scanned_as_ours(repos):
    """원격이 앞섰을 때 남이 이미 올린 파일(이름에 secret)이 검사 대상에 섞여 무관한 문서 게시를 막았다."""
    remote, work, other = repos
    git(other.parent, "clone", "-q", str(remote), str(other))
    write(other / "lib" / "secrets_vault.py", "x = 1\n")
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "vault")
    git(other, "push", "-q", "origin", "main")
    write(work / "docs" / "a.md", "v2\n")
    rc, res, _, _ = tool(work, "docs/a.md", "-m", "m")
    assert (rc, res["status"]) == (0, "PUBLISHED"), res


@pytest.mark.parametrize("body,why", [(None, "FileNotFoundError"), ("exit 1", "훅 rc 1"), ("echo '{broken'", "JSONDecodeError"), ("exit 0", None),
                                      ("cat >/dev/null; sleep 40 &\nsleep 40", "TimeoutExpired"), ("grep -q '\"git commit\"' || exit 7", None)])      # 손자가 출력을 쥔 채 멈춤 · 입력이 훅까지 감
def test_secret_check_failure_blocks(tmp_path, monkeypatch, body, why):
    import importlib.util
    monkeypatch.syspath_prepend(str(ROOT / ".claude" / "hooks" / "prompt"))      # HERE 를 바꾸면 _common 도 못 불러 이유가 달라진다
    spec = importlib.util.spec_from_file_location("dp_secret", TOOL)
    dp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dp)
    monkeypatch.setattr(dp, "SCAN_SEC", 3 if why == "TimeoutExpired" else 60)
    monkeypatch.setattr(dp, "HERE", tmp_path / "scripts")                   # None = 훅이 없는 설치
    write(tmp_path / "docs" / "a.md", "v1\n")
    git(tmp_path, "init", "-q", "-b", "main")
    git(tmp_path, "add", "docs")
    git(tmp_path, "commit", "-q", "-m", "i")
    if body:
        write(tmp_path / "hooks" / "secret-scan.sh", "SECRET_PATTERNS=(\n  'AKIA[0-9A-Z]{16}'\n)\n" + body + "\n")
    (tmp_path / "t").mkdir()
    if why is None:                              # 같은 준비에서 훅이 정상이면 통과 = 위의 막힘이 준비 탓이 아님
        dp.secret_check(tmp_path, ["docs/a.md"], str(tmp_path / "t"), "m")
        return
    t0 = time.monotonic()
    with pytest.raises(dp.Stop) as e:
        dp.secret_check(tmp_path, ["docs/a.md"], str(tmp_path / "t"), "m")
    assert e.value.status == "BLOCKED" and why in e.value.reason, e.value.reason
    assert time.monotonic() - t0 < 30                      # 손자의 40초를 기다리지 않는다


def test_secret_check_sees_the_content_being_published(repos, tmp_path):
    """게시할 인덱스를 만든 뒤 다른 세션이 파일에서 비밀값을 지워도, 올라갈 내용으로 검사한다."""
    import importlib.util
    _, work, _ = repos
    spec = importlib.util.spec_from_file_location("dp_same", TOOL)
    dp = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dp)
    idx = str(tmp_path / "pub-index")
    dp._g(work, "read-tree", "HEAD", index=idx)
    write(work / "docs" / "a.md", "k = AK" + "IA" + "Q" * 16 + "\n")
    dp._run(work, "add", "docs/a.md", index=idx)
    write(work / "docs" / "a.md", "지움\n")
    with pytest.raises(dp.Stop) as e:
        dp.secret_check(work, ["docs/a.md"], str(tmp_path), "m", idx)
    assert e.value.status == "REJECTED"


def test_other_model_trailer_not_duplicated(repos):
    _, work, _ = repos
    write(work / "docs" / "a.md", "v2\n")
    rc, res, _, _ = tool(work, "docs/a.md", "-m", "제목\n\nCo-Authored-By: Claude Opus 9.9 <noreply@anthropic.com>")
    assert rc == 0
    raw = git(work, "cat-file", "commit", res["new_commit"])
    assert raw.count("Co-Authored-By:") == 1 and "Opus 9.9" in raw


def test_crlf_message_normalized(repos):
    _, work, _ = repos
    write(work / "docs" / "a.md", "v2\n")
    rc, res, _, _ = tool(work, "docs/a.md", "-m", "제목\r\n\r\n본문")
    assert rc == 0
    raw = subprocess.run(["git", "cat-file", "commit", res["new_commit"]], cwd=str(work), capture_output=True,
                         env=_env()).stdout
    assert b"\r" not in raw and raw.count(b"Co-Authored-By: Claude Opus 5.5") == 1


def test_parent_env_index_ignored(repos, tmp_path):
    """부모 셸에 GIT_INDEX_FILE 이 남아 있어도 기본 인덱스를 쓰고 경고만."""
    _, work, _ = repos
    write(work / "docs" / "a.md", "v2\n")
    rc, res, _, err = tool(work, "docs/a.md", "-m", "m", GIT_INDEX_FILE=str(tmp_path / "stale-index"))
    assert rc == 0 and res.get("env_warning"), (res, err)
    assert git(work, "rev-parse", ":docs/a.md") == git(work, "rev-parse", "HEAD:docs/a.md")
