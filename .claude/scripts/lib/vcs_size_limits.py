"""형상관리·CI 용량 한도 검사 (2026-12-14 사용자 지시 «github·svn·cicd 파일·용량 제한을 동적으로»).

한도는 코드에 두지 않는다 — 정본 .claude/config/vcs-limits.json (+ .local.json · 환경 변수 ORCH_VCS_FILE_WARN_MB·ORCH_VCS_FILE_BLOCK_MB).
원격 주소로 호스트 종류를 고르고(github·gitlab·svn·unknown) 실제로 올라갈 객체 크기만 잰다:
  git 커밋 = 스테이징된 blob · git push = 대상 원격에 없는 커밋들의 blob 전부 · svn 커밋 = 작업본 수정·추가 파일.
Git LFS 추적 파일은 blob 이 포인터라 자연히 작다 (따로 예외 목록 없음).
한도 미확인(verified=false · null) = 경고만 · 차단 기준 없음 → 그 사실을 출력에 적는다 (미측정 ≠ 통과).
크기를 못 잰 객체(조회 실패·객체 없음)는 0바이트로 세지 않고 «미측정» 으로 따로 표시한다 (종료 코드 2).

호스트 판별 (R375 68f8924b 검토 · URL 부분 문자열 비교로 github.com.evil.example·경로 속 github.com 을 오인하던 것):
  match 항목 = «xxx://» 스킴 · «/…/» 경로 조각 · 점 있는 이름 = 호스트 이름 정확 일치 또는 하위 도메인 · 점 없는 이름 = 호스트 이름의 한 마디
  (gitlab → gitlab.회사.com) · 호스트는 URL 파싱(사용자 정보·포트 제거) 또는 SCP 형식(user@host:path)에서 뽑는다.
  나중에 읽은 설정(.local.json)의 새 호스트 항목이 먼저 비교된다 (사내 호스트 명시 덮어쓰기).

CLI:
  vcs_size_limits.py staged [--root R]              git pre-commit
  vcs_size_limits.py outgoing <remote> [<url>]      git pre-push 훅 (표준 입력 = «local_ref local_sha remote_ref remote_sha» 줄)
  vcs_size_limits.py files <경로...> [--root R]     svn 등 디스크 파일
  vcs_size_limits.py show [--root R]                적용 한도 표시
종료 코드: 0 통과(경고 포함) · 1 차단 · 2 검사 불가·미측정 포함(git 오류 — 호출부가 막을지 결정)
"""
from __future__ import annotations

import fnmatch
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlsplit

MIB = 1024 * 1024
_ZERO = "0" * 40
_GITLINK = "160000"     # 하위 모듈 = 다른 저장소 커밋 · 이 저장소에 올라가는 파일 아님


def _kit_config_dir() -> Path:
    return Path(__file__).resolve().parents[2] / "config"


def _num(v, where: str, bad: List[str]) -> Optional[float]:
    """한도 값 검증 — 양의 유한 숫자만 · None 은 미확인 · 그 밖(NaN·inf·음수·0·문자열·bool)은 무시하고 기록."""
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        bad.append("%s=%r" % (where, v))
        return None
    return float(v)


def _clean_host(h: Dict, src: str, bad: List[str]) -> Optional[Dict]:
    if not isinstance(h, dict) or not isinstance(h.get("kind"), str) or not h["kind"]:
        bad.append("%s: 호스트 항목 형식 오류 %r" % (src, h if not isinstance(h, dict) else h.get("kind")))
        return None
    out = dict(h)
    for k in ("file_warn_mb", "file_block_mb"):
        if k in out:
            v = _num(out[k], "%s %s.%s" % (src, h["kind"], k), bad)
            if v is None and out[k] is not None:
                out.pop(k)                               # 잘못된 값 = 덮어쓰지 않음 (앞 설정 값 유지) · 명시적 null 만 «미확인»
            else:
                out[k] = v
    m = out.get("match")
    if m is not None and not (isinstance(m, list) and all(isinstance(x, str) and x for x in m)):
        bad.append("%s %s.match 형식 오류" % (src, h["kind"]))
        out.pop("match")
    pls = []
    for pl in out.get("path_limits") or []:
        if isinstance(pl, dict) and isinstance(pl.get("glob"), str) and pl["glob"]:
            kb = _num(pl.get("block_kb"), "%s %s.path_limits[%s].block_kb" % (src, h["kind"], pl["glob"]), bad)
            if kb is not None:
                pls.append({**pl, "block_kb": kb})
        else:
            bad.append("%s %s.path_limits 항목 형식 오류" % (src, h["kind"]))
    if "path_limits" in out:
        if pls or not out["path_limits"]:
            out["path_limits"] = pls
        else:
            out.pop("path_limits")                       # 전부 잘못됨 = 앞 설정의 경로 한도 유지
    return out


