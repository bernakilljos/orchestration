"""inject-compact-reminder.sh 이식 — 토큰 사용률 60%+ 시 /clear·compact 안내 주입.

마지막 assistant usage 를 세션 jsonl 끝에서부터 역방향으로 읽는다 (121MB 급 파일도 즉시).
git 은 사용률 75%+ 에서 _safe_to_clear 판정할 때만 호출 (원본과 동일하게 게이트).
"""
from __future__ import annotations

import glob
import json
import os
import re


def _child_creationflags() -> int:
    """R791 Q01: 자식 창 숨김 정본(_common.child_creationflags) — 콘솔 있으면 0(물려받음) · 없으면 CREATE_NO_WINDOW · 헬퍼 실패 = 숨김."""
    try:
        from _common import child_creationflags
        return child_creationflags(1)
    except Exception:  # noqa: BLE001
        return 0x08000000 if os.name == "nt" else 0


def run(ctx):
    root = str(ctx.root)
    if not os.path.isdir(os.path.join(root, "plugins")):
        return None

    home = os.path.expanduser("~")
    cwd = os.environ.get("CLAUDE_PROJECT_DIR", os.getcwd())
    safe = re.sub(r"[^a-zA-Z0-9]", "-", cwd)
    proj = os.path.join(home, ".claude", "projects", safe)
    if not os.path.isdir(proj):
        return None
    # 2026-09-19: stdin 의 transcript_path 가 정본 (mtime 최신 jsonl 추정은 동시 세션에서 틀림)
    own = ctx.payload.get("transcript_path") or ""
    if own and isinstance(own, str) and os.path.isfile(own):
        jsonls = [own]
    else:
        jsonls = sorted(glob.glob(os.path.join(proj, "*.jsonl")), key=os.path.getmtime, reverse=True)
    if not jsonls:
        return None
    last_usage = None
    model_id = ""
    # 처음부터 끝까지 읽으면 세션 jsonl(121MB 실측)에서 10초+ -> 끝에서부터 256KB 씩 거꾸로
    try:
        with open(jsonls[0], "rb") as f:
            f.seek(0, 2)
            pos = f.tell()
            tail = b""
            while pos > 0 and last_usage is None:
                step = min(262144, pos)
                pos -= step
                f.seek(pos)
                buf = f.read(step) + tail
                lines = buf.split(b"\n")
                tail = lines[0] if pos > 0 else b""  # 잘린 첫 줄은 다음 블록과 이어 붙임
                for raw in reversed(lines[1:] if pos > 0 else lines):
                    if b'"assistant"' not in raw:
                        continue
                    try:
                        rec = json.loads(raw.decode("utf-8", errors="replace"))
                    except Exception:
                        continue
                    if rec.get("type") == "assistant":
                        msg = rec.get("message") or {}
                        u = msg.get("usage") or {}
                        # 전부 0 인 usage(한도 초과 안내 등) 는 건너뛰고 직전 실제 응답을 쓴다
                        if ((u.get("input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
                                + (u.get("cache_creation_input_tokens") or 0)) > 0:
                            last_usage = u
                            model_id = msg.get("model") or ""
                            break
    except Exception:
        return None

    if not last_usage:
        return None

    tokens = int(
        (last_usage.get("input_tokens") or 0)
        + (last_usage.get("cache_read_input_tokens") or 0)
        + (last_usage.get("cache_creation_input_tokens") or 0)
    )

    # 상한 - 정본은 statusline_context.py 가 기록한 .claude/state/context-limit.json
    limit = None
    try:
        with open(os.path.join(cwd, ".claude", "state", "context-limit.json"), encoding="utf-8") as f:
            limit = int(json.load(f).get("limit") or 0) or None
    except Exception:
        pass  # noqa: BLE001
    if not limit:
        limit = 1_000_000 if ("[1m]" in (model_id or "") or tokens > 200_000) else 200_000
    pct = tokens / limit * 100

    # R364 (2026-11-23): 60% 넘으면 매 프롬프트 같은 경고를 반복 주입 → 구간(60·75·90)이 바뀔 때만 (세션별 기록)
    band = 90 if pct >= 90 else 75 if pct >= 75 else 60 if pct >= 60 else 0
    sid = re.sub(r"[^A-Za-z0-9_-]", "", str(ctx.payload.get("session_id") or "nosession"))[:64] or "nosession"
    bfile = os.path.join(cwd, ".claude", "state", "compact-band.d", sid + ".txt")
    try:
        with open(bfile, encoding="utf-8") as f:
            prev = int(f.read().strip() or -1)
    except (OSError, ValueError):
        prev = -1
    if band == prev and band:
        return None

    def _seen():                       # 구간 기록은 안내를 다 만든 뒤에 — 판정이 훅 제한 시간에 잘리면 다음 프롬프트가 다시 안내한다
        if band == prev or getattr(ctx, "dropped", False):      # 디스패처가 시간 초과로 결과를 버린 뒤면 안내가 나가지 않았다
            return
        try:
            os.makedirs(os.path.dirname(bfile), exist_ok=True)
            with open(bfile, "w", encoding="utf-8") as f:
                f.write(str(band))
        except OSError:
            pass

    RED = "\033[1;31m"
    YEL = "\033[1;33m"
    RST = "\033[0m"

    if pct >= 75:
        ok, why = _safe_to_clear(cwd)
        _seen()
        if ok is True:
            verdict = f"지금 /clear 해도 안전 ({why}) - 0초에 비워지고 새 세션이 최근 24h 작업 자동 복구. 인계 저장(next-actions.md)까지 확인했을 때만 권한다."
        elif ok is False:
            verdict = f"지금은 /clear 보류 - {why}. 커밋 먼저."
        else:
            verdict = f"/clear 안전 판정 불가 ({why})."
        if pct >= 90:
            return f"{RED}[!!] 토큰 {pct:.0f}% ({tokens:,}/{limit:,}) - ★남은 작업이 있으면 사용자에게 compact·/clear 를 요청하지 말고 그대로 계속한다 ({_auto_compact()} 는 작업을 이어 가지만, 사용자가 직접 compact·clear 하면 다음 메시지까지 멈춘다). 작업이 다 끝났을 때만 안내: {verdict}{RST}\n"
        return f"{YEL}[!] 토큰 {pct:.0f}% ({tokens:,}/{limit:,}) - ★남은 작업이 있으면 사용자에게 compact·/clear 를 요청하지 말고 그대로 계속한다 ({_auto_compact()} 는 작업을 이어 가지만, 사용자가 직접 compact·clear 하면 다음 메시지까지 멈춘다). 작업이 다 끝났을 때만 안내: {verdict}{RST}\n"
    _seen()
    if pct >= 60:
        return f"[i] 토큰 {pct:.0f}% - 큰 파일 read 자제. 남은 작업은 그대로 계속 (compact 를 사용자에게 미루지 않는다).\n"
    return None


def _auto_compact() -> str:
    """안내에 적을 자동 compact 기준 — 실제 적용값(CLAUDE_AUTOCOMPACT_PCT_OVERRIDE)이 있을 때만 숫자를 적는다.
    12-30 R799: 설정은 80 인데 안내는 97% 로 고정돼 있었다. 값이 없으면 기본값을 짐작해 적지 않는다."""
    v = (os.environ.get("CLAUDE_AUTOCOMPACT_PCT_OVERRIDE") or "").strip()
    return f"{int(v)}% 자동 compact" if re.fullmatch(r"[0-9]{1,3}", v) and 1 <= int(v) <= 100 else "자동 compact"


def _safe_to_clear(root):
    """/clear 안전 판정 — 결과를 60초 재사용 (2026-10-12: ICM 처럼 하위 저장소가 여럿이면 매 프롬프트 git 이 1.8~3초)."""
    import json as _json
    import time as _time

    cache = os.path.join(root, ".claude", "state", "clear-safe-cache.json")
    try:
        with open(cache, encoding="utf-8") as f:
            c = _json.load(f)
        if _time.time() - c.get("ts", 0) < 60:
            return (c.get("ok"), c.get("why", ""))
    except Exception:
        pass  # noqa: BLE001
    ok, why = _safe_to_clear_git(root)
    try:
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        with open(cache, "w", encoding="utf-8") as f:
            _json.dump({"ts": _time.time(), "ok": ok, "why": why}, f, ensure_ascii=False)
    except Exception:
        pass  # noqa: BLE001
    return (ok, why)


def _budget_run(end):
    """vcs_capability._run 과 같은 계약(성공 = 출력 · 실패 = None) · 남은 시간까지만."""
    import subprocess
    import time

    def run(args, cwd, timeout=None, meta=None):
        left = end - time.monotonic()
        if left <= 0:
            return None
        try:
            r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=left,
                               stdin=subprocess.DEVNULL, creationflags=_child_creationflags())
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout if r.returncode == 0 else None
    return run


def _safe_to_clear_git(root, budget=4.0):
    """/clear 안전 판정 — 추적 중 파일의 미커밋 변경이 하나라도 있으면 보류(False) · 못 본 곳이 있으면 모름(None) · 전부 보고 없을 때만 안전(True).
    75%+ 일 때만 호출 (git·svn 사용) · 시간 예산은 훅 1개 제한(prompt-dispatch HOOK_TIMEOUT_SEC 6초)보다 짧게 · 형상관리 조회도 예산 안에서."""
    import importlib.util as ilu
    import subprocess
    import time

    end = time.monotonic() + budget
    reasons, unknown, seen = [], [], []
    det, vc = {}, None
    try:
        lib = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "scripts", "lib", "vcs_capability.py")
        spec = ilu.spec_from_file_location("_icr_vcs", lib)
        vc = ilu.module_from_spec(spec)
        spec.loader.exec_module(vc)
        vc._run = _budget_run(end)     # 원래 실행은 시간 초과 때 3배로 한 번 더 기다린다 → 여기서는 남은 예산만
        det = vc.detect(root)
        if det["kind"] == "unknown" or det.get("unobserved"):
            unknown.append("형상관리 확인 실패")
    except Exception as e:  # noqa: BLE001 — 안내 문구용 판정 · 모르면 모른다고
        unknown.append("형상관리 확인 실패 (%s)" % type(e).__name__)
    roots = det.get("roots") or {}

    #   worktree·하위 모듈의 .git 은 폴더가 아니라 파일이다 — 폴더만 찾으면 저장소 0개 = «미커밋 0» 이 됐다
    #   바로 아래의 별도 저장소는 바깥 저장소의 상태에 «?? 폴더/» 로만 나와 그 안의 수정이 보이지 않는다 → 바깥이 git 이어도 함께 본다
    repos = [root] if os.path.exists(os.path.join(root, ".git")) or roots.get("git") else []
    try:
        repos += [os.path.join(root, d) for d in sorted(os.listdir(root)) if os.path.exists(os.path.join(root, d, ".git"))]
    except OSError:
        unknown.append("폴더 목록 확인 실패")
    for n, repo in enumerate(repos):
        left = end - time.monotonic()
        if left <= 0:                  # 개수로 자르면 뒤쪽 저장소의 수정이 조용히 빠졌다 → 시간으로 자르고 못 본 수를 알린다
            unknown.append("저장소 %d개 시간 안에 확인 못 함" % (len(repos) - n))
            break
        try:
            r = subprocess.run(["git", "--no-optional-locks", "-C", repo, "status", "--porcelain"],
                               capture_output=True, text=True, timeout=min(8, max(left, 0.5)), encoding="utf-8", errors="replace",
                               creationflags=_child_creationflags())
        except Exception:  # noqa: BLE001
            r = None
        if r is None or r.returncode:  # 저장소 손상·소유자 불일치 등: 빈 출력은 «미커밋 0» 이 아니라 모름 (나머지 저장소는 계속 본다)
            unknown.append("git 확인 실패 (%s)" % os.path.basename(repo))
            continue
        seen.append("미커밋 0")
        lost = [x[3:].strip().strip('"') for x in (r.stdout or "").splitlines() if len(x) > 3 and x[:2] != "??"]
        lost = [q for q in lost if not q.startswith(("docs/deploy-history/",))]  # hook 자동 기록은 제외
        if lost:
            head = ", ".join(lost[:3]) + (f" 외 {len(lost) - 3}" if len(lost) > 3 else "")
            reasons.append(f"{os.path.basename(repo)} 미커밋 {len(lost)}건({head})")

    #   SVN: 아래 폴더에 git 저장소가 있어도 바깥 작업본을 본다 · 이 폴더가 git 저장소 안이고 SVN 이 그보다 위면 남의 작업본이라 뺀다
    wcs = [(root, det)] if roots.get("svn") and not (roots.get("git") and len(roots["svn"]) < len(roots["git"])) else []
    if vc is not None:                 # 바로 아래 폴더의 별도 SVN 작업본 (바깥도 SVN 이어도 따로 받은 작업본은 바깥 상태에 나오지 않는다)
        try:
            wcs += [(os.path.join(root, d), None) for d in sorted(os.listdir(root)) if os.path.exists(os.path.join(root, d, ".svn"))]
        except OSError:
            unknown.append("폴더 목록 확인 실패")
    for wc, d in wcs:
        try:
            mod = vc.svn_modified(d or vc.detect(wc), uncommitted=True)   # 삭제·충돌만 있어도 «미커밋 0» 이 아니다
        except Exception:  # noqa: BLE001
            mod = None
        name = "" if d else " " + os.path.basename(wc)
        if mod is None:
            unknown.append("svn 확인 실패" + name)
        else:
            seen.append("SVN 미커밋 0")
            if mod:
                reasons.append("SVN%s 미커밋 %d건(%s)" % (name, len(mod), ", ".join(mod[:3])))
    if reasons:
        return (False, " · ".join(reasons))
    if unknown:
        return (None, " · ".join(unknown[:3]))
    if not seen:
        return (None, "형상관리 없음 — 커밋 여부로 판정할 수 없음")
    return (True, " · ".join(dict.fromkeys(seen)))
