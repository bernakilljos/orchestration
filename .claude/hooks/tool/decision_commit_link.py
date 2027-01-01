"""PostToolUse Bash·PowerShell — 커밋 시점 결정 자동 연결 (12-19 R375 7eeb42a1 잔여 «커밋 시점 자동 연결 · 장기 누락률»).

`git commit` 이 성공한 직후 같은 세션의 가장 최근 결정(log-decision · replay_json.session_id)에 HEAD SHA 를
log-decision.link_result 로 연결한다 (write-once 계약 그대로 · 이미 연결된 결정은 link_result 가 판정).
연결 못 한 경우(세션 ID 없음·결정 없음·HEAD 조회 실패·새 커밋 아님·이미 연결됨)는 사유를
<결정 DB 폴더>/decision-commit-link.jsonl 에 한 줄씩 남긴다 → 누락률 = 연결 안 된 줄 / 전체 줄 (summary()).
출력에 커밋 SHA 가 없으면(-q 등) 명령 전 HEAD(commit_head_before 훅 기록)와 달라진 것이 확인될 때만 연결 · 모르면 누락.
비차단: 어떤 실패도 도구 흐름을 막지 않는다 (항상 None) · 명령에 git·commit 글자가 없으면 즉시 통과.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

from _common import load_script, msys_to_win, tool_input, tool_name

LOG_NAME = "decision-commit-link.jsonl"
BEFORE_NAME = "commit-head-before.jsonl"
LOG_MAX_BYTES = 1024 * 1024
GIT_TIMEOUT_SEC = 3
FRESH_SEC = 300          # 출력에서 커밋 SHA 를 못 읽었을 때만: HEAD 커밋 시각이 이 안이면 방금 만든 커밋으로 본다
CREATE_NO_WINDOW = 0x08000000
# git [전역 옵션] commit — commit-tree·commit-graph 는 제외
_COMMIT_RX = re.compile(r"(?:^|[\s;&|(])git(?:\.exe)?(?:\s+-[cC]\s+\S+|\s+--[\w-]+(?:=\S+)?)*\s+commit(?![\w-])")
_DRY_RX = re.compile(r"\s--dry-run\b")
# git commit 표준 출력 첫 줄: "[브랜치 (root-commit) abc1234] 제목"
_OUT_SHA_RX = re.compile(r"^\[[^\]\n]*?\s([0-9a-f]{7,40})\]", re.M)


# 따옴표 글·주석·PowerShell here-string — 왼쪽부터 한 번에 읽어 주석 속 아포스트로피가 다음 명령을 삼키지 않게 한다
_TEXT_FMT = r"""(?<![^\s;&|(])\#[^\n]*|@'\r?\n.*?\n'@|@"\r?\n.*?\n"@|"(?:[^"ESC]|ESC.)*"|'[^']*'|ESC[^\r\n]"""
_TEXT_RX = re.compile(_TEXT_FMT.replace("ESC", r"\\"), re.S)
_TEXT_PS_RX = re.compile("<#.*?#>|" + _TEXT_FMT.replace("ESC", "`"), re.S)
# 따옴표 안을 명령으로 실행하는 호출
_RUNS_TEXT_RX = re.compile(r"(?:^|[\s;&|(/])(?:bash|sh|zsh|dash|powershell|pwsh|cmd)(?:\.exe)?\s[^;&|\n]*?\s?(?:-\w*c|-Command|//?c)\s|\b(?:eval|iex|Invoke-Expression)\b", re.I)


def _views(cmd: str, powershell: bool = False):
    """(heredoc 본문을 뺀 명령, 같은 길이로 따옴표 글을 가린 명령) — 글 속 «git commit» 을 커밋으로 세지 않는다.
    heredoc 처리는 block_file_deletion 정본(셸이 받는 본문은 명령으로 남김) · "$(…)" 안은 실행되므로 남긴다."""
    if "<<" in cmd and not powershell:
        spec = importlib.util.spec_from_file_location("tool_bfd_shared", str(Path(__file__).with_name("block_file_deletion.py")))
        bfd = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(bfd)
        cmd = bfd._strip_heredocs(cmd)
    masked = (_TEXT_PS_RX if powershell else _TEXT_RX).sub(
        lambda m: m.group(0) if m.group(0)[0] == '"' and "$(" in m.group(0) else "Q" * len(m.group(0)), cmd)
    return cmd, re.sub(r"[\\`]\r?\n", lambda m: " " * len(m.group(0)), masked)      # 줄 잇기


def is_commit_command(cmd: str, powershell: bool = False) -> bool:
    if "commit" not in cmd or "git" not in cmd:
        return False
    text, masked = _views(cmd, powershell)
    if not _COMMIT_RX.search(masked):
        if not _RUNS_TEXT_RX.search(masked):
            return False
        masked = re.sub(r"[\"']", " ", text)
    return any(not _DRY_RX.search(re.split(r"[;&|\n]", masked[m.end():], maxsplit=1)[0]) for m in _COMMIT_RX.finditer(masked))


def _repo_key(repo: str) -> str:
    """전후 기록이 같은 저장소인지 비교하는 값 — 경로 정본(lib/paths.canon)."""
    import sys
    lib = str(Path(__file__).resolve().parents[2] / "scripts" / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import paths
    return paths.canon(repo)


def _repo_dir(cmd: str, cwd: str, powershell: bool = False) -> str:
    """git -C <경로> 또는 맨 앞 cd <경로> (pushd·Set-Location·Push-Location·sl 포함 · 구분은 && ; 줄바꿈) 가 있으면 그 폴더 (상대 경로는 cwd 기준) · 없으면 cwd."""
    text, masked = _views(cmd, powershell)
    c = _COMMIT_RX.search(masked)       # 커밋 명령 자신의 -C 만 (메시지 글·앞 명령의 -C 는 아님)
    if c:
        m = re.search(r"\s-C\s+(\S+)", c.group(0))
        target = text[c.start() + m.start(1):c.start() + m.end(1)] if m else None
    else:
        m = re.search(r"\bgit\s+-C\s+(\"[^\"]+\"|'[^']+'|\S+)", cmd)
        target = m.group(1) if m else None
    if not target:
        m = re.match(r"\s*(?:cd|pushd|(?i:Set-Location|Push-Location|sl))(?:\s+-(?i:LiteralPath|Path))?\s+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)[ \t]*(?:&&|;|\r?\n)", cmd)
        if m:
            target = m.group(1)
    if not target:
        return cwd
    try:
        target = target.strip("\"'") if powershell else shlex.split(target)[0]   # PowerShell 의 \ 는 이스케이프가 아니다
    except ValueError:
        target = target.strip("\"'")
    p = Path(msys_to_win(target))   # 12-25 7eeb42a1: `cd /c/...` 가 C:\c\... 로 붙어 HEAD 조회 실패하던 누락 159건
    return str(p if p.is_absolute() else Path(cwd) / p)


def _git_head(repo: str):
    """(sha, 커밋 시각 epoch) | (None, 사유)."""
    kw = {"creationflags": CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        cp = subprocess.run(["git", "-C", repo, "log", "-1", "--format=%H %ct"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_SEC, stdin=subprocess.DEVNULL, **kw)
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"git 실행 실패 {type(e).__name__}"
    parts = (cp.stdout or "").split()
    if cp.returncode != 0 or len(parts) != 2 or not re.fullmatch(r"[0-9a-f]{40}", parts[0]) or not parts[1].isdigit():
        return None, f"git rc={cp.returncode} {(cp.stderr or '').strip()[:120]}"
    return parts[0], int(parts[1])


def _response_text(payload: dict) -> str:
    resp = payload.get("tool_response")
    if isinstance(resp, str):
        return resp
    if isinstance(resp, dict):
        return "\n".join(str(resp.get(k) or "") for k in ("stdout", "output"))
    return ""


def _append(log_path: Path, row: dict) -> None:
    try:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        if log_path.exists() and log_path.stat().st_size > LOG_MAX_BYTES:
            os.replace(log_path, str(log_path) + ".1")
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def _seen_sha(log_path: Path, sha: str, tail_bytes: int = 256 * 1024) -> bool:
    """기록 끝부분(최근 줄)에 같은 HEAD SHA 가 이미 있는가 — 출력에 SHA 가 없을 때 «새 커밋» 판정 보조 · 못 읽으면 False(종전 동작)."""
    try:
        with open(log_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - tail_bytes))
            tail = f.read().decode("utf-8", errors="replace")
    except OSError:
        return False
    return f'"sha": "{sha}"' in tail


def _target(payload: dict) -> str:
    ti = payload.get("tool_input") if isinstance(payload.get("tool_input"), dict) else {}
    cwd = str(payload.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    return _repo_dir(str(ti.get("command") or ""), cwd, payload.get("tool_name") == "PowerShell")


def remember_before(payload: dict, ld) -> None:
    """명령 전 HEAD 1줄 기록 (commit_head_before 훅) · 커밋 0개 저장소 = "" · 조회 실패·도구 ID 없음 = 기록 안 함(= 모름)."""
    tid = payload.get("tool_use_id")
    if not (isinstance(tid, str) and tid):
        return
    repo = _target(payload)
    head, why = _git_head(repo)
    if head is None:
        if "any commits yet" not in str(why):
            return
        head = ""
    _append(Path(ld.DB_PATH).parent / BEFORE_NAME,
            {"at": round(time.time(), 3), "tool_use_id": tid, "repo": _repo_key(repo), "head": head})


def _before_head(log_path: Path, tid, repo: str, tail_bytes: int = 256 * 1024):
    """이 도구 호출의 명령 전 HEAD ("" = 커밋 없던 저장소) · 기록 없음·다른 저장소 = None (모름)."""
    if not (isinstance(tid, str) and tid):
        return None
    try:
        with open(log_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - tail_bytes))
            lines = f.read().decode("utf-8", errors="replace").splitlines()
    except OSError:
        return None
    for ln in reversed(lines):
        if tid not in ln:
            continue
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if isinstance(r, dict) and r.get("tool_use_id") == tid:
            return r.get("head") if r.get("repo") == _repo_key(repo) and isinstance(r.get("head"), str) else None
    return None


def _last_move_is_commit(repo: str) -> bool:
    """HEAD 를 마지막으로 옮긴 동작이 commit 인가 (reflog) — «pull 뒤 커밋 실패» 처럼 다른 명령이 옮긴 HEAD 는 연결하지 않음."""
    kw = {"creationflags": CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        cp = subprocess.run(["git", "-C", repo, "reflog", "-1", "--format=%gs", "HEAD"], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_SEC, stdin=subprocess.DEVNULL, **kw)
    except (OSError, subprocess.SubprocessError):
        return False
    return cp.returncode == 0 and (cp.stdout or "").startswith("commit")


def _subject_in_command(repo: str, sha: str, cmd: str) -> bool:
    """HEAD 커밋 제목이 이 명령 안에 있는가 — 내 커밋이 실패하는 사이 다른 세션이 만든 커밋을 구분 (-F·-C·편집기 = 확인 불가 → 누락)."""
    kw = {"creationflags": CREATE_NO_WINDOW} if os.name == "nt" else {}
    try:
        cp = subprocess.run(["git", "-C", repo, "log", "-1", "--format=%s", sha], capture_output=True, text=True,
                            encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT_SEC, stdin=subprocess.DEVNULL, **kw)
    except (OSError, subprocess.SubprocessError):
        return False
    subj = " ".join((cp.stdout or "").split())
    return cp.returncode == 0 and bool(subj) and subj in " ".join(cmd.split())


def handle(payload: dict, ld) -> dict:
    """판정 1건 → 기록 행 (테스트·run 공용). ld = log-decision 모듈 (DB 위치는 ld.DB_PATH)."""
    sid = payload.get("session_id")
    sid = sid if isinstance(sid, str) else ""
    repo = _target(payload)
    row = {"at": round(time.time(), 3), "session_id": sid or None, "tool_use_id": payload.get("tool_use_id") or None,
           "outcome": "", "reason": "", "decision_id": None, "sha": None}
    out_sha = (_OUT_SHA_RX.search(_response_text(payload)) or [None, None])[1]
    head, ct = _git_head(repo)
    if head is None:
        row.update(outcome="missed", reason="head_fail", detail=ct)
        return row
    row["sha"] = head
    if out_sha:
        if not head.startswith(out_sha):
            row.update(outcome="missed", reason="head_mismatch", detail=f"출력 {out_sha} ≠ HEAD (다른 저장소·후속 명령 추정)")
            return row
    elif time.time() - ct > FRESH_SEC:
        row.update(outcome="missed", reason="not_new_commit", detail="출력에 커밋 SHA 없음 · HEAD 커밋이 오래됨 (커밋 실패·변경 없음 추정)")
        return row
    elif _seen_sha(Path(ld.DB_PATH).parent / LOG_NAME, head):
        # 리뷰 3b4e4a5c: 출력에 SHA 없는 실패 커밋이 300초 안의 기존 HEAD 를 새 결정에 잘못 연결하던 것 → 이미 관측한 HEAD = 새 커밋 아님
        row.update(outcome="missed", reason="not_new_commit", detail="출력에 커밋 SHA 없음 · HEAD 가 앞서 관측한 커밋과 같음 (커밋 실패·변경 없음 추정)")
        return row
    elif (before := _before_head(Path(ld.DB_PATH).parent / BEFORE_NAME, payload.get("tool_use_id"), repo)) is None:
        # 12-28 7eeb42a1: 다른 세션이 300초 안에 만든(훅 기록 없는) 커밋을 실패한 커밋의 결과로 연결하던 것 → 전후 변화 확인 필수
        row.update(outcome="missed", reason="before_unknown", detail="출력에 커밋 SHA 없음 · 명령 전 HEAD 기록 없음")
        return row
    elif before == head or not _last_move_is_commit(repo):
        row.update(outcome="missed", reason="not_new_commit", detail="출력에 커밋 SHA 없음 · 명령 전후 HEAD 가 같거나 커밋이 아닌 동작이 옮김")
        return row
    elif not _subject_in_command(repo, head, str((payload.get("tool_input") or {}).get("command") or "")):
        row.update(outcome="missed", reason="message_unconfirmed", detail="출력에 커밋 SHA 없음 · HEAD 커밋 제목이 이 명령에 없음 (다른 세션 커밋 추정)")
        return row
    if not sid:
        row.update(outcome="missed", reason="no_session")
        return row
    found = ld.latest_for_session(sid, db_path=ld.DB_PATH)
    if not found.get("ok"):
        row.update(outcome="missed", reason=found.get("reason") or "no_decision")
        return row
    row["decision_id"] = found["decision_id"]
    res = ld.link_result(found["decision_id"], result_sha=head, db_path=ld.DB_PATH)
    if res.get("ok") and res.get("linked"):
        row.update(outcome="linked", reason="")
    elif res.get("ok"):
        row.update(outcome="already_linked", reason="same_sha")
    elif res.get("existing"):
        row.update(outcome="already_linked", reason="other_sha", existing=res["existing"].get("result_sha"))
    else:
        row.update(outcome="missed", reason="link_error", detail=str(res.get("reason") or "")[:200])
    return row


def summary(log_path) -> dict:
    """누락률 계산 — 커밋 관측 수 · 연결 · 이미 연결(같은 결정의 추가 커밋) · 누락(사유별)."""
    out = {"commits": 0, "linked": 0, "already_linked": 0, "missed": 0, "by_reason": {}, "miss_rate": None}
    try:
        lines = Path(log_path).read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for ln in lines:
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(r, dict):
            continue
        out["commits"] += 1
        o = r.get("outcome")
        if o in ("linked", "already_linked", "missed"):
            out[o] += 1
        if o == "missed":
            out["by_reason"][r.get("reason") or "?"] = out["by_reason"].get(r.get("reason") or "?", 0) + 1
    if out["commits"]:
        out["miss_rate"] = round(out["missed"] / out["commits"], 4)
    return out


def run(ctx):
    try:
        if tool_name(ctx) not in ("Bash", "PowerShell"):   # 2027-01-01: PowerShell 로 한 커밋은 연결도 누락 기록도 없었다
            return None
        if not is_commit_command(str(tool_input(ctx).get("command") or ""), tool_name(ctx) == "PowerShell"):
            return None
        ld = load_script("log-decision")
        if ld is None:
            return None
        try:
            row = handle(ctx.payload, ld)
        except Exception as e:  # noqa: BLE001 — 판정 중 예외도 누락 사유로 남긴다 (조용히 빠지면 누락률이 낮게 잡힘)
            row = {"at": round(time.time(), 3), "session_id": ctx.payload.get("session_id") or None, "outcome": "missed",
                   "reason": "hook_error", "detail": f"{type(e).__name__}: {e}"[:200], "decision_id": None, "sha": None}
        _append(Path(ld.DB_PATH).parent / LOG_NAME, row)
    except Exception:  # noqa: BLE001 — 기록 실패로 작업을 막지 않는다
        pass
    return None
