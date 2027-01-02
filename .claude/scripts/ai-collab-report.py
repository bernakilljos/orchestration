#!/usr/bin/env python3
"""ai-collab-report — Claude CLI ↔ ChatGPT GitHub 협업 (.ai-collab/) 보고서·요청 처리 (R325·R326 · 상주 X · 훅 X).

명령:
  report <요청ID> [--base <커밋>] [--status PASS|PARTIAL|BLOCKED] [--head <커밋> --reason <근거>]   커밋 직후 실행 → reports/<요청ID>.md + state.json 갱신
        (--head: 메시지에 요청 ID 를 빠뜨린 후속 수정 커밋을 기준 SHA 로 · base..tip 안 · 게시 전용 아님 · 자동 선택보다 최신만 ·
         --reason 8자 이상 필수 → state head_override_reason · 보고서 머리 head_override 줄 (R354 18차))
  report-body <요청ID>                                               보고서 끝에 절만 덧붙였을 때 state report_blob 만 갱신 (head·상태 그대로 · 재생성 X · 12-23)
  truth-check <요청ID|경로>...                                      보고 진실 게이트 (R371 C1 · 설치·삭제·회귀·head 주장 vs 실측 · 위반 1)
  check-requests                                                   requests/*.md 검증만 (실행 안 함 · GitHub 문서 ≠ 사용자 승인)
  prune                                                            검토 끝난 완료 보고서 정리 (내용은 Git 이력·원장에 남음)
  poll                                                             5분 주기 확인 1회 — 처리 확정 안 된 requests·reviews 만 출력 (새것 0 · 없음 3)
  ack <요청ID|경로>                                                 처리 확정 (검증·보고 뒤 · report 는 연결 커밋 있는 지시를 자동 확정)
  view <요청ID>                                                     지금 유효한 지시만 보기 (열린 key·상시 제약·결정 전문 + 나머지 절 색인 · 읽기 전용 · 보류 4)
  lookup <요청ID> <key|--lines a-b>                                  검토 원문 일부를 «데이터» 표시와 함께 조회 (읽기 전용)
  queue [--no-write]                                               남은 PARTIAL 하위 항목 큐 → next-actions collab 블록 (R354 · 재개 주입)
  wait [--interval 300] [--max-sec 604800]                          셸이 poll 반복 → 새 파일 있을 때만 끝남 (Bash 백그라운드 · 대기 중 모델 호출 0)

원칙: 같은 (요청ID, head 커밋) 은 다시 만들지 않는다 · 요청 1건 = 보고서 1개 (누적 복사 X) · 파일을 최소한으로.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
COLLAB = ROOT / ".ai-collab"
STATE = COLLAB / "state.json"
LEDGER = ROOT / ".claude" / "state" / "request-ledger.json"
GATE = ROOT / ".claude" / "state" / "regression-gate.json"
_RID = re.compile(r"^[A-Z]{1,2}\d{1,6}$")   # 2026-11-25: 원장 R### 외에 ChatGPT 지시서 ID(L001 등) 허용 · 원장에는 "[L001] …" 로 등록


def _cf() -> dict:
    """R377 (2026-12-04): pythonw(loop-runner) 같은 콘솔 없는 부모에서 git·python 을 부르면 자식마다 새 콘솔 창이 0.3초 보였다
    (기본 터미널 = Windows Terminal · 10분마다 수십 창 · 창 감시기 실측 20:37·20:58). 정본 판정(_child_creationflags: 부모에 콘솔 있으면 0)."""
    return {"creationflags": _child_creationflags(depth=2)} if os.name == "nt" else {}



_NET_GIT = ("fetch", "ls-remote", "pull", "push")


def _run_net(argv: list, timeout: float) -> subprocess.CompletedProcess:
    """R375 02e1 네트워크 단절 모의(2026-12-14) · 공유 헬퍼 lib/runner.run_tree 로 위임."""
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    from runner import run_tree
    return run_tree(argv, timeout, no_window=bool(_cf().get("creationflags")))


def _git(*args: str) -> str:
    try:   # R355: 시간 초과·실행 실패 예외 = 실패(반환 코드≠0)와 같게 빈 값 (예외로 대기 전체가 죽던 것)
        if args and args[0] in _NET_GIT:
            r = _run_net(["git", "-C", str(ROOT), *args], 30)
        else:
            r = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=30, **_cf())
    except (subprocess.SubprocessError, OSError) as e:
        print(f"[ai-collab] git {' '.join(args[:2])} 실패: {type(e).__name__}", file=sys.stderr)
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


GIT_CACHE = ROOT / ".claude" / "state" / "ai-collab-gitcache.json"
#   R375 7차: 응답 계약 확인이 보고서·리뷰마다 git 을 따로 불러 72회·약 4초 (세션 시작 훅 10초 제한 재위험 · 실측) →
#   바뀌지 않는 값만 저장: blob 머리(blob id = 내용) · 짧은 SHA→커밋 · 두 커밋 조상 관계 · 확인 1회 안 묶음 조회 1번
_GC: dict = {}
_GC_MAX = 3000


def _gc() -> dict:
    if not _GC:
        d = _load(GIT_CACHE, {})
        d = d if isinstance(d, dict) else {}
        for k in ("fm", "rp", "anc"):
            _GC[k] = d.get(k) if isinstance(d.get(k), dict) else {}
        _GC["dirty"] = False
    return _GC


def _under_tmp(p) -> bool:
    import tempfile
    try:
        return Path(p).resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())
    except (OSError, ValueError):
        return False


def _guard_operational(path: Path) -> None:
    """R375 9243a099: 시험은 임시 폴더 아래 협업 기록에만 쓴다 — request-ledger._guard_operational 과 같은 판정 (종전엔 이 스크립트만 가드가 없어
    시험이 운영 .ai-collab/state.json 을 덮어쓸 수 있었다). ① 시험 표시 변수(LEDGER_ALLOW_OPERATIONAL_WRITE=1 로만 해제) ② TEMP 아래 사본 스크립트.
    PermissionError(OSError) = 보조 기록은 기존 실패 처리대로 건너뛰고, 원장 저장은 실패로 드러난다."""
    env = os.environ.get
    by_env = (env("PYTEST_CURRENT_TEST") or env("ORCH_TEST_MODE")
              or env("ORCH_RUN_CONTEXT", "").strip().lower() == "test") and env("LEDGER_ALLOW_OPERATIONAL_WRITE") != "1"
    if (by_env or _under_tmp(__file__)) and not _under_tmp(path):
        raise PermissionError(f"시험 실행 중 운영 협업 기록 쓰기 차단 — CLAUDE_PROJECT_DIR 를 임시 폴더로 지정할 것: {path} "
                              f"[run={env('ORCH_RUN_ID') or '-'} worker={env('ORCH_WORKER_ID') or '-'} test={env('ORCH_TEST_ID') or '-'}]")


def _gc_save() -> None:
    g = _gc()
    if not g.get("dirty"):
        return
    try:
        _guard_operational(GIT_CACHE)
        out = {k: dict(list(g[k].items())[-_GC_MAX:]) for k in ("fm", "rp", "anc")}
        GIT_CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = GIT_CACHE.with_name(f"{GIT_CACHE.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, GIT_CACHE)
        g["dirty"] = False
    except OSError:
        pass


def _git_batch(lines: list, mode: str) -> bytes:
    """git cat-file --batch / --batch-check 1회 (입력 = 줄 목록) · 실패 = b"" (호출부는 개별 조회로 대체)."""
    if not lines:
        return b""
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "cat-file", f"--{mode}"], input=("\n".join(lines) + "\n").encode("utf-8"),
                           capture_output=True, timeout=30, **_cf())
        return r.stdout if r.returncode == 0 else b""
    except (subprocess.SubprocessError, OSError):
        return b""


def _prefetch(blobs: list, commits: list) -> None:
    """확인 1회 시작 때 필요한 blob 머리·커밋을 묶어서 1~2번에 읽어 캐시에 둔다."""
    g = _gc()
    need = [b for b in dict.fromkeys(blobs) if b and re.fullmatch(r"[0-9a-f]{40}", b) and b not in g["fm"]]
    out = _git_batch(need, "batch")
    i = 0
    while i < len(out):
        nl = out.find(b"\n", i)
        if nl < 0:
            break
        head = out[i:nl].decode("ascii", "replace").split()
        i = nl + 1
        if len(head) == 3 and head[2].isdigit():
            n = int(head[2])
            if head[1] == "blob":
                g["fm"][head[0]] = _frontmatter(out[i:i + n].decode("utf-8", "replace")) or {}
                g["dirty"] = True
            i += n + 1
    want = [c.lower() for c in dict.fromkeys(commits) if c and re.fullmatch(r"[0-9a-fA-F]{7,40}", c) and c.lower() not in g["rp"]]
    res = _git_batch([f"{c}^{{commit}}" for c in want], "batch-check").decode("ascii", "replace").splitlines()
    for c, ln in zip(want, res):
        parts = ln.split()
        if len(parts) == 3 and parts[1] == "commit" and _SHA40.fullmatch(parts[0]):
            g["rp"][c] = parts[0]
            g["dirty"] = True


def _blob_fm(blob: str) -> dict:
    """blob 의 YAML 머리 (캐시 → 없으면 개별 조회) · 머리 없음 = {}."""
    g = _gc()
    if blob in g["fm"]:
        return g["fm"][blob] or {}
    fm = _frontmatter(_git("cat-file", "-p", blob)) if blob else None
    if fm is not None and re.fullmatch(r"[0-9a-f]{40}", blob or ""):
        g["fm"][blob] = fm
        g["dirty"] = True
    return fm or {}


def _full_commit(ref: str) -> str:
    """짧은·전체 SHA → 저장소에 있는 커밋의 40자리 (없으면 "") · 있는 커밋만 캐시 (없는 값은 나중에 생길 수 있어 저장 X)."""
    ref = (ref or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{7,40}", ref):
        return ""
    g = _gc()
    if ref in g["rp"]:
        return g["rp"][ref]
    full = _git("rev-parse", "-q", "--verify", f"{ref}^{{commit}}").lower()
    if _SHA40.fullmatch(full):
        g["rp"][ref] = full
        g["dirty"] = True
        return full
    return ""


def _is_ancestor(a: str, b: str) -> bool:
    """a 가 b 의 조상(또는 같음)인가 — 커밋 그래프는 바뀌지 않으므로 결과 캐시 (둘 다 40자리일 때만)."""
    key = f"{a} {b}"
    g = _gc()
    if key in g["anc"]:
        return bool(g["anc"][key])
    v = _git_ok("merge-base", "--is-ancestor", a, b)
    if v is not None and _SHA40.fullmatch(a or "") and _SHA40.fullmatch(b or ""):   # 시간 초과·git 오류는 답이 아니므로 저장 X (01-02)
        g["anc"][key] = v
        g["dirty"] = True
    return bool(v)


def _git_ok(*args: str) -> bool | None:
    """반환 코드만 보는 git (merge-base --is-ancestor 처럼 출력 없이 참/거짓을 코드로 내는 명령) · 0 = True · 1 = False ·
    실행 실패·시간 초과·그 밖의 코드(없는 커밋 128 등) = None (모름 · 참이 아닌 것으로 쓰되 저장하지 않는다)."""
    try:
        rc = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, timeout=30, **_cf()).returncode
    except (subprocess.SubprocessError, OSError):
        return None
    return {0: True, 1: False}.get(rc)


_REMOTE: dict = {}   # 한 실행 안에서 한 번만 조회


def _remote_ref() -> str:
    """원격 기본 브랜치 — ① origin/HEAD(symbolic-ref) ② 명시 설정(state.json "branch" 또는 env AI_COLLAB_BRANCH) 순.
    어느 쪽이든 origin/<브랜치> 커밋이 실제로 있어야 채택 · 둘 다 없으면 "" (= BLOCKED · 호출부가 알린다).
    2026-11-25: lottoclaude 기본 브랜치가 master 인데 origin/main 이 박혀 있어 지시서·리뷰를 영원히 못 봤다 (저장소마다 다름 · 고정 금지).
    R589 리뷰 1번 (11-25): main/master 추측·origin/main 최종 대체를 없앰 — 추측이 틀리면 «새 것 없음» 으로 조용히 보였다."""
    if "ref" not in _REMOTE:
        cands = [_git("symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")]
        explicit = (os.environ.get("AI_COLLAB_BRANCH") or str(_load(STATE, {}).get("branch") or "")).strip()
        if explicit:
            cands.append(explicit if explicit.startswith("origin/") else "origin/" + explicit)
        _REMOTE["ref"] = next((c for c in cands if c and _git("rev-parse", "-q", "--verify", c + "^{commit}")), "")
    return _REMOTE["ref"]


_BLOCKED_REF = ("[ai-collab] BLOCKED: 원격 기본 브랜치를 확인할 수 없음 — origin/HEAD 없음·명시 설정(.ai-collab/state.json"
                " \"branch\" · AI_COLLAB_BRANCH) 없음 또는 그 브랜치가 원격에 없음 (`git remote set-head origin -a` 로 받기)")


def _repo_slug() -> str:
    """state.json repository 기본값 — origin URL 의 <소유자>/<저장소> · 못 읽으면 "" (다른 저장소 이름으로 채우지 않는다 · R589 리뷰 1번)."""
    m = re.search(r"[:/]([^/:\s]+/[^/\s]+?)(?:\.git)?/?$", _git("remote", "get-url", "origin"))
    return m.group(1) if m else ""


_RANK = {"BLOCKED": 0, "FAIL": 0, "PARTIAL": 1, "PASS": 2}


_PUBLICATION_EXTRA = {"guide.txt"}   # 게시 커밋에 함께 실리는 변경 기록 한 줄 (README 절차 3 · 구현 없는 회차)


def _publication_only(commit: str) -> bool:
    """이 커밋이 보고서 게시 커밋인가 — .ai-collab/ 변경이 있고 나머지는 guide.txt 뿐.
    R354 20차: 게시 커밋 c50557d4 가 guide.txt 한 줄을 실어 작업 커밋으로 판정 → 자동 head 로 뽑혔다.
    guide.txt 만 바꾼 커밋·코드가 섞인 커밋은 작업 커밋 그대로."""
    names = [n for n in _git("show", "--name-only", "--format=", commit).splitlines() if n]
    pub = [n for n in names if n.startswith(".ai-collab/")]
    return bool(pub) and all(n.startswith(".ai-collab/") or n in _PUBLICATION_EXTRA for n in names)


def _work_head() -> str:
    """HEAD 에서 거슬러 올라가 보고서 게시 커밋을 건너뛴 첫 작업 커밋.
    R375 32차 후속 P0: 다른 PC 병합 커밋은 작업 커밋이 아니다 — 31차 보충 보고가 병합 50e87875 를 tip 으로 잡아
    head=병합 · commit_link unverified 가 됐다 → 이 저장소 줄기(first-parent)만 따라가며 병합 커밋도 건너뛴다."""
    # R375 38차 검토 P0 (34차부터 잔여): ① first-parent 는 다른 PC 커밋이 fast-forward 로 들어오면 그것을 작업 커밋으로 잡고,
    #   이 작업본에서 곁가지로 만들어 병합한 작업 커밋은 놓쳤다 ② 50개 상한 ③ 못 찾으면 HEAD(게시·병합 커밋)로 대체.
    #   → 정본 = 이 작업본의 reflog 가 «commit» 으로 기록한 커밋 (로컬 전용 기록 · 다른 PC 커밋은 merge/pull 로만 들어와 제외)
    #     중 HEAD 의 조상이고 게시 전용이 아닌 최신 것 · reflog 가 없을 때(새 clone·CI)만 first-parent 전체(상한 없음) ·
    #     둘 다 없으면 "" (HEAD 로 추측하지 않음 · 호출자가 실패 처리)
    # R375 39차 검토 P0: 위 주석과 달리 로컬 기록이 있어도 유효 후보가 없으면 무조건 first-parent 로 넘어가
    #   다른 PC 커밋(fast-forward)을 작업 커밋으로 잡을 수 있었다 → first-parent 는 로컬 기록이 «전혀 없을 때만» ·
    #   로컬 기록이 있는데 HEAD 조상인 작업 커밋이 없음 / reflog 를 상한까지 읽고도 못 찾음 = "" (판정 불가 · 추측 X)
    #   같은 poll 안 여러 경로의 반복 호출은 _PCACHE 로 1회만 (잠금 보유 시간)
    # R375 40차 검토 P0: ⓐ fallback 조건이 «거른 뒤 후보 0» 이라 pull·reset 만 있는 reflog·git 조회 실패도 새 clone 처럼
    #   first-parent 로 넘어갔다 → first-parent 는 작업 소유 증거가 아니므로 fallback 자체를 없앰 · 로컬 commit 기록이 없으면
    #   이유(_PCACHE["lc_status"] = error·truncated·no_local)와 함께 "" (UNKNOWN) — 새 clone 은 작업 커밋을 만들면 reflog 에 남는다
    #   ⓑ poll 이 잠금 밖에서 미리 계산한 값을 잠금 안에서 그대로 쓰면 그 사이 commit·pull 로 HEAD 가 바뀐 것을 놓친다 →
    #   계산 당시 HEAD 를 함께 저장하고 쓸 때 HEAD 가 같을 때만 재사용 (다르면 reflog 부터 다시 계산)
    head = _git("rev-parse", "HEAD")
    if _PCACHE.get("on") and "wh" in _PCACHE:
        if _PCACHE.get("wh_head") == head and head:
            return _PCACHE["wh"]
        for k in ("wh", "wh_head", "lc", "lc_trunc", "lc_status"):
            _PCACHE.pop(k, None)
        _PCACHE["stale"] = _PCACHE.get("stale", 0) + 1
    wh = ""
    for c, _ts in _local_commits():
        if _is_ancestor(c, "HEAD") and not _publication_only(c):
            wh = c
            break
    if not wh and _PCACHE.get("lc_status") == "ok":
        _PCACHE["lc_status"] = "no_local"     # 로컬 기록은 있으나 HEAD 조상인 작업 커밋 없음 (pull·reset 만 · 다른 줄기)
    if _PCACHE.get("on"):
        _PCACHE["wh"], _PCACHE["wh_head"] = wh, head
    return wh


_PCACHE: dict = {}       # 한 번의 poll 안에서만 쓰는 git 조회 결과 (poll 시작·끝에 비움 · 다른 명령은 매번 새로 계산)
# reflog 실제 형식 (11-30 실측): "pull -q --rebase --autostash origin main (pick): …" · "rebase (pick): …" · "rebase -i (squash): …"
_LOCAL_PICK = re.compile(r"(commit( \((amend|initial)\))?|cherry-pick|(pull|rebase)\b[^:(]* \((pick|reword|edit|squash|fixup)\)):")


def _env_num(name: str, default, lo, hi, cast=float):
    """282e2cce: 숫자 환경 변수 검증 — 비숫자·NaN·Inf·범위 밖 = 안전 기본값 (기존 _reflog_max·_lease_sec 의 try/기본값 방식과 같은 계약)."""
    import math
    try:
        v = cast(float(os.environ.get(name, str(default))))
    except (ValueError, TypeError, OverflowError):
        return default
    if isinstance(v, float) and not math.isfinite(v):
        return default
    return v if lo <= v <= hi else default


def _reflog_max() -> int:
    try:
        return max(50, int(os.environ.get("AI_COLLAB_REFLOG_MAX", "5000")))
    except ValueError:
        return 5000


def _local_commits() -> list:
    """이 작업본에서 직접 만든 커밋 [(해시, reflog 시각 epoch)] 최신순 — HEAD reflog 의 commit·commit (amend)·commit (initial).
    merge·pull·fetch·reset·checkout 로 들어온 커밋(다른 PC 작업)은 넣지 않는다. 같은 해시는 처음(최신) 1번만."""
    # R375 39차 검토: ⓐ reflog 전체 무제한 읽기 → 최근 AI_COLLAB_REFLOG_MAX 항목(기본 5000)까지 · 상한에 닿으면
    #   _PCACHE["lc_trunc"] (못 찾음 = 판정 불가 · first-parent 추측 X) ⓑ rebase·cherry-pick 으로 이 작업본에서 다시 만든
    #   커밋도 로컬 작업 (pull --rebase 의 pick = 내 커밋 재적용) · 병합 커밋·fetch·reset·checkout 은 제외
    if _PCACHE.get("on") and "lc" in _PCACHE:
        return _PCACHE["lc"]
    out, seen = [], set()
    lim = _reflog_max()
    # R375 40차 검토 P0: 조회 실패(빈 출력)와 빈 reflog 를 구별 — 종료 코드를 따로 받아 lc_status 로 남김
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "reflog", "-n", str(lim), "--date=unix",
                            "--format=%H%x1f%gd%x1f%gs", "HEAD"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30, **_cf())
        so = getattr(r, "stdout", None)              # 출력이 문자열이 아니면(대체 실행기 등) 조회 실패로 = UNKNOWN
        ok = r.returncode == 0 and isinstance(so, str)
        lines = so.splitlines() if ok else []
    except (subprocess.SubprocessError, OSError):
        ok, lines = False, []
    _PCACHE["lc_trunc"] = len(lines) >= lim
    _PCACHE["lc_status"] = "error" if not ok else ("truncated" if _PCACHE["lc_trunc"] else "ok")
    for ln in lines:
        p = ln.split("\x1f")
        if len(p) < 3 or p[0] in seen:
            continue
        if not _LOCAL_PICK.match(p[2]):
            continue
        m = re.search(r"\{(\d+)\}", p[1])
        seen.add(p[0])
        out.append((p[0], int(m.group(1)) if m else 0))
    if _PCACHE.get("on"):
        _PCACHE["lc"] = out
    return out


def _session_tag() -> str:
    """현재 Claude 세션 식별자의 짧은 해시 (원문 세션 ID 는 공유 state 에 남기지 않음) · 세션 밖이면 ""."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not sid:
        return ""
    import hashlib
    return hashlib.sha1(sid.encode("utf-8")).hexdigest()[:12]


def _commits_for(rid: str, base: str, tip: str) -> list:
    """base..tip 작업 커밋 중 메시지에 rid 가 낱말로 든 것 [(전체 해시, 제목)] 최신순 (R32 ≠ R325)."""
    pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(rid) + r"(?!\d)")
    out = []
    for blk in _git("log", "--format=%H%x1f%s%x1f%b%x1e", f"{base}..{tip}").split("\x1e"):
        parts = blk.strip("\n").split("\x1f")
        # 제목 줄만 본다 — 본문은 다른 요청을 «설명» 하며 언급하기도 한다 (실측: 365ff8ec 본문의 "R325·R326 이 같은 범위" → R326 오분류)
        if len(parts) >= 2 and pat.search(parts[1]) and not _publication_only(parts[0]):
            out.append((parts[0], parts[1]))
    return out


def _load(p: Path, default):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _leak_lib():
    """lib/gate_leak (운영 상태 쓰기 기록 · 게이트 앞뒤 비교) — 못 읽으면 None."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("orch_gate_leak", Path(__file__).resolve().parent / "lib" / "gate_leak.py")
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        return m
    except Exception:  # noqa: BLE001 — 보조 모듈 없음 = 기록 안 함
        return None


def _save_state(st: dict) -> None:
    _guard_operational(STATE)
    STATE.parent.mkdir(parents=True, exist_ok=True)   # 첫 poll 이 보고서보다 먼저 와도 (.ai-collab 없음) 실패하지 않게
    # R375 37차 검토 P0: 고정 이름 state.tmp 를 두 프로세스가 겹쳐 쓰던 경합 → 상태를 바꾸는 명령은 모두 @_locked 로 직렬화
    #   (임시 파일 이름은 그대로 — 남은 반쪽 파일을 다음 저장이 덮어 정리하는 종전 계약 유지)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _new = tmp.read_bytes()                     # 줄바꿈 변환까지 끝난 실제 바이트
    try:
        _old = STATE.read_bytes()
    except OSError:
        _old = None
    os.replace(tmp, STATE)                      # 쓰는 도중 끊겨도 원본 state.json 보존
    _gl = _leak_lib()
    if _gl:                                     # 3e89fe64: 게이트가 «운영 저장» 과 «시험이 쓴 것» 을 구분할 근거
        _gl.note_write(STATE, _old, _new)


def _state() -> dict:
    st = _load(STATE, {})
    if "repository" not in st:                  # 개선 23: setdefault 는 인자를 먼저 계산해 매번 git remote 를 불렀다
        st["repository"] = _repo_slug()
    st.setdefault("requests", {})
    return st


_LOCK_DEPTH = [0]
# R375 38차 검토 P0: 예전 방식(배타 생성 파일 + 오래되면 회수 + 끝나면 무조건 삭제)의 결함 3가지
#   ① 살아 있는 소유자도 1200초(300×4)가 지나면 회수 ② «끊김 확인 → 삭제» 사이에 다른 프로세스가 만든 새 잠금까지 삭제
#   ③ 끝날 때 소유권 확인 없이 삭제 → 남의 잠금 삭제. 같은 파일의 갱신 잠금(REFRESH_LOCK)이 이미 7차 검토로 고친 방식과 같은 결함.
#   → 정본 lib/proc_lock 의 OS 잠금(커널 잠금 · 소유자가 죽으면 OS 가 해제 · 파일은 지우지 않음)으로 교체.
#     회수 판정·pid 재사용·잠금 기록 중 중단이 모두 사라진다 (잠금 파일 내용을 보지 않음).


def _locked(fn):
    """R375 37차 검토 P0: state.json 읽기→수정→쓰기 를 프로세스 사이에 직렬화 (대기 루프 poll 과 report·ack 가 겹치면
    늦게 쓴 쪽이 먼저 쓴 쪽의 inflight·answered 를 지웠다 — 36차 inflight 유실과 같은 종류).
    잠금 = state.json.lock 배타 생성 (상주 서비스 X) · 같은 프로세스 안 중첩 호출(poll→queue)은 그대로 통과 ·
    끊긴 잠금(프로세스 죽음)은 회수 · 60초 안에 못 얻으면 실패 2 (state 를 건드리지 않음 · 다음 주기 재시도).
    R375 38차 검토 P0: 잠금 = lib/proc_lock.try_lock (OS 잠금 · 파일 삭제 없음) · 기한(AI_COLLAB_LOCK_WAIT)은 모든 재시도에 적용 ·
    잠금 정본을 못 불러오면 실패 2 (잠금 없이 쓰지 않음)."""
    import functools
    import time as _t

    @functools.wraps(fn)
    def wrap(*a, **kw):
        if _LOCK_DEPTH[0]:
            _LOCK_DEPTH[0] += 1
            try:
                return fn(*a, **kw)
            finally:
                _LOCK_DEPTH[0] -= 1
        # 잠금 파일은 공유되는 .ai-collab/ 이 아니라 로컬 .claude/state/ 에 (OS 잠금이라 파일이 남으므로 git add .ai-collab 에 섞이지 않게)
        lp = ROOT / ".claude" / "state" / "ai-collab-state.lock"
        pl = _pl()
        if pl is None:
            print("[ai-collab] 잠금 정본(lib/proc_lock.py)을 불러오지 못함 — state 를 쓰지 않음", file=sys.stderr)
            return 2
        deadline = _t.monotonic() + float(os.environ.get("AI_COLLAB_LOCK_WAIT", "60"))
        while True:
            fd = pl.try_lock(lp)            # 없으면 만들고 잠금 · 이미 잡혀 있으면 None (소유자가 죽으면 OS 가 이미 풀어 둠)
            if fd is not None:
                break
            if _t.monotonic() > deadline:
                print(f"[ai-collab] state 잠금 대기 시간 초과 ({lp.name}) — 이번 주기 건너뜀", file=sys.stderr)
                return 2
            _t.sleep(0.05)
        _LOCK_DEPTH[0] = 1
        t0 = _t.monotonic()
        try:
            return fn(*a, **kw)
        finally:
            _LOCK_DEPTH[0] = 0
            pl.release(fd)                  # 내 잠금만 푼다 (파일은 남김 → 남의 잠금을 지울 일 없음)
            held = _t.monotonic() - t0
            if held > float(os.environ.get("AI_COLLAB_LOCK_WARN", "10")):   # 보유 시간 계측 (경합 원인 추적 · 출력만)
                print(f"[ai-collab] state 잠금 보유 {held:.1f}초 ({fn.__name__})", file=sys.stderr)
    return wrap


_GEN_END = "<!-- ai-collab:generated-end · 이 줄 아래는 등록 도구가 바꾸지 않음 -->"


def _split_report_existing(text: str, rid: str):
    """282e2cce: 기존 보고서에서 사람이 쓴 부분 — (표식 뒤 원문 그대로, [표식 없는 옛 판의 보존 절…]).
    - 표식이 있으면 표식 뒤 전부를 한 글자도 바꾸지 않고 보존 (빈 줄·표·코드·같은 제목 그대로 · 재등록 멱등)
    - 옛 판(표식 없음): 코드펜스 안 «## » 는 절 경계 아님 · 생성 제목(_GENERATED_SECTIONS)은 처음 나온 것만 생성 절, 뒤의 같은 제목 = 사람 절 ·
      첫 «## » 앞은 생성 머리(H1·요약·상태·근거 연속 블록)만 빼고 빈 줄 포함 그대로 «기존 본문» 절로."""
    t = text.replace("\r\n", "\n")
    if _GEN_END in t:
        return t.split(_GEN_END, 1)[1].lstrip("\n"), []
    t = re.sub(r"(?s)^---\n.*?\n---\n", "", t, count=1)
    secs, cur, fence = [], [], False
    for ln in t.split("\n"):
        if re.match(r"^\s*(```|~~~)", ln):
            fence = not fence
        if ln.startswith("## ") and not fence and cur:
            secs.append("\n".join(cur))
            cur = []
        cur.append(ln)
    if cur:
        secs.append("\n".join(cur))
    kept, seen_gen = [], set()
    for sec in secs:
        if sec.startswith("## "):
            title = sec[3:].split("\n", 1)[0].strip()
            if title in _GENERATED_SECTIONS and title not in seen_gen:
                seen_gen.add(title)
                continue
            kept.append(sec.rstrip())
            continue
        ls = sec.split("\n")
        i = 0
        while i < len(ls) and not ls[i].strip():
            i += 1
        if i < len(ls) and ls[i] == f"# {rid} 작업 보고":
            i += 1
            while i < len(ls) and not ls[i].strip():
                i += 1
            while i < len(ls) and re.match(r"^- (요청 요약|상태|근거\(원장\)):", ls[i]):
                i += 1
        own = "\n".join(ls[i:]).strip("\n")
        if own.strip():
            kept.insert(0, "## 기존 본문 (재등록 전 원문 보존)\n\n" + own)
    return "", kept


def _closure_signal(rid: str, blob: str) -> None:
    """12-22 197f1da1②: 보고서에 «종결(부분 종결) 해 주세요» 로 낸 key = 판정 대기 구조화 신호(배정 완료 기록) — 실패해도 보고는 유지.
    보고 새로 만든 경로·본문 갱신 경로 공용 (#5: 본문 갱신 경로에서 return 하느라 호출이 빠지던 것)."""
    if not blob:
        return
    try:
        subprocess.run([sys.executable, "-X", "utf8", str(ROOT / ".claude/scripts/request-ledger.py"), "closure-submitted", rid,
                        "--evidence", f"report {rid} blob {blob[:12]}"], timeout=60, check=False,
                       creationflags=_child_creationflags())   # 12-23 R791: 콘솔 없는 부모(loop-runner)에서 창이 뜨던 누락 (test_r377)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"[ai-collab] 판정 대기 기록 실패(보고는 게시됨): {type(e).__name__}", file=sys.stderr)


@_locked
def cmd_report(rid: str, base: str = "", status: str = "", head_override: str = "", reason: str = "",
               body_only: bool = False) -> int:
    if not _RID.match(rid):
        print(f"[ai-collab] 요청 ID 형식 아님: {rid!r} (예: R325 · L001)", file=sys.stderr)
        return 2
    reqs = _load(LEDGER, {}).get("requests", [])
    # 원장 ID 그대로(R589) 또는 외부 지시서 ID 를 desc 머리에 "[L001] …" 로 적어 등록한 원장 항목 (2026-11-25)
    # 12-06 R369·R371 미등록 원인: 원장 번호(로컬 프롬프트 자동 번호)와 협업 요청 번호가 같은데 내용이 다른 «ID 충돌» →
    #   명시 연결(desc 머리 [R369])을 같은 번호 항목보다 먼저 쓴다 (명시가 없으면 종전대로 같은 번호)
    explicit = [r for r in reqs if re.match(r"^\s*\[" + re.escape(rid) + r"\]", r.get("desc") or "")]
    if len(explicit) > 1:                              # c0f93818: 명시 연결 중복 = 모호 — 같은 번호 fallback 으로 추측하지 않음
        print(f"[ai-collab] 원장 명시 연결 [{rid}] 이 {len(explicit)}건 — 모호해서 등록 거부 ("
              + ", ".join(str(r.get("id")) for r in explicit[:5]) + ")", file=sys.stderr)
        return 2
    req = explicit[0] if explicit else next((r for r in reqs if r.get("id") == rid), None)
    if req is not None and not explicit and (COLLAB / "requests" / f"{rid}.md").is_file():
        if req.get("prompt_sha256") or req.get("prompt_hash"):
            # 282e2cce: 외부 협업 요청(.ai-collab/requests/<rid>.md)인데 같은 번호 원장 항목이 사용자 프롬프트 자동 번호
            #   (prompt_sha256 · R369·R371·R375 실측 충돌) = 다른 일 · 추측 연결 X · 원장 desc 머리 [<rid>] 로 명시 연결하라고 보류
            #   (같은 번호로 직접 만든 원장 항목은 종전대로 연결 — 자동 번호 표지가 없음)
            print(f"[ai-collab] {rid}: 외부 협업 요청인데 원장 명시 연결([{rid}]) 없음 · 같은 번호 원장 항목은 다른 일일 수 있어 보류 "
                  f"(request-ledger.py add \"[{rid}] …\" 로 연결)", file=sys.stderr)
            return 2
    if req is None:
        print(f"[ai-collab] 원장에 없는 요청: {rid} (원장 id 또는 desc 머리 [{rid}])", file=sys.stderr)
        return 2
    tip = _work_head()                                 # 보고서 게시 커밋(.ai-collab/ 만 바꾼 것)은 작업 커밋이 아니다
    if not tip:
        why = {"error": "reflog 조회 실패", "truncated": "reflog 상한까지 읽고도 못 찾음",
               "no_local": "이 작업본에서 만든 HEAD 조상 작업 커밋 없음"}.get(_PCACHE.get("lc_status"), "판정 불가")
        print(f"[ai-collab] 작업 커밋 확인 실패 ({why} · UNKNOWN · first-parent·HEAD 로 추측 안 함)", file=sys.stderr)
        return 2
    st = _state()
    ent = st["requests"].get(rid) or {}
    ledger_status = {"completed": "PASS"}.get(req.get("status"), req.get("verification") or "PARTIAL")
    # 원장보다 좋은 상태로는 올리지 못한다 (예: 원장 PARTIAL 인데 --status PASS) · 더 낮게 적는 것만 허용
    if status and _RANK.get(status, -1) > _RANK.get(ledger_status, -1):
        print(f"[ai-collab] 상태 거부: 원장 {rid} = {ledger_status} 인데 {status} 로 보고할 수 없음", file=sys.stderr)
        return 2
    status = status or ledger_status
    base = base or ent.get("base_commit" if ent.get("range_tip") == tip else "range_tip") or _git("rev-parse", f"{tip}~1")
    if base and not _git("cat-file", "-t", base):
        print(f"[ai-collab] 기준 커밋 없음: {base}", file=sys.stderr)
        return 2
    mine = _commits_for(rid, base, tip)                # 이 요청 ID 를 메시지에 적은 작업 커밋만 (요청별 증거 분리)
    prev_base = ent.get("base_commit") or ""
    if not mine and prev_base and prev_base != base and _git("cat-file", "-t", prev_base) \
            and _is_ancestor(prev_base, tip):
        # R375 32차 후속 P0: 지난 보고 뒤 다른 PC 커밋만 쌓였으면(fast-forward·rebase) 새 범위엔 연결 커밋이 없다 →
        #   지난 보고 범위부터 다시 찾는다 (찾으면 그 범위·head 그대로 = 같은 작업 · 못 찾으면 종전대로 unverified)
        again = _commits_for(rid, prev_base, tip)
        if again:
            mine, base = again, prev_base
    if not mine:
        # R375 38차: 작업 커밋 정본이 reflog(이 작업본) 기준이 되면서 tip 이 곁가지 커밋일 수 있다 (base..tip 이 요청 커밋을 못 덮음) →
        #   같은 기준 커밋에서 HEAD 까지로 한 번 더 찾는다 (제목에 요청 ID · 게시 전용 제외 기준은 그대로)
        for b in dict.fromkeys(x for x in (base, prev_base) if x and _git("cat-file", "-t", x)):
            again = _commits_for(rid, b, "HEAD")
            if again:
                mine, base = again, b
                break
    head = mine[0][0] if mine else tip
    reason = " ".join((reason or "").split())
    if head_override and len(reason) < 8:     # R354 18차: 수동 지정은 근거를 남긴다 (자동 선택 규칙을 벗어나는 결정)
        print("[ai-collab] --head 거부: --reason <근거 8자 이상> 필수 — 왜 자동 선택(제목에 요청 ID 든 최신 작업 커밋) 대신 이 SHA 인지",
              file=sys.stderr)
        return 2
    if head_override:      # R354 15차: 0cf9163f 처럼 ID 를 빠뜨린 후속 수정이 빠져 head 가 CI 실패한 앞 SHA 에 남았다
        full = _git("rev-parse", "--verify", "-q", head_override + "^{commit}")
        span = _git("rev-list", f"{base}..{tip}").split()
        why = ("커밋 없음" if not full else "보고서 게시 전용 커밋" if _publication_only(full)
               else "범위 밖 (base..tip 아님)" if full not in span
               else "자동 선택 head 보다 최신이 아님" if head not in _git("rev-list", f"{base}..{full}").split() or full == head
               else "")
        if why:
            print(f"[ai-collab] --head 거부: {head_override} — {why}", file=sys.stderr)
            return 2
        head = full
    elif ent.get("head_override") and ent.get("head_commit") and ent["head_commit"] != head:
        # R354 16차: --head 로 맞춘 뒤 생략하고 다시 보고하면 예전 ID 커밋으로 되돌아갔다 →
        #   지정 head 가 아직 base..tip 안이고 자동 선택보다 최신이면 그대로 둔다 (더 새 ID 커밋이 생기면 자동 선택)
        prev = ent["head_commit"]
        if prev in _git("rev-list", f"{base}..{tip}").split() and head in _git("rev-list", f"{base}..{prev}").split():
            head, head_override = prev, prev
            reason = ent.get("head_override_reason") or reason
    # R354: 하위 항목(남은 일)·근거가 바뀌어도 head·상태가 같으면 «변경 없음» 으로 건너뛰어 보고서가 옛 남은 일을 보여 줬다 → 지문에 포함
    sig = json.dumps([[i.get("i"), i.get("state"), i.get("owner"), i.get("text")] for i in (req.get("items") or [])] +
                     [req.get("evidence") or ""], ensure_ascii=False)
    import hashlib as _h
    sig = _h.sha1(sig.encode("utf-8")).hexdigest()[:12]
    if body_only:
        # 12-23 report-body: 보고서 끝에 절만 덧붙였을 때 — 자동 선택 head 가 등록 head 와 달라지면(tip 이동·곁가지) 재생성으로 가고
        #   --head <등록 head> 는 «자동 선택보다 최신 아님» 으로 거부돼 본문 blob 갱신 경로가 없었다 (07eb16a9·08e85b61 state 손 수정 ·
        #   실측 R375 tip 9b911672 ≠ range_tip 2606c9a1) → 등록 head·상태·지문 그대로 아래 «같은 head» 분기로만 (재생성 X)
        if not (ent.get("head_commit") and ent.get("report_blob")):
            print(f"[ai-collab] report-body 거부: {rid} 등록 보고 없음 (먼저 report {rid})", file=sys.stderr)
            return 2
        head, status, sig = ent["head_commit"], ent.get("status"), ent.get("items_sig", sig)
    if ent.get("head_commit") == head and ent.get("status") == status and ent.get("items_sig", sig) == sig:
        # R375 70차 P0-3: 머리 갱신 뒤 차수 절을 덧붙이면 state.report_blob 이 절 추가 전 blob 으로 남았다 (69차 실측 e1824441 ↔ 50196251).
        #   같은 head·상태 = 보고서를 다시 만들지 않는다(중복 방지 유지) · 단 본문이 바뀌었으면 state 의 report_blob 만 최종 본문으로 갱신
        #   (재생성·head·base·reported_at 은 그대로 · 수동 state 수정 대신 이 명령이 정본)
        rpt = COLLAB / "reports" / f"{rid}.md"
        cur_blob = _git("hash-object", "-w", str(rpt)) if rpt.is_file() else ""   # 12-05: -w — 커밋 전 다음 보고의 비교 기준이 사라지지 않게
        if cur_blob and ent.get("report_blob") and cur_blob != ent["report_blob"]:
            prev_blob = ent["report_blob"]
            ent["report_blob"] = cur_blob
            ent["report_body_updated_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            ent["reviewed"] = False                  # 75차: 새 본문은 아직 검토 전 (이전 검토 귀속은 head+본문 blob 으로만 — _review_approves)
            ent.pop("report_pushed_at", None)        # 새 본문은 아직 원격 반영 전 — 다음 확인에서 다시 관측
            st["requests"][rid] = ent
            _save_state(st)
            print(f"[ai-collab] 본문 갱신 기록 — {rid} report_blob {prev_blob[:8]} → {cur_blob[:8]} "
                  f"(head {head[:8]}·{status} 그대로 · 보고서 재생성 X)")
            _closure_signal(rid, cur_blob)   # 197f1da1② #5: 종결 요청 줄은 대개 이 경로(보고 뒤 절 덧붙임 → 재실행)에서 생긴다
            return 0
        print(f"[ai-collab] 변경 없음 — {rid} 는 이미 {head[:8]}·{status} 로 보고됨 (중복 생성 X)")
        return 0
    if mine:
        files = sorted({ln for c, _ in mine for ln in _git("show", "--name-status", "--format=", c).splitlines() if ln})[:80]
        commits = [f"{c[:8]} {s}" for c, s in mine][:20]
    else:
        # R328 (외부 검토): 연결 커밋이 없을 때 범위 전체로 돌아가면 다른 작업의 변경이 섞인다 → 추측하지 않고 «검증 불가»
        files, commits = [], []
        if _RANK.get(status, -1) > _RANK["PARTIAL"]:
            status = "PARTIAL"
    gate = _load(GATE, {})
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    branch = _git("rev-parse", "--abbrev-ref", "HEAD") or "(미확인)"   # R589 리뷰 1번: "main" 추측 X
    meta = {"request_id": rid, "repository": st["repository"] or "(미확인)", "branch": branch, "base_commit": base,
            "head_commit": head, "status": status, "created_at": now, "review_required": True,
            "commit_link": "verified" if mine else "unverified"}
    if req.get("id") and req.get("id") != rid:
        meta["ledger_id"] = req["id"]            # 외부 지시서 ID 로 보고할 때 원장 번호도 남김
    # post-R375: 번호 충돌 판단용 힌트 — 보고서를 만든 순간의 로컬 원장 최대 번호 (point-in-time · 이후 다른 PC·세션이 더 큰 번호를 만들 수 있음)
    _lnums = [int(m.group(1)) for r in reqs for m in [re.fullmatch(r"R(\d+)", str(r.get("id", "")))] if m]
    meta["ledger_max_id"] = f"R{max(_lnums)}" if _lnums else "(없음)"
    meta["ledger_max_source"] = ".claude/state/request-ledger.json"
    meta["ledger_max_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    meta["ledger_max_note"] = "보고 생성 시점의 로컬 원장 최댓값 (point-in-time · 이후 번호는 달라질 수 있음 · 번호 예약 근거 아님)"
    if head_override:
        meta["head_override"] = f"{head} — {reason}"
    if not mine:
        commits = [f"연결 커밋 없음 · 변경 내역 검증 불가 — {base[:8]}..{tip[:8]} 안에 제목에 {rid} 를 적은 작업 커밋이 없음 "
                   "(다른 작업과 섞이지 않게 범위 전체를 추측해 적지 않음)"]
        files = ["(검증 불가 — 위 참고)"]
    gate_tree = str(gate.get("tree") or "")
    gate_note = ("head_commit 과 같은 트리의 시험" if gate_tree and gate_tree == _git("rev-parse", f"{head}^{{tree}}")
                 else "이 요청 구현 SHA 의 시험 아님")   # 01-02: 비교 없이 늘 «아님» 으로 적어 본문의 게이트 증거와 어긋나던 것
    desc = " ".join(re.sub(r"<[^>]+>", " ", req.get("desc") or "").split())   # 붙여 넣은 원문 줄바꿈 → 한 줄 요약
    lines = ["---"] + [f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in meta.items()] + ["---", "",
             f"# {rid} 작업 보고", "", f"- 요청 요약: {desc[:240]}", f"- 상태: {status}",
             f"- 근거(원장): {(req.get('evidence') or '기록 없음')[:600]}", "",
             "## 커밋", *[f"- {c}" for c in commits], "", "## 변경 파일", *[f"- `{f}`" for f in files], "",
             "## 시험", f"- 회귀 게이트(등록 시점 최근 실행 · 트리 {gate_tree[:8] or '?'} — {gate_note}): "
                        f"{gate.get('status', '미실행')} · {str(gate.get('summary') or '').strip('= ')[:120]}",
             f"- 새 실패: {len(gate.get('new_failures') or [])}건", ""]
    # (남은 문제 절 뒤에 _GEN_END 표식 — 다음 등록 때 표식 뒤는 한 글자도 바꾸지 않고 그대로 보존)
    open_items = [i for i in (req.get("items") or []) if i.get("state") not in ("done", "na")]
    if open_items or status != "PASS":
        lines += ["## 남은 문제", *[f"- [{i.get('i')}] {(i.get('text') or '')[:120]} ({i.get('state')}"
                                     f"{' · 외부 증거 필요' if i.get('owner') == 'external' else ''})" for i in open_items[:30]]]
        if not req.get("items"):   # R354: 남은 일이 원장에 없으면 큐·재개가 못 읽는다 — 빈 제목만 두지 않고 사실대로
            lines.append("- (원장 하위 항목 없음 — 남은 일 미정리 · `request-ledger.py item-add` 로 등록 필요)")
        if req.get("status") == "approval_required":
            lines.append("- 사용자 승인(/approve) 필요")
    COLLAB.joinpath("reports").mkdir(parents=True, exist_ok=True)
    out = COLLAB / "reports" / f"{rid}.md"
    # R354: 다시 만들 때 자동 생성 절(머리·커밋·변경 파일·시험·남은 문제)만 교체하고 사람이 쓴 절(판정·분석·표)은 원문 그대로 보존
    #   (종전: 통째로 다시 써서 상세 분석이 사라짐 → 항목만 갱신해도 보고서가 빈약해지던 것)
    kept = []
    tail_keep = ""
    if out.is_file():
        tail_keep, kept = _split_report_existing(out.read_text(encoding="utf-8", errors="replace"), rid)
    lines.append(_GEN_END)
    final = "\n".join(lines).rstrip() + "\n" + ("\n" + "\n\n".join(kept) + "\n" if kept else "") \
        + ("\n" + tail_keep if tail_keep else "")      # 표식 뒤 = 빈 줄 1 + 원문 그대로 (첫 등록과 같은 모양 → 재등록 멱등)
    # R375 f59fda98 검토: CI 증거 판정은 이번에 새로 쓰거나 바뀐 줄만 (직전 보고 blob 에 이미 있던 줄 = 과거 기록 보존 · 감사는 truth-check)
    _prev_blob = str(ent.get("report_blob") or "")
    _prev_txt = (_git("cat-file", "-p", _prev_blob) if re.fullmatch(r"[0-9a-f]{40}", _prev_blob) else "") or ""
    # 12-06 R369 재등록 실측: 자동 생성 «## 커밋» 줄은 git 커밋 제목 인용(사실)인데 제목 속 «CI 성공 주장 게시 거부» 같은 글자가
    #   CI 성공 주장으로 오탐돼 게시가 막혔다 → 이번에 생성한 커밋 목록 줄만 검사 본문에서 뺀다 (판정 규칙·사람이 쓴 줄 검사는 그대로)
    _commit_lines = {f"- {c}" for c in commits} if mine else set()
    _gen_n = len("\n".join(lines).rstrip().split("\n"))          # c0f93818: 제외는 생성 구간(앞 _gen_n 줄)만 — 사람이 쓴 같은 문자열은 검사
    _fl = final.split("\n")
    _check = "\n".join([ln for ln in _fl[:_gen_n] if ln not in _commit_lines] + _fl[_gen_n:])
    bad = truth_violations(_check, _probe_installed() if _CLAIM_INSTALLED.search(final) else None,
                           gate_status=str(gate.get("status") or ""),
                           ci_known_lines=_prev_txt)   # 직전 보고 본문 — 줄 정렬로 변하지 않은 위치만 건너뜀
    if bad:      # R371 C1: 실제 상태와 어긋난 보고는 쓰지 않는다
        for b in bad:
            print(f"[ai-collab] 진실 게이트 위반 — 게시 거부: {b}", file=sys.stderr)
        return 3
    out.write_text(final, encoding="utf-8")
    # R375 7차: 이 보고가 답한 판(전달받아 처리 중이던 지시·리뷰 blob) — 같은 판 재전달 금지의 근거 (시각 단독 판정 대체)
    #   R594 ACK-05: 받은 판(로컬 HEAD 사본 = 전달 blob)만 — poll 뒤 원격이 B→C 로 바뀌었거나 아직 안 받은 판은 답한 판으로 적지 않는다
    answered = {p: (v or {}).get("blob") for p, v in (st.get("inflight") or {}).items()
                if (v or {}).get("blob") and p in (f".ai-collab/requests/{rid}.md", f".ai-collab/reviews/{rid}.md")
                and _received(p, (v or {}).get("blob"))}
    # 8397fe4c: 보고 전에 ACK 한 리뷰는 inflight 에서 빠져 answered 가 비었다 (requests.R375 answered 없음) →
    #   이 요청 리뷰를 받은 판 그대로 확정(acked)했고 그 확정이 직전 보고 뒤면 이 보고가 답한 판으로 기록
    _rv = f".ai-collab/reviews/{rid}.md"
    _ak = (st.get("acked") or {}).get(_rv) or {}
    if _rv not in answered and _ak.get("blob") and _ak.get("blob") == (st.get("seen") or {}).get(_rv) \
            and _ak.get("at", "") > str(ent.get("reported_at") or "") and _received(_rv, _ak["blob"]):
        answered[_rv] = _ak["blob"]
    _LAST_CT.clear()
    _last_commit_times()
    for p, b in answered.items():
        # R375 34차 검토 P0: 그 판을 받기 전 커밋(head)으로 답하면 응답 계약(_linked_commit: 판을 바꾼 커밋의 후손)을 못 넘어
        #   임대가 끝날 때마다 재전달된다 (32차 1f9e8887 실측) → 기록은 그대로 두고 원인을 바로 알린다 (차단 X)
        # R375 36차 검토 P0: 경고가 로컬 git log 로 출처를 따로 구해 poll 의 판정(원격 기준 _LAST_CT)과 어긋날 수 있었다 →
        #   poll 과 같은 함수·같은 출처(_linked_commit · 리뷰면 reviewed_commit 제외)로 판정
        sc = _blob_fm(b).get("reviewed_commit", "") if p.startswith(".ai-collab/reviews/") else ""
        if not _linked_commit(p, head, sc if _SHA40.fullmatch(sc) else ""):
            src = (_LAST_CT.get("h") or {}).get(p, "")
            print(f"[ai-collab] 경고: head {head[:8]} 는 {p} 의 지금 판(원격 {src[:8] or '확인 불가'})에 대한 응답 계약 미충족 — "
                  "그 판을 받기 전 커밋·리뷰가 본 커밋과 같음·출처 확인 불가 중 하나 → 재전달됩니다 "
                  "(판을 병합한 뒤의 작업 커밋으로 보고)", file=sys.stderr)
    # 52차 P0: ⓐ 종전은 _ack·_save_state 뒤 inflight 에서 판을 읽어, ACK 로 inflight 에서 빠진 판의 보고 단계가 누락됐다 →
    #   ACK 전에 받은 판(경로·전체 blob·세션·attempt)을 캡처 ⓑ 보고서 blob 을 남겨 실제 원격 반영(push)은 다음 확인에서 별도 이벤트
    _eps = [_ep(_p, _e.get("blob", ""), _e.get("sid", ""), _e.get("n", 0))
            for _p, _e in ((f".ai-collab/{_k}/{rid}.md", (st.get("inflight", {}).get(f".ai-collab/{_k}/{rid}.md") or {}))
                           for _k in ("reviews", "requests")) if _e.get("blob")]
    _rb = _git("hash-object", "-w", str(out))   # 12-05: 객체 저장 — 보고 커밋 전에 다음 report 를 돌리면 직전 원문이 없어 과거 줄까지 재검사되던 것
    # R375 7574aec3: 종전은 새 head 를 기록한 뒤 cmd_queue 에서 승인을 판정해, 직전 head 로 게시된 미소비 승인이
    #   «마지막 보고 head 아님» 으로 거부됐다(375ef37f→15:57 · d926cac5→17:18 실측) → head 를 바꾸기 직전 옛 head 기준으로
    #   같은 판정(_run_approvals)을 먼저 돌린다 · 기준·출처·원격 판 일치·신뢰 설정은 그대로 (순서만)
    _prev_head = ((st.get("requests") or {}).get(rid) or {}).get("head_commit", "")
    if _prev_head and _prev_head != head:
        for _ln in _run_approvals(rid, st, _trust_remote_approval())[0]:
            if "승인 신호 없음" not in _ln:
                print(_ln)
    st["requests"][rid] = {"head_commit": head, "base_commit": base, "range_tip": tip, "status": status,
                           "report": f"reports/{rid}.md", "reported_at": now, "reviewed": False, "items_sig": sig,
                           **({"report_blob": _rb, "report_eps": _eps} if _rb else {}),
                           **({"answered": answered} if answered else {}),
                           **({"head_override": True, "head_override_reason": reason} if head_override else {})}
    st["last_head"] = tip          # 마지막 «작업» 커밋 · 이 보고서를 올리는 게시 커밋(.ai-collab/ 만 변경)은 그 뒤에 생긴다
    if (COLLAB / "requests" / f"{rid}.md").is_file() and mine:   # 같은 ID 지시를 처리한 작업 커밋이 있으면 처리됨 (check-requests 중복 판정)
        st.setdefault("handled", {})[rid] = head
        rpath = f".ai-collab/requests/{rid}.md"   # R332: 처리 확정은 poll 이 아니라 여기 (연결 커밋이 있는 보고 뒤)
        rblob = (st.get("inflight", {}).get(rpath) or {}).get("blob")   # R333: 전달받은(inflight) 판만 · 못 받은 판을 확정하지 않음
        if rblob and _received(rpath, rblob):    # R594 ACK-05: 받지 않은 판은 처리 확정 X
            if _full_read_ok(st.get("inflight", {}).get(rpath) or {}, rblob):
                _ack(st, rpath, rblob)
            else:                                # R375 40차 P1: 전체판 검증 필요 판 = read 증거 없으면 확정 X (보고는 게시)
                print(f"[ai-collab] 처리 확정 보류: {rpath} 는 전체판 검증 필요 — `read {rpath}` 로 전체판을 받은 뒤 ack",
                      file=sys.stderr)
    _save_state(st)                                      # 실패 = 예외 → report-generated 기록 X
    for _e in _eps:
        _tk = _round_tokens(_e)                          # 개선 18: 전달→보고 구간 토큰 (미측정 = None)
        _timeline_ep("report-generated", _e, status=status, head=head[:12], report_blob=_rb[:12], tokens=_tk)
    _closure_signal(rid, _rb)
    cmd_queue(quiet=True)    # R354: 보고 직후 남은 일 큐 갱신
    print(f"[ai-collab] {out.relative_to(ROOT)} · {base[:8]}..{head[:8]} · 파일 {len(files)} · 상태 {status}")
    return 0


# R371 C1: 보고 진실 게이트 — 보고서 문구가 실제 상태와 어긋나면 게시하지 않는다
#   (installed:false 인데 INSTALLED · 대상이 남아 있는데 삭제 완료 · 회귀 RUNNING 인데 PASS · head PENDING 인데 배포/DONE)
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_CLAIM_INSTALLED = re.compile(r"\bINSTALLED\b|installed\s*[:=]\s*true|설치\s*(완료|됨)", re.I)
_CLAIM_DELETED = re.compile(r"DELETE_DONE|삭제\s*(완료|됨)|Test-Path\s*=?\s*False", re.I)
_WIN_PATH = re.compile(r"[A-Za-z]:\\[^\s`'\"|)(\]*,·]+")
# e9b5a5b8: Linux(원격 VPS 등)에선 삭제 주장 경로가 POSIX 절대 경로라 대조가 빠지던 것 — 구성 요소 2개 이상의 /a/b 형태만 (명령 /approve·URL 제외)
_POSIX_PATH = re.compile(r"(?<![\w:/.])/(?:[\w.\-]+/)+[\w.\-]+")
_CLAIM_DEPLOYED = re.compile(r"\b(DEPLOYED|DONE)\b|배포\s*완료")
_RUNNING = re.compile(r"\bRUNNING\b|회귀[^\n]{0,20}진행\s*중")
# R369 리뷰(4ab26a34): 원격 CI 실행 증거 없이 «CI PASS·성공·통과» 주장 금지 → «원격 CI 증거 없음» 으로 보고
_CLAIM_CI = re.compile(r"\bCI(?:\s+\w+)?\s*[:=]?\s*(?:전부\s*|모두\s*)?(?:PASS|성공|통과|green|success)\b"
                       r"|(?:Actions|Test Matrix|Security Scan)[^\n]{0,40}?(?:success|성공|통과)", re.I)   # «CI · 수리 첫 통과율» 같은 나열은 주장 아님
_CI_NEGATED = re.compile(r"증거\s*없음|미확인|없음|미실행|NOT_VERIFIED|아님|안\s*됨|못", re.I)
# R375 f59fda98 검토: 임의 9~12자리 숫자·다른 저장소 run 링크만으로 통과하던 것 → 구조화 증거
#   = 이 저장소(origin) 의 github.com/<소유자>/<저장소>/actions/runs/<id> 링크 + 대상 커밋 SHA(7~40자) ·
#   실제 조회(run head·conclusion) 와 일치해야 통과 · 조회 불가 = «[미확인]» 표기 필요 (부정 표기 줄은 주장 아님)
_CI_RUN = re.compile(r"github\.com/([\w.-]+/[\w.-]+)/actions/runs/(\d+)")
_SHA_TOKEN = re.compile(r"\b[0-9a-f]{7,40}\b")
_CI_CACHE: dict = {}


def _origin_slug() -> str:
    url = _git("remote", "get-url", "origin") or ""
    m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url.strip())
    return m.group(1).lower() if m else ""


def _ci_lookup(slug: str, run_id: str):
    """공개 GitHub REST 로 run 의 head_sha·conclusion 조회 · 실패·꺼짐(ORCH_CI_LOOKUP=0) = None (미확인).
    보내는 것 = 저장소 이름·run 번호뿐 (인증·개인 정보 없음)."""
    key = (slug, run_id)
    if key in _CI_CACHE:
        return _CI_CACHE[key]
    res = None
    if os.environ.get("ORCH_CI_LOOKUP", "1") != "0":
        try:
            import urllib.request
            req = urllib.request.Request(f"https://api.github.com/repos/{slug}/actions/runs/{run_id}",
                                         headers={"Accept": "application/vnd.github+json", "User-Agent": "kit-truth-gate"})
            with urllib.request.urlopen(req, timeout=5) as r:   # noqa: S310 — 고정 https 호스트
                d = json.loads(r.read().decode("utf-8"))
            res = {"head_sha": str(d.get("head_sha") or ""), "conclusion": str(d.get("conclusion") or "")}
        except Exception:  # noqa: BLE001 — 네트워크·한도·없는 run = 미확인
            res = None
    _CI_CACHE[key] = res
    return res


def _gh_get(path: str, fetch=None):
    """GitHub REST GET (저장소 이름·SHA·번호만 · 토큰 환경 변수가 있으면 인증 조회) → JSON 또는 None(실패·꺼짐 ORCH_CI_LOOKUP=0)."""
    if fetch is not None:
        return fetch(path)
    if os.environ.get("ORCH_CI_LOOKUP", "1") == "0":
        return None
    try:
        import urllib.request
        # 12-10 사용자 지시: 무인증 조회는 IP 당 시간당 60회라 막혔다 → 사용자가 설정한 토큰이 있으면 읽기 조회에만 사용 (값은 출력·기록하지 않음)
        hdr = {"Accept": "application/vnd.github+json", "User-Agent": "kit-ci-summary"}
        tok = (os.environ.get("GITHUB_PERSONAL_ACCESS_TOKEN") or "").strip()
        req = urllib.request.Request("https://api.github.com/" + path.lstrip("/"), headers=hdr)
        if tok:
            req.add_unredirected_header("Authorization", "Bearer " + tok)   # 다른 주소로 넘겨질 때 따라가지 않음
        with urllib.request.urlopen(req, timeout=10) as r:   # noqa: S310 — 고정 https 호스트
            return json.loads(r.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 — 네트워크·한도·없는 SHA = 미확인
        return None


def ci_summary_rows(sha: str, slug: str, fetch=None) -> list:
    """e9b5a5b8 P0: 커밋 SHA 의 Actions 작업별 표 — 작업 결론(continue-on-error 포함)과 pytest 단계 집계(pytest-summary 주석)를 분리.
    rc≠0·실패·오류·집계 주석 없음 = «PASS 로 세지 않음» · 조회 실패 = 미확인 행."""
    runs = _gh_get(f"repos/{slug}/actions/runs?head_sha={sha}", fetch)
    if not isinstance(runs, dict):
        return [{"job": "(조회 실패)", "conclusion": "미확인", "pytest": "미확인", "counted_pass": False}]
    rows = []
    for run in runs.get("workflow_runs") or []:
        jobs = _gh_get(f"repos/{slug}/actions/runs/{run.get('id')}/jobs", fetch)
        if not isinstance(jobs, dict):   # 12-10 실측: 조회 한도(403)로 작업 목록만 실패하면 «실행 없음» 으로 표시됐다 → 미확인 행
            rows.append({"run": run.get("name") or "", "run_id": run.get("id"), "job": f"({run.get('name') or '실행'} · 작업 조회 실패)",
                         "conclusion": "미확인", "pytest": "미확인", "counted_pass": False})
            continue
        for j in jobs.get("jobs") or []:
            anns = _gh_get(f"repos/{slug}/check-runs/{j.get('id')}/annotations", fetch)
            unread = not isinstance(anns, list)   # 주석 조회 실패 = pytest 결과 미확인 (작업 success 여도 PASS 로 세지 않음)
            anns = [] if unread else anns
            summ = next((a.get("message", "") for a in anns if isinstance(a, dict) and a.get("title") == "pytest-summary"), "")
            gate = next((a.get("message", "") for a in anns if isinstance(a, dict) and "[ci-pytest-gate]" in a.get("message", "")), "")
            if summ:
                pyt = summ.strip()
            elif gate:
                pyt = gate.strip() + " (집계 주석 없음)"
            elif unread:
                pyt = "미확인 (주석 조회 실패)"
            else:
                pyt = "pytest 단계 없음·집계 주석 없음"
            ok = bool(summ) and summ.strip().endswith("· 통과") and summ.startswith("rc=0 ")
            rows.append({"run": run.get("name") or "", "run_id": run.get("id"), "job": j.get("name") or "", "job_id": j.get("id"),
                         "conclusion": j.get("conclusion") or j.get("status") or "", "pytest": pyt[:200],
                         "counted_pass": ok or (not unread and not summ and not gate and j.get("conclusion") == "success")})
    return rows or [{"job": "(실행 없음)", "conclusion": "원격 CI 증거 없음", "pytest": "-", "counted_pass": False}]


def cmd_ci_summary(sha: str) -> int:
    """ci-summary <SHA> — 작업 결론과 pytest 단계 결과를 분리한 표(보고서에 붙일 Markdown) · 작업 success 여도 pytest 실패면 PASS 아님."""
    full = _full_commit(sha) or sha
    slug = _repo_slug()
    if not (slug and re.fullmatch(r"[0-9a-f]{7,40}", full)):
        print("[ai-collab] 저장소 이름·SHA 확인 불가", file=sys.stderr)
        return 2
    rows = ci_summary_rows(full, slug)
    print(f"| 작업 ({full[:8]}) | 작업 결론 | pytest 단계 (rc·수집·통과·실패·오류·건너뜀) | PASS 집계 |")
    print("|---|---|---|---|")
    for r in rows:
        link = f" ([run](https://github.com/{slug}/actions/runs/{r['run_id']}))" if r.get("run_id") else ""
        print(f"| {r['job']}{link} | {r['conclusion']} | {r['pytest']} | {'포함' if r['counted_pass'] else '제외'} |")
    return 0 if all(r["counted_pass"] for r in rows) else 3


def _ci_claim_violation(lines: list, i: int, slug: str, lookup) -> str | None:
    """i 번째 줄의 CI 성공 주장 1건 판정 → 위반 사유 또는 None."""
    cand = [lines[i]]
    for j in (i - 1, i + 1):   # 앞뒤 줄 증거는 그 줄이 다른 CI 주장이 아닐 때만 (인접한 다른 주장의 증거를 빌려 쓰지 않게)
        if 0 <= j < len(lines) and not _CLAIM_CI.search(lines[j]):
            cand.append(lines[j])
    near = " ".join(cand)
    runs = [(s.lower(), rid) for s, rid in _CI_RUN.findall(near)]
    if not runs:
        return "원격 CI 실행 증거(이 저장소 actions/runs 링크) 없이 CI 성공 주장 — «원격 CI 증거 없음» 으로"
    mine = [r for r in runs if slug and r[0] == slug]
    if not mine:
        return f"다른 저장소의 CI 실행 링크({runs[0][0]}) — 이 저장소({slug or '확인 불가'}) 증거 아님"
    shas = [s for s in _SHA_TOKEN.findall(near.replace(mine[0][1], "")) if not s.isdigit()]
    if not shas:
        return "CI 실행 링크에 대상 커밋 SHA(7~40자)가 없음 — 어느 커밋의 결과인지 확인 불가"
    got = lookup(*mine[0])
    if got is None:
        return "CI 실행 결과 조회 불가 — «[미확인]» 표기 필요 (성공 단정 금지)"
    if got["conclusion"] != "success":
        return f"CI 실행 결론이 {got['conclusion'] or '미완료'} — 성공 주장과 불일치"
    if not any(got["head_sha"].startswith(s) for s in shas):
        return f"CI 실행 대상 커밋 {got['head_sha'][:12]} 이 보고서 SHA({shas[0]})와 다름"
    return None


def _probe_installed():
    """관리자 실행기 설치 여부 (True·False · 확인 불가 None) — elevated-task.ps1 -Action Status JSON."""
    ps1 = ROOT / ".claude" / "scripts" / "elevated-task.ps1"
    if os.name != "nt" or not ps1.is_file():
        return None
    try:
        out = subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps1),
                              "-Action", "Status"], capture_output=True, timeout=30,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        m = re.search(rb"\{.*\}", out, re.S)
        return bool(json.loads(m.group(0)).get("installed")) if m else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _commit_exists(sha: str) -> bool:
    return _git("cat-file", "-t", sha) == "commit"


# 12-05 사용자 합의 12 — «작업|커밋|commit <SHA>» (a~f 가 하나 이상 섞인 7~40자리만 · «1955 passed» 같은 숫자 오인 X)
_WORK_SHA = re.compile(r"(?:작업|커밋|commit)\s+(?=[0-9a-f]*[a-f])([0-9a-f]{7,40})\b")
# «게이트 … 트리 <해시> … N passed» (같은 줄)
_GATE_TREE = re.compile(r"게이트[^\n]{0,60}?트리\s+([0-9a-f]{7,40})\b[^\n]{0,40}?\d+\s+passed")


def _gate_record(prefix: str):
    """이 PC 의 격리 게이트 트리별 기록(.claude/state/regression-gate.<트리12>.json) 상태 — 'pass'·'regression' 등 · 없음 = None(미확인)."""
    d = ROOT / ".claude" / "state"
    try:
        for f in d.glob(f"regression-gate.{prefix[:12]}*.json"):
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if str(r.get("tree") or "").startswith(prefix):
                return str(r.get("status") or "")
    except OSError:
        return None
    return None


def _unchanged_line_indexes(prev, lines: list) -> set:
    """직전 보고와 줄 정렬해 변하지 않은 위치의 줄 번호 집합 (prev = 본문 문자열 · 줄 집합(옛 호출) · 없음)."""
    if not prev:
        return set()
    if isinstance(prev, str):
        import difflib
        a = [x.strip() for x in prev.splitlines()]
        b = [x.strip() for x in lines]
        out = set()
        for tag, _i1, _i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if tag == "equal":
                out.update(range(j1, j2))
        return out
    return {k for k, ln in enumerate(lines) if ln.strip() in prev}


def _ci_claim_not_negated(ln: str) -> bool:
    """CI 성공 주장이 있고, 그 주장이 든 구간(· ; | 로 나눈 조각) 안에 부정 표기가 없으면 True —
    줄 어딘가의 «없음» 이 다른 주장까지 면제하던 것 (0e15bbec 검토 · 주장 단위)."""
    for seg in re.split(r"[·;|]", ln):
        if _CLAIM_CI.search(seg) and not _CI_NEGATED.search(seg):
            return True
    return False


def truth_violations(text: str, installed=None, exists=os.path.exists, gate_status: str = "",
                     commit_exists=_commit_exists, ci_lookup=None, repo_slug=None, ci_known_lines=frozenset(),
                     gate_record=None) -> list:
    """보고서 본문과 실제 상태 대조 → 위반 목록 (빈 목록 = 통과). 사실값은 인자로 받아 시험에서 바꿔 끼운다.
    R371 후속 리뷰: 설치 상태 UNKNOWN 인데 설치 주장 · 삭제 주장과 경로가 다른 줄 · head 누락 · 형식만 맞는 가짜 SHA 도 막는다."""
    fm = _frontmatter(text) or {}
    status = str(fm.get("status") or "").upper()
    head = str(fm.get("head_commit") or "").strip()
    lines = text.splitlines()
    out = []
    # 직전 보고에 이미 있던 줄은 설치·삭제·CI 주장 모두 다시 판정하지 않는다 — 과거 기록 보존
    #   (R375 다른 PC 16da0a51 실측: 옛 절의 UI 문자열이 설치 주장으로 판정돼 보고 등록 자체가 거부됨)
    #   R375 0e15bbec 검토: 문자열 집합이면 옛 성공 문장을 새 절에 복제해도 생략됨 → 직전 보고와 줄 정렬(difflib)로
    #   «변하지 않은 위치» 의 줄만 건너뜀 (새로 끼운 줄 = 같은 문자열이라도 판정) · ci_known_lines 는 직전 보고 본문(문자열) 또는 줄 집합
    known_idx = _unchanged_line_indexes(ci_known_lines, lines)
    for k, ln in enumerate(lines):
        if k in known_idx:
            continue
        if _CLAIM_INSTALLED.search(ln) and not re.search(r"installed\s*[:=]\s*false|NOT_INSTALLED|미설치", ln, re.I):
            if installed is False:
                out.append(f"설치 주장인데 실측 installed:false — {ln.strip()[:100]}")
            elif installed is None:
                out.append(f"설치 상태 확인 불가(UNKNOWN)인데 설치 주장 — {ln.strip()[:100]}")
            break
    for i, ln in enumerate(lines):
        if _CLAIM_DELETED.search(ln) and i not in known_idx:
            near = " ".join(lines[max(0, i - 1):i + 3])          # 주장과 경로가 다른 줄(앞 1·뒤 2줄)이어도 대조
            for p in dict.fromkeys(_WIN_PATH.findall(near) + _POSIX_PATH.findall(near)):
                if exists(p.rstrip(".")):
                    out.append(f"삭제 주장인데 대상이 아직 있음(Test-Path True) — {p}")
    body_running = any(_RUNNING.search(ln) for ln in lines)
    if status == "PASS" and (gate_status.lower() == "running" or body_running):
        out.append("회귀 게이트가 RUNNING(진행 중)인데 상태 PASS")
    slug = None
    # abd6da1a 검토: 주장 줄이 그대로여도 앞뒤 증거 줄(SHA·링크)이 바뀌면 다시 판정 — 주장+앞뒤 줄 모두 변하지 않았을 때만 생략
    #   (빈 줄·머리 구분선·제목 줄은 증거가 아니므로 이웃 판정에서 제외)
    def _evidence_neighbor(j):
        t = lines[j].strip()
        return bool(t) and t != "---" and not t.startswith("#")
    ci_known = {k for k in known_idx
                if all(j in known_idx for j in (k - 1, k + 1) if 0 <= j < len(lines) and _evidence_neighbor(j))}
    for i, ln in enumerate(lines):
        if i not in ci_known and _ci_claim_not_negated(ln):
            # 실행 번호·링크가 앞뒤 줄에 있어도 증거로 인정 (단 그 줄이 다른 CI 주장이 아닐 때만 — _ci_claim_violation)
            if slug is None:
                slug = (repo_slug if repo_slug is not None else _origin_slug()).lower()
            why = _ci_claim_violation(lines, i, slug, ci_lookup or _ci_lookup)
            if why:
                out.append(f"{why} — {ln.strip()[:100]}")   # 원격 CI 실행 증거 없이 CI 성공 주장 → «원격 CI 증거 없음» 으로
    # 12-05 사용자 합의 12: 새로 쓴 줄의 «작업/커밋 <SHA>» 가 저장소에 없으면 위반 (잘못된 SHA) ·
    #   «게이트 … 트리 <해시> … passed» 가 이 PC 게이트 기록과 다르면 위반 (오래된·다른 트리 PASS) · 기록 없음 = 미확인(위반 X · 다른 PC)
    rec = gate_record if gate_record is not None else _gate_record
    for i, ln in enumerate(lines):
        if i in known_idx:
            continue
        for m in _WORK_SHA.finditer(ln):
            if not commit_exists(m.group(1)):
                out.append(f"저장소에 없는 커밋 SHA 주장({m.group(1)}) — {ln.strip()[:100]}")
        g = _GATE_TREE.search(ln)
        if g:
            st_ = rec(g.group(1))
            if st_ is not None and st_ != "pass":
                out.append(f"게이트 통과 주장인데 트리 {g.group(1)} 의 이 PC 기록 = {st_} — {ln.strip()[:100]}")
    claims_done = status == "PASS" or bool(_CLAIM_DEPLOYED.search(text))
    if claims_done and not _HEX40.match(head):
        out.append(f"head_commit 이 실제 40자리 SHA 가 아님({head or '누락'}) — PASS·DEPLOYED·DONE 주장 불가")
    elif claims_done and not commit_exists(head):
        out.append(f"head_commit {head[:12]} 이 저장소에 없는 커밋 — PASS·DEPLOYED·DONE 주장 불가")
    return out


def cmd_truth_check(target: str) -> int:
    p = COLLAB / "reports" / f"{target}.md" if _RID.match(target) else Path(target)
    if not p.is_file():
        print(f"[ai-collab] 보고서 없음: {p}", file=sys.stderr)
        return 2
    text = p.read_text(encoding="utf-8", errors="replace")
    inst = _probe_installed() if _CLAIM_INSTALLED.search(text) else None
    bad = truth_violations(text, inst, gate_status=str(_load(GATE, {}).get("status") or ""))
    for b in bad:
        print(f"[ai-collab] 진실 게이트 위반 {p.name}: {b}", file=sys.stderr)
    if not bad:
        print(f"[ai-collab] 진실 게이트 통과: {p.name}")
    return 1 if bad else 0


def cmd_check_requests() -> int:
    """requests/*.md 검증만 — 실행·승인으로 간주하지 않는다. 결과를 표준 출력으로 (파일 추가 생성 X)."""
    st = _state()
    rows = []
    ledger_reqs = _load(LEDGER, {}).get("requests", [])
    for p in sorted((COLLAB / "requests").glob("*.md")):
        txt = p.read_text(encoding="utf-8", errors="replace")
        m = re.search(r"^request_id:\s*\"?([^\"\n]+)", txt, re.M)
        b = re.search(r"^base_commit:\s*\"?([0-9a-f]{7,40})", txt, re.M)
        rid = (m.group(1).strip() if m else "")
        why = []
        if not _RID.match(rid):
            why.append("request_id 없음·형식 오류")
        if not b or not _git("cat-file", "-t", b.group(1)):
            why.append("기준 커밋 없음")
        if rid in st.get("handled", {}):
            why.append("이미 처리됨 (중복)")
        # post-R375: 같은 번호 원장 항목이 로컬 프롬프트 자동 행(prompt_sha256)이고 명시 연결([<rid>] desc 머리)이 없으면 다른 일일 수 있다
        #   → 자동 재번호·추측 연결 X · 표시만 (ok 판정은 바꾸지 않음 — 지시서 자체는 유효)
        collision = ""
        if _RID.match(rid) and not any(re.match(r"^\s*\[" + re.escape(rid) + r"\]", r.get("desc") or "") for r in ledger_reqs):
            same = next((r for r in ledger_reqs if r.get("id") == rid), None)
            if same and (same.get("prompt_sha256") or same.get("prompt_hash")):
                collision = "번호 충돌(로컬 자동 행) · 명시 연결 필요"
        rows.append({**({"collision": collision} if collision else {}),"file": p.name, "request_id": rid, "ok": not why, "why": why,
                     "next": "사용자가 대화에서 지시해야 실행 (GitHub 문서는 승인 아님)"})
    print(json.dumps(rows, ensure_ascii=False, indent=1))
    return 0


_VERDICTS = {"approved", "changes_requested"}
_SHA40 = re.compile(r"[0-9a-f]{40}")


def _frontmatter(txt: str):
    """문서 맨 앞의 YAML 머리 하나만 {키: 값} 으로 · 머리 없음·닫는 줄 없음·중복 키·형식 밖 줄 = None.
    R332 (외부 검토): 본문·인용문에 쓴 «verdict: approved» 를 승인으로 읽던 것 — 머리 밖은 보지 않는다."""
    lines = txt.lstrip("﻿").replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return None
    out = {}
    for ln in lines[1:]:
        if ln.strip() == "---":
            return out
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):[ \t]*(.*?)[ \t]*(?:#.*)?$", ln)
        if not m or m.group(1) in out:            # 들여쓴 줄·목록·중복 키 = 판정 불가
            return None
        val = m.group(2)
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
            val = val[1:-1]
        out[m.group(1)] = val
    return None                                    # 닫는 --- 없음


def _review_approves(rid: str, head: str, body_blob: str = "") -> bool:
    """reviews/<rid>.md 맨 앞 YAML 머리의 verdict 가 approved 이고 reviewed_commit(40자 SHA)이 보고서 head_commit 과 같을 때만 True.
    본문·인용문 값·중복 키·누락·잘못된 값·다른(이전) 커밋 검토·파일 없음 = False (보고서 유지).
    R375 75차 P0: body_blob 을 주면(같은 head 에서 본문이 갱신된 보고서) 검토 머리의 reviewed_report_blob 이 그 본문 blob 과 같아야 —
      head 만 같은 이전 승인을 새 본문 승인으로 보지 않는다 (값 없음·다름 = False)."""
    p = COLLAB / "reviews" / f"{rid}.md"
    try:
        fm = _frontmatter(p.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return False
    if not fm or not head:
        return False
    verdict = fm.get("verdict", "").lower()
    commit = fm.get("reviewed_commit", "")
    if verdict not in _VERDICTS or verdict != "approved":   # changes_requested·pending·오타 = 보존
        return False
    if not (bool(_SHA40.fullmatch(commit)) and commit == head):   # R329: 전체 40자 SHA 정확 일치
        return False
    return not body_blob or fm.get("reviewed_report_blob", "") == body_blob


def _prune_verified(p: Path, rid: str, ent: dict) -> str:
    """R375 77차 P0: 삭제 직전 실제 파일 검증 — 지운 경우 "" · 보존 사유 반환.
    ① 현재 파일 blob == state.report_blob (report 재실행 없이 본문이 바뀌었거나 기록이 없으면 = 미확인 → 보존)
    ② 검토 머리에 reviewed_report_blob 이 있으면 그것도 같아야 (호환: 없으면 head 승인 + ① 로 판정 · 본문 갱신 보고서는 _review_approves 가 필수로 요구)
    ③ 다른 쓰기와의 경합: 이름을 바꿔 떼어 낸 뒤 다시 해시 — 다르면 되돌린다 (그 자리에 새 파일이 생겼으면 덮지 않고 떼어 낸 파일 이름을 알림)."""
    want = ent.get("report_blob") or ""
    cur = _git("hash-object", str(p)) if p.is_file() else ""
    if not want or not cur:
        return "보고서 blob 기록 없음·확인 불가 (미확인 = 보존)"
    if cur != want:
        return f"현재 본문 {cur[:8]} ≠ 보고 기록 {want[:8]} (report 재실행 전 변경 = 승인 대상 아님)"
    try:
        fm = _frontmatter((COLLAB / "reviews" / f"{rid}.md").read_text(encoding="utf-8", errors="replace")) or {}
    except OSError:
        fm = {}
    rb = fm.get("reviewed_report_blob", "")
    if rb and rb != cur:
        return f"검토한 본문 {rb[:8]} ≠ 현재 {cur[:8]}"
    aside = p.with_name(f"{p.name}.prune.{os.getpid()}")
    try:
        os.replace(p, aside)
    except OSError as e:
        return f"떼어 내기 실패 {type(e).__name__}"
    got = _git("hash-object", str(aside))
    if got == want:
        aside.unlink()
        return ""
    if not p.exists():
        os.replace(aside, p)
        return f"떼어 내는 사이 본문이 바뀜 {got[:8]} — 되돌림"
    return f"떼어 내는 사이 새 파일이 생김 — 떼어 낸 본문은 {aside.name} 로 보존"


@_locked
def cmd_prune() -> int:
    """검토 끝난(reviewed) 완료(PASS) 보고서만 지운다 · 미완료·승인 대기·검토 전은 남긴다 · 내용은 Git 이력에 보존."""
    st = _state()
    gone = []
    for rid, ent in list(st["requests"].items()):
        # R329 (외부 검토): 검토 파일이 «있기만» 하면 지우던 것 → 명시 승인 + 승인한 커밋 = 이 보고서 커밋일 때만
        body = ent.get("report_blob", "") if ent.get("report_body_updated_at") else ""   # 75차: 본문 갱신 뒤 = 그 본문을 본 승인만
        if _review_approves(rid, ent.get("head_commit", ""), body) and ent.get("status") == "PASS" and ent.get("report"):
            p = COLLAB / ent.get("report", f"reports/{rid}.md")
            # 79차 P0: 파일이 없거나 reports 밖을 가리키면 «정상 정리» 가 아니다 — 종전엔 검증을 건너뛰고 원장 report 를 비웠다
            try:
                inside = p.resolve().is_relative_to((COLLAB / "reports").resolve())
            except (OSError, ValueError):
                inside = False
            why = ("보고서 경로가 reports 밖 (원장 보존)" if not inside else
                   "보고서 파일 없음 — 정리 대상 확인 불가 (원장 보존)" if not p.is_file() else _prune_verified(p, rid, ent))
            if why:
                print(f"[ai-collab] 정리 보류 {rid} — {why}", file=sys.stderr)
                continue
            ent["report"] = ""
            ent["pruned_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            gone.append(rid)
    _save_state(st)
    print(f"[ai-collab] 정리 {len(gone)}건: {' '.join(gone) or '없음'}")
    return 0


_GENERATED_SECTIONS = {"커밋", "변경 파일", "시험", "남은 문제"}   # report 가 매번 다시 만드는 절 (나머지는 보존)


def _lease_sec() -> int:
    try:
        return max(60, int(os.environ.get("AI_COLLAB_LEASE_SEC", "1200")))
    except ValueError:
        return 1200


def _hold_sec() -> int:
    """같은 판 처리 중 임대 갱신 상한 (첫 전달부터) — 기본 임대 6배 · AI_COLLAB_HOLD_SEC 로 조정."""
    try:
        return max(_lease_sec(), int(os.environ.get("AI_COLLAB_HOLD_SEC", str(_lease_sec() * 6))))
    except ValueError:
        return _lease_sec() * 6


def _reported_after_change(st: dict, rid: str, path: str) -> bool:
    """이 요청의 보고서가 요청 파일의 마지막 변경(원격 기본 브랜치 커밋 시각) 뒤에 만들어졌나. 확인 불가 = False (다시 알림 쪽)."""
    at = ((st.get("requests") or {}).get(rid) or {}).get("reported_at")
    ct = _last_commit_times().get(path)        # R375 5차: 파일마다 git log 대신 한 번 읽은 경로별 시각
    if not at or ct is None:
        return False
    try:
        a = datetime.fromisoformat(at)
        changed = datetime.fromtimestamp(ct, tz=timezone.utc) if a.tzinfo else datetime.fromtimestamp(ct)
        return changed < a       # 같은 초 = 다시 알림 쪽
    except (ValueError, OverflowError, OSError):
        return False


def _remote_files() -> dict:
    """원격 기본 브랜치(_remote_ref) 의 requests/·reviews/ 파일 {경로: blob} (.gitkeep 제외)."""
    out = {}
    if not _remote_ref():          # BLOCKED — 빈 브랜치 이름으로 조회하면 «파일 없음» 으로 보인다
        return out
    for ln in _git("ls-tree", "-r", _remote_ref(), "--", ".ai-collab/requests", ".ai-collab/reviews").splitlines():
        meta, _, path = ln.partition("\t")
        if path and not path.endswith(".gitkeep") and meta:
            out[path] = meta.split()[-1]
    return out


def _ack(st: dict, path: str, blob: str) -> None:
    """처리 확정 — 이 내용(blob)은 다시 알리지 않는다. 처리 중 표시는 지운다."""
    st.setdefault("seen", {})[path] = blob
    # 8397fe4c: 처리 확정 증거 — 어느 판을 언제 확정했는지 (seen 은 blob 만 있어 «최신 처리 확정» 을 보고에 연결할 근거가 없었다)
    st.setdefault("acked", {})[path] = {"blob": blob, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    st.setdefault("inflight", {}).pop(path, None)


_LAST_CT: dict = {}   # 한 번의 확인(pending·poll) 동안만 쓰는 {경로: 마지막 커밋 시각} — git log 1회로 전부
#   (R375 5차: 파일마다 git log 2회 = 실측 54회·7초 → 세션 시작 훅 10초 제한에서 잘려 미처리 리뷰가 주입되지 않음)
#   확인을 시작할 때마다 비운다 (fetch 로 원격 기본 브랜치가 바뀌었을 수 있음 · 오래 도는 wait 루프에서도 최신).


def _last_commit_times() -> dict:
    """원격 기본 브랜치 기준 .ai-collab/ 아래 경로별 마지막 커밋 시각 (이번 확인 안에서는 다시 읽지 않는다)."""
    if "t" in _LAST_CT:
        return _LAST_CT["t"]
    out: dict = {}
    hashes: dict = {}
    ct = h = None
    if not _remote_ref():
        _LAST_CT["t"], _LAST_CT["h"] = out, hashes
        return out
    # R375 7차: 경로별 마지막 커밋 해시도 같은 1회 조회로 (응답 커밋이 그 후손인지 확인하는 근거)
    for ln in _git("log", "--format=@@CT %ct %H", "--name-only", _remote_ref(), "--", ".ai-collab").splitlines():
        if ln.startswith("@@CT "):
            parts = ln[5:].split()
            ct = parts[0] if parts else None
            h = parts[1] if len(parts) > 1 else None
        elif ln.strip() and ct and ct.isdigit():
            out.setdefault(ln.strip(), int(ct))   # 최신 커밋부터 나오므로 처음 본 값 = 마지막 커밋
            if h:
                hashes.setdefault(ln.strip(), h)
    _LAST_CT["t"], _LAST_CT["h"] = out, hashes
    return out


def _report_blobs() -> dict:
    """원격 기본 브랜치의 reports/ {경로: blob} — 확인 1회 안에서 1번만 (ls-tree)."""
    if "r" not in _LAST_CT:
        out = {}
        if _remote_ref():
            for ln in _git("ls-tree", "-r", _remote_ref(), "--", ".ai-collab/reports").splitlines():
                meta, _, path = ln.partition("\t")
                if path and meta:
                    out[path] = meta.split()[-1]
        _LAST_CT["r"] = out
    return _LAST_CT["r"]


def _prefetch_all(remote: dict) -> None:
    """확인 1회의 묶음 조회: 지시·리뷰·보고서 blob 머리 1번 → 그 안의 head·reviewed_commit 커밋 확인 1번."""
    blobs = list(remote.values()) + list(_report_blobs().values())
    _prefetch(blobs, [])
    g = _gc()
    commits = []
    for b in blobs:
        fm = g["fm"].get(b) or {}
        commits += [fm.get("head_commit", ""), fm.get("reviewed_commit", "")]
    _prefetch([], commits)


def _report_newer_on_remote(rid: str, path: str) -> bool:
    """원격 기본 브랜치에서 reports/<rid>.md 의 마지막 커밋이 지시·리뷰 파일의 마지막 커밋보다 나중이면 True (그 판은 보고됨)."""
    times = _last_commit_times()
    rep, src = times.get(f".ai-collab/reports/{rid}.md"), times.get(path)
    return bool(rep is not None and src is not None and rep > src)


def _answered(rid: str, path: str, seen_commit: str = "") -> bool:
    """공통 응답 계약 (지시·리뷰 공통 · R375 7차 검토 P0) — 이 판에 «보고로 답했다» 는 증거가 모두 있어야 True:
    ① 보고서가 지시·리뷰 파일의 마지막 변경 뒤에 올라감 ② 보고서 head_commit 이 저장소에 실제로 있는 커밋
    ③ 그 커밋이 지시·리뷰 파일을 마지막으로 바꾼 커밋의 후손 (무관한·이전 커밋으로 가려지지 않음)
    ④ 리뷰면 리뷰가 본 커밋(seen_commit)과 다름 (보고서 문서만 고친 경우 제외).
    하나라도 확인 불가 = False (다시 알림 쪽 · 열린 PARTIAL 의 같은 판 재전달은 poll 의 임대·백오프가 막는다)."""
    if not _report_newer_on_remote(rid, path):
        return False
    rb = _report_blobs().get(f".ai-collab/reports/{rid}.md")
    rep = _blob_fm(rb) if rb else (_frontmatter(_git("show", f"{_remote_ref()}:.ai-collab/reports/{rid}.md")) or {})
    head = rep.get("head_commit", "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{7,40}", head):
        return False                                # head 가 SHA 가 아님(PENDING 등) = 새 작업으로 답했다는 증거 없음
    return _linked_commit(path, head, seen_commit, need_src=False)


def _linked_commit(path: str, head: str, seen_commit: str = "", need_src: bool = True) -> bool:
    """응답 커밋 연결 계약 (원격 보고서·state 기록 공통 · R375 8차 검토 P0):
    head 가 저장소에 실제로 있는 커밋 · 리뷰가 본 커밋(seen_commit)과 다름 · 지시·리뷰 파일을 마지막으로 바꾼 커밋의 후손.
    need_src=True(state 기록) 면 그 «마지막으로 바꾼 커밋» 을 모를 때도 False — 오프라인·기록 손상에서 시각·blob 만으로 답함 처리 X."""
    full = _full_commit(head)
    if not full:
        return False                                # 저장소에 없는 커밋 (형식만 맞는 SHA)
    if seen_commit and full == seen_commit.lower():
        return False                                # 리뷰가 본 그 커밋 = 문서만 고침 (짧은 SHA 도 풀어서 비교)
    src = (_LAST_CT.get("h") or {}).get(path)
    if not src:
        return not need_src
    return _is_ancestor(src, full)                  # 응답 커밋이 지시·리뷰보다 앞서거나 다른 갈래면 False


def _answered_state(st: dict, rid: str, path: str, blob: str = "") -> bool:
    """report 명령이 state.json 에 남긴 보고(아직 원격에 없을 수 있음)를 응답 증거로 확인 — 기록된 head_commit 이 저장소에 있는
    커밋이어야 하고 ① 새 기록: 그 보고가 답한 판(answered[path]) = 지금 판 (해당 blob 에 대한 응답 증거 · 판이 바뀌면 다시 전달)
    ② answered 가 없는 옛 기록(R375 7차 이전): 지시 변경 뒤 보고(reported_at) — 옛 PARTIAL 이 한꺼번에 재전달되지 않게."""
    ent = (st.get("requests") or {}).get(rid) or {}
    # R375 8차 검토 P0: 예전엔 새 기록 = blob 일치만, 옛 기록 = 보고 시각만으로 답함 처리 →
    #   둘 다 응답 커밋 연결 계약(_linked_commit: 실제 커밋 · 리뷰가 본 커밋 아님 · 지시·리뷰 커밋의 후손 · 모르면 False)을 먼저 통과해야 한다
    seen_commit = ""
    if path.startswith(".ai-collab/reviews/") and blob:
        sc = _blob_fm(blob).get("reviewed_commit", "")
        seen_commit = sc if _SHA40.fullmatch(sc) else ""
    if not _linked_commit(path, ent.get("head_commit", ""), seen_commit):
        return False
    if isinstance(ent.get("answered"), dict):
        return bool(blob) and ent["answered"].get(path) == blob
    return _reported_after_change(st, rid, path)    # 옛 기록(answered 없음) = 연결 계약 + 변경 뒤 보고 둘 다


def _review_answered(rid: str, path: str, blob: str) -> bool:
    """리뷰에 답한 보고 = 리뷰 뒤에 올라간 보고서 + 그 보고서의 head_commit 이 리뷰가 본 커밋(reviewed_commit)과 다름.
    R375 6차 검토: 보고서 오타·문서만 고쳐 다시 올리면(head_commit 그대로) 시각만으로는 «답함» 이 돼 미처리 리뷰가 가려졌다.
    리뷰 머리에 reviewed_commit 이 없으면 시각만 본다 (옛 형식) · 보고서를 못 읽으면 답 안 함(다시 알림 쪽)."""
    seen_commit = _blob_fm(blob).get("reviewed_commit", "") if blob else ""
    #   짧은 SHA(8자리) 도 같은 커밋이면 «문서만 고침» (실측 R375 79ad3742) — _answered 가 rev-parse 로 풀어 비교
    return _answered(rid, path, seen_commit if _SHA40.fullmatch(seen_commit) else "")


_LOCAL_BLOBS: dict = {}


def _local_blob(path: str):
    """로컬 HEAD 에 커밋된 그 협업 파일의 blob — "" = HEAD 에 없음 · None = 확인 불가(git 실패).
    R594 16:12 리뷰 ACK-05: 예전엔 둘 다 "" 라 «확인 불가» 가 옛 판정(reported·legacy)으로 통과했고, 실패한 조회도
    같은 HEAD 로 캐시돼 재시도가 안 됐다 → 성공한 조회만 캐시 (실패는 다음 호출이 다시 읽는다)."""
    head = _git("rev-parse", "HEAD")
    if not _SHA40.fullmatch(head or ""):
        return None
    if _LOCAL_BLOBS.get("_head") != head:
        listing = _git("ls-tree", "-r", "HEAD", "--", ".ai-collab")
        if not listing:
            return None          # .ai-collab 이 HEAD 에 아예 없거나 조회 실패 — 구분 못 하면 확인 불가 (캐시 X)
        _LOCAL_BLOBS.clear()
        _LOCAL_BLOBS["_head"] = head
        for ln in listing.splitlines():
            parts = ln.split(None, 3)
            if len(parts) == 4:
                _LOCAL_BLOBS[parts[3].replace("\\", "/")] = parts[2]
    return _LOCAL_BLOBS.get(path, "")


def _received(path: str, blob: str) -> bool:
    """이 저장소가 그 판(blob)을 실제로 받았나 = 로컬 HEAD 사본 blob 과 같음. 없음·확인 불가·다른 판 = False."""
    return bool(blob) and _local_blob(path) == blob


def _classify(st: dict, path: str, blob: str) -> str:
    """pending(세션 시작·프롬프트)과 poll(대기)이 같은 기준으로 판정 (R375 6차 검토: 둘이 따로 판정해 어긋나던 것 공통화).
    seen = 이 판 처리 확정 · legacy = R332 이전 처리 지시 · reported = 이 판 뒤 보고됨 · approved = 승인 리뷰 · pending = 할 일."""
    m = _ACK_PATH.fullmatch(path)
    if not m:
        return "seen"
    kind, rid = m.groups()
    # R594 16:12 리뷰 ACK-05: 받은 판 확인을 seen·legacy·보고 판정보다 먼저 — 로컬 HEAD 에 없음·확인 불가·다른 판이면
    #   seen=A·answered=True 여도 pending (다운로드·보고 기록만으로 처리 완료 X). 승인 리뷰는 할 일이 아니라 기존 계약 유지.
    if not (kind == "reviews" and _verdict_of(blob) == "approved") and not _received(path, blob):
        return "pending"
    if (st.get("seen") or {}).get(path) == blob:
        return "seen"
    if kind == "requests":
        if rid in (st.get("handled") or {}) and path not in (st.get("seen") or {}):
            return "legacy"
        # R375 7차: 시각 단독(_reported_after_change · state.json 기록 시각) 판정 제거 → 리뷰와 같은 응답 계약
        #   report 명령이 남긴 state 기록(PARTIAL 보고 · 아직 push 전)도 같은 계약을 통과할 때만 인정 — 같은 판 재전달 금지 유지
        return "reported" if (_answered(rid, path) or _answered_state(st, rid, path, blob)) else "pending"
    if _verdict_of(blob) == "approved":           # 정확 일치만 (endswith 금지 · R375 6차)
        return "approved"
    return "reported" if _review_answered(rid, path, blob) else "pending"


def pending_lines(fetch_timeout: float = 8.0) -> list:
    """R372: 세션 시작용 읽기 전용 확인 — 처리 확정(seen) 안 된 requests/·reviews/ 를 한 줄씩 (inflight·state 쓰기 X).
    fetch 가 안 되면 이미 받아 둔 원격 기본 브랜치 기준으로 (오프라인이어도 아는 만큼은 알린다)."""
    _LAST_CT.clear()
    out = []
    try:
        r = _run_net(["git", "-C", str(ROOT), "fetch", "-q", "origin"], fetch_timeout)
        if r.returncode != 0:
            out.append(f"(원격 확인 실패 — 마지막으로 받아 둔 {_remote_ref()} 기준)")
    except (subprocess.SubprocessError, OSError):
        out.append(f"(원격 확인 시간 초과 — 마지막으로 받아 둔 {_remote_ref()} 기준)")
    if not _remote_ref():                       # R589 리뷰 1번: 브랜치 미확인 = «없음» 이 아니라 BLOCKED
        return out + [_BLOCKED_REF]
    st = _state()
    # 완료 여부 = 협업 보고 기록(state.json requests · PASS) — 원장 ID(대화 요청 R###)와 협업 ID 가 겹쳐 엉뚱한 요청이
    #   «완료» 로 보이던 것(실측: 원장 R375 = '삭제 했다매' 대화 요청) 때문에 원장은 보지 않는다
    done = {rid for rid, ent in (st.get("requests") or {}).items() if (ent or {}).get("status") == "PASS"}
    items = []
    remote = _remote_files()
    _prefetch_all(remote)                        # R375 7차: 응답 계약 확인용 조회를 묶어서 (개별 72회 → 1~2회)
    for path, blob in sorted(remote.items()):
        if _classify(st, path, blob) != "pending":
            continue
        kind, rid = _ACK_PATH.fullmatch(path).groups()
        if kind == "reviews":
            v = _review_verdict(blob) or "판정 없음"
            again = " · 완료 처리된 요청에 온 새 수정 요청 → 원장 재개" if rid in done else ""
            items.append(f"- 리뷰 {rid}: {v}{again} → 지적 사항 수정·시험·push·보고 (`{path}` · blob {blob[:8]})")
        else:
            items.append(f"- 지시 {rid}: 미처리 → 읽고 실행 (`{path}`)")
    # R375 6차 검토: fetch 실패만 있고 받아 둔 판 기준 할 일이 없으면 빈 목록 = «없음» 처럼 보였다 → 확인 불가를 그대로 알림
    if out and not items:
        res = out + ["(받아 둔 판 기준 미처리 없음 — 원격 최신 여부 UNKNOWN)"]
    else:
        res = (out + items) if items else []
    _write_pending_cache(res, ok=not out)      # 프롬프트 경로(prompt_notice)는 이 결과만 읽는다 (네트워크 X)
    _gc_save()
    return res


_DELIVER_MAX = 4000      # 한 판 전달 본문 상한 (매 poll 장문 전체를 모델에 넘기지 않음)
_DELIVER_DIFF_MAX = 12000
_BLOB_MAX = 2 * 1024 * 1024   # 리뷰·지시 원문 읽기 상한 (바이트 · 환경 변수 AI_COLLAB_BLOB_MAX 로 조정)
_DIFF_LINES_MAX = 4000        # 줄 단위 순서 비교(SequenceMatcher · 최악 제곱 비용) 상한 · 넘으면 개수 기반 선형 비교


def _line_diff(a: list, b: list) -> list:
    """이전 판 a → 새 판 b 의 삭제(- )·추가(+ ) 줄. R375 38차 검토 P0: autojunk=False 순서 비교는 반복 줄이 많은 장문에서
    비용이 제곱으로 커진다 → 두 판 합이 상한 이하일 때만 순서 비교 · 넘으면 줄 개수 차이(Counter)로 선형 시간 (순서 대신 개수 보존)."""
    # R375 39차 검토 P0: 개수 비교(Counter)는 같은 줄 집합의 순서 변경(제약·예외 위치 이동)을 잃고, 순서 변경과 추가가
    #   섞이면 추가만 전달됐다 → ① 공통 앞·뒤 줄을 선형으로 떼어 낸 가운데만 비교 (대부분의 수정은 여기서 정확한 순서 비교)
    #   ② 가운데도 상한을 넘으면 개수 비교 + 순서 변경 검사(남은 공통 줄의 순서가 두 판에서 다른가 · 선형) →
    #   다르면 맨 앞에 _REORDER_MARK (전달 쪽이 «전체판 검증 필요» 로 표시 · 위치를 추측해 보여 주지 않음)
    p, n = 0, min(len(a), len(b))
    while p < n and a[p] == b[p]:
        p += 1
    q = 0
    while q < n - p and a[len(a) - 1 - q] == b[len(b) - 1 - q]:
        q += 1
    ma, mb = a[p:len(a) - q], b[p:len(b) - q]
    if len(ma) + len(mb) <= _DIFF_LINES_MAX:
        import difflib
        out = []
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, ma, mb, autojunk=False).get_opcodes():
            if tag in ("delete", "replace"):
                out += ["- " + ln for ln in ma[i1:i2]]
            if tag in ("insert", "replace"):
                out += ["+ " + ln for ln in mb[j1:j2]]
        return out
    from collections import Counter
    ca, cb = Counter(ma), Counter(mb)
    gone, add = ca - cb, cb - ca
    out, kept_a, kept_b = [], [], []
    for ln in ma:                      # 이전 판 순서대로 사라진 줄
        if gone[ln] > 0:
            out.append("- " + ln)
            gone[ln] -= 1
        else:
            kept_a.append(ln)
    for ln in mb:                      # 새 판 순서대로 생긴 줄
        if add[ln] > 0:
            out.append("+ " + ln)
            add[ln] -= 1
        else:
            kept_b.append(ln)
    if kept_a != kept_b:
        out.insert(0, _REORDER_MARK)
    return out


_REORDER_MARK = "! 순서 변경 있음 — 장문이라 줄 위치를 보존해 비교하지 못함 · 전체판을 읽어 위치를 확인할 것"


def _read_blob(blob: str):
    """blob 원문 (검증됨) 또는 None — git 객체 해시 sha1("blob <길이>\\0" + 내용) 이 blob id 와 같을 때만.
    R375 37차 검토 P0: cat-file 실패 = 빈 문자열이 정상 판처럼 전달됐다."""
    import hashlib
    if not blob or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", blob):
        return None
    # R375 38차 검토 P0: ⓐ 크기 확인 없이 전체를 메모리에 올렸다 → 먼저 객체 크기(cat-file -s)를 보고 상한 초과면 읽지 않음
    #   (None = 전달·수신 기록 X · stderr 에 읽기 실패 · 사람이 전체 명령으로 읽음) ⓑ errors=replace 는 깨진 바이트를
    #   조용히 바꿔 «검증된 원문» 이 아니게 됐다 → 엄격 디코딩 · 실패 = None
    try:
        lim = int(os.environ.get("AI_COLLAB_BLOB_MAX", str(_BLOB_MAX)))
        s = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-s", blob], capture_output=True, text=True, timeout=30, **_cf())
        if s.returncode != 0 or not s.stdout.strip().isdigit() or int(s.stdout) > lim:
            return None
        r = subprocess.run(["git", "-C", str(ROOT), "cat-file", "blob", blob], capture_output=True, timeout=30, **_cf())
    except (subprocess.SubprocessError, OSError, ValueError):
        return None
    if r.returncode != 0:
        return None
    h = hashlib.sha1 if len(blob) == 40 else hashlib.sha256      # sha256 객체 형식 저장소
    if h(b"blob %d\0" % len(r.stdout) + r.stdout).hexdigest() != blob:
        return None
    try:
        return r.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _delivery_text(st: dict, path: str, blob: str, prev_inflight: str = "") -> str:
    """R375 36차 검토 P0: 종전 cat-file[:4000] = 앞부분만 → 51,663자 리뷰 맨 끝의 새 지시가 잘려 전달되지 않았다.
    상한 안 = 전체 · 넘으면 ① 이전에 받은 판(답한 판·처리 확정 판·직전 전달 판)이 있으면 그 판 대비 추가·변경 줄만
    ② 없으면 머리말 + 마지막 절. 잘랐으면 전체 글자 수·blob·전체 읽기 명령을 맨 앞에 표시 (조용한 잘림 X).
    R375 37차 검토 P0: ⓐ 읽기 실패(빈 값)를 «짧은 판» 으로 정상 전달하던 것 → 내용 해시를 blob id 와 대조해
    맞지 않으면 None (호출자는 전달·수신 기록을 하지 않음) ⓑ 추가·변경 줄만 = 삭제만 있는 변경·삭제된 제약을 놓침 →
    삭제 줄(-)·추가 줄(+) 모두 · 차이가 비면(공백·줄 끝만 바뀜) 머리말 + 마지막 절로."""
    full = _read_blob(blob)
    if full is None:
        return None
    if len(full) <= _DELIVER_MAX:
        return full
    m = _ACK_PATH.fullmatch(path)
    rid = m.group(2) if m else ""
    prev = [b for b in (((st.get("requests") or {}).get(rid) or {}).get("answered", {}).get(path, ""),
                        (st.get("seen") or {}).get(path, ""), prev_inflight) if b and b != blob]
    old = _read_blob(prev[0]) if prev else None
    note = f"[전체 {len(full)}자 · blob {blob} · 전체: git cat-file -p {blob}]"
    if old:
        diff = _line_diff(old.splitlines(), full.splitlines())   # 비교 정본 (38차: 장문 반복 줄 선형 처리)
        body = "\n".join(diff)
        if body.strip():
            cut = len(body) > _DELIVER_DIFF_MAX
            # R375 40차 검토 P1: 바뀐 줄 자체가 잘린 전달도 전체판 검증 대상 (순서 변경과 같은 표시 · ACK 는 read 증거 필요)
            full_req = " [전체판 검증 필요]" if (diff and diff[0] == _REORDER_MARK) or cut else ""
            return (f"{note}{full_req} 이전 판 {prev[0][:8]} 대비 바뀐 줄만 (- 삭제 · + 추가){' (바뀐 줄도 잘림 — 전체 명령으로 읽을 것)' if cut else ''}\n"
                    + body[:_DELIVER_DIFF_MAX])
    fm_end = full.find("\n---", 4) + 4 if full.startswith("---") else 0
    last = full.rfind("\n## ")
    tail = full[last + 1:] if last > fm_end else full[-_DELIVER_MAX:]
    cut = len(tail) > _DELIVER_DIFF_MAX
    # R375 41차 검토 P0: 이 경로는 비교할 이전 판이 없어 본문 가운데를 통째로 뺀다 → 마지막 절이 짧아도 항상 전체판 요구
    return (f"{note} [전체판 검증 필요] 머리말 + 마지막 절만{' (마지막 절도 잘림)' if cut else ''}\n"
            + full[:fm_end].rstrip() + "\n…\n" + tail[:_DELIVER_DIFF_MAX])


def cmd_poll() -> int:
    """R330 5분 주기 확인 1회분 — origin 을 받아 requests/·reviews/ 에서 아직 처리 확정 안 된 파일만 알린다.
    새 파일 있음 = 0 (내용 출력 · «처리 중» 표시) · 없음·처리 중만 = 3 · fetch 실패 = 2 · 원격 기본 브랜치 미확인 = 4 (BLOCKED). 실행·승인으로 간주하지 않는다.
    R332 (외부 검토): 알리기만 해도 seen(처리 확정)으로 적어, 세션이 처리 도중 끊기면 다음 주기에 사라지던 것 →
    poll 은 inflight(처리 중 · 임대 시간)만 적고, 처리 확정(seen)은 보고(report)·ack 가 적는다.
    임대 시간 안 = 다른 주기·세션이 같은 요청을 겹쳐 받지 않음 · 지나면 다시 전달 (중단·재시작 복구)."""
    _LAST_CT.clear()
    try:
        r = _run_net(["git", "-C", str(ROOT), "fetch", "-q", "origin"], 60)
    except (subprocess.SubprocessError, OSError) as e:   # R355: 시간 초과 = fetch 실패 (2)
        print(f"[ai-collab] fetch 실패: {type(e).__name__}", file=sys.stderr)
        return 2
    if r.returncode != 0:
        print(f"[ai-collab] fetch 실패: {(r.stderr or '').strip()[:160]}", file=sys.stderr)
        return 2
    if not _remote_ref():                       # R589 리뷰 1번: fetch 성공·브랜치 미확인 = BLOCKED 4 (정상 무변경 3 과 구별)
        print(_BLOCKED_REF, file=sys.stderr)
        return 4
    # R375 38차 검토 P0: 네트워크 fetch(최대 60초)까지 state 잠금을 쥐면 report·ack 가 그동안 막힌다 →
    #   잠금은 state 읽기→판정→쓰기 구간(_poll_apply)만
    # R375 39차 검토: 잠금 밖에서 reflog·작업 커밋을 미리 계산해 두고(_PCACHE) 잠금 안에서는 재사용 · 끝나면 비움
    _PCACHE.clear()
    _PCACHE["on"] = True                         # 재사용은 이 poll 안에서만 (다른 명령·다음 poll 은 새로 계산)
    _POLL_POST.clear()
    try:
        _work_head()
        rc = _poll_apply()
    finally:
        _PCACHE.clear()
    post = dict(_POLL_POST)
    _POLL_POST.clear()
    reported, busy = post.get("reported") or [], post.get("busy")
    left = cmd_queue(quiet=True) if reported else 0   # R354: 다시 깨우지 않는 대신 남은 일을 재개 큐에 남김 (개선 23: 잠금 밖)
    if busy is not None:
        print(f"[ai-collab] 새 요청·검토 없음{f' (처리 중 {len(busy)}건: ' + ' '.join(busy) + ')' if busy else ''}"
              f"{f' (보고됨·미확정 {len(reported)}건 · ' + (f'남은 실행 가능 항목 {left} → next-actions collab)' if left >= 0 else '재개 큐 기록 실패 — stderr·state.json queue_error)') if reported else ''}")
    return rc


_POLL_POST: dict = {}   # 개선 23: 잠금 안 판정 결과 → 잠금 밖 후처리(큐 갱신·출력)


@_locked
def _poll_apply() -> int:
    _PENDING_DELIV.clear()
    st = _state()
    seen = st.setdefault("seen", {})
    inflight = st.setdefault("inflight", {})
    handled = st.get("handled", {})
    now = datetime.now(timezone.utc)
    new, busy, reported, changed, unread = [], [], [], False, []
    remote = _remote_files()
    _prefetch_all(remote)
    for path, blob in remote.items():
        # 판정 정본 = _classify (pending_lines 와 같은 기준 · R375 6차 검토 공통화 · 아래 이력은 _classify 안에 그대로 반영)
        #   legacy: R332 이전에 처리한 지시 (handled 만 있음) — 재실행 X
        # R346 후속 9 (2026-11-20): 보고서(PARTIAL·BLOCKED)를 이미 올린 요청이 임대 시간마다 영원히 다시 전달돼
        #   (처리 확정은 연결 커밋·완료가 있어야 함 · R347~R349 = 20분마다 대기가 깨어나 할 일 없이 모델 호출) →
        #   요청 파일의 마지막 변경 뒤에 보고서가 있으면 «이 판은 보고됨» (열린 상태 유지 · 확정 X · 요청이 바뀌면 다시 전달).
        # R375 후속 (2026-11-24): 세션 시작 목록(pending_lines)과 대기(poll)의 «보고됨» 판정이 달랐다 —
        #   poll 은 state.json 기록만 봐서 손으로 쓴 보고서(R363·R364 등)가 있는 지시·리뷰를 계속 «새 것» 으로 돌려
        #   wait 가 켜지자마자 끝났다 (리뷰를 기다리는 루프가 실제로는 돌지 못함). → 같은 git 이력 워터마크를 쓴다.
        #   승인 리뷰 = 할 일 없음 (pending 과 같은 기준 · 정확 일치만)
        kind = _classify(st, path, blob)
        if kind == "seen":
            continue
        if kind in ("legacy", "approved"):
            _ack(st, path, blob)
            changed = True
            continue
        if kind == "reported":
            reported.append(path)
            continue
        cur = inflight.get(path) or {}
        same = cur.get("blob") == blob
        n = int(cur.get("n", 0) or 0) if same else 0
        if same:
            try:
                age = (now - datetime.fromisoformat(cur.get("at", ""))).total_seconds()
            except ValueError:
                age = _lease_sec()
            # R364 (2026-11-23): 내용이 그대로인데 20분마다 무기한 재전달(백오프 없음) → 재전달할 때마다 간격 2배 (최대 16배)
            if age < _lease_sec() * (2 ** min(n, 4)):
                busy.append(path)
                continue
            # R375 36차 검토 P0: 작업 한 바퀴(약 40분)가 임대(20분)보다 길어 처리 중인 같은 판이 재전달됐다 →
            #   전달 뒤 새 작업 커밋이 생겼으면(세션 살아 있음 = 하트비트) 임대만 갱신 · 없으면 죽은 세션 → 종전대로 재전달 ·
            #   첫 전달부터 상한(_hold_sec) 넘으면 갱신 X (무한 임대 금지)
            try:
                hold = (now - datetime.fromisoformat(cur.get("first") or cur.get("at", ""))).total_seconds()
            except ValueError:
                hold = float("inf")
            wh = _work_head()
            # R375 37차 검토 P0: 아무 새 커밋 = 생존 증거 X (다른 요청·다른 PC 작업도 갱신시켰다) →
            #   전달 뒤 새 커밋 중 제목에 이 요청 ID 가 든 작업 커밋이 있을 때만 (보고 연결과 같은 _commits_for 기준)
            m_rid = _ACK_PATH.fullmatch(path)
            alive = bool(cur.get("wh") and wh and wh != cur["wh"] and m_rid
                         and _commits_for(m_rid.group(2), cur["wh"], wh))
            # R375 38차 검토 P0: 같은 요청 ID 라도 다른 PC·다른 세션의 커밋은 이 전달을 받은 세션의 생존 증거가 아니다 →
            #   ⓐ 이 작업본에서 직접 만든 커밋(reflog commit)이고 전달 시각 이후일 것 ⓑ 전달을 받은 세션과 지금 확인하는
            #   세션이 같을 것 (세션 태그가 둘 다 있을 때 · 다르면 받은 세션이 끊긴 것 → 지금 세션에 재전달)
            if alive:
                try:
                    t_at = datetime.fromisoformat(cur.get("first") or cur.get("at", "")).timestamp()
                except ValueError:
                    t_at = float("inf")
                local = {c for c, ts in _local_commits() if ts >= t_at - 1}
                alive = any(c in local for c, _s in _commits_for(m_rid.group(2), cur["wh"], wh))
            # R375 39차 검토 P0: ⓐ sid 한쪽이 없으면(세션 밖 실행·옛 기록) 생존 확정 X — 양쪽이 있고 같을 때만
            #   ⓑ 다른 세션이 poll 했다는 사실만으로 받은 세션이 죽었다고 확정 X → 상한(_hold_sec) 전까지는 재전달도
            #   갱신도 하지 않고 처리 중으로 둠 (두 세션이 동시에 살아 있을 수 있음) · 상한 뒤에는 재전달
            sid_cur, sid_now = cur.get("sid") or "", _session_tag()
            if alive and not (sid_cur and sid_now and sid_cur == sid_now):
                alive = False
            if alive and hold < _hold_sec():
                inflight[path] = {**cur, "at": now.isoformat(timespec="seconds"), "wh": wh}
                busy.append(path)
                changed = True
                continue
            if sid_cur and sid_now and sid_cur != sid_now and hold < _hold_sec():
                busy.append(path)
                continue
        # R375 34차 검토 P0: 종전 bool(cur) = 이 경로에 예전 판 기록만 있어도 true → 새 판(2666860d)이 «재전달» 로 보였다 ·
        #   재전달 = 같은 판을 다시 보냄일 때만 (새 판은 즉시 전달 · 표시 false)
        text = _delivery_text(st, path, blob, cur.get("blob", ""))
        if text is None:                       # R375 37차 검토 P0: 읽기·해시 검증 실패 = 전달·수신 기록 X (다음 주기 재시도)
            unread.append(path)
            continue
        # R375 39차 검토: 순서 변경을 보존하지 못한 전달 = 전체판 읽기가 필요하다는 표시를 따로 (전달 ≠ 읽음 · ACK 는 보고·ack 가)
        frr = "[전체판 검증 필요]" in text.split("\n", 1)[0]
        new.append({"path": path, "blob": blob, "text": text, "redelivery": same, "full_read_required": frr})
        _POLL_SAME_SESSION.append(bool(same and cur.get("sid") and cur.get("sid") == _session_tag()))
        # R375 40차 검토 P1: full_read_required 는 표시일 뿐 읽음 증거가 아니다 → 전달 기록에 frr 를 남기고
        #   처리 확정(ack·report)은 `read <경로>` 로 그 blob 전체판을 받은 기록(read_blob)이 있을 때만
        ent = {"blob": blob, "at": now.isoformat(timespec="seconds"), "n": (n + 1) if same else 0,
               "first": (cur.get("first") or cur.get("at")) if same else now.isoformat(timespec="seconds"),
               "wh": _work_head(), "sid": _session_tag()}
        if frr or (same and cur.get("frr")):
            ent["frr"] = True
        if same and cur.get("read_blob") == blob and cur.get("read_sid", "") == ent["sid"]:   # 41차: 같은 세션 재전달만 승계
            ent["read_blob"], ent["read_sid"] = blob, ent["sid"]
        inflight[path] = ent
        changed = True
        _e = _ep(path, blob, ent["sid"], ent["n"])
        _PENDING_DELIV.append(_e)
        _timeline_ep("delivery-attempt", _e, redelivery=same)   # 52차: 상태 저장·출력 전 = 시도 (전달 확정 아님)
    # 52차 P0: 보고서의 원격 반영 관측 — 원격 reports/<ID>.md blob = 보고 때 남긴 blob 이면 report-pushed (1회)
    #   53차: 이 시각은 실제 push 시각이 아니라 «다음 확인에서 원격에서 본 시각»(observed) · 출력 flush 도 소비자 ACK 가 아님
    for _rid, _ent in (st.get("requests") or {}).items():
        if isinstance(_ent, dict) and _ent.get("report_blob") and not _ent.get("report_pushed_at") and \
                _report_blobs().get(f".ai-collab/reports/{_rid}.md") == _ent["report_blob"]:
            _ent["report_pushed_at"] = now.isoformat(timespec="seconds")
            changed = True
            for _e in _ent.get("report_eps") or []:
                _timeline_ep("report-pushed", _e, report_blob=_ent["report_blob"][:12], basis="원격 관측 시각(실제 push 시각 아님)")
    _gc_save()
    _write_pending_cache([f"- {'리뷰' if '/reviews/' in p else '지시'} {Path(p).stem}: 미처리 (`{p}`)"
                          for p in sorted([x["path"] for x in new] + busy)], ok=True)   # pending_lines 와 같은 경로 순서
    if new:
        st["last_poll_hit"] = now.isoformat(timespec="seconds")
    if changed:
        _save_state(st)
    for p in unread:
        print(f"[ai-collab] 읽기 실패 — {p} {remote.get(p, '')[:8]} 원문을 읽지 못했거나 blob 해시 불일치 (전달·수신 기록 안 함 · 다음 주기 재시도)",
              file=sys.stderr)
    # R375 개선 23 (2026-12-01): 재개 큐 갱신(cmd_queue · 자식 프로세스 최대 30초)과 «새 요청 없음» 출력은 잠금 밖(cmd_poll)으로 —
    #   종전은 state 잠금을 쥔 채 실행해 그동안 report·ack 가 기다렸다 · 판정·기록 결과는 그대로 넘긴다
    _POLL_POST["reported"] = list(reported)
    if not new and unread:
        return 2                               # 읽기 실패 = 실패 (정상 무변경 3 과 구별 · wait 는 다음 주기 재시도)
    if not new:
        _POLL_POST["busy"] = list(busy)
        return 3
    print(json.dumps(new, ensure_ascii=False, indent=1))
    sys.stdout.flush()                                   # 출력 실패 = 예외 → delivered 기록 X
    for _e in _PENDING_DELIV:                            # 52차: 상태 저장·출력까지 성공한 판만 «전달됨»
        _timeline_ep("delivered", _e)
        _LAST_DELIVERED.append(_e)
    return 0


def _open_queue() -> list:
    """R354: 보고(PARTIAL·BLOCKED)는 했지만 끝나지 않은 협업 요청의 열린 하위 항목 — 정본은 원장 items.
    [(rid, status, [항목…], 항목 없음 여부)] · 협업 보고서가 있는 요청만 (사용자 대화 요청과 섞지 않음)."""
    reqs = (_state().get("requests") or {})
    out = []
    for r in _load(LEDGER, {}).get("requests", []):
        rid = r.get("id") or ""
        # aa1fc0d9 P0 ROADMAP-EXECUTION-LINK: 원장 desc 머리 [R791] 명시 연결 = 협업 ID 로 조회 (종전: 원장 번호 R804 로만 찾아
        #   명시 연결된 외부 요청 13건이 큐·실행 후보·배정에 한 번도 오르지 못함)
        m = re.match(r"^\s*\[(" + _RID.pattern.strip("^$") + r")\]", r.get("desc") or "")
        if m and m.group(1) in reqs:
            rid = m.group(1)
        ent = reqs.get(rid)
        lk = (ent or {}).get("linked") or {}
        if lk.get("ledger_id") and lk["ledger_id"] != r.get("id"):
            # 번호 충돌 (실측 12-14): 로컬 자동 번호 원장 R791~R793(사용자 프롬프트) ≠ 협업 R791(원장 R804 명시 연결) —
            #   연결된 협업 ID 는 연결된 원장 항목만 (같은 번호 다른 일을 섞지 않음 · 로컬 이력은 보존)
            continue
        if not ent or ent.get("pruned_at") or r.get("status") == "completed":
            continue
        if r.get("verification") not in ("PARTIAL", "BLOCKED") and r.get("status") != "approval_required":
            continue
        items = [x for x in (r.get("items") or []) if x.get("state") not in ("done", "na")]
        out.append((rid, r.get("verification") or r.get("status"), items, not (r.get("items") or [])))
    return out


_REVIEW_ITEM_RX = re.compile(r"^\s*[-*]\s*(P[0-3])\b[\s:.)\-]*(\S.*)$", re.M)
# 61차 P0: «## …검토» 만 인식해 58~60차 «사용자 추가 지시» 절과 번호 목록·필수 산출물 줄이 큐에서 빠지던 것
_REVIEW_HEAD_RX = re.compile(r"(?m)^## .*(?:검토|지시)")
_REVIEW_NUM_RX = re.compile(r"^\s*(\d{1,2})\.\s+(\S.*)$", re.M)
_REVIEW_REQ_RX = re.compile(r"^\s*(다음 보고 필수|산출물|실행 순서)\s*[:：]\s*(\S.*)$", re.M)
_RID_RX = re.compile(r"[A-Z]{1,2}\d{1,6}")
# 57차 검토: 외부 승인·사용자 증거가 필요한 지시를 모두 [claude] 로 분류하지 말 것 (보수적 단서 — 맞으면 external)
_EXTERNAL_HINT = re.compile(r"(사용자\s*(?:승인|결정|캡처|화면\s*캡처)\s*(?:필요|후|대기)|유료\s*(?:호출|API)\s*(?:승인|필요)|"
                            r"운영\s*DB\s*(?:변경|스키마)\s*승인|대상\s*PC\s*에서\s*(?:확인|실측))")


def _external_hint(text: str) -> bool:
    """e11733db: 외부 단서 판정 — 분류 이름·메타 언급만으로 external 로 바꾸지 않음. 제외: ① 분류 나열 라벨 바로 뒤(«F 외부 조건·사용자 승인 대기»
    처럼 앞 15자 안에 «A~G + 공백») ② 항목 종류를 말하는 경우(일치 직후 «항목»·«분리»·«여부») ③ 인용부호(«»·“”·"·') 안 · 실제 차단 조건 문장만 external."""
    t = text or ""
    for mt in _EXTERNAL_HINT.finditer(t):
        before, after = t[max(0, mt.start() - 15):mt.start()], t[mt.end():mt.end() + 4].lstrip()
        if re.search(r"(?:^|[\s/(])[A-G]\s", before) or re.match(r"(항목|분리|여부)", after):
            continue
        opens = sum(t[:mt.start()].count(c) for c in "«“") - sum(t[:mt.start()].count(c) for c in "»”")
        if opens > 0 or t[:mt.start()].count('"') % 2 == 1:
            continue
        return True
    return False


def _norm_text(t: str) -> str:
    return " ".join((t or "").split())


def review_items(text: str, answered_text: str = "") -> list:
    """R375 [F]·57차: 검토 지시 줄 `- P0/P1/P2/P3 …` → [(우선순위, 정규화한 전체 글)] (150자 절단 없음 — 표시만 줄임).
    대상 절 = 마지막 보고가 답한 검토 판(answered_text)에 없던 «## …검토» 절 전부 (보고 뒤 여러 회차가 쌓여도 이전 미완료 지시가
    사라지지 않음) · 답한 판을 모르면 최신 절만 (옛 회차 대량 유입 방지)."""
    body = text.replace("\r\n", "\n")
    heads = [m.start() for m in re.finditer(_REVIEW_HEAD_RX, body)]   # 61차: «사용자 추가 지시» 절도 포함
    if not heads:
        secs = [body]
    else:
        bounds = heads + [len(body)]
        allsec = []
        for i, s in enumerate(heads):
            nxt = re.search(r"(?m)^## ", body[s + 3:bounds[i + 1]] if i + 1 < len(heads) else body[s + 3:])
            e = s + 3 + nxt.start() if nxt else (bounds[i + 1] if i + 1 < len(heads) else len(body))
            allsec.append(body[s:e])
        ans = answered_text.replace("\r\n", "\n") if answered_text else ""
        # 61차: 제목만이 아니라 절 전체 글로 대조 — 같은 제목 절을 고쳐 쓴 경우도 새 내용으로 봄 (같은 항목은 키로 중복 제거)
        ans_n = _norm_text(ans) if ans else ""
        new = [sc for sc in allsec if ans and _norm_text(sc) not in ans_n]
        secs = new or allsec[-1:]
    out = []
    for sec in secs:
        out += [(m.group(1), _norm_text(m.group(2))) for m in _REVIEW_ITEM_RX.finditer(sec)]
        out += [("N" + m.group(1), _norm_text(m.group(2))) for m in _REVIEW_NUM_RX.finditer(sec)]     # 번호 목록 지시
        out += [("R", _norm_text(m.group(1) + ": " + m.group(2))) for m in _REVIEW_REQ_RX.finditer(sec)]  # 필수 산출물·순서
    return out


def review_item_key(rid: str, prio: str, text: str) -> str:
    """57차 검토: 안정 항목 ID = sha1(요청 ID | 우선순위 | 정규화한 전체 글) 16자리 (같은 접두사 다른 지시·우선순위 구분)."""
    import hashlib
    return hashlib.sha1(f"{rid}|{prio}|{_norm_text(text)}".encode("utf-8")).hexdigest()[:16]


def _legacy_review_key(rid: str, text: str) -> str:
    """8857dde0 판 키(150자 절단·우선순위 없음 · 12자리) — 그때 완료 기록한 항목 호환."""
    import hashlib
    return hashlib.sha1(f"{rid}|{_norm_text(text)[:150]}".encode("utf-8")).hexdigest()[:12]


def _ledger_item_texts() -> dict:
    """원장 항목 매핑 — {요청 ID: {정규화 글…, '@키'…}} (원장 항목 글이 검토 지시와 같거나 «@<키>» 를 담으면 원장이 정본)."""
    out: dict = {}
    for r in _load(LEDGER, {}).get("requests", []):
        s = out.setdefault(r.get("id") or "", set())
        for x in r.get("items") or []:
            t = _norm_text(x.get("text") or "")
            s.add(t)
            s.update(re.findall(r"@([0-9a-f]{12,16})", t))
    return out


# 12-28: 검토 설명의 번호 줄 «1. <이미 있는 key>: …» 이 새 항목으로 등록돼 같은 일이 두 번 생겼다 (33건 · 11건 실측)
_KEY_LEAD_RX = re.compile(r"^[`*\s]*([0-9a-f]{8,16})[`*]*\s*(?:[:：]|[-—–]\s)")


def _addendum_target(text: str, rid: str, seen: dict, done: dict) -> str:
    """번호 줄이 같은 요청의 «열려 있는» 항목 하나를 정확히 가리키면 그 key · 없음·여럿·완료된 항목 = "" (종전대로 새 항목)."""
    m = _KEY_LEAD_RX.match(text or "")
    if not m:
        return ""
    hit = [k for k, v in seen.items() if k.startswith(m.group(1)) and isinstance(v, dict) and v.get("rid") == rid]
    return hit[0] if len(hit) == 1 and hit[0] not in done else ""


def _attached_texts(seen: dict) -> set:
    """이미 어떤 항목에 추가 조건으로 붙은 글 {(요청, 글)} — 그 항목이 완료돼도 새 항목으로 다시 열지 않는다
    (12-31 실측 4건: 상위가 종결되는 순간 붙어 있던 번호 줄이 새 항목으로 등록됨)."""
    return {(v.get("rid"), t) for v in seen.values() if isinstance(v, dict) and isinstance(v.get("addenda"), list) for t in v["addenda"]}


def _review_queue(st: dict, covered=None, record: bool = True) -> list:
    """R375 [F]·57차: changes_requested 검토 지시 → 자동 큐 [(rid, [항목 dict…], 주석)].
    - 요청 전체가 아니라 항목 단위로 원장과 대조 (원장 항목 글 일치 또는 «@키» = 원장 정본 · 미매핑 지시는 큐에 남김)
    - 처음 본 항목은 review_items_seen 에 기록 (최신 절에서 밀려나도 열린 채 유지) · 완료(review_items_done)·옛 키 완료는 제외
    - 머리 request_id 가 파일 이름과 다르면 제외 · reviewed_commit 이 마지막 보고 SHA 와 다르면 주석으로 표시
    covered 인자는 호환용(무시) — 종전 «원장에 열린 항목이 하나라도 있으면 요청 전체 제외» 가 별개 신규 결함을 숨겼다."""
    done = st.get("review_items_done") or {}
    seen = st.setdefault("review_items_seen", {})
    ledger = _ledger_item_texts()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    rdir = ROOT / ".ai-collab" / "reviews"
    files = {p.stem: p for p in sorted(rdir.glob("*.md"))} if rdir.is_dir() else {}
    notes, lost_rids = {}, set()
    for rid, p in files.items():
        if not _RID_RX.fullmatch(rid):
            continue
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        fm = _frontmatter(txt) or {}
        c = fm.get("reviewed_commit", "")
        if fm.get("request_id", "") != rid:
            continue                                   # 57차: 머리 request_id 와 파일 이름이 같아야 그 요청의 검토
        if fm.get("verdict") != "changes_requested" or not _SHA40.fullmatch(c) or _full_commit(c) != c.lower():
            continue
        rent = (st.get("requests") or {}).get(rid) or {}
        head = rent.get("head_commit", "") or rent.get("head", "")
        ablob = ((rent.get("answered") or {}).get(f".ai-collab/reviews/{rid}.md") or "") if isinstance(rent.get("answered"), dict) else ""
        answered_text = (_git("cat-file", "-p", ablob) or "") if re.fullmatch(r"[0-9a-f]{40}", ablob or "") else ""
        if head and not c.lower().startswith(head.lower()[:7]) and not head.lower().startswith(c.lower()[:7]):
            notes[rid] = "검토 대상 %s ≠ 마지막 보고 %s" % (c[:8], head[:8])
        if not answered_text and head:                 # 12-17 M02-10: 답한 판 본문을 못 읽으면 보고 커밋에 들어 있던 그 파일로 대신
            answered_text = _git("show", f"{head}:.ai-collab/reviews/{rid}.md") or ""
        if not answered_text:
            # 그래도 모르면 종전대로 최신 절만 큐에 넣되, 빠진 이전 절 지시 수를 알린다 (독립 판정 8f06b91e: 조용히 빠지던 것)
            latest = {review_item_key(rid, pr, t) for pr, t in review_items(txt)}
            lost = {review_item_key(rid, pr, t) for pr, t in review_items(txt, "(답한 판 모름)")} - latest - set(seen) - set(done)
            if lost:
                lost_rids.add(rid)
                notes[rid] = " · ".join(x for x in (notes.get(rid), "답한 검토 판을 확인 못 함 — 이전 절 지시 %d건은 큐에 없음 (원문 직접 확인)" % len(lost)) if x)
        for pr, t in review_items(txt, answered_text):
            k = review_item_key(rid, pr, t)
            tgt = _addendum_target(t, rid, seen, done) if k not in seen and pr.startswith("N") else ""
            if tgt:                                      # 추가 조건으로 원래 항목에 붙임 (원문 보존 · 새 항목 X)
                add = seen[tgt].get("addenda") if isinstance(seen[tgt].get("addenda"), list) else []
                if record and t not in add:
                    seen[tgt]["addenda"] = [*add, t]
                if _NEEDS_INDEP_RX.search(t):
                    seen[tgt]["needs_independent"] = True
                continue
            if k not in seen and (rid, t) in _attached_texts(seen):
                continue
            if k not in seen and record:
                seen[k] = {"rid": rid, "prio": pr, "text": t, "first_at": now,
                           "owner": "external" if _external_hint(t) else "claude", "legacy": _legacy_review_key(rid, t)}
            if k in seen and _NEEDS_INDEP_RX.search(t) and not seen[k].get("needs_independent"):
                seen[k]["needs_independent"] = True      # 8b0cb3e1 P0: 독립 승인 필수 key = 수동 완료 X (구조화 승인 신호만)
    out = {}
    # 61차: 옛 12자 키(150자 절단)가 같은 항목이 둘 이상이면 옛 완료 기록이 어느 것인지 알 수 없음 → 옛 키 완료 인정 X
    from collections import Counter
    leg_n = Counter((v.get("rid"), v.get("legacy")) for v in seen.values() if isinstance(v, dict) and v.get("legacy"))
    attached = _attached_texts(seen)
    for k, v in seen.items():
        rid = v.get("rid", "")
        if (rid, v.get("text")) in attached:
            continue                                   # 원래 항목이 정본 (열려 있으면 그쪽에 보이고 · 완료됐으면 함께 끝난 것)
        leg_ok = v.get("legacy") in done and leg_n[(rid, v.get("legacy"))] == 1
        if rid not in files or k in done or leg_ok:
            continue
        lt = ledger.get(rid) or set()
        if v.get("text") in lt or k in lt or k[:12] in lt:
            continue                                   # 원장 항목이 정본
        crit = (st.get("review_items_criteria") or {}).get(k) or {}
        req = ((st.get("review_items_required") or {}).get(k) or {}).get("names") or []
        extra = ({"criteria": crit} if crit else {}) | ({"required": req} if req else {})
        out.setdefault(rid, []).append(dict(v, key=k, **extra))
    for rid in lost_rids:
        out.setdefault(rid, [])                        # 열린 항목이 0 이어도 «빠진 지시 있음» 은 보이게
    return [(rid, sorted(items, key=lambda x: (x.get("prio", "P9"), x.get("first_at", ""))), notes.get(rid, ""))
            for rid, items in sorted(out.items())]


def _active_review_item(st: dict, rid: str, key: str):
    """그 요청의 실제 검토 항목인가 — 기록(review_items_seen)에 없으면 현재 검토 파일로 한 번 새로 고친 뒤 판정
    (queue --no-write 로 키를 본 직후 완료해도 거부되지 않게 · 임의 키·다른 요청 키는 여전히 거부)."""
    v = (st.get("review_items_seen") or {}).get(key)
    if not (isinstance(v, dict) and v.get("rid") == rid):
        _review_queue(st)
        v = (st.get("review_items_seen") or {}).get(key)
    return v if isinstance(v, dict) and v.get("rid") == rid else None


@_locked
def cmd_review_item_done(rid: str, key: str, evidence: str) -> int:
    """R375 [F]·57차: 검토 자동 항목 완료 — 근거 필수 · 그 요청의 실제 활성 항목 키여야 함(임의 키·다른 요청 키 거부) ·
    이미 완료면 거부(이력 보존) · 다시 필요하면 review-item-reopen."""
    if not evidence.strip():
        print("[ai-collab] 근거(--evidence) 필수", file=sys.stderr)
        return 2
    st = _state()
    v = _active_review_item(st, rid, key)
    if not v:
        print(f"[ai-collab] {rid} 의 활성 검토 항목 키가 아님: {key} (queue 로 키 확인)", file=sys.stderr)
        return 2
    done = st.setdefault("review_items_done", {})
    if key in done:
        print(f"[ai-collab] 이미 완료된 항목: {key} (다시 열려면 review-item-reopen)", file=sys.stderr)
        return 2
    if v.get("needs_independent"):                     # 8b0cb3e1 P0: 독립 승인 필수 key — 근거 문자열만으로 수동 완료 X
        print(f"[ai-collab] {key} 는 독립 승인 필수 항목 — 수동 완료 거부 (원격 구조화 승인 신호 review-approvals 로만)", file=sys.stderr)
        return 2
    why = _criteria_gate(st, key)                      # c0f93818 (b) + 8b0cb3e1: 요구 기준 완전성·전부 verified
    if why:
        print(f"[ai-collab] key 완료 거부 — {why}", file=sys.stderr)
        return 2
    done[key] = {"rid": rid, "evidence": evidence[:300], "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (st.get("claims") or {}).pop(f"{rid}@{key}", None)     # f4f848dc: 완료 = claim 해제 (같은 잠금 안 읽기→쓰기)
    _save_state(st)
    print(f"[ai-collab] {rid} 검토 항목 {key} 완료 기록")
    return 0


CRITERION_STATES = ("verified", "pending", "external_blocked", "user_accepted")
_OK_STATES = ("verified", "user_accepted")
_NO_ACCEPT_RX = re.compile(r"(?i)보안|권한|승인|독립|시험|테스트|회귀|운영승격|security|auth|test")   # 8645a33d·3b071ca5: 사용자 결정으로 한계 수용·운영 확인 분리한 기준 = 완료 게이트 통과 (검증 표기 아님)


def _user_decision_commit(evidence: str, rid: str = "", key: str = "", name: str = "") -> str:
    """user_accepted 근거 = 실존 커밋 SHA · 그 커밋이 이 요청의 검토 파일(.ai-collab/reviews/<rid>.md)에 «USER-DECISION» 절을 추가 ·
    de635b7d P0: 추가된 절 본문에 이 key(앞 8자리)와 기준 이름(또는 앞 영숫자 토큰 · 예: B2재부팅 → B2)이 있어야 하고 ·
    커밋이 원격 기본 브랜치에 있고(원격 신뢰 출처) 이 작업본이 만든 커밋(reflog)이 아니어야 함 (임의 문자열·다른 key 재사용·로컬 위조 거부)."""
    if not (rid and key and name):
        return ""
    ref = _remote_ref()
    mine = {c for c, _ts in _local_commits()}
    tok = re.match(r"[A-Za-z0-9]+", name)
    names = {name} | ({tok.group(0)} if tok and len(tok.group(0)) >= 2 else set())
    for sha in re.findall(r"\b[0-9a-f]{7,40}\b", evidence or ""):
        full = _git("rev-parse", "-q", "--verify", sha + "^{commit}")
        if not full or full in mine or not ref:
            continue
        if subprocess.run(["git", "-C", str(ROOT), "merge-base", "--is-ancestor", full, ref],
                          capture_output=True, **_cf()).returncode != 0:
            continue
        added = _added_outside_fence(full, f".ai-collab/reviews/{rid}.md")
        known = _known_criteria(key)
        if any(_decision_section_names(sec, key, names, known) for sec in _decision_sections(added)):
            return full
        # 06004195·23731629: key 단위 범위 종결 — 같은 한 줄에 이 key(앞 8자리)와 «종결»·«범위 제외» 가 함께 있으면 그 key 의 기준 전체 수용
        #   (기준 이름이 원장 표기와 달라 N3 가 막히던 것 · 보안·시험·독립 승인 기준·needs_independent 거부는 호출부에서 그대로)
        #   ca613eb9 P0 보강: 같은 USER-DECISION 절 안(절 머리 ~ 다음 ## 전)의 줄만 · 전체 key(16자리) · 인용(>) 줄 제외 ·
        #   «종결 금지»·«종결하지 말라»·«범위 제외 안 함» 같은 부정 뒤따름 거부 · 같은 줄에 부정 단어(금지·말라·않·불가·보류) 있으면 거부
        #   1a533778: 부정 판정을 줄 전체가 아니라 «종결» 이 든 구절 안에서만 (설명 구절의 «위장하지 말라» 가 정상 결정을 막던 회귀) ·
        #   정확한 key 토큰(앞뒤 16진 아님) · 명시 결정 필드(결정: 종결 / 결정=범위 제외) 우선
        sec = False
        key_rx = _key_token_rx(key)
        for ln in added:
            if ln.startswith("## "):
                sec = "USER-DECISION" in ln
                continue
            if not sec or ln.lstrip().startswith(">"):
                continue
            ln = _strip_quotes(ln)             # 42bff423 판정: key 전체 종결 분기도 기준 분기와 같게 인용 제거 뒤 판정
            if not key_rx.search(ln):
                continue
            # 72fb626b 판정: 같은 결정 단위(구절)에 이 key 와 종결 표현이 함께 있고 다른 16진 id 가 없어야 한다
            #   (종전: 줄 전체로 판정 → «대상KEY 참고; 다른KEY 결정: 종결» 에서 대상KEY 도 수용)
            # 6f8a3447 독립 검토(52603ca4): 종결을 긍정한 «그 구절» 이 가리키는 범위를 공통 결정 단위(_decision_unit)로 판정 —
            #   종전엔 요청 기준 이름이 줄 어디에든 있으면 한정 아님으로 보고 다른 구절의 종결 표현을 받아 범위가 번졌다
            spans = _clause_spans(ln)
            if _ids_mine(_HEX_ID_RX.findall(ln), key):
                # 이 key 하나만 있는 줄 = 그 줄 전체가 이 key 의 결정 단위 (실제 결정 23731629 형태 유지) · 범위는 종결 구절별로
                if _scope_closure_affirmed(ln) and any(_decision_unit(ln, i, key, names, known) for i in _closure_clause_indexes(ln, spans)):
                    return full
                continue
            for i, (_pos, part) in enumerate(spans):   # 다른 key 가 섞인 줄 = 구절 단위로 엄격히
                ids = _HEX_ID_RX.findall(part)
                if (key_rx.search(part) and ids and _ids_mine(ids, key) and _scope_closure_affirmed(part)
                        and _decision_unit(ln, i, key, names, known)):
                    return full
    return ""


_WHOLE_SCOPE_WORDS = {"전체", "모든", "전", "하위", "나머지", "남은", "잔여", "이", "각", "종결", "완료", "해당"}
_NOT_SCOPE_WORDS = {"기준", "기존", "같은", "동일", "위", "이번", "현재", "원래", "사용자", "결정", "판정"}   # «<말> 기준·범위» 의 <말> 이 범위 지목이 아닌 것
_ADVERB_WORDS = {"즉시", "바로", "모두", "최종", "일괄", "정식", "공식", "그대로", "함께", "이제", "지금", "따라서", "그래서", "그러므로", "사용자"}
_WORK_UNIT_WORDS = {"개발", "작업", "요청", "항목", "과제", "건", "key", "KEY"}      # 그 key 자체를 가리키는 일반 작업 단위 (실제 결정 3b071ca5 «R371 개발을 종결»)
_ADNOMINAL_ENDINGS = ("한", "된", "인", "는", "던", "할", "될")                     # 관형형 = 종결을 꾸밈 (실제 결정 8645a33d «충분한 종결 증거»)
_CLAUSE_SPLIT_RX = re.compile(r"[.;。]|\s*(?:(?<!제외)|(?<=범위 제외)|(?<=조건에서 제외))(?:하되|하며|이고|이며|지만|으나)\s*")       # 결정 단위 = 한 줄의 한 구절
_HEX_ID_RX = re.compile(r"(?<![0-9a-fA-F])[0-9a-f]{8,40}(?![0-9a-fA-F])")
_REMAINDER_RX = re.compile(r"나머지|남은|잔여|그\s*(?:외|밖)|이외|외에는")
# 종결 표현을 바로 앞에서 한정한 «<무엇> 기준» (설명 문장의 «기존 기준을 …» 은 무관)
_CRIT_TAIL = r"(?:만|은|는|을|의|에|이|까지)?\s*[:：]?\s*(?:결정\s*[:=]\s*)?(?:사용자\s*)?(?:범위\s*)?(?:종결|제외|수용)"


def _ids_mine(ids: list, key: str) -> bool:
    return all(key.startswith(x) or x.startswith(key) for x in ids)


def _known_criteria(key: str) -> set:
    """이 key 에 등록된 기준 이름 (요구 기준 목록 + 기록된 기준)."""
    st = _state()
    return set((st.get("review_items_required") or {}).get(key, {}).get("names") or []) | set((st.get("review_items_criteria") or {}).get(key) or {})


def _clause_spans(line: str) -> list:
    """한 줄 → [(시작 위치, 구절)] — re.split(_CLAUSE_SPLIT_RX) 와 같은 구절 · 위치 포함."""
    out, pos = [], 0
    for m in _CLAUSE_SPLIT_RX.finditer(line):
        out.append((pos, line[pos:m.start()]))
        pos = m.end()
    out.append((pos, line[pos:]))
    return out


def _closure_clause_indexes(line: str, spans: list) -> list:
    """줄 단위 종결 긍정(_scope_closure_affirmed)의 근거가 된 구절 번호 — 명시 결정 필드가 있으면 그 필드가 시작하는 구절 하나,
    없으면 «종결/범위 제외» 를 긍정한 구절 전부."""
    m = re.search(r"결정\s*[:=]\s*([^·;|]+)", line)
    if m:
        return [max((i for i, (p, _c) in enumerate(spans) if p <= m.start()), default=0)]
    return [i for i, (_p, c) in enumerate(spans) if _CLOSE_RX.search(c) and not _not_affirmed(c)]


# 12-23 52603ca4 (④⑤ 의 같은 종류): 결정 표현의 «대상 낱말» 을 구분자·조사와 무관하게 거슬러 올라가 판정 — 허용 목록(fail-closed)
_SUBJECT_EXPR_RX = re.compile(r"범위\s*제외|종결|수용|인정|채택")
_SUBJECT_PARTICLES = ("에서는", "까지는", "으로는", "에는", "에서", "까지", "부터", "은", "는", "이", "가", "을", "를", "의", "에", "도", "만", "과", "와")
_SUBJECT_STOP = _WHOLE_SCOPE_WORDS | _NOT_SCOPE_WORDS | _ADVERB_WORDS | {"수용", "인정", "채택", "제외"}
_SUBJECT_SKIP = _WORK_UNIT_WORDS | {"범위", "대한"}                                  # 대상 낱말이 아님 → 그 앞 낱말로
_SUBJECT_MODIFIERS = {"충분한", "완전한", "명확한", "정확한", "적절한", "필요한", "동일한"}   # 결정 표현을 꾸미는 관형어 (실제 결정 8645a33d «충분한 종결 증거»)
_SUBJECT_MODIFIER_ENDINGS = ("하는", "되는", "있는", "없는", "적인")
_SUBJECT_MEANS = {"증거", "근거", "결정", "판정", "지시", "사유", "기록", "자료", "결과", "요약", "확인", "합의", "별도"}   # «<수단>(으)로 종결» = 수단 (범위 지목 아님)
_WORD_CH = "0-9A-Za-z가-힣_"


def _subject_stem(tok: str) -> str:
    for p in _SUBJECT_PARTICLES:
        if tok.endswith(p) and len(tok) > len(p):
            return tok[:-len(p)]
    return tok


_SUBJECT_JOINERS = {"및", "또는", "그리고", "혹은"}


def _name_qualifier(pre: str, name_end: list, names: set, aliases: frozenset) -> str:
    """«<맨 낱말> <요청 기준 이름> 종결» 의 <맨 낱말> — 조사 없이 공백만으로 기준 이름 앞에 붙어 그 기준을 한정하는 다른 대상 («화면 로그»·«UI 로그»).
    조사·관형어·나열·key/요청 번호·숫자·전체 범위 말·별칭·다른 기준 이름이면 한정 아님 (""). 검토 3873 «불명확 범위 fail closed»."""
    m = next((m for m in (rx.search(pre) for rx in name_end) if m), None)
    rest = pre[:m.start()] if m else ""
    mm = re.search(r"([%s]+)[ \t]+$" % _WORD_CH, rest)
    if not mm:
        return ""
    tok = mm.group(1)
    if (_subject_stem(tok) != tok or tok in names or tok in _SUBJECT_JOINERS or tok in _SUBJECT_SKIP or tok.isdigit()
            or tok in (_SUBJECT_STOP | set(aliases)) or tok in _SUBJECT_MODIFIERS or tok in _SUBJECT_MEANS
            or tok.endswith(_SUBJECT_MODIFIER_ENDINGS + _ADNOMINAL_ENDINGS)
            or _HEX_ID_RX.fullmatch(tok) or re.fullmatch(r"R\d+(?:#\d+)?", tok)):
        return ""
    return tok


def _decision_subject_others(clause: str, names: set, aliases: frozenset = frozenset()) -> set:
    """구절의 결정 표현(종결·범위 제외·수용·인정·채택)마다 그 «대상 낱말» 을 뒤에서 앞으로 찾아, 요청 기준·전체 범위·이 key 가 아닌 것을 돌려준다.
    종전 규칙 ④⑤ 는 대상 낱말과 결정 표현이 공백 하나로 붙은 꼴만 봤다 → 붙여 쓰기(«화면종결»)·구두점(«화면: 종결»·«화면, 종결»·«화면(UI) 종결»)·
    보조사(«UI는 종결»)·작업 단위 뒤 구두점(«화면 항목: 종결»)·종결 아닌 결정 표현(«로그 참고, 화면 수용») 이 key 전체·요청 기준 결정으로 수용됐다.
    거슬러 올라가며: 구분자·숫자(날짜)·작업 단위·«범위» 는 건너뜀 → 요청 기준 이름·key/SHA·요청 번호·전체 범위 말·부사·별칭·수단(«증거로»)·
    관형어(«충분한»)·다른 결정 표현(«종결 인정») 에서 멈춤(정상) → 그 밖의 낱말 = 다른 대상. 단 그 낱말 바로 앞이 요청 기준(«로그 기준은 한계 수용»)이면
    요청 기준의 목적어로 본다. 결정 필드 이름(«결정:»)은 대상이 아니다 — 공백만으로 붙은 앞 낱말(«화면 결정: 종결»)을 대상으로 본다."""
    out = set()
    name_end = [re.compile(r"(?<![%s])%s(?:\s*기준)?(?:%s)?$" % (_WORD_CH, re.escape(n), "|".join(_SUBJECT_PARTICLES))) for n in names]
    for m in _SUBJECT_EXPR_RX.finditer(clause):
        pre, plain, field = clause[:m.start()], "", False
        while True:
            body = re.sub(r"[^%s]+$" % _WORD_CH, "", pre)
            sep, pre = pre[len(body):], body
            if field and sep.strip():                 # «<설명> — 결정: 종결» = 설명과 구두점으로 나뉜 결정 필드 (정상) · «화면 결정: 종결» 은 계속 판정
                break
            if not pre or any(rx.search(pre) for rx in name_end):
                if pre and not plain:                 # 12-23 설계 검증: 기준 이름 바로 앞(공백만)의 맨 낱말이 그 기준을 한정 («화면 로그 종결») = 애매 → 다른 대상
                    q = _name_qualifier(pre, name_end, names, aliases)
                    if q:
                        out.add(q)
                plain = "" if pre else plain          # 요청 기준에 닿음 = 정상 · 구절 처음까지 낱말 하나뿐 = 다른 대상
                break
            tok = re.search(r"[%s]+$" % _WORD_CH, pre).group(0)
            pre = pre[:-len(tok)]
            if plain:                                 # 낱말 하나 앞이 요청 기준이 아님 → 다른 대상
                break
            stem = _subject_stem(tok)
            if tok == "결정" and re.match(r"\s*[:=：]", sep):
                field = True
                continue
            if _HEX_ID_RX.fullmatch(tok) or _HEX_ID_RX.fullmatch(stem) or re.fullmatch(r"R\d+", stem):
                break
            if tok.isdigit() or tok in _SUBJECT_SKIP or stem in _SUBJECT_SKIP:
                continue
            if {tok, stem} & (_SUBJECT_STOP | set(aliases)) or tok in _SUBJECT_MODIFIERS or tok.endswith(_SUBJECT_MODIFIER_ENDINGS):
                break
            means = re.sub(r"(?:으로|로)$", "", tok)
            if means != tok and (means in _SUBJECT_MEANS or means in _SUBJECT_STOP):
                break
            plain = stem
        if plain:
            out.add(plain)
    return out


# 12-28 ccbeb1aa: «<무엇>을 뺀 나머지 종결» 의 <무엇> = 닫지 않는 기준 («제외한다» 는 결정 값이라 표지 아님)
#   (공백은 부르는 쪽이 한 칸으로 줄인다 — 긴 공백에서 제곱 시간)
_EXCEPT_RX = re.compile(r"(?:을|를|은|는|만|도|이|가)? ?(?:뺀|빼고|빼면|빼서|빠진|아닌|미포함|제외한(?!다)|제외하(?=[고면며여되])|"
                        r"제외(?= ?(?:나머지|종결|후 |뒤 |[,，)）]))|이외|(?<![예해국의])외(?:에|의|(?= ))|말고|남기고|남긴)")


def _excludes_requested(clause: str, names: set, known: set) -> bool:
    """제외 표지 앞(직전 결정 표현 뒤)에 요청 기준이 있으면 참 · 제외 대상이 등록된 다른 기준인지 확인 못 하면 참 (fail-closed)."""
    clause = re.sub(r"\s+", " ", clause)
    for m in _EXCEPT_RX.finditer(clause):
        if re.search(r"(?:범위|조건에서) ?$", clause[:m.start()]):      # «범위 제외» = 결정 값
            continue
        seg = clause[:m.start()]
        prev = [a.end() for a in _ACCEPT_RX.finditer(seg)]
        seg = seg[prev[-1]:] if prev else seg
        if any(_name_token_in(seg, n) for n in names):
            return True
        w = re.search(r"([%s]+)\s*$" % _WORD_CH, re.sub(r"\s*(?:기준|항목|범위)\s*$", "", seg))
        if not w or _subject_stem(w.group(1)) not in known - names:
            return True
    return False


def _clause_scope(clause: str, names: set, known: set, aliases: frozenset = frozenset()) -> tuple:
    """긍정 결정 구절이 가리키는 범위 → ("requested"|"other"|"whole", 지목된 다른 기준들).
    다른 기준 = 결정 표현을 «바로 앞에서 한정한» 등록된 다른 기준 이름 또는 «<무엇> 기준»(전체·모든·남은 등 제외) —
    구절에 증거·설명으로 나열된 기준 이름은 범위 한정이 아니다 (실제 결정 8645a33d: «… 명령, 환경, 전후 SHA를 충분한 종결 증거로 인정한다» = key 전체 결정).
    요청 기준과 다른 기준이 함께 있으면 나열(A·B / A, B / A와 B / A 및 B)로 묶인 경우만 요청 기준 결정 · 그 밖은 other (애매하면 거부)."""
    if _excludes_requested(clause, names, known):      # 12-28 ccbeb1aa: 제외한 기준은 그 결정으로 닫히지 않음
        return "other", set()
    req = {n for n in names if _name_token_in(clause, n)}
    others = {n for n in known if n not in names and re.search(re.escape(n) + r"(?:\s*기준)?" + _CRIT_TAIL, clause)}
    others |= {w for w in re.findall(r"([0-9A-Za-z가-힣_]+)\s*기준" + _CRIT_TAIL, clause)
               if w not in _WHOLE_SCOPE_WORDS and w not in names}
    # 12-18 독립 검토(e0015691) 3번: 애매한 구절은 명시적 전체·정확 기준 결정만 —
    #   ① 결정 표현에서 떨어져 있어도 «<무엇> 기준» 이 요청 기준 아닌 것을 가리키면 다른 기준 («명령 기준은 요약 증거로 종결 인정, 로그 참고»)
    #   ② «기준» 이 없어도 «<무엇> 범위 제외·종결» 의 <무엇> 이 전체 범위 말·key 가 아니면 다른 범위 («로그 참고. 화면 범위 제외»)
    others |= {w for w in re.findall(r"([0-9A-Za-z가-힣_]+)\s*기준", clause)
               if w not in _WHOLE_SCOPE_WORDS and w not in _NOT_SCOPE_WORDS and w not in names}
    #   ③ 12-18 f6bd1983 3번: «만» 으로 한정한 범위도 같게 («화면만 종결» · «화면 범위만 종결» · «화면만 범위 종결») —
    #      종전엔 «만» 이 붙으면 위 ② 에 안 걸려 key 전체 결정(whole)으로 수용됐다
    others |= {w for w in re.findall(r"(?<![0-9A-Za-z가-힣_])([0-9A-Za-z가-힣_]+?)(?:만\s*(?:범위\s*)?(?:에서\s*)?|\s+범위\s*(?:만\s*)?(?:에서\s*)?)"
                                     r"(?:제외|종결)", clause)
               if w not in _WHOLE_SCOPE_WORDS and w not in _NOT_SCOPE_WORDS and w not in names and not _HEX_ID_RX.fullmatch(w)}
    #   ④ 18b6beed 독립 판정(52603ca4): «만»·«기준»·«범위» 없이 종결 표현 바로 앞에 붙은 범위 말 («화면 종결»·«화면에 대한 종결»·
    #      «화면을 종결») 도 같게 — 종전엔 key 전체(whole) 결정으로 수용 · 도구 조사(«증거로 종결»)·부사는 범위 지목 아님
    others |= {w for w in re.findall(r"(?<![0-9A-Za-z가-힣_`])([0-9A-Za-z가-힣_]+?)(?:에\s*대한|에|을|를|의)?\s+종결", clause)
               if w not in _WHOLE_SCOPE_WORDS and w not in _NOT_SCOPE_WORDS and w not in names and w not in _ADVERB_WORDS
               and w not in _WORK_UNIT_WORDS and w not in aliases and w != "범위"
               and not w.endswith(("로", "만") + _ADNOMINAL_ENDINGS) and not _HEX_ID_RX.fullmatch(w)}
    #   ⑤ 12-22 (④ 의 같은 종류): 범위 말과 종결 사이에 일반 작업 단위·«범위»(+조사) 가 끼면 ④ 의 «종결 바로 앞 낱말» 이
    #      작업 단위라 제외돼 key 전체로 수용됐다 («화면 항목 종결»·«화면 범위를 종결») → 그 앞 낱말로 범위 판정
    #      (요청 번호 «R371 개발을 종결» · 전체 범위 말 «남은 작업 종결» · key 별칭은 그대로 전체 결정)
    others |= {w for w in re.findall(r"(?<![0-9A-Za-z가-힣_`])([0-9A-Za-z가-힣_]+)\s+(?:항목|작업|건|요청|과제|개발|범위)"
                                     r"\s*(?:에\s*대한|에|을|를|의|은|는)?\s*(?:만\s*)?종결", clause)
               if w not in _WHOLE_SCOPE_WORDS and w not in _NOT_SCOPE_WORDS and w not in names and w not in _ADVERB_WORDS
               and w not in _WORK_UNIT_WORDS and w not in aliases and w != "범위" and not re.fullmatch(r"R\d+(?:#\d+)?", w)
               and not w.endswith(("로",) + _ADNOMINAL_ENDINGS) and not _HEX_ID_RX.fullmatch(w)}
    #   ⑥ 12-23 (④⑤ 의 같은 종류): 붙여 쓰기·구두점·보조사·작업 단위 뒤 구두점·종결 아닌 결정 표현 — 결정 표현의 대상 낱말을 직접 판정
    others |= _decision_subject_others(clause, names, aliases)
    if not others:
        return ("requested" if req else "whole"), others
    if not req:
        return "other", others
    item = r"(?:%s)(?:\s*기준)?" % "|".join(sorted((re.escape(n) for n in req | others), key=len, reverse=True))
    covered = set()
    for m in re.finditer(item + r"(?:\s*(?:[·,/]|및|와|과)\s*" + item + r")+", clause):
        inrun = {n for n in req | others if _name_token_in(m.group(0), n) or (n in others and n in m.group(0))}
        if inrun & req:
            covered |= inrun
    return ("requested" if others <= covered else "other"), others


def _decision_denied(clause: str) -> bool:
    """구절 안의 결정 표현(수용·인정·종결·채택·범위 제외) «자체» 가 부정·질문·미확정인가 — 결정 표현 바로 뒤에 부정·질문이 붙거나
    («종결하지 않는다»·«수용 금지»·«인정 여부 확인») 바로 앞에 미확정 표지가 붙은(«잠정 종결»·«조건부 수용») 경우만.
    구절의 다른 서술에 붙은 부정은 상충이 아니다 (실제 결정 3b071ca5 «B2: 강제 재부팅 금지 …» ·
    8645a33d «N2 종결 반영하고 상세 로그 자체가 검증됐다고 표기하지 않는다»)."""
    for m in _ACCEPT_RX.finditer(clause):
        rest = re.sub(r"^\s*(?:처리|확정|승인)?\s*(?:은|는|을|를|이|가|도|만)?\s*", "", clause[m.end():])
        if _NEG_RX.match(rest) or _QUERY_RX.match(rest) or _TENTATIVE_RX.match(rest):
            return True
        if re.search(r"(?:" + _TENTATIVE_RX.pattern + r"|조건부)\s*(?:범위\s*)?$", clause[:m.start()]):
            return True
    return False


def _decision_unit(line: str, idx: int, key: str, names: set, known: set):
    """6f8a3447 독립 검토(52603ca4): 두 소비 분기(기준 지목 결정 · key 전체 종결)가 함께 쓰는 구조화된 결정 단위.
    호출부가 «이 줄의 idx 번째 구절이 이 key 의 긍정 결정» 임을 확인한 뒤 부른다 → 그 결정이 요청 기준(names)의 근거가 되면
    {"key", "scope": "requested"|"whole", "criterion", "affirmative", "text"} · 아니면 None (fail-closed):
      ① 결정 구절이 다른 기준을 지목(other) ② 같은 줄의 다른 구절이 요청 기준의 수용·종결을 부정·질문·미확정으로 다룸(상충)
      ③ 전체 결정이 «나머지·남은·그 밖» 범위인데 요청 기준은 같은 줄 다른 구절에서 따로 다뤄짐(요청 기준이 빠진 나머지).
    요청 기준 이름이 줄에 언급만 된 것은 근거가 아니다 — 결정 구절 자체가 요청 기준이거나 기준을 지목하지 않은 전체 결정이어야 한다."""
    spans = _clause_spans(line)
    clause = spans[idx][1]
    # 18b6beed: 줄에서 이 key 바로 앞에 붙은 표지(실제 결정 8645a33d «N2 3c6ac8be…» → «N2 종결 반영») = 그 key 의 별칭
    aliases = frozenset(m.group(1) for m in re.finditer(r"([0-9A-Za-z가-힣_]+)\s*`?([0-9a-f]{8,40})(?![0-9a-fA-F])", line)
                        if _ids_mine([m.group(2)], key))
    scope, _others = _clause_scope(clause, names, known, aliases)
    if scope == "other":
        return None
    for i, (_pos, c) in enumerate(spans):
        if i == idx or not _ids_mine(_HEX_ID_RX.findall(c), key) or not any(_name_token_in(c, n) for n in names):
            continue
        if scope == "whole" and _REMAINDER_RX.search(clause):
            return None
        if _decision_denied(c):
            return None
    return {"key": key, "scope": scope, "criterion": (sorted(names, key=len)[-1] if scope == "requested" else ""),
            "affirmative": True, "text": clause.strip()}


def _limited_to_other_criterion(line: str, key: str, name: str) -> bool:
    """6a0dbded(52603ca4): 줄의 종결 결정이 «다른 기준» 만 가리키면 참 — name 의 근거가 못 된다.
    6f8a3447 독립 검토: 종전 «name 이 줄에 있으면 한정 아님» 을 없애고 공통 결정 단위(_decision_unit)로 판정 —
    종결을 긍정한 구절 중 name(또는 전체 범위)을 가리키는 것이 하나도 없으면 참."""
    tok = re.match(r"[A-Za-z0-9]+", name)
    names = {name} | ({tok.group(0)} if tok and len(tok.group(0)) >= 2 else set())
    known = _known_criteria(key)
    idxs = _closure_clause_indexes(line, _clause_spans(line))
    return bool(idxs) and not any(_decision_unit(line, i, key, names, known) for i in idxs)


def _added_outside_fence(commit: str, path: str) -> list:
    """R375 52603ca4 보완 (54dc28f8 판정): 커밋이 추가한 줄 중 «그 커밋 뒤 전체 파일 문맥» 에서 코드펜스 밖인 줄만 ·
    종전엔 추가 줄만으로 펜스 상태를 추정 → 이전 커밋이 열어 둔 펜스 안에 추가한 USER-DECISION 이 정상 절로 오인됐다.
    12-28 ccbeb1aa: 공백 4칸·탭으로 들여쓴 코드 줄도 뺀다 — 단 목록 안에 들여쓴 하위 목록 줄은 본문 (들여쓴 그 밖의 줄 = fail-closed 제외) ·
    펜스 표시 줄 자체도 뺀다 (뒤 _decision_sections 가 다시 뒤집지 않게) · 파일·diff 조회 실패 = 빈 목록 (fail-closed)."""
    raw = _git_batch([f"{commit}:{path}"], "batch")      # _git 은 strip 해 앞 빈 줄이 사라지면 줄 번호가 어긋난다 → 원본 그대로
    diff = _git("show", "--format=", "-U0", commit, "--", path)
    nl = raw.find(b"\n")
    if nl < 0 or raw[:nl].endswith(b"missing") or not diff:
        return []
    size = int(raw[:nl].split()[-1])
    lines = raw[nl + 1:nl + 1 + size].decode("utf-8", "replace").splitlines()
    fence_at, fence = [], False
    item_at = -1                               # 직전 목록 항목의 본문 시작 칸 (-1 = 목록 밖)
    para = False                               # 바로 앞줄이 본문 문단 — 들여쓴 줄은 그 문단의 이어쓰기 (CommonMark: 들여쓴 코드는 문단을 끊지 못함)
    for ln in lines:
        if re.match(r"\s*(```|~~~)", ln):
            fence_at.append(None)              # 펜스 표시 줄 = 제외
            fence = not fence
            para = False
            continue
        code = False
        if not fence and ln.strip():
            x = ln.expandtabs(4)
            ind = len(x) - len(x.lstrip(" "))
            mk = re.match(r" *(?:[-*+]|\d{1,9}[.)]) +", x)
            if ind >= 4:
                code = not para and not (mk and 0 <= item_at and ind < item_at + 4)
            if mk and not code:
                item_at = mk.end()
            elif ind == 0 and not para:
                item_at = -1
            head = re.match(r" {0,3}(?:#{1,6}(?: |$)|(?:[-*_] ?){3,}$)", x)
            if head:
                item_at = -1
            para = not code and not head
        else:
            para = False
        fence_at.append(fence or code)
    out, n = [], 0
    for ln in diff.splitlines():
        m = re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", ln)
        if m:
            n = int(m.group(1))
            continue
        if ln.startswith("+") and not ln.startswith("+++"):
            i = n - 1
            if 0 <= i < len(lines) and fence_at[i] is False and lines[i] == ln[1:]:
                out.append(ln[1:])
            n += 1
    return out


_QUOTE_RX = re.compile(r'"[^"]*"|“[^”]*”|‘[^’]*’|`[^`]*`|「[^」]*」|『[^』]*』|\'[^\']*\'')
_CODE_ID_RX = re.compile(r"`([0-9a-f]{8,40})`")


def _strip_quotes(ln: str) -> str:
    """인용 문자열 제거 — 단 백틱 안이 16진 key·SHA 하나뿐이면 식별자 표기(코드 서식)라 남긴다
    (gate15 실측: 정상 결정 «N3 `<key>`: 범위 종결» 의 key 까지 지워 기존 시험 회귀)."""
    return _QUOTE_RX.sub(" ", _CODE_ID_RX.sub(r"\1", ln))
_PARTICLE = {"은", "는", "이", "가", "을", "를", "의", "에", "와", "과", "도", "만", "로", "으로", "에서", "에는", "으로는", "로는",
             "이나", "나", "까지", "부터", "처럼", "이며", "이고", "이지만", "이다", "입니다", "과는", "와는"}


def _name_token_in(part: str, n: str) -> bool:
    """기준 이름이 정확한 토큰으로 있는가 — 앞이 영숫자·한글이 아니고, 뒤가 영숫자가 아니며 한글이면 조사(은·는·을…)만 허용
    (종전 substring: 기준 «로그» 가 «로그인» 에도 일치)."""
    for m in re.finditer(re.escape(n), part):
        a, b = m.start(), m.end()
        if a and re.match(r"[A-Za-z0-9_가-힣]", part[a - 1]):
            continue
        if b < len(part) and re.match(r"[A-Za-z0-9_]", part[b]):
            continue
        tail = re.match(r"[가-힣]+", part[b:])          # 8701ada5 판정: 뒤 한글 덩어리 전체가 조사일 때만 (로그이력 = 다른 단어)
        if tail and tail.group(0) not in _PARTICLE:
            continue
        return True
    return False


def _decision_sections(added: list) -> list:
    """추가된 줄을 제목(#~####) 단위로 나눠 제목에 USER-DECISION 이 있는 절만 — 다른 절의 key·기준 이름과 섞이지 않게 (52603ca4) · 인용 줄 제외 ·
    d4e88063: 코드펜스(```·~~~) 안의 줄은 제목·본문 모두 무시 (펜스 안 가짜 USER-DECISION 제목·본문 거부)."""
    out, cur, fence = [], None, False
    for ln in added:
        if re.match(r"\s*(```|~~~)", ln):
            fence = not fence
            continue
        if fence:
            continue
        if re.match(r"#{1,4} ", ln):
            cur = [ln] if "USER-DECISION" in ln else None
            if cur is not None:
                out.append(cur)
        elif cur is not None and not ln.lstrip().startswith(">"):
            cur.append(ln)
    return out


_ACCEPT_RX = re.compile(r"(?i)수용|인정|종결|채택|범위\s*제외|accept")


def _decision_section_names(sec: list, key: str, names: set, known=None) -> bool:
    """그 절에 이 key 의 이 기준을 «긍정 수용» 하는 결정 단위가 있는가.
    d4e88063 P0: 종전엔 절 안 어디든 key 접두와 기준 이름이 있기만 하면 참 → «로그 기준 수용 금지» 같은 부정 결정도 통과하고
    다른 key 의 기준과 섞여도 통과. 이제 결정 단위 = 한 줄의 한 구절(마침표·;·하되·하며·이고·이며·지만·으나 로 나눔):
    같은 구절에 ① 이 key 토큰(앞 8자리 이상 · 앞뒤 16진 아님) ② 기준 이름 ③ 수용 표현(수용·인정·종결·채택·범위 제외) 이 함께 있고
    ④ 부정(_NEG_RX) 없음 ⑤ 이 key 접두가 아닌 다른 16진 id 없음 — 하나라도 어긋나면 그 구절은 근거 아님 (fail-closed)."""
    if known is None:
        known = _known_criteria(key)
    for ln in sec:
        ln = _strip_quotes(ln)              # 54dc28f8·8701ada5 판정: 인용 안의 key·기준·수용 표현은 결정 아님 (key 가 인용 밖이어도)
        for i, (_pos, part) in enumerate(_clause_spans(ln)):
            ids = re.findall(r"(?<![0-9a-fA-F])[0-9a-f]{8,16}(?![0-9a-fA-F])", part)
            if not ids or any(not key.startswith(x) for x in ids):
                continue
            if any(_name_token_in(part, n) for n in names) and _ACCEPT_RX.search(part) and not _not_affirmed(part) and not _sampled_or_rejected(ln, part):
                # 6f8a3447 독립 검토: 이름이 구절에 «있기만» 한 것은 근거 아님 — 그 구절의 결정이 요청 기준을 가리켜야 한다
                #   («로그 참고하여 명령 기준 종결 인정» = 명령 결정) · key 전체 종결 분기와 같은 결정 단위
                u = _decision_unit(ln, i, key, names, known)
                if u and u["scope"] == "requested":
                    return True
    return False


_CLOSE_RX = re.compile(r"종결|범위\s*제외")
_NEG_RX = re.compile(r"금지|하지\s*(?:말|않)|말라|말\s*것|않는다|않음|않고|불가|보류|안\s*함|하지\s*마")
# 0f0b7422 독립 검토(52603ca4): 긍정 표현이 있어도 질문·확인/검토 요청·조건·미래 계획이면 결정 값이 아님 («결정: 종결 여부 확인») · fail-closed
_QUERY_RX = re.compile(r"여부|[?？]|할지|할까|일지|인지(?![가-힣])|"
                       r"(?:확인|검토|판정|결정)\s*(?:요청|바람|바랍니다|필요|부탁|해\s*(?:주|줘)|중)|"
                       r"(?:요청|문의)(?:합니다|드립니다|함)?\s*$|"
                       r"(?:하|되|이|라)면\s*(?:종결|수용|인정|채택)|(?:후|뒤)(?:에)?\s*(?:종결|수용|인정|채택)|"
                       r"경우(?:에만|에는|에)|조건부|조건으로|예정|고려|검토\s*후")


# dafedea4 독립 검토(52603ca4): 금지어 사전만으론 «종결 제안»·«종결 대상 아님» 같은 미확정 구절이 통과 → fail-closed 허용 목록:
# 결정 구절은 긍정 결정 값(종결·범위 제외·조건에서 제외·수용·인정·채택 [+처리·확정·승인] [+함·한다·합니다·됨])으로 «끝나야» 한다 (한국어 서술어 = 구절 끝) ·
# 끝의 괄호 설명(«(기술 PASS 아님)»)·문장부호만 떼고 판단 · 그 밖의 꼬리(제안·대상 아님·여부 확인·검토 등)는 전부 거부.
_AFFIRM_TAIL_RX = re.compile(r"(?:종결|(?:범위|조건에서)\s*제외|수용|인정|채택)"
                             r"(?:\s*(?:처리|확정|승인|인정|수용))?"
                             r"(?:\s*(?:함|한다|합니다|했다|했음|됨|완료))?$")


# cbd4e280 독립 검토(52603ca4): 가정·예시·제안·잠정 등 미확정 접두/표지가 긍정 어미로 끝나도 결정 아님 («결정: 가정: 종결»·«예시: 범위 종결»·«결정: 종결 (예시)»)
_TENTATIVE_RX = re.compile(r"가정|예시|예컨대|가령|제안|잠정|임시|아마|만약|만일|추정|초안|시안|후보")
# 12-28 ccbeb1aa: 결정 필드에서 떨어져 있어도 줄 전체가 예시인 표지 — 괄호로 묶은 미확정 표지(«(예시) <key> 결정: 종결») · 줄 머리 «예시:»·«예)»
_EX_WORD = r"(?:(?:작성|형식|표기)\s?)?(?:e\.g\.?|예|" + _TENTATIVE_RX.pattern + r")(?:임|입니다)?"
_EXAMPLE_MARK_RX = re.compile(r"[(（\[【<「『]\s?" + _EX_WORD + r"\s?(?:[:：][^)）\]】>」』]{0,80})?[)）\]】>」』]|"
                              r"^\s{0,8}(?:[-*+|]|\d{1,9}[.)])?\s?(?:\[[ xX]\]\s?)?[*_]{0,3}" + _EX_WORD + r"[*_]{0,3}"
                              r"(?:\s?[:：)）|]|\s[-—–]\s|\s(?=`?[0-9a-fA-F]{8,}))", re.I)
# 12-28 ccbeb1aa (ChatGPT a9ea0c67 «샘플 표지»): 낱말을 하나씩 더하면 샘플·견본·템플릿·example·모의… 가 계속 샌다 → key 앞 표지는 «아는 것만» 인정하고
#   그 밖은 결정이 아닌 것으로 본다(fail-closed). 표지 = 줄 머리의 (…)·[…]·**…**·«낱말:» · 아는 것 = 결정·종결·사용자·범위·대상 등 결정 문맥 낱말·번호·우선순위·체크 표시
_LEAD_LABEL_RX = re.compile(r"^\s{0,8}(?:(?:[-*+|]|\d{1,9}[.)])\s{1,4})?(?:\[[ xXvV✓]\]\s?)?"
                            r"(?:[*_]{0,3}[(（\[【<「『]([^)）\]】>」』]{0,40})[)）\]】>」』][*_]{0,3}|\*\*([^*]{1,40})\*\*|([^\s:：`*|]{1,20})\s?[:：])"
                            r"\s?[:：]?\s?(?=[`*_]{0,4}[0-9a-fA-F]{8,}\b)")
# 12-29 설계 검증 4회차: 아는 낱말로 «시작» 만 하면 인정하던 것(«승인불가»·«사용자미승인»·«범위밖») → 낱말 전체가 아는 것이어야 한다 (붙는 말도 정해진 것만)
_KNOWN_WORD = (r"(?:(?:결정|종결|확정|승인|사용자|범위|대상|기존|대표|이관|재개|항목|직접|지시|명시|판정|key|키)+(?:사항|된|한|할|자)?|[RPNQ]\d+(?:@[0-9a-fA-F]+)?|(?-i:[A-Z])\d*|\d+(?:[-.:/~]\d+)*|[0-9a-fA-F]{8,})"
               r"(?:안|건|번째|번|급|차|호|항|개|월|일)?(?:의|은|는|이|가|을|를|에|으로|로|에서|만|도|과|와)?")
_KNOWN_LABEL_RX = re.compile(_KNOWN_WORD + r"$", re.I)
_REJECT_WORD = r"(?:거절|불채택|미채택|반대|가안|rejected|denied|declined|안\s정|안정(?![화적성]|\s?(?:버전|판|동작))|not\s(?:approved|accepted)|반려|취소|철회|폐기|보류|거부|무효|기각|부결|불가|불허|미승인|미결정|미확정|미정|안\s?(?:함|됨)|않(?:음|는다|았음)|표본(?!\s?\d+\s?(?:건|개|줄|종|행|%)\s(?!없|[^()（）\[\]]{0,30}(?:미달|부족|불충분|미만|미확보)(?!\s?(?:해소|없|아님|아니)))[가-힣]))"
# 12-29 ccbeb1aa: 괄호·콜론 없이 붙은 말(«샘플 <key> 결정: 종결»·«검토 중 <key> …»)도 표지다 → key 와 같은 구절에서 key 앞의 낱말이 모두 아는 것이어야 한다
#   (결정 필드가 없고 key 가 긴 설명문 가운데 언급된 줄은 표지가 붙은 것이 아니므로 보지 않는다)
_KNOWN_LEAD_RX = re.compile(_KNOWN_LABEL_RX.pattern + r"|(?:USER-DECISION(?:-[RQPN]?\d\w*)*|USER|DECISION|최신|잔여|남은|해당|위의?|이|그|후보|예외|없음|없이|예정대로|이번|최종|즉시|및|와|과|두|전체|정합화|원장|요구|원문이?|등록된|채팅|대화|\S*[0-9a-f]{8,}에)(?:$|[,:：])", re.I)
_LEAD_KEY_RX = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{16}(?![0-9a-fA-F])")
_ANY_KEY_RX = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{8,16}(?![0-9a-fA-F])")
# 12-29 설계 검증: 표지가 마침표·|·· 로 떨어져 있거나(«샘플. <key> …»·«| 견본 | <key> …») key 뒤에 붙거나 아는 낱말로 시작해도(«결정예시»·«1번샘플») 표본이다
#   조각이 표본 낱말로 끝날 때만 — «더미 데이터 제거. <key> 결정: 종결» 의 더미는 작업 설명이다
_SAMPLE_WORD = r"샘플|견본|본보기|예시|예문|예제|템플릿|모의|가짜|더미|검토\s?중|(?<![A-Za-z])(?:examples?|samples?|templates?|dummy|mock)(?![A-Za-z])"
_SAMPLE_END = r"(?:\s?(?:문구|문장|문서|줄|자료|용|임|입니다|이다|이며|이고))?"
_REJECT_END = r"\s?(?:처리|표시|의견)?\s?(?:됨|함|된|한|한다|했다|했음|하였음|되었음|됐음|임|(?:합|입|됩|했습|됐습|되었습|하였습)니다)?"
# 거부 낱말은 작업 설명에도 흔하다(«입력 거부. <key> 결정: 종결») → 혼자 있거나 누가·무엇을 거부했는지가 함께 있을 때만
_REJECT_PART = r"^\W*(?:(?:사용자|검토자?|독립|결정|종결|승인|최종)[은는이가을를]?\s?){0,3}(?:" + _REJECT_WORD + r")" + _REJECT_END
_SAMPLE_PART_RX = re.compile(r"(?:(?:" + _SAMPLE_WORD + r")" + _SAMPLE_END + "|" + _REJECT_PART + r"|^\W*(?:보기|양식|서식|형식|테스트용?|시험용|연습용?|참고용|(?:demo|test)(?!_)))[^0-9A-Za-z가-힣]*$", re.I)
_SAMPLE_AFTER_KEY_RX = re.compile(r"[^0-9A-Za-z가-힣]{0,8}(?:[은는의]\s)?(?:" + _SAMPLE_WORD + "|(?:작성|표기)?\\s?(?:형식|양식|서식)(?:\\s?(?:설명|안내))?|" + _REJECT_WORD + _REJECT_END + r")" + _SAMPLE_END + r"[^0-9A-Za-z가-힣]{0,8}(?:사용자\s*)?(?:결정|(?:범위\s*)?(?:종결|제외)|수용)", re.I)
# 줄 끝 괄호 설명은 자유 글이라 표지 하나만 든 경우만 본다 («종결 (샘플)» · «종결 (기술 PASS 아님)» 은 설명)
_TAIL_SAMPLE_RX = re.compile(r"[(（\[]\s?`?(?:샘플|견본|본보기|보기|예문|예제|템플릿|양식|서식|형식|모의|가짜|더미|테스트용?|시험용|연습용?|참고용|examples?|samples?|templates?|dummy|mock|test|demo|e\.g\.?)"
                             r"(?:\s?(?:문구|문장|문서|줄|자료|용|임|입니다)){0,2}`?\s?[)）\]]\s*[.。!]?\s*$", re.I)
# 앞 글이 길어도 줄 끝 괄호가 거부 낱말뿐이면 결정이 아니다 («종결. <긴 설명> (반려)») · 결정·승인이 «없다» 는 말이 key 앞에 있으면 결정이 아니다
_TAIL_REJECT_ONLY_RX = re.compile(r"[(（\[]\s?(?:사용자\s?)?(?:" + _REJECT_WORD + ")" + _REJECT_END + r"\s?(?:[—–:：,-][^()（）\[\]]{0,60})?[)）\]]\s*[.。!]?\s*$", re.I)
_LEAD_NONE_RX = re.compile(r"(?:결정|승인|확정|판정|지시|동의)\S{0,3}\s?(?:없음|없이)[^.;。·|]{0,20}$")
_TAIL_PART_RX = re.compile(r"(?:종결|제외|수용|인정|채택)[^.;。·|]{0,20}[·|,;—–-]\s?(?:사용자\s?)?(?:" + _SAMPLE_WORD + "|" + _REJECT_WORD + _REJECT_END + r")" + _SAMPLE_END + r"(?:\s?[(（\[][^()（）\[\]]{0,60}[)）\]])?[\s.。!|]*$", re.I)      # «결정: 종결 · 견본» · «종결 · 거절 (12-29)»
# 결정 뒤 괄호에 거부 낱말이 있으면 결정이 아니다 — 예외는 그 낱말이 화면·파일 같은 물건을 꾸미거나(«(취소 버튼 문구는 유지)») 바로 뒤에서 부정되고(«(반려 이력 없음)») 괄호 끝이 끝난 일일 때만 («(반려 해소 필요)»·«(거절 이유 삭제 요청)» 은 미결)
_REJECT_AS_NOUN = (r"(?=[^()（）\[\]]{0,60}(?:유지|정리|통과|확인|없음|없다|아님|완료|해제|해소|삭제|제거|차단)(?:됨|함|했음|됐음|완료)?\s?[.。]?\s?[)）\]])(?![^()（）\[\]]{0,60}(?:미해|미완|실패|못|않|안\s|[가-힣]\s전\s|대기|필요|요청|예정|\s중\s|없음\s?아님))(?:"
                   r"\s?(?:버튼|화면|문구|파일|토큰|목록|함수|규칙|시험|대상\s?(?:파일|항목|폴더|목록|코드|문서))|"
                   r"\s?(?:된|한)?\s?(?:사유|이력|기록|이유|건|것|의견|표시)?[은는이가도]?\s?(?:없|아님|아니|해제|해소|삭제|제거|차단))")
_TAIL_REJECT_RX = re.compile(r"(?:종결|제외|수용|인정|채택)[^(（\[]{0,20}(?:[(（\[][^()（）\[\]]{0,80}[)）\]]\s?){0,3}[(（\[][^()（）\[\]]{0,60}(?:(?:" + _SAMPLE_WORD + r")(?:\s?(?:문구|문장|문서|줄|자료|용|임|입니다|이다)){0,2}\s?[.。!]?\s?[)）\]]|" + _REJECT_WORD
                             + "(?!" + _REJECT_AS_NOUN + "))", re.I)


def _sampled_or_rejected(line: str, part: str) -> bool:
    """기준별 수용 구절에 표본·거부 표지가 붙었는가 — key 전체 종결과 같은 표지 규칙."""
    at = max(line.find(part), 0)
    if any(len(p) <= 200 and len(p.split()) <= 3 and _SAMPLE_PART_RX.search(p) for p in re.split(r"[.;。·|]", line[:at])):      # «샘플. <key> 로그 기준 수용» — 구절만 보면 앞의 표지가 사라진다
        return True
    return _unknown_label(part, short=True) or bool(_TAIL_REJECT_RX.search(line[at:]) or _TAIL_PART_RX.search(line[at:]))


def _unknown_label(line: str, short: bool = False) -> bool:
    """key 앞에 모르는 표지가 붙었거나 줄 끝이 표본 표지인가 — 결정문이 아니라 형식 설명·표본일 수 있다.
    short = 줄여 쓴 key(8~15자리)도 key 로 본다 — 호출부가 그 번호를 이 key 의 앞부분으로 이미 확인한 경우만 (12-30 판정 b4a1da4e)."""
    m = _LEAD_LABEL_RX.search(line)
    check = m and re.search(r"\[[ xXvV✓]?\]", m.group(0))            # [ ]·[x] = 체크 표시 · 빈 (…) 는 백틱 안 표지가 인용으로 지워진 자리 = 모르는 표지
    if m and not check and not all(_KNOWN_LEAD_RX.match(w) for w in re.split(r"[\s·,/+&`*_()（）]+", next((g for g in m.groups() if g is not None), "").strip("`*_ ()") or "?") if w):
        return True
    head = re.match(r"\s*(?:(?:[-*+|>]|#{1,6}|\d{1,9}[.)])\s+)?(?:\[[ xXvV✓]\]\s?)?", line).end()
    cuts = [head, *(m.end() for m in re.finditer(r"[.;。·|]", line[head:]) )]
    cuts = [head, *(head + c for c in cuts[1:])]
    marked = lambda p: len(p) <= 200 and len(p.split()) <= 3 and bool(_SAMPLE_PART_RX.search(p))  # noqa: E731
    bad = next((b for a, b in zip(cuts, cuts[1:]) if marked(line[a:b - 1])), len(line) + 1)          # 표본 조각이 처음 끝나는 자리 (key 마다 다시 자르면 긴 줄에서 제곱으로 느려진다)
    at = 0
    for k in _ANY_KEY_RX.finditer(line):      # 짧은 해시는 커밋·파일 표시로도 쓰인다 («b31 마무리: b14ada78 … 종결») → 표본 낱말만 본다
        while at + 1 < len(cuts) and cuts[at + 1] <= k.start():
            at += 1
        if bad <= k.start() or marked(line[cuts[at]:k.start()]) or _SAMPLE_AFTER_KEY_RX.match(line, k.end()):
            return True
    k = _LEAD_KEY_RX.search(line) or (_ANY_KEY_RX.search(line) if short else None)
    if k:
        parts = [p for p in re.split(r"[.;。·|]", line[head:k.start()] if k.start() > head else "")]
        lead = parts[-1]
        if not lead.strip("`*_ ") and len(parts) > 1 and len(parts[-2].split()) <= (2 if line.lstrip().startswith("|") else 1):      # «| 모르는말 | <key> |»·«모르는말. <key>» — 짧은 앞 조각은 표지다 («화면은 확인함. <key>» 는 문장)
            lead = parts[-2]
        words = [w for w in (x.strip("`*_()（）[]【】<>「」『』«»\"',:：=@—–-") for x in lead.split()) if w]
        label = len(words) <= 3 and not re.match(r"[`*_]{0,3}[가-힣]", line[k.end():]) or re.match(r"[^.;。]*결정\s*[:=]", line[k.end():]) or re.match(r"[`*_\s:：—–-]{0,6}(?:[은는을를]\s*)?(?:범위\s*)?(?:종결|제외|수용)", line[k.end():])
        if label and any(not _KNOWN_LEAD_RX.match(w) for x in words for w in re.split(r"[()（）]", x) if w):      # «사용자 결정(12-29) <key>»
            return True
    k = k or _ANY_KEY_RX.search(line)      # 16자리 key 가 있으면 앞의 짧은 커밋 번호가 아니라 그 key 앞을 본다
    if k and _LEAD_NONE_RX.search(line[max(0, k.start() - 60):k.start()]):
        return True
    return bool(_TAIL_SAMPLE_RX.search(line) or _TAIL_REJECT_ONLY_RX.search(line) or _TAIL_PART_RX.search(line) or _TAIL_REJECT_RX.search(line))


# 명시 결정 필드(«결정: …»)는 값 «전체» 가 긍정 결정 값과 정확히 일치해야 함 (끝만 맞으면 통과하던 것 → 정확 일치)
_AFFIRM_FULL_RX = re.compile(r"(?:범위\s*)?" + _AFFIRM_TAIL_RX.pattern)


def _strip_tail_notes(p: str) -> str:
    t = p.strip()
    while True:
        u = re.sub(r"\s*(?:\([^()]*\)|（[^（）]*）)\s*$", "", t).rstrip(" \t.。!·,-—–")
        if u == t:
            return t
        t = u


def _affirm_tail(p: str) -> bool:
    """구절이 명시 긍정 결정 값으로 끝나는가 — 끝 괄호 설명·문장부호·공백 제거 후."""
    return bool(_AFFIRM_TAIL_RX.search(_strip_tail_notes(p)))


def _not_affirmed(p: str) -> bool:
    """부정(_NEG_RX)·질문·요청·조건(_QUERY_RX)·미확정 표지(_TENTATIVE_RX)이거나 명시 긍정 결정 값으로 끝나지 않으면 결정 값 아님 (fail-closed)."""
    return bool(_NEG_RX.search(p) or _QUERY_RX.search(p) or _TENTATIVE_RX.search(p)) or not _affirm_tail(p)


def _scope_closure_affirmed(line: str) -> bool:
    """1a533778: 사용자 결정 한 줄이 그 key 의 범위 종결을 긍정하는가 — ① 명시 필드 `결정: 종결`·`결정=범위 제외` (필드 값에 부정 없음)
    ② 없으면 구절(마침표·;·하되·하며·이고·이며·지만) 단위로 나눠 «종결/범위 제외» 가 든 구절 중 부정 없는 것이 하나라도 있으면 긍정 ·
    다른 구절(설명)의 부정은 무관 · 종결 구절 자체가 부정이면 거부 (fail-closed)."""
    if _unknown_label(line):
        return False
    m = re.search(r"결정\s*[:=]\s*([^·;|]+)", line)
    if not m:
        c = _CLOSE_RX.search(line)
        if c and _EXAMPLE_MARK_RX.search(line[:c.start()]):       # 필드 없는 «(예시) <key> 종결»
            return False
    if m:
        val = m.group(1)
        # 2026-12-15 R375 52603ca4 (5260 잔여): 필드 값만 보고 필드 «앞» 의 미확정 표지(«가정: 결정: 종결한다»·«(예시) 결정: 종결») 를 안 봤다
        #   → 필드 바로 앞이 미확정 표지(+ : ) ] — · 공백)로 끝나면 결정 아님 · 줄 앞쪽 설명의 일반 단어(«S 후보 … 결정: 종결»)는 종전대로
        if re.search(r"(?:" + _TENTATIVE_RX.pattern + r")\s*[:：=)）\]]?\s*(?:[-—–·]\s*)?$", line[:m.start()]):
            return False
        if _EXAMPLE_MARK_RX.search(line[:m.start()]):
            return False
        return (bool(_CLOSE_RX.search(val)) and not _not_affirmed(val)
                and bool(_AFFIRM_FULL_RX.fullmatch(_strip_tail_notes(val))))
    parts = re.split(r"[.;。]|\s*(?:(?<!제외)|(?<=범위 제외)|(?<=조건에서 제외))(?:하되|하며|이고|이며|지만|으나)\s*", line)
    return any(_CLOSE_RX.search(p) and not _not_affirmed(p) for p in parts)


def _key_token_rx(key: str):
    """1a533778: 정확한 key 토큰 정규식 — 앞뒤가 16진 문자가 아닐 때만 일치 (더 긴 key 의 일부·접두 충돌 거부)."""
    return re.compile(r"(?<![0-9a-fA-F])" + re.escape(key) + r"(?![0-9a-fA-F])")


@_locked
def cmd_review_item_criterion(rid: str, key: str, name: str, state: str, evidence: str) -> int:
    """c0f93818 결정 (b): 기존 key 안 하위 기준별 상태 — verified·pending·external_blocked (신규 key 없음 · 전체 key 완료 기준 유지).
    verified·external_blocked 는 근거 필수 · 완료된 key 는 거부(재개 후) · 상태 변경은 이력에 남김."""
    if state not in CRITERION_STATES:
        print(f"[ai-collab] 상태는 {'/'.join(CRITERION_STATES)} 중 하나: {state!r}", file=sys.stderr)
        return 2
    if not re.fullmatch(r"[\w.\-가-힣]{1,60}", name or ""):
        print(f"[ai-collab] 하위 기준 이름 형식 오류: {name!r}", file=sys.stderr)
        return 2
    if state != "pending" and not evidence.strip():
        print("[ai-collab] verified·external_blocked·user_accepted 는 근거(--evidence) 필수", file=sys.stderr)
        return 2
    decision = ""
    if state == "user_accepted":
        if _NO_ACCEPT_RX.search(name):                 # 7f99667b: 보안·권한·필수 시험·독립 승인·운영 승격 기준은 수용으로 우회 X (fail-closed)
            print(f"[ai-collab] {name}: 보안·권한·시험·독립 승인·운영 승격 기준은 user_accepted 불가", file=sys.stderr)
            return 2
        decision = _user_decision_commit(evidence, rid, key, name)
        if not decision:
            print("[ai-collab] user_accepted 근거에 «USER-DECISION» 절을 검토 파일에 추가한 실존 커밋 SHA 필요", file=sys.stderr)
            return 2
    st = _state()
    v = _active_review_item(st, rid, key)
    if not v:
        print(f"[ai-collab] {rid} 의 활성 검토 항목 키가 아님: {key}", file=sys.stderr)
        return 2
    if key in (st.get("review_items_done") or {}):
        print(f"[ai-collab] 이미 완료된 항목: {key} (하위 기준을 바꾸려면 review-item-reopen)", file=sys.stderr)
        return 2
    if decision and v.get("needs_independent"):        # 7f99667b: 독립 승인 필수 key 는 사용자 수용으로 닫지 않음
        print(f"[ai-collab] {key} 는 독립 승인 필수 항목 — user_accepted 불가", file=sys.stderr)
        return 2
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    crit = st.setdefault("review_items_criteria", {}).setdefault(key, {})
    old = crit.get(name)
    if old and old.get("state") != state:
        st.setdefault("review_items_history", []).append({"key": key, "rid": rid, "criterion": name, "from": old, "at": now})
    crit[name] = {"state": state, "evidence": evidence[:300], "at": now} | ({"decision": decision} if decision else {})
    # ee9331af 보류(0ba3b013): claim 이 «다음 후보» 표시에만 쓰이고 실제 작업과 연결되지 않던 것 — 하위 기준 기록 = 그 key 를
    #   지금 실제로 작업 중이라는 증거이므로 같은 잠금·저장 안에서 그 후보의 heartbeat 갱신 (완료 시 해제는 review-item-done 이 함)
    # de635b7d: pending 기록·같은 상태 반복 기록은 진척이 아니다 → 상태가 실제로 바뀌어 verified·user_accepted·external_blocked 가 될 때만
    if state != "pending" and (not old or old.get("state") != state):
        st.setdefault("claims", {})[f"{rid}@{key}"] = now
    _save_state(st)
    print(f"[ai-collab] {rid} 검토 항목 {key} 하위 기준 {name} = {state}")
    return 0


_NEEDS_INDEP_RX = re.compile(r"독립\s*(?:승인|검증|판정|확인)")


def _criteria_gate(st: dict, key: str) -> str:
    """8b0cb3e1 P0: 하위 기준 완전성 — 기준을 하나라도 기록했으면 원래 요구 기준 목록(review-item-criteria-required)이 선언돼 있어야 하고
    요구 기준 전부 + 기록된 기준 전부 verified 여야 완료 가능 · 위반 사유("" = 통과 · 기준을 안 쓴 key 는 종전대로 통과)."""
    crit = (st.get("review_items_criteria") or {}).get(key) or {}
    req = ((st.get("review_items_required") or {}).get(key) or {}).get("names") or []
    if not crit and not req:
        return ""
    if not req:
        return "요구 기준 목록 미선언 (review-item-criteria-required 로 원문 기준 선언 필요 — 임의 기준 하나로 완료 X)"
    missing = [n for n in req if n not in crit]
    if missing:
        return "요구 기준 미기록: " + ", ".join(missing[:8])
    notyet = sorted(n for n, c in crit.items() if (c or {}).get("state") not in _OK_STATES)
    if notyet:
        return f"하위 기준 미검증 {len(notyet)}건: " + ", ".join(f"{n}={crit[n].get('state')}" for n in notyet[:8])
    return ""


_APPROVAL_RX = re.compile(r"(?ms)^```ai-collab-approval[ \t]*\n(.*?)^```[ \t]*$")
# 12-12 사용자 지시 «끝까지 반영»: 검토자가 원격에 커밋한 짧은 판정 줄 {"request_id","key","verdict"} (evidence_sha·criteria 없음) —
#   Claude 요청 문구(025ea33b)가 이 형식을 안내해 검토자가 그대로 씀. 블록이 없는 key 만 · 같은 key 상충 판정 = 거부 ·
#   바로 위 «### …<key 앞 4자리>…» 절 본문이 기준별 근거 (기록·요구 기준명이 그 절에 전부 있어야) · 출처·자체 게시·활성·완료 검사는 블록과 동일 ·
#   evidence_sha 대신 «그 줄을 넣은 원격 커밋이 이 요청 마지막 보고 head 이후» 로 묶는다 (오래된 판정 재생 X).
_SHORT_VERDICT_RX = re.compile(r'(?m)^\{"request_id":"([^"]+)","key":"([0-9a-f]{16})","verdict":"([a-z_]+)"\}[ \t]*$')


# 짧은 판정 줄이 받는 낱말 전부 — 여기 없는 낱말이 하나라도 있으면 거부하고 기준별 승인 블록을 쓴다.
_MET_WORD = "(?:(?:확인|대조|충족|통과|일치|인정)(?:함|됨|했다|됐다|했음|됐음)?|(?i:verified|passed|pass))"
_PROOF_WORD = "(?:(?i:diff|png|sha256|sha|gpg|pytest)|해시|서명|시험|로그|캡처|코드|커밋|원문|출력|재게시|[0-9a-f]{7,40})"
_SHORT_TITLE = r"### (?:\[?(?:FINAL|LATER|OWN|REVIEW)-)?`?([0-9a-f]{4,16})`?\]?(?: (?:검토|재검토|독립 검토|최종 검토|승인))?"


_ANY_NAME = r"[^\s:：|·;]{1,60}"      # 뒤따르는 절의 기준명 — 띄어쓰기 없는 이름만 (문장을 이름 자리에 넣지 못하게)


def _short_body(name: str) -> str:
    """«기준명: <근거 낱말…> 확인» 이 한 번 이상 이어지는 절 본문 정규식."""
    seg = (rf"[ \t|*`-]*(?:{name})[`*]*[ \t]*[:：|][ \t]*(?:{_PROOF_WORD}[ \t]+)*{_MET_WORD}"
           rf"(?:[ \t]*\({_PROOF_WORD}\))?[ \t.。`*|]*")
    return rf"{seg}(?:[\n·;]+{seg})*"


def _short_not_met(names: list, title: str, body: str, key: str, rec: dict) -> list:
    """짧은 판정 줄로 통과시킬 수 없는 기준. 짧은 줄은 기준을 모두 verified 로 채우므로 절 전체가 정해진 꼴일 때만 받는다(fail-closed):
    제목은 _SHORT_TITLE · 본문은 «기준명: <근거 낱말…> 확인» 의 나열뿐이고 낱말은 전부 _PROOF_WORD·_MET_WORD 안에 있어야 한다.
    요구 기준이 없는 항목은 «독립판정: 확인» 으로 적는다. 부정어를 골라 막는 방식은 고칠 때마다 다른 표현이 샜다 (12-31 설계 검증 52~56회차)."""
    want = names or ["독립판정"]
    name = "|".join(re.escape(n) for n in sorted(want, key=len, reverse=True))
    head = re.fullmatch(_SHORT_TITLE, title.strip())
    if not (head and key.startswith(head.group(1))) or not re.fullmatch(_short_body(name), body.strip()):
        return list(want)
    said = set(re.findall(rf"(?:^|[\n·;])[ \t|*`-]*({name})[`*]*[ \t]*[:：|]", body.strip()))
    return [n for n in want if n not in said or (rec.get(n) or {}).get("state") == "external_blocked"]


def _in_fence(before: str) -> bool:
    """글 끝이 코드 블록 안인가 — 울타리는 같은 글자·같거나 긴 길이로만 닫힌다."""
    opened = ""
    for m in re.finditer(r"(?m)^[ \t]*(`{3,}|~{3,})[ \t]*(.*)$", before):
        if not opened:
            opened = "" if m.group(1)[0] == "`" and "`" in m.group(2) else m.group(1)     # ```글``` 한 줄은 울타리가 아니다
        elif m.group(1)[0] == opened[0] and len(m.group(1)) >= len(opened) and not m.group(2):
            opened = ""
    return bool(opened)


def _short_verdicts(text: str, rid: str) -> list:
    """원격 검토 본문의 짧은 판정 줄 → [(key, verdict, 절 제목, 절 본문, 줄 원문, 단독 여부, 출처 글)] (같은 절·줄 중복은 하나로).
    단독 = 코드 블록 안이 아니고 · 줄 뒤부터 파일 끝까지 같은 꼴의 검토 절(제목·본문·판정 줄)뿐. 뒤에 오는 글이 승인을 거두는지 뜻으로 가리지 않는다 —
    인용·주석·코드 블록의 닫는 줄도 «다른 글» 이라 함께 걸린다 (12-31 설계 검증 57·58회차). 뒤에 글이 더 있으면 기준별 승인 블록을 쓴다.
    출처 글 = 절 본문 끝부터 판정 줄까지 — 본문은 «구현: 확인» 처럼 key 마다 같을 수 있어 key 가 든 줄까지 묶어 넣은 커밋을 찾는다."""
    out, seen = [], set()
    more = re.compile(rf"(?:\s*{_SHORT_TITLE}[ \t]*\n\s*{_short_body(_ANY_NAME)}\s*\n{_SHORT_VERDICT_RX.pattern[5:-1]}(?=\n|\Z))*\s*")
    for m in _SHORT_VERDICT_RX.finditer(text):
        if m.group(1) != rid:
            continue
        before = text[:m.start()]
        h = before.rfind("\n### ")
        head_line, _, body = before[h + 1:].partition("\n") if h >= 0 else ("", "", "")
        sig = (m.group(2), m.group(3), head_line.strip(), body.strip())
        if sig in seen:
            continue
        seen.add(sig)
        alone = not _in_fence(before) and bool(more.fullmatch(text, m.end()))
        out.append((*sig, m.group(0).strip(), alone, text[max(h + 1, m.start() - 120):m.end()].strip()))
    return out


def _approval_signals(rid: str, st: dict) -> list:
    """c0f93818 결정 (c): 원격 검토 파일 안 구조화 승인 블록(```ai-collab-approval + JSON) 판정 → [{key, ok, why, sig}].
    신뢰 경로 = 원격 기본 브랜치에 커밋된 검토 판(작업본 수정본 X · 작업본이 원격과 다르면 전부 거부) ·
    필수: request_id = 파일 · verdict 정확히 "approved" · key = 이 요청의 활성 검토 항목 · evidence_sha = 40자리 실존 커밋 =
    검토 머리 reviewed_commit = 이 요청 마지막 보고 head_commit (오래된 SHA X) · criteria = 기록된 하위 기준 전부 verified + 근거
    (일부만 승인·자유 본문·Claude 자체 보고 = 완료 X · 전체 요청 verdict 와 별개)."""
    ref = _remote_ref()
    rel = f".ai-collab/reviews/{rid}.md"
    if not ref:
        return [{"key": "", "ok": False, "why": "원격 기본 브랜치 확인 불가"}]
    remote = _git("show", f"{ref}:{rel}")
    if not remote:
        return []
    lp = ROOT / rel
    try:
        local = lp.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n") if lp.is_file() else ""
    except OSError:
        local = ""
    if local.strip() != remote.replace("\r\n", "\n").strip():
        return [{"key": "", "ok": False, "why": "작업본 검토 파일이 원격 판과 다름 (원격 커밋판만 신뢰)"}]
    # 8b0cb3e1 P0: 원격 판이 최신인가 — ls-remote 원격 끝 = 추적 ref (확인 불가·다름 = 전부 거부 · 수동 독립 확인 유지)
    tip = _git("rev-parse", ref).lower()
    br = ref.split("/", 1)[1] if "/" in ref else ref
    ls = _git("ls-remote", "origin", f"refs/heads/{br}").split()
    if not ls or ls[0].lower() != tip:
        return [{"key": "", "ok": False, "why": "원격 최신 판 확인 불가 또는 추적 ref 가 오래됨 (git fetch 후 다시 · 수동 독립 확인 유지)"}]
    local_made = {h for h, _t in _local_commits()}
    lc_ok = _PCACHE.get("lc_status") in ("ok", "no_local") or bool(local_made)
    my_email = _git("config", "user.email").strip().lower()
    fm = _frontmatter(remote) or {}
    reviewed = str(fm.get("reviewed_commit") or "").lower()
    head = str(((st.get("requests") or {}).get(rid) or {}).get("head_commit") or "").lower()
    crit_all = st.get("review_items_criteria") or {}
    req_all = st.get("review_items_required") or {}
    used = {a.get("ident") for a in (st.get("review_approvals") or []) if isinstance(a, dict)}
    blocks = list(_APPROVAL_RX.finditer(remote.replace("\r\n", "\n")))
    from collections import Counter
    key_n = Counter()
    for b in blocks:
        try:
            key_n[str((json.loads(b.group(1)) or {}).get("key") or "")] += 1
        except (ValueError, AttributeError):
            pass
    items = [(m.group(1), None) for m in blocks]
    shorts = _short_verdicts(remote.replace("\r\n", "\n"), rid)
    verd = {}
    for k, v, *_r in shorts:
        verd.setdefault(k, set()).add(v)
    for k, v, htitle, body, raw, alone, src in shorts:
        if v != "approved" or k in key_n:
            continue
        names = sorted(set((crit_all.get(k) or {}).keys()) | set((req_all.get(k) or {}).get("names") or []))
        crit = {n: {"verdict": "verified", "evidence": f"{htitle[4:]}: {body}"[:600]} for n in (names or ["독립판정"])}
        items.append((raw, {"request_id": rid, "key": k, "verdict": v, "criteria": crit,
                            "_short": {"title": htitle, "body": body, "names": names, "conflict": len(verd[k]) > 1, "alone": alone, "src": src}}))
    out = []
    for raw, pre in items:
        try:
            sig = pre if pre is not None else json.loads(raw)
        except ValueError:
            out.append({"key": "", "ok": False, "why": "JSON 형식 오류"})
            continue
        if not isinstance(sig, dict):
            out.append({"key": "", "ok": False, "why": "JSON 객체 아님"})
            continue
        key = str(sig.get("key") or "")
        why = ""
        ev = str(sig.get("evidence_sha") or "").lower()
        crit = sig.get("criteria") if isinstance(sig.get("criteria"), dict) else {}
        rec = crit_all.get(key) or {}
        req = (req_all.get(key) or {}).get("names") or []
        short = sig.pop("_short", None)
        import hashlib
        ident = hashlib.sha1(json.dumps(sig, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
        # 어차피 거부될 블록(중복·사용됨·완료)은 커밋 출처를 찾지 않는다 — git log -S 는 블록마다 이력 전체를 훑어
        # 매 조회 76~129초 동안 상태 잠금을 쥐었다 (12-17 실측 · 거부 판정은 그대로 · 통과 후보는 종전대로 전부 검사)
        settled = key_n[key] > 1 or ident in used or key in (st.get("review_items_done") or {})
        intro = "" if settled else _git("log", "--reverse", "--format=%H%x1f%ae", "-S", (short["src"] if short is not None else raw.strip()[:200]), ref, "--", rel).split("\n")[0]
        ih, _, iemail = intro.partition("\x1f")
        if short is not None and ih:
            sig["evidence_sha"] = ev = ih.lower()     # 짧은 줄 = 그 줄을 넣은 원격 커밋 (head 이후 검사는 아래)
        if key_n[key] > 1:
            why = f"같은 key 승인 블록 {key_n[key]}개 — 중복·상충이라 전부 거부"
        elif ident in used:
            why = "이미 사용된 승인 블록 (재개 뒤 같은 승인 재생 X)"
        elif settled:
            why = "이미 완료"
        elif not ih:
            why = "승인 블록을 넣은 원격 커밋을 찾지 못함 (출처 확인 불가)"
        elif not lc_ok:
            why = "이 작업본 커밋 기록(reflog) 판정 불가 — 자체 게시 여부 확인 불가"
        elif ih.lower() in local_made:
            why = f"승인 블록 커밋 {ih[:8]} 이 이 작업본에서 만든 커밋 (자체 게시 승인 X)"
        elif my_email and iemail.strip().lower() == my_email:
            why = f"승인 블록 커밋 {ih[:8]} 작성자가 이 작업본 사용자 (자체 게시 승인 X)"
        elif sig.get("request_id") != rid:
            why = "request_id 불일치"
        elif sig.get("verdict") != "approved":
            why = f"verdict 가 approved 아님 ({sig.get('verdict')!r})"
        elif not _active_review_item(st, rid, key):
            why = "이 요청의 활성 검토 항목 키 아님"
        elif short is not None and short["conflict"]:
            why = "같은 key 짧은 판정 줄이 서로 다름 (승인·수정 요청 상충) — 거부"
        elif short is not None and not (short["title"] and key[:4] in short["title"] and short["body"]):
            why = "짧은 판정 줄 바로 위에 이 key 의 검토 절(### …key…) 근거가 없음"
        elif short is not None and [n for n in short["names"] if n not in short["body"]]:
            why = "검토 절에 기준명 없음: " + ", ".join([n for n in short["names"] if n not in short["body"]][:5])
        elif short is not None and not short["alone"]:
            why = "짧은 판정 줄이 코드 블록 안에 있거나 줄 뒤에 다른 글이 이어짐(파일 끝까지) — 기준별 승인 블록 필요"
        elif short is not None and (left := _short_not_met(short["names"], short["title"], short["body"], key, rec)):
            why = ("짧은 판정 줄로 통과시킬 수 없는 기준 (외부 대기로 기록됐거나, 검토 절이 «기준명: 해시 확인» 꼴의 나열이 아님 · "
                   "기준별 승인 블록 필요): ") + ", ".join(left[:5])
        elif short is not None and any(h.lower() in local_made or (my_email and e.strip().lower() == my_email)
                                       for h, _s, e in (x.partition("\x1f") for x in _git(
                                           "log", "--format=%H%x1f%ae", f"{ih}..{ref}", "--", rel).split("\n") if x)):
            why = f"짧은 판정 줄 커밋 {ih[:8]} 뒤에 이 작업본이 검토 파일을 고침 (상충 줄 삭제 등 자체 편집 X)"
        elif short is not None and not (head and _git_ok("merge-base", "--is-ancestor", head, ih)):
            why = f"짧은 판정 줄 커밋 {ih[:8]} 이 이 요청 마지막 보고 head ({head[:8] or '없음'}) 이후가 아님"
        elif short is None and not (_SHA40.fullmatch(ev) and _full_commit(ev) == ev):
            why = "evidence_sha 가 40자리 실존 커밋 아님"
        elif short is None and ev != reviewed:
            why = f"evidence_sha ≠ 검토 머리 reviewed_commit ({reviewed[:8] or '없음'})"
        elif short is None and ev != head:
            why = f"evidence_sha ≠ 이 요청 마지막 보고 head ({head[:8] or '없음'}) — 오래된·다른 SHA"
        elif not crit:
            why = "criteria 없음 (기준별 근거 필수)"
        else:
            bad = [n for n, c in crit.items() if not (isinstance(c, dict) and c.get("verdict") == "verified"
                                                       and str(c.get("evidence") or "").strip())]
            miss = sorted((set(rec) | set(req)) - set(crit))
            if (rec or len(crit) > 1) and not req:
                why = "요구 기준 목록 미선언 — 원래 기준 완전성 확인 불가"
            elif bad:
                why = "기준 일부 미승인·근거 없음: " + ", ".join(sorted(bad)[:5])
            elif miss:
                why = "기록된 하위 기준 누락: " + ", ".join(miss[:5])
        out.append({"key": key, "ok": not why, "why": why or "통과", "sig": sig, "ident": ident, "commit": ih})
    return out


@_locked
def cmd_review_item_owner(rid: str, key: str, owner: str, evidence: str) -> int:
    """006183bb 결함: 외부 판정 정규식이 지시 글 안의 분류 이름(«사용자 승인 대기»·«사용자 결정 필요» 등 언급)에 걸려 Claude 실행 항목을
    external 로 기록 → 근거와 함께 담당 주체 정정 (claude|external) · 열린 활성 key 만 · 이전 값은 이력에 보존."""
    if owner not in ("claude", "external"):
        print(f"[ai-collab] 담당은 claude|external: {owner!r}", file=sys.stderr)
        return 2
    if not evidence.strip():
        print("[ai-collab] 정정 근거(--evidence) 필수", file=sys.stderr)
        return 2
    st = _state()
    v = _active_review_item(st, rid, key)
    if not v or key in (st.get("review_items_done") or {}):
        print(f"[ai-collab] {rid} 의 열린 활성 검토 항목 키가 아님: {key}", file=sys.stderr)
        return 2
    old = v.get("owner")
    if old == owner:
        print(f"[ai-collab] {key} 담당 이미 {owner}")
        return 0
    st.setdefault("review_items_history", []).append({"key": key, "rid": rid, "owner_from": old, "owner_to": owner,
                                                      "evidence": evidence[:300],
                                                      "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    st["review_items_seen"][key]["owner"] = owner
    _save_state(st)
    print(f"[ai-collab] {rid} 검토 항목 {key} 담당 {old} → {owner}")
    return 0


@_locked
def cmd_review_item_criteria_required(rid: str, key: str, names_csv: str, evidence: str) -> int:
    """8b0cb3e1 P0: key 의 원래 요구 기준 목록 선언 — 원문 인용(--evidence) 필수 · 이름 형식 검증 · 바꾸면 이전 목록 이력 보존."""
    names = [n.strip() for n in (names_csv or "").split(",") if n.strip()]
    if not names or any(not re.fullmatch(r"[\w.\-가-힣]{1,60}", n) for n in names) or len(set(names)) != len(names):
        print(f"[ai-collab] 요구 기준 목록 형식 오류: {names_csv!r} (쉼표 구분 · 중복 X)", file=sys.stderr)
        return 2
    if not evidence.strip():
        print("[ai-collab] 요구 기준의 원문 인용(--evidence) 필수", file=sys.stderr)
        return 2
    st = _state()
    if not _active_review_item(st, rid, key) or key in (st.get("review_items_done") or {}):
        print(f"[ai-collab] {rid} 의 열린 활성 검토 항목 키가 아님: {key}", file=sys.stderr)
        return 2
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    reqs = st.setdefault("review_items_required", {})
    if key in reqs:
        st.setdefault("review_items_history", []).append({"key": key, "rid": rid, "required_from": reqs[key], "at": now})
    reqs[key] = {"names": names, "evidence": evidence[:300], "at": now}
    _save_state(st)
    print(f"[ai-collab] {rid} 검토 항목 {key} 요구 기준 {len(names)}개 선언")
    return 0


@_locked
def cmd_review_approvals(rid: str, apply: bool = False) -> int:
    """(c) 승인 신호 판정 출력 · --apply 면 통과한 것만 정상 완료 경로(하위 기준 verified 기록 → review_items_done)로 연결."""
    st = _state()
    if apply and not _trust_remote_approval():
        # dc884016: reflog·이메일 판별은 독립 주체 인증이 아님 → 기본은 판정만 · 적용은 사용자가 설정으로 신뢰를 켰을 때만 (수동 독립 확인 유지)
        lines, nrej, _ = _run_approvals(rid, st, False)
        for ln in lines:
            print(ln)
        if any("통과" in ln for ln in lines):
            print(f"[ai-collab] {rid}: 통과한 신호도 자동 완료하지 않음 — 출처가 독립 주체로 인증되지 않음 · 수동 독립 확인 필요 "
                  "(사용자가 AI_COLLAB_TRUST_REMOTE_APPROVAL=1 을 설정한 경우에만 --apply 적용)")
        return 3 if nrej else 4
    lines, nrej, n = _run_approvals(rid, st, apply)
    for ln in lines:
        print(ln)
    return 3 if nrej else 0


def _trust_remote_approval() -> bool:
    """dc884016: 원격 승인 신호 자동 적용 신뢰 — 사용자 설정(환경 변수)만 · 기본 꺼짐."""
    return os.environ.get("AI_COLLAB_TRUST_REMOTE_APPROVAL", "") == "1"


def _run_approvals(rid: str, st: dict, apply: bool):
    """승인 신호 판정·적용 (호출자가 잠금 보유) → (출력 줄, 거부 수, 적용 수) · 신호 없음 = ([], 0, 0)."""
    res = _approval_signals(rid, st)
    if not res:
        return [f"[ai-collab] {rid}: 구조화 승인 신호 없음"], 0, 0
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    n, nrej, lines = 0, 0, []
    for r in res:
        lines.append(f"[ai-collab] {rid} 승인 신호 {r['key'] or '(키 없음)'}: {'통과' if r['ok'] else '거부'} — {r['why']}")
        nrej += 0 if r["ok"] else 1
        if not (apply and r["ok"]):
            continue
        sig, key = r["sig"], r["key"]
        if key in (st.get("review_items_done") or {}) or r["ident"] in {a.get("ident") for a in st.get("review_approvals") or []}:
            lines.append(f"[ai-collab] {rid} 승인 신호 {key}: 적용 직전 재검증 실패 (이미 완료·사용됨)")
            nrej += 1
            continue
        crit = st.setdefault("review_items_criteria", {}).setdefault(key, {})
        for name, c in sig["criteria"].items():
            crit[name] = {"state": "verified", "evidence": f"원격 승인 {sig['evidence_sha'][:8]}: {str(c.get('evidence'))[:240]}", "at": now}
        st.setdefault("review_items_done", {})[key] = {"rid": rid, "at": now,
                                                       "evidence": f"구조화 승인 신호 · evidence_sha {sig['evidence_sha']}"}
        (st.get("claims") or {}).pop(f"{rid}@{key}", None)
        st.setdefault("review_approvals", []).append({"rid": rid, "key": key, "evidence_sha": sig["evidence_sha"], "at": now,
                                                      "ident": r["ident"], "commit": r["commit"],
                                                      "gen": int((st.get("review_items_gen") or {}).get(key) or 0)})
        n += 1
    if n:
        _save_state(st)
        lines.append(f"[ai-collab] {rid} 승인 신호 {n}건 완료 연결")
    return lines, nrej, n


@_locked
def cmd_review_item_group(rid: str, name: str, keys_csv: str, evidence: str) -> int:
    """af3ec81b 정합화: 같은 대표 구현을 공유하는 기존 key 묶음 기록 (첫 key = 대표) — key 삭제·완료 X · 원문 보존 · queue 표시만.
    근거 = 묶음을 지시한 검토 커밋 SHA(.ai-collab/reviews 변경 커밋) 필수 · key 는 전부 그 요청의 활성 항목 · 이미 다른 묶음이면 거부."""
    if not re.fullmatch(r"[\w.\-가-힣]{1,40}", name or ""):
        print(f"[ai-collab] 묶음 이름 형식 오류: {name!r}", file=sys.stderr)
        return 2
    src = ""
    for s in re.findall(r"\b[0-9a-f]{7,40}\b", evidence or ""):
        full = _git("rev-parse", "-q", "--verify", s + "^{commit}")
        if full and _git("show", "--name-only", "--format=", full, "--", ".ai-collab/reviews"):
            src = full
            break
    if not src:
        print("[ai-collab] 근거에 묶음을 지시한 검토 커밋 SHA 필요 (.ai-collab/reviews 변경 커밋)", file=sys.stderr)
        return 2
    st = _state()
    seen = st.get("review_items_seen") or {}
    keys = []
    for p in [x.strip() for x in keys_csv.split(",") if x.strip()]:
        hit = [k for k, v in seen.items() if k.startswith(p) and (v or {}).get("rid") == rid] if len(p) >= 8 else []
        if len(hit) != 1:
            print(f"[ai-collab] {rid} 의 활성 key 로 하나만 맞아야 함: {p} (일치 {len(hit)})", file=sys.stderr)
            return 2
        keys.append(hit[0])
    if len(keys) < 2 or len(set(keys)) != len(keys):
        print("[ai-collab] 묶음은 서로 다른 key 2개 이상", file=sys.stderr)
        return 2
    groups = st.setdefault("review_items_groups", {})
    for g, gv in groups.items():
        if g != name and set(gv.get("keys") or []) & set(keys):
            print(f"[ai-collab] 이미 다른 묶음({g})에 있는 key 포함", file=sys.stderr)
            return 2
    groups[name] = {"rid": rid, "keys": keys, "rep": keys[0], "source": src, "evidence": evidence[:300],
                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _save_state(st)
    print(f"[ai-collab] {rid} 묶음 {name}: key {len(keys)}개 · 대표 {keys[0][:8]} (근거 검토 {src[:8]})")
    return 0


@_locked
def cmd_review_item_reopen(rid: str, key: str, reason: str) -> int:
    """57차: 재발한 같은 결함 = 명시 재개 — 완료 기록은 지우지 않고 이력(review_items_history)으로 옮긴 뒤 다시 열림."""
    if not reason.strip():
        print("[ai-collab] 재개 사유(--reason) 필수", file=sys.stderr)
        return 2
    st = _state()
    done = st.setdefault("review_items_done", {})
    if not _active_review_item(st, rid, key) or key not in done or (done[key] or {}).get("rid") != rid:
        print(f"[ai-collab] {rid} 의 완료된 검토 항목이 아님: {key}", file=sys.stderr)
        return 2
    gen = st.setdefault("review_items_gen", {})
    gen[key] = int(gen.get(key) or 0) + 1              # 8b0cb3e1 P1: 재개 세대 — 이전 승인·verified 기준 무효화 (이력엔 보존)
    old_crit = (st.get("review_items_criteria") or {}).pop(key, None)
    st.setdefault("review_items_history", []).append({"key": key, "rid": rid, "done": done.pop(key), "reopen_reason": reason[:300],
                                                      "gen": gen[key], "criteria_before": old_crit,
                                                      "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    _save_state(st)
    print(f"[ai-collab] {rid} 검토 항목 {key} 재개")
    return 0


@_locked
def cmd_queue(write: bool = True, quiet: bool = False) -> int:
    """R354: 남은 일 큐를 출력하고 next-actions 의 collab 블록에 적는다 (세션 재시작·compact 뒤 재개 주입 · 나이 무관).
    poll 이 보고된 PARTIAL 을 다시 깨우지 않는 것(R346 후속 9)은 유지 — 대신 남은 일이 여기 남아 조용히 정체하지 않는다.
    항목 없는 PARTIAL 은 «남은 일 미정리» 로 따로 표시 (조용히 빠지지 않게 · item-add 로 정리할 대상)."""
    # 8b0cb3e1 P1: 원격 구조화 승인 신호를 큐 갱신(대기 루프·poll 뒤)에 연결 — 통과분만 정상 완료 · 거부는 사유 출력 (신호 없으면 조용히)
    rdir = COLLAB / "reviews"
    if write and rdir.is_dir():
        _st = _state()
        for rp in sorted(rdir.glob("*.md")):
            if _RID_RX.fullmatch(rp.stem) and "```ai-collab-approval" in (rp.read_text(encoding="utf-8", errors="replace")):
                for ln in _run_approvals(rp.stem, _st, _trust_remote_approval())[0]:   # dc884016: 기본 판정만
                    print(ln)
    q = _open_queue()
    lines, n_claude, n_ext = [], 0, 0
    for rid, status, items, unlisted in q:
        if unlisted:
            lines.append(f"- {rid} ({status}) — 남은 일 미정리: 보고서 «남은 것» 을 `request-ledger.py item-add {rid} …` 로 등록")
            continue
        for x in items:
            ext = x.get("owner") == "external"
            n_ext += ext
            n_claude += not ext
            lines.append(f"- {rid}#{x.get('i')} [{'external' if ext else 'claude'}] {(x.get('text') or '')[:140]}")
    # R375 [F]: 원장에 항목이 없는 요청 ID 의 changes_requested 검토 → 지시 줄 자동 큐 (끝낸 키 제외 · 중복 0)
    # 57차: 항목 단위 원장 대조 · 처음 본 항목 기록(최신 절에서 밀려나도 유지) · 외부 단서 = [external]
    _st = _state()
    rq = _review_queue(_st)
    if write and _st.get("review_items_seen"):
        # review_items_seen 기록 (잠금 안 · --no-write 는 저장 X) — 저장 실패는 기존 계약대로 stderr 만 남기고 계속
        #   (R354 장애 주입 시험: 종전 _save_state 직접 호출이 state.tmp 쓰기 실패 예외로 queue 자체를 죽였다 · 58차 게이트 5건)
        _save_state_quiet(_st, "검토 자동 항목 기록")
    n_dec = 0
    for rid, items, note in rq:
        if not items and note:
            lines.append(f"- {rid} · {note}")
        for x in items:
            crit_ext = _criteria_external_only(x)          # a5903246 표시 결함: 하위 기준이 전부 외부 대기면 표시도 external
            dec = _decision_pending(x) and x.get("owner") != "external"   # 06004195: 판정 대기 = 실행 가능과 따로 셈
            ext = x.get("owner") == "external" or crit_ext
            n_ext += ext
            n_dec += dec and not ext
            n_claude += not ext and not dec
            tag = ("external·하위 기준" if crit_ext and x.get("owner") != "external" else ("external" if ext else
                   ("판정 대기" if dec else "claude")))
            grp = next(((g, gv.get("rep", "")) for g, gv in (_st.get("review_items_groups") or {}).items()
                        if x["key"] in (gv.get("keys") or [])), None)
            if grp:                                        # af3ec81b: 묶음 = 대표 구현 공유 · 차이 조건만 검증
                tag += f"·묶음 {grp[0]}" + ("(대표)" if grp[1] == x["key"] else f"(대표 {grp[1][:8]})")
            lines.append(f"- {rid}@{x['key']} [{tag}] (검토 {x.get('prio')}) {x.get('text', '')[:130]}"
                         + (f" · {note}" if note else ""))
    head = (f"협업 요청 {len(q) + len(rq)}건 · 실행 가능 [claude] {n_claude}{(' · 판정 대기 ' + str(n_dec)) if n_dec else ''} · 외부 증거 필요 [external] {n_ext}"
            f" · 미정리 {sum(1 for *_, u in q if u)} (정본: request-ledger.json items + 검토 자동 항목 · 완료: "
            f"ai-collab-report.py review-item-done <ID> <키> --evidence … · 갱신: ai-collab-report.py queue)")
    if n_dec:                                      # 06004195: 판정 대기(기준 전부 verified·남은 일 = 판정)는 실행 후보 아님 · 0 이면 표시 X
        head += "\n판정 대기 항목은 실행 후보 아님 (다른 실행 가능 후보를 계속 고름 · 판정 재요청 안 함)"
    orphan = _collab_view().orphan_open(_st, {p.stem for p in rdir.glob("*.md")} if rdir.is_dir() else set())
    if orphan:                                     # 12-17 D5: 검토 파일이 없어 조용히 빠지던 열린 key
        head += f"\nUNKNOWN {len(orphan)}건 — 검토 파일이 없어 큐에 못 올린 열린 key (종결 아님): {', '.join(orphan[:5])}"
    nxt = _plan_next(_st, q, rq, write)            # R375 합의 19: 고착(동순위 뒤집기 X) + 바뀔 때만 이력·이유 기록
    if nxt:                                    # R375 12-05 P0-1·P0-2: ChatGPT 연결 없이도 로컬 원장·검토 항목에서 다음 1건 제시
        head += f"\n다음 실행 후보 (자체 판단 · 외부 독립 승인 아님): {nxt}"
    body = (head + "\n" + "\n".join(lines)) if (q or rq) else ""
    if not quiet:
        print(body or "[ai-collab] 남은 협업 요청 없음")
    if write:
        # R354 검토 P1: 자식 종료 코드를 보지 않아 기록 실패(권한·잠금·폴더 충돌)가 성공처럼 지나가 재개 큐가 낡은 채 남았다 →
        #   rc·stderr 검사 · 실패는 stderr + state.json queue_error (다음 성공 때 해제) · 재시도 1회 없음 (다음 report·poll 이 다시 시도)
        na = Path(__file__).resolve().parent / "auto-save-next-actions.py"
        err = ""
        try:
            r = subprocess.run([sys.executable, "-X", "utf8", str(na), "collab"], input=body.encode("utf-8"),
                               env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)}, capture_output=True, timeout=30, **_cf())
            if r.returncode != 0:
                tail = (r.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
                err = f"rc={r.returncode} {tail[0][:200]}"
        except (OSError, subprocess.SubprocessError) as e:
            err = f"{type(e).__name__}: {str(e)[:200]}"
        st = _state()
        if err:
            print(f"[ai-collab] collab 큐 기록 실패 — {err} (다음 세션 재개 큐가 낡았을 수 있음 · "
                  f".claude/state/next-actions.md 확인)", file=sys.stderr)
            st["queue_error"] = {"rc": err.split()[0], "detail": err,
                                 "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            saved = _save_state_quiet(st, err)
            # R354 3차 검토 P2: state 저장마저 실패하면 stderr 에만 남아 다음 세션이 놓친다 → 운영 로그에도 시각 있는 ERROR 1줄
            #   (기존 SessionStart·프롬프트 «로그 오류 자동 점검» surface_log_errors 가 .claude/logs/*.log 를 읽어 다음 세션에 주입)
            _log_queue_error(err if saved else f"{err} · state.json queue_error 기록도 실패")
            return -1
        had = st.pop("queue_error", None) is not None
        # R354 11차 검토: 해소 표시를 먼저 남기고 queue_error 해제가 실패하면 «다 복구» 가 아닌데 해소로 보였다 → 해제 성공 뒤에만
        if had and not _save_state_quiet(st, "queue_error 해제"):
            return -1
        ref = _log_tail_queue_error_ref()
        if ref is not None:
            # R354 4차 검토 P2: 복구한 뒤에도 24시간 안의 ERROR 줄이 다음 세션에 다시 주입됐다 → 해소 표시 1줄을 남긴다 (스캐너가 이전 ERROR 를 뺀다)
            # R354 7차 검토 P2: 같은 접두어·다른 원인 오류까지 해소하지 않도록 같은 상관 ID(ref) 를 적는다 (ID 없는 옛 줄은 옛 형식 그대로)
            _log_queue_line(f"[RESOLVED] {_QUEUE_LOG_MARK}{f' (ref={ref})' if ref else ''} — 다음 queue 에서 복구됨 (재개 큐 재생성 완료)")
        # (queue_error 해제 저장은 해소 표시 앞으로 옮김 · R354 11차)
    return n_claude


def _prio_rank(x: dict) -> int:
    """우선순위 숫자 — 칸 값이 P<n> 이면 n · 번호형(N1 등)이면 본문의 첫 «P<n>» · 없으면 9 (문자열 비교로 N1 이 P0 앞에 서던 것 방지)."""
    m = re.fullmatch(r"P(\d)", str(x.get("prio") or "")) or re.search(r"\bP(\d)\b", str(x.get("text") or ""))
    return int(m.group(1)) if m else 9


def _next_candidate(q, rq) -> str:
    """다음 실행 후보 1건 — 외부 증거 필요([external]) 제외 · 검토 항목은 우선순위(P0→P9)·처음 본 순 · 없으면 원장 항목 오래된 요청 순.
    순서 근거가 원장·검토 기록 안에만 있어 ChatGPT 미연결·오프라인에서도 같은 결과 (자체 판단 표시 · 승인 상태와 구분)."""
    c = _candidates(q, rq)                      # 합의 19: 후보 순서 정본 1곳
    return c[0][2] if c else ""


def _real_path(p) -> str:
    """실제 위치의 정본 (lib/paths.real · 직접 normcase·realpath 금지 래칫)."""
    lib = str(Path(__file__).resolve().parent / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import paths
    return paths.real(p)


def _clone_id(root) -> str:
    """작업본 표식 (경로 해시 — state.json 은 git 에 올라가므로 이 PC 경로를 적지 않는다)."""
    import hashlib
    return hashlib.sha1(_real_path(root).encode("utf-8")).hexdigest()[:10]


def _peer_claims(fn):
    """ed50aa60: state.json·잠금이 작업본마다 따로라 같은 PC 의 두 작업본이 같은 후보를 동시에 잡았다 (R796 반례) →
    같은 저장소(첫 커밋이 같음)의 작업본 목록과 OS 잠금을 사용자 로컬 폴더에 1개 두고, 그 안에서 다른 작업본의 state 를 읽는다.
    claim 정본은 각 작업본 state.json 그대로 (목록 = 경로뿐). 첫 커밋을 모르거나 잠금을 못 얻으면 종전처럼 진행하고 알린다.
    범위 = 같은 PC. 다른 PC 사이 배제는 보장하지 않음 (state 가 git 으로 전달된 뒤에만)."""
    import functools
    import time as _t

    @functools.wraps(fn)
    def wrap(*a, **kw):
        first = (_git("rev-list", "--max-parents=0", "HEAD") or "").split()
        if not first:
            print("[ai-collab] 첫 커밋을 읽지 못해 다른 작업본 확인 못 함 — 이 작업본 안에서만 중복 착수를 막음", file=sys.stderr)
            return fn(*a, **kw)
        base =os.environ.get("AI_COLLAB_SHARED_DIR") or os.environ.get("LOCALAPPDATA" if os.name == "nt" else "XDG_STATE_HOME")
        d = (Path(base) if base else Path.home() / ("AppData/Local" if os.name == "nt" else ".local/state")) / "orchestration-claims"
        reg = d / f"{first[-1][:40]}.json"
        pl, fd = _pl(), None
        deadline = _t.monotonic() + float(os.environ.get("AI_COLLAB_LOCK_WAIT", "60"))
        while pl is not None:
            st, fd = pl.lock_state(reg.with_suffix(".lock"))
            if st != pl.BUSY or _t.monotonic() >= deadline:
                break
            _t.sleep(0.05)
        if fd is None:
            print("[ai-collab] 다른 작업본 확인 못 함 — 이 작업본 안에서만 중복 착수를 막음", file=sys.stderr)
            return fn(*a, **kw)
        try:
            try:
                got = json.loads(reg.read_text(encoding="utf-8"))
                if not isinstance(got, list):
                    raise ValueError("목록이 아님")          # 아래에서 알린다
                roots = [x for x in got if isinstance(x, str) and Path(x).is_dir()]
            except FileNotFoundError:                      # 첫 실행 = 목록이 아직 없음 (정상)
                roots = []
            except (OSError, ValueError) as e:
                roots = []
                print(f"[ai-collab] 작업본 목록 읽기 실패({type(e).__name__}) — 다른 작업본 확인 못 함", file=sys.stderr)
            me = _real_path(ROOT)
            peers = [x for x in roots if _clone_id(x) != _clone_id(me)]
            if len(peers) == len(roots):
                try:
                    tmp = reg.with_suffix(f".{os.getpid()}.tmp")
                    tmp.write_text(json.dumps(peers + [me], ensure_ascii=False), encoding="utf-8")
                    os.replace(tmp, reg)
                except OSError as e:
                    print(f"[ai-collab] 작업본 목록 저장 실패({type(e).__name__}) — 다른 작업본이 이 착수를 못 볼 수 있음", file=sys.stderr)
            return fn(*a, **kw, peers=peers)
        finally:
            pl.release(fd)
    return wrap


def _peer_owner(peers, cid: str, sid: str) -> str:
    """다른 작업본에서 «그 작업본이 직접» 잡은 유효한 claim 의 세션 (git 으로 받은 남의 기록 사본은 세지 않음) · 없으면 ''."""
    for root in peers:
        try:
            st = json.loads((Path(root) / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
            o = (st.get("claim_owner") or {}).get(cid) or {}
            if o.get("clone") == _clone_id(root) and o.get("sid") != sid and _claim_active(st, cid, root):
                return o.get("sid") or "세션 모름"
        except FileNotFoundError:                          # 협업 기록이 없는 작업본 = 잡은 것도 없음 (정상)
            continue
        except (OSError, ValueError, AttributeError) as e:
            print(f"[ai-collab] 다른 작업본({_clone_id(root)}) 기록 읽기 실패({type(e).__name__}) — 그 작업본의 착수는 확인 못 함", file=sys.stderr)
    return ""


@_peer_claims
@_locked
def cmd_claim(cand_id: str, file: str = "", peers=()) -> int:
    """6468f2a4: 후보 ID(예: R375@key · R9#2) 진행 표시 — state claims[ID] = 지금 (UTC · 최근 200개) · 잠금 안 읽기→쓰기.
    0ba3b013: 실제 착수·소유권 — claim_owner[ID] = {세션, 시각, HEAD, 파일, start}. start = changed(그 파일이 HEAD 와 실제로 다름) /
    declared(선언만 · 착수 증거 아님). 다른 세션이 유효하게 잡고 있으면 거부(rc 3) — 같은 일을 두 세션이 시작하지 않게."""
    if not re.fullmatch(r"R\d+[@#][\w.-]{1,80}", cand_id or ""):
        print(f"[ai-collab] 후보 ID 형식 오류: {cand_id!r}", file=sys.stderr)
        return 2
    st = _state()
    cl = st.setdefault("claims", {})
    owners = st.setdefault("claim_owner", {})
    sid = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "")[:36]
    prev = owners.get(cand_id) if isinstance(owners.get(cand_id), dict) else {}
    if prev.get("sid") and prev["sid"] != sid and _claim_active(st, cand_id):
        print(f"[ai-collab] {cand_id} 는 다른 세션({prev['sid'][:8]})이 진행 중 — 다른 후보를 고를 것", file=sys.stderr)
        return 3
    other = _peer_owner(peers, cand_id, sid)
    if other:
        print(f"[ai-collab] {cand_id} 는 이 PC 의 다른 작업본에서 다른 세션({other[:8]})이 진행 중 — 다른 후보를 고를 것", file=sys.stderr)
        return 3
    start = "declared"
    if file:
        rel = os.path.relpath(os.path.abspath(str(ROOT / file)), str(ROOT)).replace("\\", "/")
        if rel.startswith("..") or not (ROOT / rel).is_file():
            print(f"[ai-collab] claim 파일 없음·저장소 밖: {file}", file=sys.stderr)
            return 2
        file = rel
        # ccd5d06a 검토: 원래 있던 미커밋 변경은 이 후보의 착수 증거가 아님 → 처음 잡을 때의 내용 지문과 달라져야 changed
        blob = _git("hash-object", "--", rel)
        base = prev.get("base") if prev.get("sid") == sid and prev.get("file") == rel else ""
        start = "changed" if base and blob and blob != base else "declared"
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds")   # 735d8a39-2: 같은 초 claim/start 순서 판별
    cl[cand_id] = now
    st["claims"] = dict(sorted(cl.items(), key=lambda kv: kv[1])[-200:])
    owners[cand_id] = {"sid": sid, "at": now, "head": _git("rev-parse", "HEAD")[:12], "file": file, "start": start, "clone": _clone_id(ROOT),
                       **({"base": base or blob} if file else {}), **({} if sid else {"owner": "unknown"})}
    st["claim_owner"] = {k: v for k, v in owners.items() if k in st["claims"]}
    print(f"[ai-collab] {cand_id} 착수 기록 ({start}{' · ' + file if file else ''}{'' if sid else ' · 소유 세션 모름 — 중복 착수를 막지 못함'})")
    return 0 if _save_state_quiet(st, "claim") else 1


def _criteria_external_only(x: dict) -> bool:
    """c0f93818 (b) + 8b0cb3e1 P0: 요구 기준 목록이 선언·전부 기록됐고 남은(verified 아닌) 하위 기준이 전부 external_blocked = 외부 대기
    (pending 하나라도 = 실행 가능 · 임의 기준 하나로 외부 대기 처리 X) — 후보 제외와 queue 표시가 같은 판정을 쓴다."""
    crit = x.get("criteria") or {}
    req = x.get("required") or []
    if not req or any(n not in crit for n in req):
        return False
    rest = [(c or {}).get("state") for c in crit.values() if (c or {}).get("state") not in _OK_STATES]
    return bool(rest) and all(v == "external_blocked" for v in rest)


def _decision_pending(x: dict) -> bool:
    """06004195: 판정 대기 = 요구 기준 목록이 선언·전부 기록됐고 모든 하위 기준이 verified/user_accepted (남은 일 = ChatGPT 판정뿐) —
    실행 후보가 아님 (내가 할 일 없음 · 이 후보에 고착돼 독립 실행 가능 후보 B 를 6시간 미루던 것 방지 · 판정 재요청도 하지 않음)."""
    #   독립 승인 필수(needs_independent) key 만 — 아니면 기준 전부 verified = 내가 review-item-done 으로 닫을 «완료 기록 대상» (실행 후보 유지)
    if not x.get("needs_independent"):
        return False
    crit = x.get("criteria") or {}
    req = x.get("required") or []
    if not req or any(n not in crit for n in req):
        return False
    return all((c or {}).get("state") in _OK_STATES for c in crit.values())


def _candidates(q, rq) -> list:
    """후보 목록 [(순위 키, ID, 표시 문구)] — 외부 증거 필요·판정 대기 제외 · 검토 항목(P0→P9·처음 본 순) 다음 원장 항목(요청 순)."""
    out = []

    def _blocked(x):                                   # 00470769: 차단 표시 항목은 실행 후보 아님 (상태·표시 둘 다)
        if bool(x.get("blocked")) or str(x.get("status") or "").lower() == "blocked":
            return True
        return _criteria_external_only(x) or _decision_pending(x)
    def _aged(x) -> int:
        """c0f93818 결정 (a): 오래 기다린 후보 순위를 AGING_DAYS 마다 한 단계씩 올림 (상한 AGING_MAX) · N# 은 순위 아님 · 시각 오류 = 0."""
        try:
            t = datetime.fromisoformat(str(x.get("first_at")))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)     # 282e2cce: 시간대 없는 기록 = UTC 로 해석 (예외로 가중이 꺼지던 것)
            d = (datetime.now(timezone.utc) - t).total_seconds() / 86400
        except (ValueError, TypeError, OverflowError):
            return _prio_rank(x)
        r = _prio_rank(x)                              # 바닥 1 — 오래 기다려도 P0 와 같은 순위가 되지 않음 (P0 는 계속 앞 · 기아는 공정성 슬롯)
        return r if r == 0 else max(1, r - min(_aging_max(), int(max(0.0, d) // _aging_days())))
    for rid, items, _note in rq:
        for x in items:
            if x.get("owner") != "external" and not _blocked(x):
                out.append(((_aged(x), str(x.get("first_at") or ""), _prio_rank(x),
                             bool(x.get("urgent")) or bool(_URGENT_RX.search(str(x.get("text") or "")))), f"{rid}@{x.get('key')}",
                            f"{rid}@{x.get('key')} (검토 {x.get('prio')}) {(x.get('text') or '')[:120]}"))
    n = 0
    for rid, _status, items, unlisted in q:
        if unlisted:
            continue
        for x in items:
            if x.get("owner") != "external" and not _blocked(x):
                n += 1
                # aa1fc0d9: 항목 글에 P<n> 이 있으면 그 순위 (명시 연결 실행 과제가 검토 항목 뒤 순위 10 에 묻혀 runnable 12 에 못 들던 것)
                pr = _prio_rank(x) if re.search(r"\bP\d\b", str(x.get("text") or "")) else 10
                out.append(((pr, f"{n:06d}", pr, False), f"{rid}#{x.get('i')}", f"{rid}#{x.get('i')} {(x.get('text') or '')[:120]}"))
    size = {f"{rid}@{x.get('key')}": _remaining_size(x)[1] for rid, items, _n in rq for x in items}
    # 12-15 사용자 지시: 같은 순위(대기 가중 반영)면 잔여 작업량 S→M→L 순 · 그다음 처음 본 순 (원장 항목 = 크기 없음 → M 취급)
    return sorted(out, key=lambda c: (c[0][0], size.get(c[1], 1), c[0][1:]))


def _size_bounds() -> tuple:
    """S·M 상한 (남은 기준 수) — 환경 변수 ORCH_REVIEW_SIZE_S_MAX(기본 1)·ORCH_REVIEW_SIZE_M_MAX(기본 3) · 잘못된 값 = 기본."""
    def _i(name, d):
        try:
            v = int(os.environ.get(name, d))
            return v if v >= 0 else d
        except ValueError:
            return d
    smax = _i("ORCH_REVIEW_SIZE_S_MAX", 1)
    return smax, max(smax, _i("ORCH_REVIEW_SIZE_M_MAX", 3))


def _remaining_size(x: dict) -> tuple:
    """검토 항목 잔여 작업량 → (등급 S·M·L, 정렬 0·1·2, 남은 기준 수) — 필수 ∪ 기록된 하위 기준 중 완료(verified·user_accepted)·external_blocked 아닌 수 ·
    기준 기록이 하나도 없으면 미측정 = M (작게 추정하지 않음)."""
    crit = x.get("criteria") or {}
    names = list(dict.fromkeys(list(x.get("required") or []) + list(crit)))
    if not names:
        return "M", 1, None
    n = sum(1 for nm in names if ((crit.get(nm) or {}).get("state") or "pending") not in (*_OK_STATES, "external_blocked"))
    smax, mmax = _size_bounds()
    return ("S", 0, n) if n <= smax else ("M", 1, n) if n <= mmax else ("L", 2, n)


REPLAN_KEEP = 50
def _aging_days() -> float:
    """c0f93818 (a): 몇 일마다 한 단계 (기본 1 · 0.01~365 밖·비숫자 = 1)."""
    return _env_num("AI_COLLAB_AGING_DAYS", 1.0, 0.01, 365.0)


def _aging_max() -> int:
    """상한 단계 (기본 8 · 0~9 밖·비숫자 = 8) — P9 후보도 최대 P1 까지."""
    return _env_num("AI_COLLAB_AGING_MAX", 8, 0, 9, int)


def _fair_p0_streak() -> int:
    """282e2cce: 일반 P0 를 연속 몇 번 고른 뒤 가장 오래 기다린 비-P0 에 1 슬롯 (기본 3 · 1~50 밖 = 3 · 0 = 끔)."""
    v = _env_num("AI_COLLAB_FAIR_P0_STREAK", 3, 0, 50, int)
    return v


_URGENT_RX = re.compile(r"긴급|사용자\s*(?:명시|최신)|운영\s*장애|보안\s*사고|데이터\s*손실")
REPLAN_STALE_SEC = _env_num("AI_COLLAB_REPLAN_STALE_SEC", 6 * 3600.0, 60, 30 * 86400)   # 같은 후보 고착 상한 (기아 방지)


def _claim_active(st: dict, cid: str, root=None) -> bool:
    """6468f2a4: 진행 중 판정 = 그 «후보» 의 claim 시각 (요청 단위 보고 시각 X · 미래 시각 X) · REPLAN_STALE_SEC 안.
    e76cb853: 명령으로 적은 시각만 보면 실제로 고치는 중인 후보도 6시간 뒤 끊겼다 → 소유 세션이 그 파일을 편집한 기록도 heartbeat."""
    at = (st.get("claims") or {}).get(cid)
    if not at:
        return False
    if _within_stale(at):
        return True
    o = (st.get("claim_owner") or {}).get(cid)
    if not isinstance(o, dict) or not o.get("sid") or not o.get("file"):
        return False
    sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
    try:
        import vcs_capability
        return _within_stale(vcs_capability.last_edit_at(Path(root or ROOT), o["sid"], o["file"]))
    except ImportError:
        return False


def _within_stale(since) -> bool:
    try:
        return -60 <= (datetime.now(timezone.utc) - datetime.fromisoformat(str(since))).total_seconds() <= REPLAN_STALE_SEC
    except (ValueError, TypeError):
        return False


def _plan_next(st: dict, q, rq, write: bool) -> str:
    """R375 합의 19 동적 재계획: 이전 후보(state next_candidate)가 아직 큐에 있고 새 1순위가 «우선순위 숫자» 로 엄격히 앞서지 않으면
    이전 후보 유지 (같은 순위·처음 본 시각 차이로 후보가 왔다 갔다 하는 반복 재계획 방지) · 후보가 바뀔 때만 replan_history 에
    {at, from, to, reason} 1건 (최근 REPLAN_KEEP 건) · 이유 = 이전 후보 완료·사라짐 / 더 높은 우선순위 도착 / 첫 계획.
    write=False(--no-write)면 판단만 하고 저장 X. 저장은 호출자 흐름의 _save_state_quiet (실패해도 queue 는 계속)."""
    cands = _candidates(q, rq)
    if not cands:
        if write and st.get("next_candidate"):
            st.setdefault("replan_history", []).append({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                                        "from": st["next_candidate"].get("id"), "to": None,
                                                        "reason": "남은 실행 후보 없음"})
            st["replan_history"] = st["replan_history"][-REPLAN_KEEP:]
            st.pop("next_candidate", None)
            _save_state_quiet(st, "재계획 이력")
        return ""
    best = cands[0]
    prev = st.get("next_candidate") if isinstance(st.get("next_candidate"), dict) else None
    pick, reason = best, ""
    if prev:
        cur = next((c for c in cands if c[1] == prev.get("id")), None)
        if cur is None:
            reason = "이전 후보 완료·큐에서 사라짐"
        elif prev.get("fair") and _within_stale(prev.get("since")):
            # ebd8c22f (12-10 실측): 공정성 슬롯을 받은 비-P0 가 다음 점검(5분)에 원래 있던 P0 로 바로 되돌아가던 기아 (3회 중 3회) →
            #   슬롯은 고착 기한까지 유지 · 긴급 P0 만 앞지름
            pick = next((c for c in cands if c[0][2] == 0 and c[0][3]), cur)
            reason = "긴급 P0 도착" if pick is not cur else ""
        elif best[1] != cur[1] and best[0][0] < cur[0][0] and not (_claim_active(st, cur[1]) and best[0][2] >= cur[0][2]):
            # c0f93818 (a) 반례: 대기 가중만으로 올라온 후보는 진행 중(claim 활성) 후보를 빼앗지 않음 — 원래 등급이 더 높을 때만 교체
            reason = f"더 높은 우선순위 도착 (P{best[0][0]} < 이전 P{cur[0][0]})" if best[0][0] < 10 else "우선순위 변경"
        else:
            pick = cur                                   # 고착 — 같은·낮은 순위로는 바꾸지 않음
            try:
                age = (datetime.now(timezone.utc) - datetime.fromisoformat(str(prev.get("since")))).total_seconds()
            except (ValueError, TypeError):
                age = 0.0
            others = [c for c in cands if c[1] != cur[1]]
            active = _claim_active(st, cur[1])
            if age > REPLAN_STALE_SEC and others and not active:      # 00470769: 차단돼도 큐에 남아 영원히 고착되는 것 방지 — 다음 후보로 넘기고 이유 기록
                pick, reason = others[0], f"고착 기한 초과 {int(age // 3600)}시간 (기아 방지 · 차단 가능성 확인 필요)"
    else:
        reason = "첫 계획"
    # 282e2cce 공정성 슬롯: 일반(긴급·사용자 명시 아님) P0 를 연속 N 번 새로 고르면 다음 한 번은 가장 오래 기다린 실행 가능 비-P0
    #   (P0 가 끝없이 새로 들어와도 바닥 1 로 올라간 후보가 영구 기아 X · 긴급 P0 는 슬롯보다 앞 · 연속 수는 후보가 바뀔 때만 셈)
    slot = False
    streak = int(st.get("p0_streak") or 0) if isinstance(st.get("p0_streak"), int) else 0
    fair = _fair_p0_streak()
    if fair and (not prev or pick[1] != prev.get("id")) and pick[0][2] == 0 and not pick[0][3] and streak >= fair:
        waiting = sorted((c for c in cands if c[0][2] != 0 and c[0][2] < 10), key=lambda c: c[0][1])
        if waiting:
            slot = True
            pick, reason = waiting[0], f"공정성 슬롯 (일반 P0 연속 {streak}회 뒤 가장 오래 기다린 후보)"
    if write and (not prev or pick[1] != prev.get("id")):
        st["p0_streak"] = streak + 1 if (pick[0][2] == 0 and not pick[0][3]) else 0
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        st.setdefault("replan_history", []).append({"at": now, "from": prev.get("id") if prev else None, "to": pick[1],
                                                    "reason": reason})
        st["replan_history"] = st["replan_history"][-REPLAN_KEEP:]
        st["next_candidate"] = {"id": pick[1], "since": now, **({"fair": True} if slot else {})}
        # 323d02f7·556eae4c P0: 종전 «후보 선택 = claim» 이라 선택만 된 후보가 실행 중처럼 보였다(진행 판정 _claim_active 오염) →
        #   선택은 reservations(예약 · 진척 아님)에만 기록 · claim(실제 착수·진척)은 실제 작업(하위 기준 기록·수동 claim)만 갱신
        rv = st.setdefault("reservations", {})
        rv[pick[1]] = now
        st["reservations"] = dict(sorted(rv.items(), key=lambda kv: str(kv[1]))[-200:])
        _save_state_quiet(st, "재계획 이력")
    if write:   # 12-10 병렬 자동 진행: Stop·대기 판정(request-ledger independent_next)이 LLM·재계산 없이 읽는 실행 가능 순서
        # 12-15 병목 1 (부록 C): 종전 [:RUNNABLE_KEEP=12] 로 잘라 저장 → 원장 전체 후보 42건 중 30건(종결 후보 6건 포함)이
        #   Stop·대기 판정(independent_next)·lanes 에 보이지 않아, 앞 12건이 모두 보류·실행·판정 대기면 «후보 0» 으로 멈췄다.
        #   후보 평가(_candidates)는 이미 원장 전체 · 저장도 전체 순서 그대로 (상한 숫자 없음 · 크기 = 실제 열린 후보 수)
        run = [{"id": c[1], "text": c[2][:160]} for c in [pick] + [c for c in cands if c[1] != pick[1]]]
        if st.get("runnable") != run:
            st["runnable"] = run
            _save_state_quiet(st, "실행 가능 순서")
    return pick[2] + (f" · 재계획 이유: {reason}" if reason and (not prev or pick[1] != prev.get("id")) else "")


_QUEUE_LOG_MARK = "collab 재개 큐 기록 실패"


def _queue_log_path() -> Path:
    return ROOT / ".claude" / "logs" / "ai-collab.log"


def _log_tail_queue_error_ref():
    """운영 로그 끝부분에서 재개 큐에 관한 마지막 줄이 아직 해소되지 않은 ERROR 면 그 상관 ID (ID 없는 옛 줄 = "") ·
    해소됐거나 없으면 None (끝 16KB 만 읽음 · 읽기 실패면 None)."""
    try:
        with _queue_log_path().open("rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 16384))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for ln in reversed(tail):
        if _QUEUE_LOG_MARK in ln:
            if "[ERROR]" not in ln or "[RESOLVED]" in ln:
                return None
            m = re.search(r"\(ref=([\w-]{6,})\)", ln)
            return m.group(1) if m else ""
    return None


def _log_queue_error(detail: str) -> bool:
    """재개 큐 기록 실패를 .claude/logs/ai-collab.log 에 남김 (state.json 과 별개 통로). 로그도 못 쓰면 stderr 만 (False).
    상관 ID: 아직 해소 안 된 같은 장애가 이어지면 같은 ID · 새 장애면 새 ID (해소 표시가 이 장애만 정확히 가리키게)."""
    import uuid
    ref = _log_tail_queue_error_ref() or uuid.uuid4().hex[:10]
    return _log_queue_line(f"[ERROR] {_QUEUE_LOG_MARK} (ref={ref}) — {detail[:300]} "
                           f"(다음 세션 재개 큐가 낡았을 수 있음 · python .claude/scripts/ai-collab-report.py queue 로 재확인)")


def _log_queue_line(text: str) -> bool:
    try:
        p = _queue_log_path()
        _guard_operational(p)
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")
        return True
    except OSError as e:
        print(f"[ai-collab] 운영 로그 기록도 실패 — {type(e).__name__} (stderr 가 유일한 기록)", file=sys.stderr)
        return False


def _save_state_quiet(st: dict, context: str) -> bool:
    """R354 2차 검토: queue_error 를 적는 저장 자체가 실패하면 예외가 원래 오류를 덮었다 →
    실패도 stderr 에 따로 남기고 False (원자 교체라 기존 state.json 은 그대로 · 다음 queue·report·poll 이 다시 시도 · 재시도 루프 X)."""
    try:
        _save_state(st)
        return True
    except OSError as e:
        print(f"[ai-collab] queue_error 기록 실패 — {type(e).__name__}: {str(e)[:160]} "
              f"(기존 state.json 유지 · 원래 상황: {context[:120]})", file=sys.stderr)
        try:
            STATE.with_suffix(".tmp").unlink()
        except OSError:
            pass
        return False


_ACK_PATH = re.compile(r"\.ai-collab/(requests|reviews)/([A-Z]{1,2}\d{1,6})\.md")


def _request_done(rid: str) -> str:
    """지시 처리 완료 증거 — 제목에 rid 를 적은 작업 커밋(보고서 게시 커밋 제외) 또는 원장 completed+근거. 없으면 ''.
    원장이 승인 대기·미완료(PARTIAL·BLOCKED)면 커밋이 있어도 '' (끝나지 않은 일을 확정하지 않음)."""
    # 01-01: 협업 번호와 원장 번호가 다르면(R792 → 원장 R973 · desc 머리 «[R792]») 원장을 못 찾아 미완료 검사가 빠졌다
    #   → cmd_report 와 같은 연결 순서(명시 연결 먼저 · 여러 건 = 모호해서 확정 X)
    reqs = _load(LEDGER, {}).get("requests", [])
    linked = [r for r in reqs if re.match(r"^\s*\[" + re.escape(rid) + r"\]", r.get("desc") or "")]
    if len(linked) > 1:
        return ""
    req = linked[0] if linked else next((r for r in reqs if r.get("id") == rid), None)
    if req and (req.get("status") == "approval_required" or
                (req.get("status") != "completed" and req.get("verification") in ("PARTIAL", "BLOCKED", "FAIL"))):
        return ""
    pat = re.compile(r"(?<![A-Za-z0-9])" + re.escape(rid) + r"(?!\d)")
    for blk in _git("log", "-n", "300", "--format=%H%x1f%s%x1e").split("\x1e"):
        parts = blk.strip("\n").split("\x1f")
        if len(parts) == 2 and pat.search(parts[1]) and not _publication_only(parts[0]):
            return f"커밋 {parts[0][:8]}"
    if req and req.get("status") == "completed" and (req.get("evidence") or "").strip():
        return "원장 completed"
    return ""


def _verdict_of(blob: str) -> str:
    """검토 파일(blob) 머리의 명시 판정 값 — 정확히 approved·changes_requested 중 하나이고 reviewed_commit 이 저장소에 있는
    40자 SHA 일 때만 그 값 · 그 밖(대소문자 다름 포함 · 'not_approved' 같은 값)은 "" (R375 6차: endswith 판정 제거)."""
    fm = _blob_fm(blob) if blob else {}
    if not fm:
        return ""
    v, c = fm.get("verdict", ""), fm.get("reviewed_commit", "")
    if v in _VERDICTS and _SHA40.fullmatch(c) and _full_commit(c) == c.lower():
        return v
    return ""


def _review_verdict(blob: str) -> str:
    """사람이 읽는 판정 문구 (ack 근거·목록 표시) — 값 판정은 _verdict_of."""
    v = _verdict_of(blob)
    return f"판정 {v}" if v else ""


WAIT_DIR = ROOT / ".claude" / "state" / "ai-collab-wait.d"     # 대기 루프 생존 표시 — 프로세스마다 파일 1개 (장비·pid·시작 시각)
#   R375 7차 검토: 단일 파일(ai-collab-wait.json)을 여러 세션이 덮어쓰고 종료 때 검사→삭제 경합 → 프로세스별 파일로 분리
PENDING_CACHE = ROOT / ".claude" / "state" / "ai-collab-pending.json"  # 마지막 확인 결과 (프롬프트 경로는 이것만 읽음)
REFRESH_LOCK = ROOT / ".claude" / "state" / "ai-collab-refresh.lock"   # OS 잠금 (파일은 지우지 않음 · 주인이 죽으면 OS 가 해제)
_FUTURE_SKEW = 120.0     # 박동 시각이 이만큼 미래면 손상으로 봄 (시계 오차 허용 범위)


def _pl():
    """공용 프로세스·잠금 모듈 (lib/proc_lock.py · 정본) — 경로로 적재해 sys.path 와 무관하게."""
    name = "_kit_proc_lock"
    if name not in sys.modules:
        import importlib.util
        try:
            spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / "lib" / "proc_lock.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:  # noqa: BLE001 — R375 8차: 못 불러옴 = None (호출부가 생존 증거 없음·갱신 안 함으로 처리 · fail closed)
            return None
        sys.modules[name] = mod
    return sys.modules[name]


def _pstart(pid) -> str:
    pl = _pl()
    return pl.proc_start(pid) if pl else ""


def _atomic_json(p: Path, obj) -> None:
    _guard_operational(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


def _pid_alive(pid: int) -> bool:
    """같은 장비의 프로세스가 살아 있나 — 정본 lib/proc_lock.pid_alive (확인 불가 = False: 생존 표시는 살아 있다는 증거가 필요)."""
    pl = _pl()
    return bool(pl) and pl.pid_alive(pid, unknown=False)


def _hb_file(pid: int = None) -> Path:
    import socket
    return WAIT_DIR / f"{socket.gethostname()}-{pid or os.getpid()}.json"


def _hb_write(interval: float, started: str) -> None:
    import socket
    _atomic_json(_hb_file(), {"pid": os.getpid(), "pstart": _pstart(os.getpid()),
                              "host": socket.gethostname(), "root": str(ROOT),
                              "session": os.environ.get("CLAUDE_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID") or "",
                              "interval": interval, "started": started,
                              "beat": datetime.now(timezone.utc).isoformat(timespec="seconds")})


def _hb_judge(hb, now: datetime) -> dict:
    """표시 하나 판정 — ① 형식 ② 이 장비·저장소 ③ 박동이 미래 아님 ④ 최근 박동(주기×2+120초) ⑤ pid 생존
    ⑥ 같은 프로세스(시작 시각 일치 · PID 재사용 차단)."""
    import socket
    if not isinstance(hb, dict) or not hb:
        return {"alive": False, "why": "표시 손상"}
    try:
        age = (now - datetime.fromisoformat(hb.get("beat", ""))).total_seconds()
        limit = float(hb.get("interval") or 300) * 2 + 120
        pid = int(hb.get("pid") or 0)
    except (ValueError, TypeError):
        return {"alive": False, "why": "표시 손상"}
    if hb.get("host") != socket.gethostname() or hb.get("root") != str(ROOT):
        return {"alive": False, "why": "다른 장비·저장소 표시", **hb}
    if age < -_FUTURE_SKEW:
        return {"alive": False, "why": f"박동 시각이 미래 ({int(-age)}초)", **hb}
    if age > limit:
        return {"alive": False, "why": f"박동 {int(age)}초 전 (한도 {int(limit)}초)", **hb}
    if not _pid_alive(pid):
        return {"alive": False, "why": "프로세스 종료", "age": age, **hb}
    if hb.get("pstart") and _pstart(pid) not in ("", hb.get("pstart")):
        return {"alive": False, "why": "pid 가 다른 프로세스로 재사용됨", "age": age, **hb}
    return {"alive": True, "age": age, **hb}


def wait_alive(now: datetime = None) -> dict:
    """대기 루프가 지금 돌고 있나 — 프로세스별 표시 중 하나라도 _hb_judge 를 통과하면 alive
    (다른 세션의 살아 있는 루프도 alive = 겹쳐 돌리지 않음). 손상·죽은·재사용 표시는 alive 근거가 아니다."""
    now = now or datetime.now(timezone.utc)
    seen = []
    try:
        files = sorted(WAIT_DIR.glob("*.json"))
    except OSError:
        files = []
    for f in files:
        r = _hb_judge(_load(f, {}), now)
        if r.get("alive"):
            return r
        seen.append(r)
    return {"alive": False, "why": seen[-1]["why"] if seen else "표시 없음", "stale": len(seen)}


def _hb_prune(now: datetime = None) -> int:
    """이 장비의 죽은 루프 표시만 지운다 (프로세스 종료·재사용·한도 넘은 박동·손상) — 살아 있는 표시·다른 장비 표시는 그대로."""
    import socket
    now = now or datetime.now(timezone.utc)
    gone = 0
    try:
        files = list(WAIT_DIR.glob(f"{socket.gethostname()}-*.json"))
    except OSError:
        return 0
    for f in files:
        if f == _hb_file():
            continue
        r = _hb_judge(_load(f, {}), now)
        if not r.get("alive") and r.get("why") != "다른 장비·저장소 표시":
            try:
                f.unlink()
                gone += 1
            except OSError:
                pass
    return gone


def _write_pending_cache(lines: list, ok: bool) -> None:
    try:
        _atomic_json(PENDING_CACHE, {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                     "ok": ok, "lines": lines})
    except OSError:
        pass


_RESTART = "`python -X utf8 .claude/scripts/ai-collab-report.py wait --interval 300` 백그라운드 재시작"


def prompt_notice(max_age: float = 600.0, spawn=None) -> str:
    """프롬프트 훅용 — 네트워크·git 호출 없이 파일만 읽는다 (사용자 응답을 지연시키지 않음 · R375 6차 검토 F/G/J).
    대기 루프가 살아 있으면 "" (그 루프가 Claude 를 깨운다 · 중복 실행 X).
    죽어 있으면 ① 미처리 줄 ② 확인 결과가 없거나 손상이면 UNKNOWN (7차 검토: 빈 캐시를 «없음» 으로 보이게 하지 않음)
    ③ 미처리 없음이어도 «루프 꺼짐» 1줄 — 결과가 max_age 보다 오래됐으면 백그라운드 갱신을 띄운다 (실행은 1개만)."""
    if not COLLAB.is_dir():
        # R375 88차: 협업 폴더가 없는 프로젝트(전파받은 대상 등)에서 매 프롬프트 «UNKNOWN · 루프 꺼짐» 문구와 백그라운드
        #   git fetch 가 붙었다 — 협업 채널은 그 프로젝트에 .ai-collab 이 있을 때만 (형상관리와 무관)
        return ""
    w = wait_alive()
    if w.get("alive"):
        return ""
    cache = _load(PENDING_CACHE, {})
    cache = cache if isinstance(cache, dict) else {}
    lines = cache.get("lines") if isinstance(cache.get("lines"), list) else None
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(cache.get("at", ""))).total_seconds()
    except (ValueError, TypeError, AttributeError):
        age = float("inf")
    bad = age == float("inf") or age < -_FUTURE_SKEW or lines is None
    if bad or age > max_age:
        _spawn_refresh(spawn)
    if bad:
        return (f"[협업 폴더 확인 결과 UNKNOWN · 대기 루프 꺼짐 ({w.get('why')}) · 확인 기록 없음·손상 — 백그라운드 확인 시작]\n"
                f"→ {_RESTART}")
    when = f"{int(age // 60)}분 전 확인"
    if not cache.get("ok", True):
        when += " · 원격 확인 실패 = 최신 여부 UNKNOWN"
    if not lines:
        return f"[대기 루프 꺼짐 ({w.get('why')}) · 협업 미처리 없음 ({when})]\n→ {_RESTART}"
    return f"[협업 폴더 미처리 · 대기 루프 꺼짐 · {when}]\n" + "\n".join(lines[:8]) + (f"\n- 외 {len(lines) - 8}건" if len(lines) > 8 else "") + f"\n→ 처리 후 {_RESTART}"


def _child_creationflags(depth: int = 1) -> int:
    """분리 실행 플래그 — 정본 hooks/prompt/_common.child_creationflags (R363): 부모에 콘솔이 있으면 0(상속) · 없으면 CREATE_NO_WINDOW.
    R376 (2026-11-29): 종전 CREATE_NO_WINDOW | DETACHED_PROCESS 는 MS 문서대로 DETACHED 가 NO_WINDOW 를 무시시켜 자식에 콘솔이 없었고,
    refresh 가 부르는 git(약 30회/회차)마다 새 콘솔 창이 보였다 (실측 재현: 두 플래그 조합 → 1창/호출 · CREATE_NO_WINDOW 단독 → 0창).
    정본을 못 불러오면 CREATE_NO_WINDOW 만 (DETACHED 는 다시 쓰지 않는다).
    R375 c7b3b9dc 검토: 매 호출 sys.path.insert 누적 제거(정본 함수는 1회만 불러와 보관 · 경로는 바로 원복) ·
    depth = 래퍼 단 수 (직접 호출 1 · _cf 경유 2) — 정본 계측이 실제 subprocess 호출 위치를 기록."""
    if os.name != "nt":
        return 0
    # 정본 이름(child_creationflags) 그대로 부른다 — 창 플래그 출처 AST 검사(test_r376)가 정본 헬퍼로 인식하는 형태
    child_creationflags = _CF_FN.get("fn")
    if child_creationflags is None and "fn" not in _CF_FN:
        p = str(ROOT / ".claude" / "hooks" / "prompt")
        sys.path.insert(0, p)
        try:
            from _common import child_creationflags
        except Exception:  # noqa: BLE001
            child_creationflags = None
        finally:
            try:
                sys.path.remove(p)
            except ValueError:
                pass
        _CF_FN["fn"] = child_creationflags
    if child_creationflags is None:
        return 0x08000000
    try:
        return child_creationflags(depth)
    except TypeError:   # depth 인자 없는 옛 정본(전파 직후 혼재)
        return child_creationflags()
    except Exception:  # noqa: BLE001
        return 0x08000000


_CF_FN: dict = {}


def _spawn_refresh(spawn=None) -> bool:
    """pending 갱신을 분리 프로세스로 띄운다 · 기다리지 않는다. 갱신 중(OS 잠금이 잡혀 있음)이면 안 띄움.
    R375 7차 검토: O_EXCL 파일 + 120초 stale 교체 + 끝날 때 무조건 unlink 는 오래된 작업이 새 주인의 잠금을 지울 수 있었다 →
    OS 잠금(lib/proc_lock · 파일 삭제 없음) · 실제 독점은 자식(cmd_refresh)이 잠금을 잡을 때 정해진다 (둘이 떠도 하나만 실행)."""
    pl = _pl()
    fd = pl.try_lock(REFRESH_LOCK) if pl else None
    if fd is None:
        return False                     # 다른 갱신이 진행 중 (또는 잠금 정본 못 불러옴 = 띄우지 않음)
    pl.release(fd)
    cmd = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()), "refresh"]
    if spawn:
        spawn(cmd)
        return True
    flags = _child_creationflags()   # R376: DETACHED_PROCESS 가 CREATE_NO_WINDOW 를 무효화 → refresh 의 git 호출(약 30회)마다 콘솔 창이 떴다
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, start_new_session=(os.name != "nt"),
                         env={**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT)})
        return True
    except OSError:
        return False


def cmd_refresh() -> int:
    """백그라운드 갱신 1회 — OS 잠금을 잡은 프로세스만 pending_lines 결과를 캐시에 쓴다 (state.json 은 쓰지 않음).
    잠금을 못 잡으면(다른 갱신 진행 중) 아무것도 하지 않고 0."""
    pl = _pl()
    fd = pl.try_lock(REFRESH_LOCK) if pl else None
    if fd is None:
        return 0                         # 잠금 정본 못 불러옴도 = 쓰지 않음
    try:
        lines = pending_lines()
        _write_pending_cache(lines, ok=not any(x.startswith("(원격 확인") for x in lines))
        return 0
    finally:
        pl.release(fd)                   # 내 잠금만 푼다 (파일은 남김 · 다른 주인의 잠금을 지울 일 없음)


def cmd_wait(interval: float = 300.0, max_sec: float = 7 * 86400.0) -> int:
    """R333: 세션 cron 이 5분마다 모델 턴을 깨워 poll 하던 것 (실측 192턴 · 모델 호출 397 · 캐시 읽기 1.37억 토큰이 모두 «없음») →
    셸이 혼자 poll 을 반복하고 새 파일이 있을 때(0)만 끝나 Claude 를 한 번 깨운다. Bash run_in_background 로 실행 (세션과 수명 같음 · 상주 서비스 X).
    fetch 실패는 끝내지 않고 간격 늘리기(최대 4배)로 계속 (556eae4c) · 시간 초과 = 3 · 같은 세션 재전달만 = 대기 계속 (85a51e4d)."""
    import time as _t
    t0 = _t.time()
    fails = 0
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        _hb_prune()                            # 이 장비의 죽은 루프 표시 정리 (OOM·강제 종료로 남은 것)
    except OSError:
        pass
    # R375 41차 검토 P0: 재대기 계약 — ⓐ 같은 세션의 살아 있는 루프가 이미 있으면 겹쳐 돌리지 않음(중복 전달 방지 · rc 5)
    #   ⓑ 직전 루프가 전달하고 끝난 시각 → 이번 재시작까지의 공백을 실제로 재서 append 기록 (운영 메모리만으로 «재발 방지» 주장 X)
    # R375 42차 검토 P0: 생존 표시 조회(_same_session_loop)와 표시 생성 사이에 원자적 소유권이 없어 동시 시작 둘 다 통과 가능 →
    #   세션별 OS 잠금(lib/proc_lock · 소유자가 죽으면 OS 가 해제 = PID 재사용 무관)으로 실행권을 원자적으로 확보 ·
    #   세션 식별자가 없으면 같은 세션인지 판정 불가(UNKNOWN) — 잠금·계측 없이 실행 (빈 sid 끼리 같은 세션으로 보지 않음)
    # R375 43차 검토 P0: 소유권 불명(세션 ID 없음 · 잠금 모듈 로드 실패 · 잠금 파일 접근 오류)이면 잠금 없이 돌던 것 →
    #   자동 전달(처리 중 기록·임대)을 하지 않도록 실행 보류 rc 6 · 잠금 결과는 ACQUIRED/BUSY/UNKNOWN 3분류(lock_state)
    tag = _session_tag()
    if not tag:
        print("[ai-collab] 세션 식별자 없음 — 실행권 소유 판정 불가(UNKNOWN) · 자동 전달 보류 (rc 6 · Claude 세션 안에서 실행)",
              file=sys.stderr)
        return 6
    pl = _pl()
    if pl is None or not hasattr(pl, "lock_state"):
        print("[ai-collab] 잠금 정본(lib/proc_lock.py)을 불러오지 못함 — 실행권 판정 불가(UNKNOWN) · 자동 전달 보류 (rc 6)",
              file=sys.stderr)
        return 6
    state, claim = pl.lock_state(WAIT_DIR / f"session-{tag}.lock")
    if state == pl.BUSY:
        dup = _same_session_loop()
        print(f"[ai-collab] 같은 세션의 대기 루프가 이미 돌고 있음 (실행권 잠금 보유 중"
              f"{' · pid ' + str(dup.get('pid')) if dup else ''}) — 겹쳐 실행 안 함", file=sys.stderr)
        return 5
    if state != pl.ACQUIRED:
        print("[ai-collab] 실행권 잠금 파일 접근 오류 — 경합인지 판정 불가(UNKNOWN) · 자동 전달 보류 (rc 6)", file=sys.stderr)
        return 6
    rc = 3
    try:                                       # 43차: 잠금을 잡은 뒤의 모든 단계(계측·루프·정리)는 이 try 안 → 예외에도 반납
        try:
            _LAST_DELIVERED.clear()                # 52차: 이전 호출의 전달 혼입 방지 (실행 시작마다 초기화)
            _wait_gap_record(tag)
        except Exception as e:  # noqa: BLE001 — 계측 실패가 대기 자체를 막지 않게 (기록만)
            print(f"[ai-collab] 재대기 공백 계측 실패: {type(e).__name__}", file=sys.stderr)
        rc = _wait_loop(interval, max_sec, t0, started)
        return rc
    finally:                                   # 끝날 때 내 표시만 지운다 (프로세스별 파일이라 다른 루프 표시와 경합 없음)
        try:
            _hb_file().unlink(missing_ok=True)
            if rc in (0, 4):                   # 전달·BLOCKED 로 끝남 = 세션이 처리 후 다시 켜야 함 → 끝난 시각 기록 (세션별 파일)
                _atomic_json(_wait_exit_path(tag), {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                                    "rc": rc, "session": tag, "pid": os.getpid(),
                                                    "eps": list(_LAST_DELIVERED)})   # 52차: 전달 단위 키
                for _e in _LAST_DELIVERED:
                    _timeline_ep("exit", _e, rc=rc)
        except OSError:
            pass
        finally:
            pl.release(claim)                  # 실행권 반납 (파일은 남김 · 프로세스가 죽어도 OS 가 해제)


def _wait_exit_path(tag: str = "") -> Path:
    """마지막 «전달하고 끝남» 시각 (재시작 공백 계측 기준) — WAIT_DIR 과 같은 state 폴더 (시험이 WAIT_DIR 을 격리하면 함께 격리).
    R375 42차 검토 P0: 저장소 공용 단일 파일이라 다른 세션이 덮어쓰기·소비·삭제 → 세션별 파일 (tag 없음 = 옛 공용 파일 경로)."""
    return WAIT_DIR.parent / (f"ai-collab-wait-exit.{tag}.json" if tag else "ai-collab-wait-exit.json")


def _wait_gaps_path() -> Path:
    """재시작 공백 기록 (append-only · 계측 보존) — <.claude>/logs (WAIT_DIR 기준으로 계산)."""
    return WAIT_DIR.parent.parent / "logs" / "ai-collab-wait-gaps.jsonl"


def _same_session_loop() -> dict:
    """이 장비·저장소에서 같은 세션이 띄운 살아 있는 다른 대기 루프 (세션 밖이면 판정하지 않음 = {})."""
    me = os.environ.get("CLAUDE_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not me:
        return {}
    now = datetime.now(timezone.utc)
    try:
        files = sorted(WAIT_DIR.glob("*.json"))
    except OSError:
        return {}
    for f in files:
        r = _hb_judge(_load(f, {}), now)
        if r.get("alive") and r.get("session") == me and int(r.get("pid") or 0) != os.getpid():
            return r
    return {}


def _wait_gap_record(tag: str) -> None:
    """직전 루프가 전달하고 끝난 뒤 이번 루프가 켜지기까지의 공백(초)을 WAIT_GAPS 에 한 줄 추가하고 표시.
    42차: 이 세션의 종료 기록만 소비 (호출부가 세션 실행권 잠금을 쥔 상태 = 같은 세션 두 루프가 동시에 소비 X) ·
    옛 공용 파일은 그 기록의 세션이 나와 같을 때만 (다른 세션 기록은 건드리지 않음)."""
    path = _wait_exit_path(tag)
    ex = _load(path, {})
    if not (isinstance(ex, dict) and ex.get("at")):
        legacy = _load(_wait_exit_path(), {})
        if isinstance(legacy, dict) and legacy.get("at") and legacy.get("session") == tag:
            path, ex = _wait_exit_path(), legacy
        else:
            _killed_gap_record(tag)
            return
    try:
        now = datetime.now(timezone.utc)
        gap = (now - datetime.fromisoformat(ex["at"])).total_seconds()
        gp = _wait_gaps_path()
        _guard_operational(gp)
        gp.parent.mkdir(parents=True, exist_ok=True)
        with open(gp, "a", encoding="utf-8") as f:
            f.write(json.dumps({"exit_at": ex["at"], "exit_rc": ex.get("rc"), "restart_at": now.isoformat(timespec="seconds"),
                                "gap_sec": round(gap, 1), "session": tag, "eps": ex.get("eps") or []},
                               ensure_ascii=False) + "\n")
        for _e in ex.get("eps") or []:                   # 전달 → 재대기 연결 (같은 전달 단위 키)
            if isinstance(_e, dict):
                _timeline_ep("rewait", _e, gap_sec=round(gap, 1))
        path.unlink(missing_ok=True)
        print(f"[ai-collab] 재대기 공백 {int(gap)}초 (직전 루프 종료 {ex['at']} → 지금 재시작)", file=sys.stderr)
    except (OSError, ValueError, TypeError):
        pass


_LAST_DELIVERED: list = []   # 이 루프가 «전달됨» 으로 확정한 전달 단위 키 (cmd_wait 시작마다 초기화)
_PENDING_DELIV: list = []    # 이번 poll 의 전달 시도 (출력 성공 뒤 delivered)
_POLL_SAME_SESSION: list = []   # 85a51e4d: 이번 poll 전달 항목별 «같은 세션에 같은 판 재전달» 여부 (wait 가 끝낼지 판단)
_TL_STEPS = ("delivery-attempt", "delivered", "exit", "rewait", "report-generated", "report-pushed")
_TL_WARNED: set = set()


def _ep(path: str, blob: str, session: str, attempt) -> dict:
    """R375 52차 P1 전달 단위 키 — 경로·전체 blob·세션·attempt (종전 요청 stem + blob 12자는 재전달·다른 세션을 섞었다)."""
    return {"path": path, "blob": blob or "", "session": session or "", "attempt": int(attempt or 0)}


def _ep_key(e: dict) -> str:
    return f"{e.get('path')}|{e.get('blob')}|{e.get('session')}|{e.get('attempt')}"


def _timeline_path() -> Path:
    return WAIT_DIR.parent.parent / "logs" / "ai-collab-timeline.jsonl"


def _tl_warn(kind: str, e: Exception) -> None:
    """계측 실패는 작업을 막지 않되 진단 가능하게 (종류별 1회 stderr)."""
    if kind not in _TL_WARNED:
        _TL_WARNED.add(kind)
        print(f"[ai-collab] 타임라인 {kind} 실패({type(e).__name__}) — 작업은 계속 · 계측 누락", file=sys.stderr)


def _timeline_ep(step: str, e: dict, **extra) -> None:
    """R375 51·52차 (사용자 추가 지시 10 · 운영 관측성): 협업 단계를 전달 단위 키로 append-only 기록 + 공용 trace(kind collab).
    단계: delivery-attempt(상태 저장·출력 전) · delivered(출력 성공) · exit · rewait · report-generated(상태 저장 성공) · report-pushed(원격 blob 일치)."""
    row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "step": step, **e,
           "rid": Path(e.get("path") or "").stem, **extra}
    try:
        tp = _timeline_path()
        _guard_operational(tp)
        tp.parent.mkdir(parents=True, exist_ok=True)
        with open(tp, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as ex:
        _tl_warn("파일 기록", ex)
    if WAIT_DIR != ROOT / ".claude" / "state" / "ai-collab-wait.d":
        return                                       # 시험 등으로 state 를 격리한 실행 = 공용 trace(운영 DB) 에 쓰지 않음
    try:
        import importlib.util
        name = "_collab_trace"
        if name not in sys.modules:
            spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / "lib" / "trace.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            sys.modules[name] = mod
        tid = "collab:" + hashlib_sha1(_ep_key(e))
        if sys.modules[name].emit("collab", step, "info", trace_id=tid, detail={**e, **extra}) == "none":
            raise OSError("trace 기록 0건")
    except Exception as ex:  # noqa: BLE001 — 공용 trace 실패 = 파일 기록만
        _tl_warn("공용 trace", ex)


def hashlib_sha1(text: str) -> str:
    import hashlib
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _transcript_path():
    """이 세션의 Claude Code 대화 기록(jsonl) — ~/.claude/projects/*/<세션 ID>.jsonl (읽기 전용 · 못 찾으면 None)."""
    sid = os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CLAUDE_SESSION_ID") or ""
    if not re.fullmatch(r"[0-9A-Za-z-]{8,64}", sid):
        return None
    base = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude")) / "projects"
    try:
        hits = sorted(base.glob(f"*/{sid}.jsonl"))
    except OSError:
        return None
    return hits[0] if hits else None


def session_tokens_between(path, t0: datetime, t1: datetime) -> dict:
    """대화 기록에서 t0~t1 사이 assistant 메시지의 usage 합계 → {input, output, cache_read, cache_create, messages} · 실패 = {}.
    같은 메시지가 여러 줄로 나뉘어 기록되면 message.id 기준 마지막 값만 센다 (중복 합산 방지)."""
    by_id = {}
    try:
        with open(path, "rb") as f:
            for raw in f:
                if b'"usage"' not in raw:
                    continue
                try:
                    d = json.loads(raw.decode("utf-8"))
                    ts = datetime.fromisoformat(str(d.get("timestamp", "")).replace("Z", "+00:00"))
                except (ValueError, UnicodeDecodeError):
                    continue
                if ts.tzinfo is None or not (t0 <= ts <= t1):
                    continue
                msg = d.get("message") or {}
                u = msg.get("usage") or {}
                if not isinstance(u, dict):
                    continue
                by_id[msg.get("id") or d.get("uuid") or len(by_id)] = u
    except OSError:
        return {}
    tot = {"input": 0, "output": 0, "cache_read": 0, "cache_create": 0, "messages": len(by_id)}
    for u in by_id.values():
        tot["input"] += int(u.get("input_tokens") or 0)
        tot["output"] += int(u.get("output_tokens") or 0)
        tot["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
        tot["cache_create"] += int(u.get("cache_creation_input_tokens") or 0)
    return tot


def _round_tokens(e: dict):
    """개선 18: 이 전달 단위의 delivered 시각부터 지금까지 토큰 — 전달 기록·대화 기록이 없으면 None (0 으로 쓰지 않음)."""
    rows, _info = _read_timeline()
    t0 = None
    for r in rows:
        if r.get("step") == "delivered" and _ep_key(r) == _ep_key(e):
            try:
                t = datetime.fromisoformat(r["at"])
            except (KeyError, ValueError, TypeError):
                continue
            t0 = t if t0 is None else min(t0, t)
    tp = _transcript_path()
    if t0 is None or tp is None:
        return None
    tot = session_tokens_between(tp, t0, datetime.now(timezone.utc))
    return tot or None


_TL_MAX_BYTES_CAP = 64 * 1024 * 1024
_TL_MAX_LINE = 64 * 1024


def _tl_env_int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return min(hi, max(lo, int(os.environ.get(name, default))))
    except ValueError:
        return default


def _read_timeline(max_bytes: int = None, max_lines: int = None) -> tuple:
    """타임라인을 «연 순간의 파일 끝» 까지만, 끝에서 max_bytes 안에서 줄 단위로 읽음 → (행, 정보).
    R375 53차 P1: 종전은 하한만 있고 상한이 없었으며 seek 뒤 EOF 까지 읽어 동시 append·긴 줄이면 예산을 넘었다 →
      바이트 상한(AI_COLLAB_TIMELINE_MAX_BYTES 기본 8MB · 최대 64MB) · 줄 수 상한(AI_COLLAB_TIMELINE_MAX_LINES 기본 200000) ·
      한 줄 64KB 초과 = 해석하지 않고 손상으로 셈 · 연 뒤 붙은 내용은 읽지 않음(스냅샷 끝).
    정보 = truncated(앞부분 생략) · first_line_dropped(잘린 첫 줄 버림) · lines_capped · bad · read_bytes · error — 불완전 조회를 숨기지 않음."""
    if max_bytes is None:
        max_bytes = _tl_env_int("AI_COLLAB_TIMELINE_MAX_BYTES", 8 * 1024 * 1024, 1024, _TL_MAX_BYTES_CAP)
    max_bytes = min(max(1024, int(max_bytes)), _TL_MAX_BYTES_CAP)
    if max_lines is None:
        max_lines = _tl_env_int("AI_COLLAB_TIMELINE_MAX_LINES", 200000, 1, 5000000)
    rows = []
    info = {"truncated": False, "first_line_dropped": False, "lines_capped": False, "bad": 0, "read_bytes": 0, "error": ""}
    try:
        with open(_timeline_path(), "rb") as f:
            end = f.seek(0, 2)                           # 스냅샷 끝 — 이후 append 는 읽지 않음
            start = max(0, end - max_bytes)
            f.seek(start)
            budget = end - start
            if start > 0:
                info["truncated"] = True
                first = f.readline(min(budget, _TL_MAX_LINE + 1))
                budget -= len(first)
                info["first_line_dropped"] = True
                info["read_bytes"] += len(first)
            n = 0
            while budget > 0:
                ln = f.readline(min(budget, _TL_MAX_LINE + 1))
                if not ln:
                    break
                budget -= len(ln)
                info["read_bytes"] += len(ln)
                if len(ln) > _TL_MAX_LINE or (not ln.endswith(b"\n") and budget > 0):
                    info["bad"] += 1                     # 너무 긴 줄 — 해석하지 않고 줄바꿈까지 버림 (나머지 조각을 줄로 세지 않음)
                    while budget > 0 and not ln.endswith(b"\n"):
                        ln = f.readline(min(budget, _TL_MAX_LINE + 1))
                        if not ln:
                            break
                        budget -= len(ln)
                        info["read_bytes"] += len(ln)
                    continue
                n += 1
                if n > max_lines:
                    info["lines_capped"] = True
                    break
                try:
                    rows.append(json.loads(ln.decode("utf-8")))
                except (ValueError, UnicodeDecodeError):
                    info["bad"] += 1
    except FileNotFoundError:
        pass
    except OSError as e:
        info["error"] = type(e).__name__
    return rows, info


def timeline_summary(rows: list) -> tuple:
    """전달 단위(경로·전체 blob·세션·attempt) 별 구간 지연(초) → (결과, 무효 행 수).
    구간: 전달→종료 · 종료→재대기 · 전달→보고 생성 · 보고 생성→원격 반영. 각 단계는 앞 단계 «이후» 의 첫 기록만 연결 —
    앞 단계가 없거나 순서가 뒤집히면 None(판별 불가 · 0 으로 쓰지 않음). 시각은 시간대가 있는 ISO 만 (naive 섞임 = 무효)."""
    by, bad = {}, 0
    for r in rows:
        ok = (isinstance(r, dict) and r.get("step") in _TL_STEPS and isinstance(r.get("path"), str) and r.get("path")
              and isinstance(r.get("blob"), str) and r.get("blob") and isinstance(r.get("session"), str)
              and isinstance(r.get("attempt"), int) and isinstance(r.get("at"), str))
        t = None
        if ok:
            try:
                t = datetime.fromisoformat(r["at"])
            except ValueError:
                t = None
        if not ok or t is None or t.tzinfo is None:
            bad += 1
            continue
        by.setdefault(_ep_key(r), {"rid": Path(r["path"]).stem, "blob": r["blob"], "session": r["session"],
                                   "attempt": r["attempt"], "ev": []})["ev"].append((t, r["step"]))

    def first_after(ev, step, after):
        c = [t for t, s in ev if s == step and (after is None or t >= after)]
        return min(c) if c else None

    def span(a, b):
        return round((b - a).total_seconds(), 1) if a is not None and b is not None else None
    out = []
    for key, d in by.items():
        ev = d["ev"]
        dl = first_after(ev, "delivered", None)
        ex = first_after(ev, "exit", dl) if dl else None
        rw = first_after(ev, "rewait", ex) if ex else None
        rg = first_after(ev, "report-generated", dl) if dl else None
        rp = first_after(ev, "report-pushed", rg) if rg else None
        out.append({"rid": d["rid"], "blob": d["blob"], "session": d["session"], "attempt": d["attempt"],
                    "attempt_only": dl is None and any(s == "delivery-attempt" for _, s in ev),
                    "deliver_exit": span(dl, ex), "exit_rewait": span(ex, rw),
                    "deliver_report": span(dl, rg), "report_push": span(rg, rp)})
    return out, bad


def cmd_timeline(rid: str = "") -> int:
    rows, info = _read_timeline()
    res, bad = timeline_summary(rows)
    res = [x for x in res if not rid or x["rid"] == rid]
    notes = ([f"앞부분 생략(상한 초과 · 잘린 첫 줄 버림)"] if info["truncated"] else []) + \
            (["줄 수 상한 도달"] if info.get("lines_capped") else []) + \
            ([f"해석 불가 줄 {info['bad'] + bad}"] if info["bad"] + bad else []) + \
            ([f"읽기 실패 {info['error']}"] if info["error"] else [])
    if notes:
        print("[ai-collab] 불완전 조회: " + " · ".join(notes))
    if not res:
        print("[ai-collab] 단계 지연: 미측정 (전달 기록 없음)")
        return 3
    f = lambda v: "판별 불가" if v is None else f"{v:.0f}초"
    for x in res:
        head = f"{x['rid']}@{x['blob'][:12]} · 세션 {x['session'][:8] or '?'} · attempt {x['attempt']}"
        if x["attempt_only"]:
            print(f"[ai-collab] {head} · 전달 시도만 기록(출력·저장 확정 없음)")
            continue
        print(f"[ai-collab] {head} · 전달→종료 {f(x['deliver_exit'])} · 종료→재대기 {f(x['exit_rewait'])} · "
              f"전달→보고 {f(x['deliver_report'])} · 보고→원격 관측 {f(x['report_push'])}")
    return 0 if not notes else 1


def _killed_gap_record(tag: str) -> None:
    """R375 개선 21 (2026-12-01): 메모리 부족 정리 등으로 루프가 강제 종료되면 종료 기록이 없어 재대기 공백이 측정되지 않았다
    (실측: 강제 종료된 pid 3616 의 생존 표시가 남아 있었음 — 정상 종료는 표시를 지운다) →
    같은 장비·저장소·세션의 «죽은» 루프 표시가 있으면 마지막 박동 시각부터를 공백 하한으로 기록(exit_rc killed) 후 그 표시만 정리.
    살아 있거나 다른 세션·다른 장비 표시는 건드리지 않음."""
    me = os.environ.get("CLAUDE_SESSION_ID") or os.environ.get("CLAUDE_CODE_SESSION_ID") or ""
    if not me:
        return
    now = datetime.now(timezone.utc)
    try:
        files = sorted(WAIT_DIR.glob("*.json"))
    except OSError:
        return
    for f in files:
        hb = _load(f, {})
        if not isinstance(hb, dict) or hb.get("session") != me or int(hb.get("pid") or 0) == os.getpid():
            continue
        j = _hb_judge(hb, now)
        if j.get("alive") or j.get("why") in ("다른 장비·저장소 표시", "표시 손상") or not hb.get("beat"):
            continue
        try:
            gap = (now - datetime.fromisoformat(hb["beat"])).total_seconds()
            gp = _wait_gaps_path()
            _guard_operational(gp)
            gp.parent.mkdir(parents=True, exist_ok=True)
            with open(gp, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"exit_at": hb["beat"], "exit_rc": "killed", "restart_at": now.isoformat(timespec="seconds"),
                                     "gap_sec": round(gap, 1), "session": tag, "killed_pid": hb.get("pid"),
                                     "basis": "마지막 박동부터(하한) · " + str(j.get("why"))}, ensure_ascii=False) + "\n")
            f.unlink(missing_ok=True)
            print(f"[ai-collab] 직전 루프 비정상 종료 감지(pid {hb.get('pid')} · {j.get('why')}) — 마지막 박동 {hb['beat']} 부터 "
                  f"재대기 공백 {int(gap)}초 이상", file=sys.stderr)
        except (OSError, ValueError, TypeError):
            continue


_APPROVED = ("approved", "accept", "accepted", "pass", "lgtm", "verified")


def review_rounds(rid: str = "") -> list:
    """R375 개선 14 (2026-12-01): 독립 검토 회차 = reviews/<ID>.md 이력에서 reviewed_commit 이 바뀐 커밋 · 각 회차의 verdict.
    → [{rid, round, reviewed_commit, verdict, commit}] (git 이력이 정본 · 조회 실패 = 빈 목록)."""
    out = []
    files = [f".ai-collab/reviews/{rid}.md"] if rid else sorted(
        ln for ln in _git("ls-files", ".ai-collab/reviews").splitlines() if ln.endswith(".md"))
    for f in files:
        prev = None
        n = 0
        for c in _git("log", "--reverse", "--format=%H", "--", f).split():
            body = _git("show", f"{c}:{f}")
            if not body:
                continue
            fm = {}
            for ln in body.splitlines()[:30]:
                m = re.match(r'^(verdict|reviewed_commit):\s*"?([^"\s]*)"?', ln)
                if m:
                    fm[m.group(1)] = m.group(2)
            rc = fm.get("reviewed_commit") or ""
            if rc and rc != prev:
                n += 1
                out.append({"rid": Path(f).stem, "round": n, "reviewed_commit": rc[:12], "verdict": (fm.get("verdict") or "").lower(),
                            "commit": c[:12]})
                prev = rc
    return out


def accuracy_summary(rounds: list, min_n: int = 5) -> dict:
    """분모 = 독립 검토 회차 수 · 분자 = 승인 판정 회차 · 표본 < min_n = UNKNOWN (비율 만들지 않음)."""
    n = len(rounds)
    appr = sum(1 for r in rounds if r["verdict"] in _APPROVED)
    chg = sum(1 for r in rounds if "change" in r["verdict"] or "reject" in r["verdict"])
    return {"rounds": n, "approved": appr, "changes_requested": chg, "other": n - appr - chg,
            "first_pass_rate": (round(appr / n, 3) if n >= min_n else None),
            "status": "measured" if n >= min_n else "UNKNOWN(표본 %d<%d)" % (n, min_n),
            "basis": "독립 검토(ChatGPT) 회차별 판정 · 구현자 자기 평가 아님"}


def cmd_accuracy(rid: str = "") -> int:
    s = accuracy_summary(review_rounds(rid))
    rate = "판별 불가" if s["first_pass_rate"] is None else f"{s['first_pass_rate'] * 100:.1f}%"
    print(f"[ai-collab] 독립 검토 {s['rounds']}회 · 승인 {s['approved']} · 수정 요구 {s['changes_requested']} · 기타 {s['other']} · "
          f"첫 통과율 {rate} ({s['status']} · {s['basis']})")
    return 0 if s["rounds"] else 3


def cmd_wait_gaps() -> int:
    """재시작 공백 계측 요약 — 표본 수·p50·p95·최대 (표본 0 = 미측정 · 0초로 쓰지 않음)."""
    rows = []
    try:
        for ln in _wait_gaps_path().read_text(encoding="utf-8").splitlines():
            try:
                rows.append(float(json.loads(ln)["gap_sec"]))
            except (ValueError, KeyError, TypeError):
                continue
    except OSError:
        pass
    if not rows:
        print("[ai-collab] 재대기 공백: 미측정 (기록 없음)")
        return 3
    rows.sort()
    q = lambda p: rows[min(len(rows) - 1, int(round(p * (len(rows) - 1))))]
    print(f"[ai-collab] 재대기 공백 표본 {len(rows)} · p50 {q(0.5):.0f}초 · p95 {q(0.95):.0f}초 · 최대 {rows[-1]:.0f}초")
    return 0


def _wait_loop(interval: float, max_sec: float, t0: float, started: str) -> int:
    import time as _t
    fails = 0
    while True:
        try:
            _hb_write(interval, started)       # R375 6차: 생존 표시 — 프롬프트 훅이 «루프 죽음» 을 알아채는 근거
        except OSError:
            pass
        _POLL_SAME_SESSION.clear()
        try:
            rc = cmd_poll()
        except (subprocess.SubprocessError, OSError) as e:   # R355: 일시 조회 실패 예외 = fetch 실패와 같이 세고 다음 주기에 재시도
            print(f"[ai-collab] 확인 실패 (다음 주기 재시도): {type(e).__name__}", file=sys.stderr)
            rc = 2
        if rc == 0 and _POLL_SAME_SESSION and all(_POLL_SAME_SESSION):
            # 85a51e4d P0: 미ACK 검토의 같은 판이 같은 세션에 임대 만료로 재전달될 때마다 wait 가 끝나 독립 작업이 사용자 재지시까지 멈췄다 →
            #   같은 세션 재전달만 있으면 알림만 남기고 계속 대기 (새 판·다른 세션 재전달·BLOCKED 는 종전대로 끝냄 · 재전달 기록·백오프는 poll 그대로)
            print(f"[ai-collab] 같은 세션에 이미 전달된 미ACK 판 {len(_POLL_SAME_SESSION)}건 재알림 — 대기 계속 "
                  "(처리했으면 ack · 판이 바뀌면 다시 끝남)", flush=True)
            rc = 3
        if rc in (0, 4):                        # 4 = BLOCKED (설정 문제 · 기다려도 안 풀림 → 바로 끝내 알림)
            return rc
        fails = fails + 1 if rc == 2 else 0
        # 556eae4c P0: 종전 원격 확인 연속 실패 3회 = rc 2 로 끝남 → 호출자 재시작에 의존해 원격 장애 동안 검토 수신이 멈췄다 →
        #   끝내지 않고 제한된 간격 늘리기(최대 4배)로 계속 (상한은 max_sec 그대로 · 성공하면 원래 간격)
        wait_s = interval * min(2 ** max(fails - 1, 0), 4) if fails else interval
        if fails:
            print(f"[ai-collab] 원격 확인 연속 실패 {fails}회 — {int(wait_s)}초 뒤 다시 (끝내지 않음)", file=sys.stderr, flush=True)
        if _t.time() - t0 + wait_s > max_sec:
            print("[ai-collab] 대기 시간 끝 — 새 요청·검토 없음")
            return 3
        sys.stdout.flush()
        _t.sleep(wait_s)


def _full_read_ok(cur: dict, blob: str) -> bool:
    """R375 40차 검토 P1: 전체판 검증 필요(frr)로 전달된 판은 그 blob 전체판을 read 로 받은 기록이 있어야 처리 확정 가능.
    R375 41차 검토 P0: 다른 세션의 읽기 기록 승계 차단 — 읽은 세션(read_sid) = 전달받은 세션(sid) 일 때만 (읽음 ≠ 이해·완료)."""
    if not cur.get("frr"):
        return True
    # 42차: 빈 sid 끼리 일치는 세션 증거가 아니다 (세션 밖 실행) — 읽은 세션이 비어 있으면 인정하지 않음
    rs = cur.get("read_sid", "")
    return cur.get("read_blob") == blob and bool(rs) and rs == cur.get("sid", "")


@_locked
def cmd_read(path: str) -> int:
    """전달받은 판의 전체판을 출력하고 «전체판 받음»(read_blob) 을 기록 — blob 해시 대조가 맞을 때만 (전달 ≠ 읽음 구분)."""
    p = path.replace("\\", "/")
    st = _state()
    cur = (st.get("inflight") or {}).get(p) or {}
    if not cur.get("blob"):
        print(f"[ai-collab] read 거부: {p} 는 전달받지 않음 (poll 로 먼저 받아야 함)", file=sys.stderr)
        return 2
    full = _read_blob(cur["blob"])
    if full is None:
        print(f"[ai-collab] read 실패: blob {cur['blob'][:8]} 읽기·해시 대조 실패 (기록 안 함)", file=sys.stderr)
        return 2
    # R375 41차 검토 P0: ⓐ 전달받은 세션만 읽기 기록 (다른 세션이 대신 읽은 기록 승계 X) ⓑ 출력·flush 가 실패하면
    #   (파이프 끊김 등) 전체판이 전달되지 않은 것 → 기록하지 않음
    if not _session_tag():
        print(f"[ai-collab] read 거부: 세션 식별자 없음 — 전달받은 세션의 읽기 증거로 기록할 수 없음 (UNKNOWN)", file=sys.stderr)
        return 2
    if cur.get("sid", "") != _session_tag():
        print(f"[ai-collab] read 거부: {p} 는 다른 세션이 전달받음 — 그 세션이 읽거나, 상한 뒤 재전달받은 세션이 읽어야 함",
              file=sys.stderr)
        return 2
    try:
        sys.stdout.write(full if full.endswith("\n") else full + "\n")
        sys.stdout.flush()
    except (OSError, ValueError) as e:
        print(f"[ai-collab] read 실패: 전체판 출력 실패 ({type(e).__name__}) — 읽기 기록 안 함", file=sys.stderr)
        return 2
    cur["read_blob"] = cur["blob"]
    cur["read_sid"] = cur.get("sid", "")
    cur["read_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    _save_state(st)
    print(f"[ai-collab] 전체판 받음 기록: {p} · blob {cur['blob'][:8]} · {len(full)}자", file=sys.stderr)
    return 0


def _collab_view():
    """lib/collab_view.py (지금 유효한 지시 보기) — 필요할 때만 불러온다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("collab_view", str(Path(__file__).resolve().parent / "lib" / "collab_view.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def cmd_view(rid: str, want: str = "") -> int:
    """지금 유효한 지시 보기(view)·원문 일부 조회(lookup) — state 저장·전체판 읽음 기록 없음 (ACK 조건 완화 아님)."""
    if not _RID.match(rid):
        print(f"[ai-collab] 요청 ID 형식 아님: {rid!r}", file=sys.stderr)
        return 2
    rc, out = _collab_view().run(sys.modules[__name__], rid, want)
    print(out, file=sys.stderr if rc else sys.stdout)
    return rc


@_locked
def cmd_link(rid: str) -> int:
    """aa1fc0d9 P0 ROADMAP-EXECUTION-LINK: 외부 정식 요청(requests/<rid>.md) 수신 → 원장 명시 연결 → 실행 큐 등록 (보고 아님 · 실행 ACK 아님).
    조건: 요청 파일이 원격 기본 브랜치에 있고(원본 blob) · 원장 desc 머리 [<rid>] 명시 연결이 정확히 1건 · 그 원장 항목에 열린 하위 항목.
    기록: state.requests[<rid>].linked = {ledger_id, blob, at} · head_commit 은 쓰지 않음(작업 커밋 보고 전) · 재실행 = 같은 값이면 변화 없음."""
    if not _RID.match(rid):
        print(f"[ai-collab] 요청 ID 형식 아님: {rid!r}", file=sys.stderr)
        return 2
    path = f".ai-collab/requests/{rid}.md"
    ref = _remote_ref()
    blob = _git("rev-parse", f"{ref}:{path}") if ref else ""
    if not blob:
        print(f"[ai-collab] {rid}: 원격 기본 브랜치에 {path} 없음 또는 조회 실패 (UNKNOWN) — 연결 안 함", file=sys.stderr)
        return 4 if not ref else 2
    reqs = _load(LEDGER, {}).get("requests", [])
    explicit = [r for r in reqs if re.match(r"^\s*\[" + re.escape(rid) + r"\]", r.get("desc") or "")]
    if len(explicit) != 1:
        hint = ", ".join(str(r.get("id")) for r in explicit[:5]) or f'request-ledger.py add "[{rid}] …"'
        print(f"[ai-collab] {rid}: 원장 명시 연결 [{rid}] {len(explicit)}건 — 정확히 1건이어야 함 ({hint})", file=sys.stderr)
        return 2
    led = explicit[0]
    open_items = [x for x in (led.get("items") or []) if x.get("state") not in ("done", "na")]
    if not open_items:
        print(f"[ai-collab] {rid}: 원장 {led.get('id')} 에 열린 하위 항목 0 — 실행 단위가 없어 큐 등록 불가 "
              f"(request-ledger.py item-add {led.get('id')} \"…\")", file=sys.stderr)
        return 2
    st = _state()
    ent = st["requests"].get(rid) or {}
    new = {"ledger_id": led.get("id"), "blob": blob, "items_open": len(open_items)}
    old = {k: (ent.get("linked") or {}).get(k) for k in new}
    if old != new:
        ent["linked"] = {**new, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        ent.setdefault("status", led.get("verification") or "PARTIAL")
        st["requests"][rid] = ent
        _save_state(st)
        print(f"[ai-collab] {rid} 연결: 원장 {led.get('id')} · blob {blob[:10]} · 열린 항목 {len(open_items)} (실행 큐 등록 · 보고 아님)")
    else:
        print(f"[ai-collab] {rid} 이미 연결됨 (변화 없음)")
    return 0


@_locked   # 12-23 Fable 호출 계약 검증 3: 상태 저장 명령 중 유일하게 잠금 없음 (poll 과 겹치면 inflight·seen 덮음 · 357줄 «모두 @_locked» 계약)
def cmd_ack(target: str) -> int:
    """처리 확정 — 경로(.ai-collab/requests/R332.md) 또는 요청 ID(R332 = 그 ID 의 requests·reviews 중 처리 중인 것).
    R333 (외부 검토): 검증 없이 아무 경로·아무 판이나 확정하던 것 → 아래를 모두 만족할 때만 확정한다.
      ① 협업 폴더의 requests/·reviews/ 경로 ② poll 로 전달받은(inflight) 파일 ③ 전달받은 판 = origin 의 지금 판(바뀌었으면 새 판을 다시 받아 처리)
      ④ 지시 = 처리 완료 증거(연결 작업 커밋·원장 completed · 승인 대기·미완료 X) / 검토 = 머리의 명시 판정."""
    st = _state()
    inflight = st.get("inflight", {})
    if _RID.match(target):
        paths = [p for p in (f".ai-collab/requests/{target}.md", f".ai-collab/reviews/{target}.md") if p in inflight]
        if not paths:
            print(f"[ai-collab] 확정 거부: {target} 는 전달받아 처리 중인 파일이 없음 (poll 로 먼저 받아야 함)", file=sys.stderr)
            return 2
    else:
        paths = [target.replace("\\", "/")]
    remote = _remote_files() if _remote_ref() else None   # None = BLOCKED (원격 판 대조가 필요한 단계에서만 4)
    blocked = False
    done, refused = [], []
    for p in paths:
        m = _ACK_PATH.fullmatch(p)
        cur = inflight.get(p) or {}
        if not m:
            refused.append(f"{p}: 협업 폴더 requests/·reviews/ 경로 아님")
        elif not cur.get("blob"):
            refused.append(f"{p}: 전달받지 않음 (poll 로 먼저 받아야 함)")
        elif remote is None:
            blocked = True
            refused.append(f"{p}: 원격 판 대조 불가 — {_BLOCKED_REF}")
        elif remote.get(p) != cur["blob"]:
            refused.append(f"{p}: 전달 뒤 내용이 바뀜 — 새 판을 다시 받아 처리해야 함")
        elif not (m.group(1) == "reviews" and _verdict_of(cur["blob"]) == "approved") and not _received(p, cur["blob"]):
            # 6ca33c6e 실측(12-13): 병합 전 확정 → seen 기록·처리 중 표시 삭제 → _classify(받은 판 확인 우선 · ACK-05)가 같은 판을
            #   pending 으로 보고 다음 poll 이 «새 전달» 로 다시 냄 — 확정도 같은 기준(로컬 HEAD 에 그 판이 있어야)
            refused.append(f"{p}: 이 판이 아직 로컬에 병합되지 않음 — pull(병합) 뒤 확정")
        elif not _full_read_ok(cur, cur["blob"]):
            refused.append(f"{p}: 전체판 검증 필요 판인데 전체판을 받은 기록 없음 (`read {p}` 먼저)")
        else:
            why = _request_done(m.group(2)) if m.group(1) == "requests" else _review_verdict(cur["blob"])
            if not why:
                refused.append(f"{p}: 처리 완료 증거 없음 (지시 = 제목에 ID 를 적은 작업 커밋·원장 completed · 검토 = 머리의 명시 판정)")
            else:
                _ack(st, p, cur["blob"])
                done.append(f"{p} ({why})")
    if done:
        _save_state(st)
        print(f"[ai-collab] 처리 확정 {len(done)}건: {' · '.join(done)}")
    for r in refused:
        print(f"[ai-collab] 확정 거부 — {r}", file=sys.stderr)
    return 0 if done and not refused else (4 if blocked else 2)


def cmd_report_sync_check() -> int:
    """3b9fedc3 P0 REPORT-SYNC (12-18): 커밋할 트리(인덱스)의 reports/<ID>.md blob 과 «같은 트리» state.json 의
    requests.<ID>.report_blob 을 비교 — 다르면 2 (커밋 훅이 차단). report 실행 뒤 본문에 절을 더 붙여 보고 파일만 push 하면
    원격 blob 이 기록과 영영 달라 report-pushed 관측(poll 1675행)이 성립하지 않았다 (12-18 실측: 31ff2eec ≠ 76000418).
    고치는 길 = 같은 head 로 `report <ID>` 재실행(본문 blob 만 갱신 · 563~579행) 후 state.json 도 함께 스테이징.
    보고 기록이 없는 요청·보고 파일을 바꾸지 않은 커밋은 비교하지 않는다 (0). 인덱스의 state 를 못 읽으면 2 (확정 불가 = 차단).
    24445c34 경계: state 만 스테이징해도 report_blob 이 새로 생기거나 바뀐 요청은 대조 · 참조된 보고가 트리에 없으면 2 ·
    state 구조가 틀리면(최상위·requests 가 객체 아님) 예외 대신 원인 명시 2 · 참조 제거(정식 정리)·무관 state 변경(큐·ACK)은 0."""
    names = [p for p in _git("diff", "--cached", "--name-only").split("\n") if p]
    staged = [p for p in names if re.fullmatch(r"\.ai-collab/reports/[A-Za-z0-9_-]+\.md", p)]
    state_staged = ".ai-collab/state.json" in names
    if not staged and not state_staged:
        return 0

    def _requests_of(rev: str, where: str):
        """state.json 의 requests (dict) · 없거나 구조가 틀리면 (None, 사유) — 예외로 죽지 않고 UNKNOWN 으로 (24445c34 반례 3)."""
        raw = _git("show", rev + ".ai-collab/state.json")
        try:
            st = json.loads(raw or "")
        except ValueError:
            return None, f"{where} .ai-collab/state.json 을 읽지 못함"
        if not isinstance(st, dict):
            return None, f"{where} .ai-collab/state.json 최상위가 객체 아님 ({type(st).__name__})"
        req = st.get("requests")
        req = {} if req is None else req              # 빈 배열 등 다른 형은 «or {}» 로 덮지 않는다 (구조 오류를 정상으로 X)
        if not isinstance(req, dict):
            return None, f"{where} state.requests 가 객체 아님 ({type(req).__name__})"
        return req, ""

    req, why = _requests_of(":", "커밋할 트리의")
    if req is None:
        print(f"[ai-collab] 보고 동기화 확인 불가 — {why} (UNKNOWN · 차단)", file=sys.stderr)
        return 2

    def _ref(reqs: dict, rid: str) -> str:
        ent = reqs.get(rid)
        return str(ent.get("report_blob") or "") if isinstance(ent, dict) else ""

    check = {Path(p).stem for p in staged}
    if state_staged:
        # 24445c34 반례 1: state 만 스테이징해 report_blob 을 새로 만들거나 바꾸면 보고 변경이 없어도 대조한다
        #   (참조 제거 = 정식 정리 → 대조할 참조 없음 · 큐·ACK 같은 무관 state 변경 = 참조 그대로 → 대조 안 함)
        head_req, _ = _requests_of("HEAD:", "HEAD")
        head_req = head_req or {}
        check |= {rid for rid in req if _ref(req, rid) and _ref(req, rid) != _ref(head_req, rid)}
    bad = []
    for rid in sorted(check):
        want = _ref(req, rid)
        if not want:
            continue                                   # 보고 기록 없는 요청·참조 정리 = 비교 안 함
        p = f".ai-collab/reports/{rid}.md"
        blob = _git("rev-parse", ":" + p)
        if not blob:                                   # 24445c34 반례 2: 참조된 보고가 커밋할 트리에 없음(삭제·조회 실패) = 성공 아님
            bad.append(f"{rid}: state.report_blob {want[:8]} 이 가리키는 {p} 가 커밋할 트리에 없음 (삭제 또는 조회 실패)")
        elif blob != want:
            bad.append(f"{rid}: 커밋할 보고 {blob[:8]} ≠ state.report_blob {want[:8]}")
    if bad:
        print("[ai-collab] 보고 본문과 원장(state.json) 불일치 — " + " · ".join(bad)
              + " → `python -X utf8 .claude/scripts/ai-collab-report.py report <ID>` 를 다시 실행하고 .ai-collab/state.json 도 함께 스테이징",
              file=sys.stderr)
        return 2
    return 0


def main(argv: list) -> int:
    if not argv:
        print(__doc__)
        return 2
    if argv[0] == "report-sync-check":
        return cmd_report_sync_check()
    op = argv[0]
    if op == "report-body" and len(argv) == 2:
        return cmd_report(argv[1], body_only=True)
    if op == "report" and len(argv) >= 2:
        opts = dict(zip(argv[2::2], argv[3::2]))
        rc = cmd_report(argv[1], opts.get("--base", ""), opts.get("--status", ""), opts.get("--head", ""),
                        opts.get("--reason", ""))
        # 323d02f7·556eae4c: 보고 = 진척 아님 — 종전 보고 성공마다 «현재 다음 후보» claim 을 갱신해 같은 요청의 다른 key 보고가
        #   유령 claim 을 유지했다 → 제거 (claim 은 실제 작업 key 의 하위 기준 기록·수동 claim 만)
        return rc
    if op == "link" and len(argv) >= 2:
        rc = 0
        for rid in argv[1:]:
            rc = max(rc, cmd_link(rid))
        return rc
    if op == "check-requests":
        return cmd_check_requests()
    if op == "read" and len(argv) >= 2:
        return cmd_read(argv[1])
    if op in ("view", "lookup") and len(argv) >= (2 if op == "view" else 3):   # 12-17 CONTEXT-LIFECYCLE D1·D2 (읽기 전용)
        return cmd_view(argv[1], argv[-1] if op == "lookup" else "")
    if op == "wait-gaps":
        return cmd_wait_gaps()
    if op == "accuracy":
        return cmd_accuracy(argv[1] if len(argv) > 1 else "")
    if op == "timeline":
        return cmd_timeline(argv[1] if len(argv) > 1 else "")
    if op == "pending":
        lines = pending_lines()
        print("\n".join(lines) if lines else "[ai-collab] 미처리 지시·리뷰 없음")
        return 0 if lines else 3
    if op == "truth-check" and len(argv) >= 2:
        return max(cmd_truth_check(t) for t in argv[1:])
    if op == "prune":
        return cmd_prune()
    if op == "poll":
        return cmd_poll()
    if op == "refresh":                         # prompt_notice 가 띄우는 백그라운드 갱신 1회 (사람이 직접 불러도 무해)
        return cmd_refresh()
    if op == "ci-summary" and len(argv) >= 2:            # e9b5a5b8 P0: 작업 결론 ≠ pytest 단계 결과 (참고 단계 실패를 PASS 로 세지 않음)
        return cmd_ci_summary(argv[1])
    if op == "alive":                           # 대기 루프 생존 판정 (진단용)
        print(json.dumps(wait_alive(), ensure_ascii=False))
        return 0
    if op == "queue":
        return 1 if cmd_queue(write="--no-write" not in argv[1:]) < 0 else 0
    if op == "claim" and len(argv) >= 2:                 # 6468f2a4: 후보별 진행 표시(heartbeat) — 고착 기한 안이면 다른 후보로 넘기지 않음
        return cmd_claim(argv[1], argv[argv.index("--file") + 1] if "--file" in argv[:-1] else "")
    if op == "review-item-done" and len(argv) >= 3:      # R375 [F]
        opts = dict(zip(argv[3::2], argv[4::2]))
        return cmd_review_item_done(argv[1], argv[2], opts.get("--evidence", ""))
    if op == "review-item-criterion" and len(argv) >= 5:  # c0f93818 (b): 하위 기준 상태
        opts = dict(zip(argv[5::2], argv[6::2]))
        return cmd_review_item_criterion(argv[1], argv[2], argv[3], argv[4], opts.get("--evidence", ""))
    if op == "review-item-owner" and len(argv) >= 4:     # 006183bb: 외부 판정 오분류 정정 (근거 필수 · 이력 보존)
        opts = dict(zip(argv[4::2], argv[5::2]))
        return cmd_review_item_owner(argv[1], argv[2], argv[3], opts.get("--evidence", ""))
    if op == "review-item-criteria-required" and len(argv) >= 4:   # 8b0cb3e1 P0: 원래 요구 기준 목록
        opts = dict(zip(argv[4::2], argv[5::2]))
        return cmd_review_item_criteria_required(argv[1], argv[2], argv[3], opts.get("--evidence", ""))
    if op == "review-item-group" and len(argv) >= 4:     # af3ec81b: 기존 key 묶음(대표 구현 공유) 기록
        opts = dict(zip(argv[4::2], argv[5::2]))
        return cmd_review_item_group(argv[1], argv[2], argv[3], opts.get("--evidence", ""))
    if op == "review-approvals" and len(argv) >= 2:      # c0f93818 (c): 구조화 승인 신호 판정 · --apply = 통과분 완료 연결
        return cmd_review_approvals(argv[1], "--apply" in argv[2:])
    if op == "review-item-reopen" and len(argv) >= 3:    # 57차: 재발 결함 명시 재개
        opts = dict(zip(argv[3::2], argv[4::2]))
        return cmd_review_item_reopen(argv[1], argv[2], opts.get("--reason", ""))
    if op == "ack" and len(argv) >= 2:
        return cmd_ack(argv[1])
    if op == "wait":
        opts = dict(zip(argv[1::2], argv[2::2]))
        try:
            return cmd_wait(float(opts.get("--interval", 300)), float(opts.get("--max-sec", 7 * 86400)))
        except ValueError:
            print("[ai-collab] --interval·--max-sec 는 초 단위 숫자", file=sys.stderr)
            return 2
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
