#!/usr/bin/env python3
"""게이트 중 문서 게시 한 명령 — 별도 인덱스로 origin/main 위에 문서만 커밋 · 기본 인덱스 정리 · push 명령 안내.

12-23: 12월 실기록에서 손 절차(GIT_INDEX_FILE → read-tree → add → commit-tree → update-ref → 기본 인덱스 reset)가 16번 틀렸다.
  흔한 실수 = HEAD 기준 read-tree(원격 리뷰 파일 되돌림) · GIT_INDEX_FILE 이 남은 채 다음 명령 · 기본 인덱스 reset 누락
  (pre-commit-full-check.sh 8번이 다음 코드 커밋을 막음) · 코드 파일을 문서로 섞어 게시(회귀 게이트 우회) · 메시지 CRLF.

사용:
  python -X utf8 .claude/scripts/doc-publish.py <경로...> -m <메시지> [--dry-run]

순서 (하나라도 어긋나면 ref 를 바꾸기 전에 멈춤):
  1. HEAD 가 refs/heads/main 인지 · `git fetch --refmap= origin refs/heads/main` (원격 추적 ref 를 바꾸지 않음 · 실패 = BLOCKED 3)
  2. 로컬 main 이 원격 main 과 같거나 그 조상일 때만 (앞섬·갈라짐 = BLOCKED 3 · 안 올린 커밋이 있으면 먼저 정리)
  3. 임시 인덱스(tempfile · 자식 프로세스 환경에만 GIT_INDEX_FILE)에 원격 main 트리를 읽고 경로를 add
  4. 문서만 허용: .ai-collab/ 아래 전부 · docs/ · 최상위 CLAUDE.md·guide.txt (__pycache__·.pyc 는 거부) — 인자와 «실제 바뀐 경로» 둘 다 검사
  5. 원격에서 바뀐(로컬 main 이후) 경로를 덮거나, 최근 커밋의 변경을 옛 판으로 되돌리면 거부 (pre-commit 8번과 같은 판정 · 기준 = 원격 main)
  6. REPORT-SYNC: commit-tree 는 커밋 훅을 거치지 않으므로 훅 0번과 같은 정본(ai-collab-report.py report-sync-check)을
     임시 인덱스로 직접 불러 막는다 (재구현 X). 그 검사기의 기준은 HEAD(=로컬 main ⊆ 원격 main) 라 대조 범위가 원격 기준보다 넓거나 같다.
  7. 승인어 원문 유출 검사: user_approval.py 를 import 하지 않고 _DEFAULT_WORD_SHA256 값만 읽어 새로 추가된 줄의 낱말 sha256 대조 (일치 낱말은 출력 X)
  8. commit-tree -p <원격 main> · update-ref refs/heads/main <새> <옛> (비교 교체)
  9. 기본 인덱스: 옛 main → 새 커밋 사이 바뀐 경로만 reset (기본 인덱스에 다른 내용을 스테이징한 비문서 경로는 건드리지 않고 보고)
     작업 폴더: 원격에서만 바뀐 경로는 로컬 파일이 옛 판 그대로일 때만 새 판으로 맞춤 (그대로 두면 다음 `git add` 가 원격 변경을 되돌림)
  10. push 는 하지 않는다 — 출력 마지막 줄 = 그대로 실행할 `git push origin main`
출력: 결과 JSON 한 줄 (+ 성공 시 마지막 줄 push 명령).
종료 코드: 0 게시·dry-run·변경 없음 · 2 거부(경로·되돌림·REPORT-SYNC·비밀·인자) · 3 BLOCKED(fetch 실패·로컬 앞섬·git 실패)
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRAILER = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
PUSH_CMD = "git push origin main"
_HEX64 = re.compile(r"[0-9a-f]{64}")


def _gate_mod():
    """gate-isolated.py 의 _clean_env·_git 재사용 (verify-change.py 와 같은 방식 · 저장소 위치 변수 제거 규칙 공유)."""
    spec = importlib.util.spec_from_file_location("gate_isolated_dp", HERE / "gate-isolated.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


G = _gate_mod()


class Stop(Exception):
    def __init__(self, rc: int, status: str, reason: str, **extra):
        super().__init__(reason)
        self.rc, self.status, self.reason, self.extra = rc, status, reason, extra


SCAN_SEC = 60      # 비밀값 훅 시간 제한


def _run_tree():
    lib = str(Path(__file__).resolve().parent / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    from runner import run_tree
    return run_tree


def _run(repo: Path, *args: str, index: str | None = None, timeout: int = 120) -> subprocess.CompletedProcess:
    """stderr 가 필요한 호출용 — 환경은 G._clean_env (부모의 GIT_INDEX_FILE 무시) + 임시 인덱스는 이 자식에만."""
    env = G._clean_env()
    if index:
        env["GIT_INDEX_FILE"] = index
    if args and args[0] == "fetch":      # 응답 없는 원격이면 손자(git-remote-http)가 출력 통로를 쥐어 시간 제한이 듣지 않는다 → 나무째 종료하는 공용 헬퍼 (12-29 a56dc4a2)
        return _run_tree()(["git", "-c", "core.quotepath=off", *args], timeout, cwd=str(repo), env=env)
    return subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=str(repo), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=env,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _g(repo: Path, *args: str, index: str | None = None) -> str | None:
    out = G._git(repo, "-c", "core.quotepath=off", *args, timeout=120, isolated=True,
                 env_extra={"GIT_INDEX_FILE": index} if index else None)
    return out.strip() if out is not None else None


def _lines(s: str | None) -> list[str]:
    return [x for x in (s or "").replace("\r", "").split("\n") if x]


# ── 경로 규칙 ──────────────────────────────────────────────────────────────
def doc_path_reason(p: str) -> str:
    """문서 게시 허용이면 "" · 아니면 거부 사유."""
    s = p.replace("\\", "/")
    parts = s.split("/")
    if not s or s.startswith("/") or re.match(r"^[A-Za-z]:", s) or ".." in parts:
        return "저장소 밖·절대 경로"
    if "__pycache__" in parts or s.lower().endswith((".pyc", ".pyo")):
        return "__pycache__·.pyc 는 게시하지 않음"
    if s.startswith(".ai-collab/") or s.startswith("docs/") or s in ("CLAUDE.md", "guide.txt"):
        return ""
    return "문서 아님 (허용: .ai-collab/ · docs/ · CLAUDE.md · guide.txt) — 코드는 회귀 게이트로 커밋"


def _norm_arg(repo: Path, a: str) -> str:
    s = a.strip().strip("\r").strip('"').strip("'")
    p = Path(s)
    if p.is_absolute():
        try:
            s = str(p.resolve().relative_to(repo.resolve()))
        except ValueError:
            return "/" + s          # 저장소 밖 → doc_path_reason 이 거부
    s = s.replace("\\", "/")
    while s.startswith("./"):
        s = s[2:]
    return s.rstrip("/")


# ── 메시지 ────────────────────────────────────────────────────────────────
def normalize_message(msg: str) -> str:
    m = msg.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if not any(ln.startswith("Co-Authored-By: Claude ") for ln in m.split("\n")):      # 다른 모델 이름의 서명이 이미 있으면 더하지 않는다
        m = m + "\n\n" + TRAILER
    return m + "\n"


# ── 승인어 유출 검사 ───────────────────────────────────────────────────────
def approval_hashes(kit_root: Path) -> set[str]:
    """user_approval.py 를 import 하지 않고 _DEFAULT_WORD_SHA256 만 정규식으로 + 사용자 교체 해시(환경 변수·로컬 state)."""
    out: set[str] = set()
    ua = kit_root / ".claude" / "hooks" / "prompt" / "user_approval.py"
    try:
        m = re.search(r'^_DEFAULT_WORD_SHA256\s*=\s*"([0-9a-f]{64})"', ua.read_text(encoding="utf-8"), re.M)
        if m:
            out.add(m.group(1))
    except FileNotFoundError:
        pass
    except (OSError, UnicodeDecodeError) as e:
        raise Stop(3, "BLOCKED", f"승인어 기준 파일을 읽지 못해 유출 검사를 할 수 없음 ({type(e).__name__})") from None
    v = (os.environ.get("ORCH_APPROVAL_WORD_SHA256") or "").strip().lower()
    if _HEX64.fullmatch(v):
        out.add(v)
    try:
        v = (kit_root / ".claude" / "state" / "approval-word.sha256").read_text(encoding="utf-8").strip().lower()
        if _HEX64.fullmatch(v):
            out.add(v)
    except FileNotFoundError:           # 파일 없음 = 이 PC 에 승인어 없음 (user_approval.py 와 같은 뜻)
        pass
    except (OSError, UnicodeDecodeError) as e:      # 있는데 못 읽음 = 검사를 못 한 것 → 통과로 보지 않는다
        raise Stop(3, "BLOCKED", f"승인어 해시 파일을 읽지 못해 유출 검사를 할 수 없음 ({type(e).__name__})") from None
    return out


_EDGE = re.compile(r"^[\s.!~,。]+|[\s.!~,。]+$")


def text_leaks(text: str, hashes: set[str]) -> bool:
    """낱말(\\w+ 전체 · 앞뒤 마침 부호 제거)과 한글 연속 구간의 부분 문자열(1~12자) sha256 대조."""
    if not hashes or not text:
        return False
    cands: set[str] = set()
    for tok in re.findall(r"\w+", text):
        if len(tok) <= 40:
            cands.add(_EDGE.sub("", tok))
    for run in re.findall(r"[가-힣]+", text):
        for i in range(len(run)):
            for j in range(i + 1, min(len(run), i + 12) + 1):
                cands.add(run[i:j])
    return any(hashlib.sha256(c.encode("utf-8")).hexdigest() in hashes for c in cands if c)


def _added_text(repo: Path, base: str, path: str, index: str) -> str:
    """임시 인덱스 판에서 원격 판에 없던 줄만 (큰 state.json 도 바뀐 줄만 검사)."""
    new = _run(repo, "show", ":" + path, index=index)
    if new.returncode != 0:
        if _g(repo, "ls-files", "-s", "--", ":(literal)" + path, index=index) != "":      # 지운 파일이면 볼 글이 없다 · 그 밖은 검사를 못 한 것
            raise Stop(3, "BLOCKED", f"게시할 내용을 읽지 못해 검사할 수 없음: {path}")
        return ""
    old = _run(repo, "show", f"{base}:{path}")
    old_lines = set(old.stdout.split("\n")) if old.returncode == 0 else set()
    return "\n".join(x for x in new.stdout.split("\n") if x not in old_lines)


# ── 비밀값 검사 ─────────────────────────────────────────────────────────────
def secret_check(repo: Path, paths: list[str], tmpdir: str, message: str, source: str | None = None) -> None:
    """commit-tree·update-ref 로 게시하면 커밋 훅이 돌지 않고, 뒤이은 push 의 훅은 기본 인덱스만 본다 (12-29 설계 검증).
    → 커밋과 같은 훅(secret-scan.sh)을 따로 만든 인덱스(HEAD + 게시할 파일)로 부른다 — 훅은 HEAD 와 다른 것을 전부 보므로,
      원격 기준 인덱스를 그대로 쓰면 원격이 앞섰을 때 남이 이미 올린 파일까지 검사해 막는다. 메시지는 같은 훅의 패턴 목록으로 본다. 검사를 못 하면 게시하지 않는다.
    source = 게시할 인덱스. 파일을 다시 읽으면 그 사이 바뀐 내용을 검사하게 되므로 게시할 내용 그대로를 옮겨 담는다."""
    scan = HERE.parent / "hooks" / "secret-scan.sh"
    try:
        sys.path.insert(0, str(HERE.parent / "hooks" / "prompt"))
        from _common import bash_exe
        body = scan.read_text(encoding="utf-8").split("SECRET_PATTERNS=(", 1)[1].split("\n)", 1)[0]
        pats = re.findall(r"^\s+'([^']+)'", body, re.M)
        if not pats:
            raise ValueError("패턴 목록이 비어 있음")
        index = str(Path(tmpdir) / "scan-index")
        if _g(repo, "read-tree", "HEAD", index=index) is None:
            raise ValueError("검사용 인덱스를 만들지 못함")
        if source:                               # 경로를 명령줄에 늘어놓으면 수백 개에서 길이 제한에 걸린다 → 입력으로 넘긴다
            row = {x.split("\t", 1)[1]: x.split("\t", 1)[0] for x in (_run(repo, "ls-files", "-s", "-z", index=source).stdout or "").split("\0") if "\t" in x}
            if not row:
                raise ValueError("게시할 인덱스를 읽지 못함")
            q = _run_tree()(["git", "update-index", "-z", "--index-info"], SCAN_SEC, cwd=str(repo), env={**G._clean_env(), "GIT_INDEX_FILE": index},
                            stdin_text="".join(f"{row.get(p, '0 ' + '0' * 40)}\t{p}\0" for p in paths))
            if q.returncode != 0:
                raise ValueError("검사용 인덱스를 만들지 못함")
        if not source and _run(repo, "add", "-A", "--", *paths, index=index).returncode != 0:
            raise ValueError("검사용 인덱스를 만들지 못함")
        env = G._clean_env()
        env.update(GIT_INDEX_FILE=index, CLAUDE_PROJECT_DIR=repo.as_posix())
        # 훅이 띄운 git 이 출력 통로를 쥔 채 남으면 subprocess.run 은 시간 제한 뒤에도 끝나지 않는다 → 나무째 종료하는 공용 헬퍼
        r = _run_tree()([bash_exe(), scan.as_posix()], SCAN_SEC, cwd=str(repo), env=env,
                        stdin_text=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit"}, "cwd": repo.as_posix()}))
        if r.returncode != 0:
            raise ValueError(f"훅 rc {r.returncode}")
        out = (json.loads(r.stdout) if r.stdout.strip() else {}).get("hookSpecificOutput") or {}
    except (OSError, ImportError, IndexError, ValueError, AttributeError, subprocess.SubprocessError) as e:
        raise Stop(3, "BLOCKED", f"비밀값 검사를 하지 못함 ({type(e).__name__}: {str(e)[:120]})") from None
    if out.get("permissionDecision") == "deny":
        raise Stop(2, "REJECTED", "비밀값 훅이 막음 — " + str(out.get("permissionDecisionReason") or "사유 없음"))
    if re.search("|".join(pats), message):
        raise Stop(2, "REJECTED", "커밋 메시지에 비밀값 꼴이 있음 (값은 출력하지 않음)")


# ── 본체 ──────────────────────────────────────────────────────────────────
def publish(repo: Path, paths: list[str], message: str, dry_run: bool) -> dict:
    res: dict = {"dry_run": dry_run}
    if os.environ.get("GIT_INDEX_FILE"):
        res["env_warning"] = "부모 환경에 GIT_INDEX_FILE 이 남아 있음 — 이 도구는 무시하고 기본 인덱스를 씀 (셸에서 unset GIT_INDEX_FILE)"
    if not message.strip():
        raise Stop(2, "REJECTED", "커밋 메시지(-m)가 비어 있음")
    norm = [_norm_arg(repo, a) for a in paths]
    bad = [f"{p}: {r}" for p in norm if (r := doc_path_reason(p))]
    if bad:
        raise Stop(2, "REJECTED", "문서만 게시 가능 — " + " · ".join(bad))

    head_ref = _g(repo, "symbolic-ref", "-q", "HEAD")
    if head_ref != "refs/heads/main":
        raise Stop(3, "BLOCKED", f"현재 브랜치가 main 이 아님 ({head_ref or '분리된 HEAD'})")
    f = _run(repo, "fetch", "--quiet", "--no-tags", "--refmap=", "origin", "refs/heads/main", timeout=180)
    if f.returncode != 0:
        raise Stop(3, "BLOCKED", "git fetch origin main 실패 — " + (f.stderr.strip().splitlines() or ["원인 미상"])[-1])
    remote = _g(repo, "rev-parse", "--verify", "FETCH_HEAD^{commit}")
    old = _g(repo, "rev-parse", "--verify", "refs/heads/main")
    if not remote or not old:
        raise Stop(3, "BLOCKED", "원격 main 또는 로컬 main 을 확인할 수 없음")
    res.update(base=remote, old_main=old)
    if old != remote and G._git(repo, "merge-base", "--is-ancestor", old, remote, isolated=True) is None:
        ahead = _lines(_g(repo, "rev-list", f"{remote}..{old}"))
        raise Stop(3, "BLOCKED", f"로컬 main 이 원격 main 보다 앞섬·갈라짐 (안 올린 커밋 {len(ahead)}개) — 먼저 push 또는 정리",
                   unpushed=[c[:12] for c in ahead[:10]])

    tmpdir = tempfile.mkdtemp(prefix="doc-publish-")
    idx = str(Path(tmpdir) / "index")
    try:
        if _g(repo, "read-tree", remote, index=idx) is None:
            raise Stop(3, "BLOCKED", "임시 인덱스에 원격 main 트리를 읽지 못함")
        a = _run(repo, "add", "-A", "--", *norm, index=idx)
        if a.returncode != 0:
            raise Stop(2, "REJECTED", "git add 실패 — " + (a.stderr.strip().splitlines() or ["원인 미상"])[-1])
        changed = _lines(_g(repo, "diff", "--cached", "--name-only", remote, index=idx))
        res["published"] = changed
        if not changed:
            res.update(status="NOOP", reason="원격 main 과 차이 없음 — 게시할 변경 없음")
            return res
        bad = [f"{p}: {r}" for p in changed if (r := doc_path_reason(p))]
        if bad:
            raise Stop(2, "REJECTED", "실제 바뀐 경로에 문서가 아닌 것 — " + " · ".join(bad))

        # 5. 원격 변경 덮어쓰기·옛 판 되돌림
        remote_changed = set(_lines(_g(repo, "diff", "--name-only", old, remote))) if old != remote else set()
        clobber = sorted(set(changed) & remote_changed)
        if clobber:
            raise Stop(2, "REJECTED", "원격에서 바뀐 경로를 로컬 옛 판 기반으로 덮음 — 먼저 원격 판을 받아 합친 뒤 게시: "
                       + " · ".join(clobber[:5]))
        recent = set(_lines(_g(repo, "log", "-20", "--name-only", "--format=", remote)))
        reverts = []
        for p in changed:
            if p not in recent:
                continue
            last = _g(repo, "log", "-1", "--format=%H", remote, "--", p)
            if not last or _g(repo, "rev-parse", "-q", "--verify", last + "^") is None:
                continue
            before = _g(repo, "rev-parse", "-q", "--verify", f"{last}^:{p}") or ""
            now = _g(repo, "rev-parse", "-q", "--verify", ":" + p, index=idx) or ""
            if before == now:
                reverts.append(f"{p} ({last[:8]} 이전 판)")
        if reverts:
            raise Stop(2, "REJECTED", "최근 커밋 변경을 옛 판으로 되돌림 (pre-commit 8번 기준) — " + " · ".join(reverts[:5]))

        # 6. REPORT-SYNC (훅 0번 정본을 임시 인덱스로 직접 호출)
        if any(re.fullmatch(r"\.ai-collab/(reports/[^/]+\.md|state\.json)", p) for p in changed):
            script = HERE / "ai-collab-report.py"
            if not script.is_file():
                raise Stop(3, "BLOCKED", "보고서·state 게시인데 REPORT-SYNC 검사기(ai-collab-report.py)가 없음 — 확인 불가")
            env = G._clean_env()
            env.update(GIT_INDEX_FILE=idx, CLAUDE_PROJECT_DIR=str(repo))
            r = subprocess.run([sys.executable, "-X", "utf8", str(script), "report-sync-check"], cwd=str(repo), env=env,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                               stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode != 0:
                raise Stop(2, "REJECTED", "REPORT-SYNC 불일치 — " + (r.stderr.strip() or r.stdout.strip() or f"rc {r.returncode}"))

        # 7. 승인어 원문
        hashes = approval_hashes(HERE.parents[1])
        leaked = [p for p in changed if text_leaks(_added_text(repo, remote, p, idx), hashes)]
        if leaked:
            raise Stop(2, "REJECTED", "승인어 원문이 든 파일 (낱말은 출력하지 않음): " + " · ".join(leaked))
        if text_leaks(message, hashes):
            raise Stop(2, "REJECTED", "커밋 메시지에 승인어 원문이 있음 (낱말은 출력하지 않음)")
        secret_check(repo, changed, tmpdir, message, idx)

        tree = _g(repo, "write-tree", index=idx)
        if not tree:
            raise Stop(3, "BLOCKED", "write-tree 실패")
        res["tree"] = tree
        if dry_run:
            res.update(status="DRY_RUN", reason="검사 통과 · ref·인덱스·작업 폴더 변경 없음")
            return res
        msgf = Path(tmpdir) / "msg.txt"
        msgf.write_bytes(normalize_message(message).encode("utf-8"))
        new = _g(repo, "commit-tree", tree, "-p", remote, "-F", str(msgf))
        if not new:
            raise Stop(3, "BLOCKED", "commit-tree 실패")
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    u = _run(repo, "update-ref", "-m", "doc-publish", "refs/heads/main", new, old)
    if u.returncode != 0:
        raise Stop(3, "BLOCKED", "update-ref 실패(그 사이 main 이 바뀜?) — " + u.stderr.strip(), new_commit=new)
    res["new_commit"] = new

    # 9. 기본 인덱스·작업 폴더 정리 (HEAD = new)
    moved = _lines(_g(repo, "diff", "--name-only", old, new))
    pub = set(changed)
    reset, kept, synced, stale = [], [], [], []
    for p in moved:
        old_blob = _g(repo, "rev-parse", "-q", "--verify", f"{old}:{p}") or ""
        idx_blob = _g(repo, "rev-parse", "-q", "--verify", ":" + p) or ""
        if p not in pub and idx_blob != old_blob and doc_path_reason(p):
            kept.append(p)                  # 비문서 경로에 다른 스테이징이 있음 = 남의 코드 스테이징 → 건드리지 않음
            continue
        reset.append(p)
        if p in pub:
            continue
        wt = repo / p
        wt_blob = (_g(repo, "hash-object", "--", p) or "") if wt.is_file() else ""
        if wt_blob == old_blob:             # 로컬 파일이 옛 판 그대로 → 새 판으로 (아니면 로컬 편집 보존 · 보고)
            synced.append(p)
        else:
            stale.append(p)
    for i in range(0, len(reset), 100):
        if _run(repo, "reset", "-q", "--", *reset[i:i + 100]).returncode not in (0, 1):
            raise Stop(3, "BLOCKED", "기본 인덱스 reset 실패 — 직접: git reset -q -- <경로>", new_commit=new)
    for p in synced:
        if _g(repo, "cat-file", "-e", f"{new}:{p}") is not None:
            _run(repo, "checkout", new, "--", p)
        else:
            try:
                (repo / p).unlink()
            except OSError:
                stale.append(p)
    res.update(status="PUBLISHED", reset_paths=reset, index_kept=kept, worktree_synced=synced,
               worktree_stale=stale, next=PUSH_CMD)
    return res


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="게이트 중 문서 게시 (origin/main 기준 · 문서만 · push 는 안내만)")
    ap.add_argument("paths", nargs="+")
    ap.add_argument("-m", "--message", required=True)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    top = G._git(Path.cwd(), "rev-parse", "--show-toplevel", isolated=True)
    if not top:
        print(json.dumps({"status": "BLOCKED", "reason": "git 저장소 안에서 실행해야 함"}, ensure_ascii=False))
        return 3
    repo = Path(top.strip())
    try:
        res = publish(repo, a.paths, a.message, a.dry_run)
    except Stop as e:
        print(json.dumps({"status": e.status, "reason": e.reason, **e.extra}, ensure_ascii=False))
        return e.rc
    except subprocess.TimeoutExpired as e:
        print(json.dumps({"status": "BLOCKED", "reason": f"시간 초과: {e.cmd}"}, ensure_ascii=False))
        return 3
    print(json.dumps(res, ensure_ascii=False))
    if res.get("status") == "PUBLISHED":
        print(PUSH_CMD)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
