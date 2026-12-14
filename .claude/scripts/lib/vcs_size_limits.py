"""형상관리·CI 용량 한도 검사 (2026-12-14 사용자 지시 «github·svn·cicd 파일·용량 제한을 동적으로»).

한도는 코드에 두지 않는다 — 정본 .claude/config/vcs-limits.json (+ .local.json · 환경 변수 ORCH_VCS_FILE_WARN_MB·ORCH_VCS_FILE_BLOCK_MB).
원격 주소로 호스트 종류를 고르고(github·gitlab·svn·unknown) 실제로 올라갈 객체 크기만 잰다:
  git 커밋 = 스테이징된 blob · git push = 원격에 없는 커밋들의 blob 전부 · svn 커밋 = 작업본 수정·추가 파일.
Git LFS 추적 파일은 blob 이 포인터라 자연히 작다 (따로 예외 목록 없음).
한도 미확인(verified=false · null) = 경고만 · 차단 기준 없음 → 그 사실을 출력에 적는다 (미측정 ≠ 통과).

CLI:
  vcs_size_limits.py staged [--root R]              git pre-commit
  vcs_size_limits.py outgoing <remote> [<url>]      git pre-push 훅 (표준 입력 = «local_ref local_sha remote_ref remote_sha» 줄)
  vcs_size_limits.py files <경로...> [--root R]     svn 등 디스크 파일
  vcs_size_limits.py show [--root R]                적용 한도 표시
종료 코드: 0 통과(경고 포함) · 1 차단 · 2 검사 불가(git 오류 — 호출부가 막을지 결정)
"""
from __future__ import annotations

import fnmatch
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

MIB = 1024 * 1024
_ZERO = "0" * 40


def _kit_config_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "config"