def load_policy(root: Optional[Path] = None) -> Dict:
    """정본 + 프로젝트 .local.json(호스트 kind 단위 덮어쓰기). 없으면 빈 정책 (= unknown 만) · 깨진 파일·값은 invalid 에 기록."""
    bad: List[str] = []
    pol: Dict = {"hosts": [], "unknown": {"kind": "unknown", "file_warn_mb": None, "file_block_mb": None}, "invalid": bad}
    dirs = [_kit_config_dir()]
    if root is not None:
        d = Path(root) / ".claude" / "config"
        if d.resolve() != dirs[0].resolve():
            dirs.append(d)
    for d in dirs:
        for name in ("vcs-limits.json", "vcs-limits.local.json"):
            fp = d / name
            try:
                data = json.loads(fp.read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as e:
                bad.append("%s 읽기 실패 (%s) — 무시" % (name, type(e).__name__))
                continue
            if not isinstance(data, dict):
                bad.append("%s 최상위가 객체가 아님 — 무시" % name)
                continue
            hosts = data.get("hosts") or []
            if not isinstance(hosts, list):
                bad.append("%s hosts 가 목록이 아님 — 무시" % name)
                hosts = []
            by_kind = {h.get("kind"): h for h in pol["hosts"]}
            for raw in hosts:
                h = _clean_host(raw, name, bad)
                if h is None:
                    continue
                if h["kind"] in by_kind:
                    by_kind[h["kind"]].update(h)
                else:
                    pol["hosts"].insert(0, h)            # 나중 설정의 새 호스트가 먼저 비교됨 (사내 호스트 명시 덮어쓰기)
                    by_kind[h["kind"]] = h
            unk = data.get("unknown")
            if unk is not None:
                if isinstance(unk, dict):
                    u = _clean_host({"kind": "unknown", **unk}, name, bad)
                    if u:
                        pol["unknown"].update(u)
                else:
                    bad.append("%s unknown 이 객체가 아님 — 무시" % name)
    return pol


_SCP = re.compile(r"^(?:[^@/\s]+@)?([^:/\s]+):(?!//)")


def parse_remote(url: Optional[str]) -> Tuple[str, str, str]:
    """원격 주소 → (스킴, 호스트 소문자, 경로). 로컬 경로·파싱 불가 = 호스트 ''."""
    u = (url or "").strip()
    if not u:
        return "", "", ""
    if "://" in u:
        try:
            p = urlsplit(u)
            return (p.scheme or "").lower(), (p.hostname or "").lower(), p.path or ""
        except ValueError:
            return "", "", ""
    m = _SCP.match(u)
    if m and len(m.group(1)) > 1:                       # «C:/…» 같은 Windows 드라이브는 호스트 아님
        return "ssh", m.group(1).lower(), u[m.end():]
    return "file", "", u


def _match(entry: str, scheme: str, host: str, path: str) -> bool:
    e = entry.lower()
    if e.endswith("://"):
        return scheme == e[:-3]
    if e.startswith("/"):
        return e in ("/" + path.lstrip("/")).lower()
    if not host:
        return False
    if "." in e:
        return host == e or host.endswith("." + e)
    return e in host.split(".")


def host_rule(url: Optional[str], pol: Dict) -> Dict:
    scheme, host, path = parse_remote(url)
    for h in pol.get("hosts") or []:
        if any(_match(m, scheme, host, path) for m in h.get("match") or []):
            return h
    return pol.get("unknown") or {"kind": "unknown"}


def _env_mb(name: str, bad: List[str]) -> Optional[float]:
    v = os.environ.get(name, "").strip()
    if not v:
        return None
    try:
        f = float(v)
    except ValueError:
        bad.append("%s=%r (숫자 아님 — 무시)" % (name, v))
        return None
    return _num(f, name, bad)


def limits(url: Optional[str], root: Optional[Path] = None) -> Dict:
    """→ {kind, warn, block (바이트 · None=미확인), verified, source, path_limits, override, invalid, host}"""
    pol = load_policy(root)
    bad = pol["invalid"]
    h = host_rule(url, pol)
    w, b = h.get("file_warn_mb"), h.get("file_block_mb")
    ew, eb = _env_mb("ORCH_VCS_FILE_WARN_MB", bad), _env_mb("ORCH_VCS_FILE_BLOCK_MB", bad)
    fw = ew if ew is not None else w
    fb = eb if eb is not None else b
    return {
        "kind": h.get("kind", "unknown"),
        "host": parse_remote(url)[1],
        "warn": int(fw * MIB) if fw else None,
        "block": int(fb * MIB) if fb else None,
        "verified": bool(h.get("verified")) and ew is None and eb is None,
        "source": h.get("source") or h.get("why") or "",
        "path_limits": h.get("path_limits") or [],
        "override": [n for n, v in (("ORCH_VCS_FILE_WARN_MB", ew), ("ORCH_VCS_FILE_BLOCK_MB", eb)) if v is not None],
        "invalid": list(bad),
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


def svn_url(root: Path) -> Optional[str]:
    try:
        r = subprocess.run(["svn", "info", "--show-item", "url", str(root)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    return (r.stdout.strip() or None) if r.returncode == 0 else None


def _blob_sizes(root: Path, shas: Iterable[str]) -> Optional[Dict[str, Optional[int]]]:
    """→ {sha: 크기 | None(객체 없음)} · blob 아닌 객체(트리·커밋)는 빠짐 · git 실행 실패 = None."""
    shas = [s for s in dict.fromkeys(shas) if s and s != _ZERO]
    if not shas:
        return {}
    out = _git(root, "cat-file", "--batch-check=%(objectname) %(objecttype) %(objectsize)", inp="\n".join(shas) + "\n")
    if out is None:
        return None
    res: Dict[str, Optional[int]] = {}
    for line in out.splitlines():
        p = line.split()
        if len(p) == 3 and p[1] == "blob":
            res[p[0]] = int(p[2])
        elif len(p) == 2 and p[1] == "missing":
            res[p[0]] = None
    return res


def staged_items(root: Path) -> Optional[List[Tuple[str, Optional[int]]]]:
    """스테이징된 추가·수정 파일 → [(경로, blob 크기 | None=미측정)] (삭제·하위 모듈 제외)."""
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
        if len(f) >= 4 and f[1] != _GITLINK:
            pairs.append((path, f[3]))
    sizes = _blob_sizes(root, (s for _, s in pairs))
    if sizes is None:
        return None
    return [(p, sizes.get(s)) for p, s in pairs]


def _remote_tips(root: Path, target: Optional[str]) -> Optional[List[str]]:
    """대상 원격에 **지금 실제로 있는** ref 끝 중 로컬에 있는 커밋 (8397fe4c: 로컬 추적 ref 는 원격 브랜치 삭제·rewind·
    URL 변경 뒤에도 남아, 원격에 없는 커밋을 «이미 있음» 으로 빼 검사가 누락될 수 있었다).
    조회 실패 = None (호출부는 제외 없이 전부 = 보수적) · 원격이 비었으면 []."""
    if not target:
        return None
    try:
        if str(Path(__file__).resolve().parent) not in sys.path:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
        from runner import run_tree      # 응답 없는 원격이면 손자(git-remote-http)가 출력 통로를 쥐어 시간 제한이 듣지 않는다 → 나무째 종료하는 공용 헬퍼 (12-29 a56dc4a2)
        r = run_tree(["git", "-C", str(root), "ls-remote", "--", target], int(os.environ.get("ORCH_VCS_LSREMOTE_TIMEOUT", "30")),
                     env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.SubprocessError, ValueError, ImportError):
        return None
    if r.returncode != 0:
        return None
    shas = sorted({ln.split()[0] for ln in r.stdout.splitlines() if ln.strip() and len(ln.split()[0]) >= 40})
    if not shas:
        return []
    chk = _git(root, "cat-file", "--batch-check=%(objectname) %(objecttype)", inp="\n".join(shas) + "\n")
    if chk is None:
        return None
    return [ln.split()[0] for ln in chk.splitlines() if ln.endswith(" commit")]


def push_items(root: Path, updates: Iterable[Tuple[str, str]], remote: Optional[str] = None,
               url: Optional[str] = None) -> Optional[List[Tuple[str, Optional[int]]]]:
    """pre-push (local_sha, remote_sha) 들 → 대상 원격에 없는 커밋이 담은 blob [(경로, 크기 | None)].
    원격 끝을 로컬이 알면 그 커밋 기준 · 모르면(새 브랜치·남이 먼저 push) 대상 원격을 **지금** 조회(ls-remote · push URL 우선)한
    끝 중 로컬에 있는 커밋 기준 · 조회 실패면 제외 없이 전부 = 보수적 후보 (오래된 추적 ref·다른 원격 객체를 빼지 않는다).
    같은 blob 이 여러 경로에 있으면 경로마다 따로 (경로별 한도 · workflow 이름 바뀜 누락 방지)."""
    items: Dict[Tuple[str, str], Optional[int]] = {}
    tips: Optional[List[str]] = None
    asked = False
    for local, rsha in updates:
        if not local or local == _ZERO:
            continue                                     # 브랜치 삭제 push
        known = bool(rsha) and rsha != _ZERO and _git(root, "cat-file", "-e", rsha + "^{commit}") is not None
        if known:
            rng = [local, "--not", rsha]
        else:
            if not asked:
                tips, asked = _remote_tips(root, url or remote), True
            rng = [local, "--not", *tips] if tips else [local]
        # 커밋마다 바뀐 경로 전부 (-z = 줄바꿈·특수 문자 이름 안전 · 같은 blob 이 다른 경로에 새로 생겨도 경로별로 잡힘 ·
        #   rev-list --objects 는 같은 blob 을 한 번만 내서 경로 한도를 놓쳤다) · 병합은 부모마다(-m) = 보수적
        out = _git(root, "log", "--raw", "-z", "--no-abbrev", "--no-renames", "--diff-filter=ACMRT", "-m", "--root",
                   "--format=", *rng)
        if out is None:
            return None
        objs = []
        toks = out.split("\0")
        i = 0
        while i < len(toks):
            t = toks[i].lstrip("\n")
            if t.startswith(":") and i + 1 < len(toks):
                f = t.split()
                if len(f) >= 4 and f[1] != _GITLINK:
                    objs.append((f[3], toks[i + 1]))
                i += 2
            else:
                i += 1
        sizes = _blob_sizes(root, (s for s, _ in objs))
        if sizes is None:
            return None
        for sha, path in objs:
            if sha in sizes:
                items[(sha, path)] = sizes[sha]
    return [(p, s) for (_, p), s in items.items()]


def evaluate(items: List[Tuple[str, Optional[int]]], lim: Dict) -> Dict:
    blocked, warned, unknown = [], [], []
    for path, size in items:
        p = path.replace("\\", "/")
        if size is None:
            unknown.append(p)
            continue
        hit = False
        for pl in lim.get("path_limits") or []:
            kb = pl.get("block_kb")
            if kb and fnmatch.fnmatch(p, pl.get("glob", "")) and size > kb * 1024:
                blocked.append((p, size, "%s KB 초과 — %s" % (int(kb) if float(kb).is_integer() else kb, pl.get("why", ""))))
                hit = True
        if hit:
            continue
        if lim.get("block") and size > lim["block"]:
            blocked.append((p, size, "%s 차단 한도 %.0f MiB 초과" % (lim["kind"], lim["block"] / MIB)))
        elif lim.get("warn") and size > lim["warn"]:
            warned.append((p, size, "%s 경고 한도 %.0f MiB 초과" % (lim["kind"], lim["warn"] / MIB)))
    return {"blocked": blocked, "warned": warned, "unknown": unknown, "checked": len(items)}


def report(res: Dict, lim: Dict, what: str) -> str:
    lines = []
    for tag, rows in (("[X] 차단", res["blocked"]), ("[!] 경고", res["warned"])):
        for p, s, why in rows:
            lines.append("%s %s — %.1f MiB (%s)" % (tag, p, s / MIB, why))
    for p in res.get("unknown") or []:
        lines.append("[?] 미측정 %s — git 객체를 찾지 못해 크기 확인 못 함 (통과로 보지 않음)" % p)
    if res["blocked"]:
        lines.append("  → Git LFS 로 옮기거나(git lfs track \"<패턴>\" 후 다시 add) 파일을 나누거나 저장소에서 빼세요 · "
                     "서버 한도가 다르면 .claude/config/vcs-limits.local.json 또는 ORCH_VCS_FILE_BLOCK_MB")
    if lim.get("block") is None and res["checked"]:
        lines.append("[i] %s 원격의 차단 한도 미확인 — 차단하지 않음 (경고 기준만 · 서버 값을 알면 vcs-limits.local.json 에)" % lim["kind"])
    if lim.get("override"):
        lines.append("[i] 환경 변수 한도 적용: %s" % ", ".join(lim["override"]))
    for b in lim.get("invalid") or []:
        lines.append("[i] 잘못된 한도 설정 무시: %s" % b)
    if lines:
        lines.insert(0, "[용량 검사 · %s] %s 파일 %d개" % (lim["kind"], what, res["checked"]))
    return "\n".join(lines)


def _rc(res: Dict) -> int:
    return 1 if res["blocked"] else (2 if res.get("unknown") else 0)


def check_files(root: Path, rels: Iterable[str], url: Optional[str] = None) -> Tuple[int, str]:
    """디스크 파일 크기 검사 (svn 커밋 훅 공용) → (0 통과·1 차단·2 미측정 포함, 안내문).
    url 을 안 주면 작업본의 실제 서버 URL(svn info) · 그것도 모르면 svn 규칙으로 보고 «URL 미확인» 을 적는다."""
    note = ""
    if url is None:
        url = svn_url(Path(root))
        if url is None:
            url, note = "svn://", "[i] svn 서버 URL 확인 실패 — svn 기본 규칙 적용 (서버별 한도 미적용)"
    items: List[Tuple[str, Optional[int]]] = []
    for rel in rels:
        fp = Path(rel) if Path(rel).is_absolute() else Path(root) / rel
        try:
            if fp.is_dir() or not fp.exists():
                continue                                  # 폴더·삭제 예정 = 올라가는 파일 아님
            items.append((rel, fp.stat().st_size))
        except OSError:
            items.append((rel, None))
    lim = limits(url, root)
    res = evaluate(items, lim)
    msg = report(res, lim, "svn 커밋")
    if note and (msg or items):
        msg = (msg + "\n" if msg else "") + note
    return _rc(res), msg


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
        remote = argv[1] if len(argv) > 1 else None
        url = argv[2] if len(argv) > 2 else remote_url(root, remote)
        ups = []
        for line in sys.stdin.read().splitlines():
            f = line.split()
            if len(f) == 4:
                ups.append((f[1], f[3]))
        lim, items, what = limits(url, root), push_items(root, ups, remote, url), "push"
    elif cmd == "files":
        rc, msg = check_files(root, argv[1:])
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
    return _rc(res)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