def load_policy(root: Optional[Path] = None) -> Dict:
    """정본 + 프로젝트 .local.json(호스트 kind 단위 덮어쓰기). 없거나 깨지면 빈 정책 (= unknown 만)."""
    pol: Dict = {"hosts": [], "unknown": {"kind": "unknown", "file_warn_mb": None, "file_block_mb": None}}
    dirs = [_kit_config_dir()]
    if root is not None:
        d = Path(root) / ".claude" / "config"
        if d.resolve() != dirs[0].resolve():
            dirs.append(d)
    for d in dirs:
        for name in ("vcs-limits.json", "vcs-limits.local.json"):
            try:
                data = json.loads((d / name).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            by_kind = {h.get("kind"): h for h in pol["hosts"]}
            for h in data.get("hosts") or []:
                if h.get("kind") in by_kind:
                    by_kind[h["kind"]].update(h)
                else:
                    pol["hosts"].append(dict(h))
                    by_kind[h.get("kind")] = pol["hosts"][-1]
            if isinstance(data.get("unknown"), dict):
                pol["unknown"].update(data["unknown"])
    return pol


def host_rule(url: Optional[str], pol: Dict) -> Dict:
    u = (url or "").lower()
    for h in pol.get("hosts") or []:
        if u and any(m.lower() in u for m in h.get("match") or []):
            return h
    return pol.get("unknown") or {"kind": "unknown"}


def _env_mb(name: str) -> Optional[float]:
    v = os.environ.get(name, "").strip()
    try:
        return float(v) if v else None
    except ValueError:
        return None


def limits(url: Optional[str], root: Optional[Path] = None) -> Dict:
    """→ {kind, warn, block (바이트 · None=미확인), verified, source, path_limits, override}"""
    pol = load_policy(root)
    h = host_rule(url, pol)
    w, b = h.get("file_warn_mb"), h.get("file_block_mb")
    ew, eb = _env_mb("ORCH_VCS_FILE_WARN_MB"), _env_mb("ORCH_VCS_FILE_BLOCK_MB")
    return {
        "kind": h.get("kind", "unknown"),
        "warn": int((ew if ew is not None else w) * MIB) if (ew if ew is not None else w) else None,
        "block": int((eb if eb is not None else b) * MIB) if (eb if eb is not None else b) else None,
        "verified": bool(h.get("verified")) and ew is None and eb is None,
        "source": h.get("source") or h.get("why") or "",
        "path_limits": h.get("path_limits") or [],
        "override": [n for n, v in (("ORCH_VCS_FILE_WARN_MB", ew), ("ORCH_VCS_FILE_BLOCK_MB", eb)) if v is not None],
    }


def _git(root: Path, *args: str, inp: Optional[str] = None) -> Optional[str]:
    try:
        r = subprocess.run(["git", "-C", str(root), *args], input=inp, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def remote_url(root: Path, remote: Optional[str] = None) -> Optional[str]:
    name = remote or (_git(root, "config", "--get", "branch.%s.remote" % ((_git(root, "rev-parse", "--abbrev-ref", "HEAD") or "").strip()))
                      or "origin").strip() or "origin"
    out = _git(root, "remote", "get-url", name)
    return out.strip() if out else (name if "://" in name or "@" in name else None)


def _blob_sizes(root: Path, shas: Iterable[str]) -> Optional[Dict[str, int]]:
    shas = [s for s in dict.fromkeys(shas) if s and s != _ZERO]
    if not shas:
        return {}
    out = _git(root, "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)", inp="\n".join(shas) + "\n")
    if out is None:
        return None
    res = {}
    for line in out.splitlines():
        p = line.split()
        if len(p) == 3 and p[1] == "blob":
            res[p[0]] = int(p[2])
    return res


def staged_items(root: Path) -> Optional[List[Tuple[str, int]]]:
    """스테이징된 추가·수정 파일 → [(경로, blob 크기)] (삭제 제외)."""
    out = _git(root, "diff", "--cached", "--raw", "--no-abbrev", "--no-renames", "-z", "--diff-filter=ACMRT")
    if out is None:
        return None
    parts = out.split("\0")
    pairs = []
    i = 0
    while i + 1 < len(parts):
        meta, path = parts[i], parts[i + 1]
        i += 2
        f = meta.split()
        if len(f) >= 4:
            pairs.append((path, f[3]))
    sizes = _blob_sizes(root, (s for _, s in pairs))
    if sizes is None:
        return None
    return [(p, sizes.get(s, 0)) for p, s in pairs]


def push_items(root: Path, updates: Iterable[Tuple[str, str]]) -> Optional[List[Tuple[str, int]]]:
    """pre-push (local_sha, remote_sha) 들 → 원격에 없는 커밋이 담은 blob [(경로, 크기)].
    원격 sha 가 0 (새 브랜치) 이면 원격 추적 브랜치 전부를 제외 기준으로 (이미 올라간 객체 중복 계산 X)."""
    items: Dict[str, Tuple[str, int]] = {}
    for local, remote in updates:
        if not local or local == _ZERO:
            continue                                     # 브랜치 삭제 push
        known = bool(remote) and remote != _ZERO and _git(root, "cat-file", "-e", remote + "^{commit}") is not None
        rng = [local, "--not", remote] if known else [local, "--not", "--remotes"]   # 원격 끝을 모르면(남이 먼저 push) 추적 브랜치 기준
        out = _git(root, "rev-list", "--objects", *rng)
        if out is None:
            return None
        objs = []
        for line in out.splitlines():
            sha, _, path = line.partition(" ")
            if path:
                objs.append((sha, path))
        sizes = _blob_sizes(root, (s for s, _ in objs))
        if sizes is None:
            return None
        for sha, path in objs:
            if sha in sizes and (sha not in items or items[sha][1] < sizes[sha]):
                items[sha] = (path, sizes[sha])
    return list(items.values())


def evaluate(items: List[Tuple[str, int]], lim: Dict) -> Dict:
    blocked, warned = [], []
    for path, size in items:
        p = path.replace("\\", "/")
        hit = False
        for pl in lim.get("path_limits") or []:
            kb = pl.get("block_kb")
            if kb and fnmatch.fnmatch(p, pl.get("glob", "")) and size > kb * 1024:
                blocked.append((p, size, "%s KB 초과 — %s" % (kb, pl.get("why", ""))))
                hit = True
        if hit:
            continue
        if lim.get("block") and size > lim["block"]:
            blocked.append((p, size, "%s 차단 한도 %.0f MiB 초과" % (lim["kind"], lim["block"] / MIB)))
        elif lim.get("warn") and size > lim["warn"]:
            warned.append((p, size, "%s 경고 한도 %.0f MiB 초과" % (lim["kind"], lim["warn"] / MIB)))
    return {"blocked": blocked, "warned": warned, "checked": len(items)}


def report(res: Dict, lim: Dict, what: str) -> str:
    lines = []
    for tag, rows in (("[X] 차단", res["blocked"]), ("[!] 경고", res["warned"])):
        for p, s, why in rows:
            lines.append("%s %s — %.1f MiB (%s)" % (tag, p, s / MIB, why))
    if res["blocked"]:
        lines.append("  → Git LFS 로 옮기거나(git lfs track \"<패턴>\" 후 다시 add) 파일을 나누거나 저장소에서 빼세요 · "
                     "서버 한도가 다르면 .claude/config/vcs-limits.local.json 또는 ORCH_VCS_FILE_BLOCK_MB")
    if lim.get("block") is None and res["checked"]:
        lines.append("[i] %s 원격의 차단 한도 미확인 — 차단하지 않음 (경고 기준만 · 서버 값을 알면 vcs-limits.local.json 에)" % lim["kind"])
    if lim.get("override"):
        lines.append("[i] 환경 변수 한도 적용: %s" % ", ".join(lim["override"]))
    if lines:
        lines.insert(0, "[용량 검사 · %s] %s 파일 %d개" % (lim["kind"], what, res["checked"]))
    return "\n".join(lines)


def check_files(root: Path, rels: Iterable[str], url: Optional[str] = "svn://") -> Tuple[int, str]:
    """디스크 파일 크기 검사 (svn 커밋 훅 공용) → (0 통과·1 차단, 안내문)."""
    items = []
    for rel in rels:
        fp = Path(rel) if Path(rel).is_absolute() else Path(root) / rel
        try:
            if fp.is_file():
                items.append((rel, fp.stat().st_size))
        except OSError:
            continue
    lim = limits(url, root)
    res = evaluate(items, lim)
    return (1 if res["blocked"] else 0), report(res, lim, "svn 커밋")


def _root(argv: List[str]) -> Path:
    if "--root" in argv:
        i = argv.index("--root")
        r = Path(argv[i + 1])
        del argv[i:i + 2]
        return r
    out = _git(Path.cwd(), "rev-parse", "--show-toplevel")
    return Path(out.strip()) if out else Path.cwd()


def main(argv: List[str]) -> int:
    argv = list(argv)
    root = _root(argv)
    cmd = argv[0] if argv else "show"
    if cmd == "show":
        print(json.dumps(limits(remote_url(root), root), ensure_ascii=False, indent=2))
        return 0
    if cmd == "staged":
        lim, items, what = limits(remote_url(root), root), staged_items(root), "커밋"
    elif cmd == "outgoing":
        url = argv[2] if len(argv) > 2 else remote_url(root, argv[1] if len(argv) > 1 else None)
        ups = []
        for line in sys.stdin.read().splitlines():
            f = line.split()
            if len(f) == 4:
                ups.append((f[1], f[3]))
        lim, items, what = limits(url, root), push_items(root, ups), "push"
    elif cmd == "files":
        url = None
        try:
            r = subprocess.run(["svn", "info", "--show-item", "url", str(root)], capture_output=True, text=True, timeout=30)
            url = r.stdout.strip() if r.returncode == 0 else None
        except (OSError, subprocess.SubprocessError):
            pass
        rc, msg = check_files(root, argv[1:], url or "svn://")
        if msg:
            print(msg, file=sys.stderr)
        return rc
    else:
        print(__doc__)
        return 2
    if items is None:
        print("[용량 검사] git 객체 조회 실패 — 크기를 확인하지 못함 (미측정)", file=sys.stderr)
        return 2
    res = evaluate(items, lim)
    msg = report(res, lim, what)
    if msg:
        print(msg, file=sys.stderr)
    return 1 if res["blocked"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
