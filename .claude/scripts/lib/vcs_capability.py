"""형상관리 capability 탐지 — 대상 PC·프로젝트는 Git만 · SVN만 · 둘 다 · 둘 다 없음일 수 있다 (R375 88차 · 사용자 지시).

계약 (최소):
  detect(path)               → 어떤 형상관리가 이 경로를 관리하나 + 도구 실행 가능 여부 + 판정 근거
  owner(path, file)          → 그 파일을 관리하는 쪽 (중첩·동일 경로 복수 관리면 가장 가까운 루트 · 같은 깊이 둘이면 ambiguous)
  wc_identity(det)           → 버전 증거 식별 (git = HEAD SHA · svn = 저장소 UUID + 리비전 + 경로 · 없음 = None)
  manifest(root, files)      → 파일 내용 증거 (경로: sha256 앞 16) — 형상관리 없는 곳의 증거 유형

kind:
  "git" · "svn" · "git+svn"(둘 다) · "none"(확인된 무형상관리: 루트까지 올라가며 표식 없음)
  "unknown"(탐지 실패: 권한 거부·경로 없음 등 — none 과 구분)
도구: 표식이 있어도 실행 파일이 없거나 실행 실패면 tool_ok=False → 상태·변경 조회는 UNKNOWN (설치·init·checkout 강제 X).
읽기 전용: 이 모듈은 대상 저장소에 쓰지 않는다 (commit/update/push/checkout 없음 · svn 은 로컬 조회만 · 네트워크 X).
단일 전역 provider·PC 이름·프로젝트 이름·OS 이름 하드코딩 없음 — 표식 표와 PATH 로만 판정.
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

# 표식 표 (종류 추가 = 한 줄) — (표식 이름, 종류, 도구 실행 파일)
MARKERS = ((".git", "git", "git"), (".svn", "svn", "svn"))
TIMEOUT = float(os.environ.get("VCS_CAP_TIMEOUT", "10"))  # 3초는 부하 때 svn 첫 실행이 넘겨 «도구 없음» 오판 (회귀 게이트 실측 2026-12-04)


def _run(args: List[str], cwd: str, timeout: Optional[float] = None) -> Optional[str]:
    # 2026-12-04 회귀 게이트 실측: 전체 시험 직후 PC 가 바쁠 때 svn 한 번이 10초를 넘겨 «결과 없음» = «도구 없음» 으로 오판 →
    #   시간 초과는 «느림» 이지 «없음» 이 아니다: 그때만 시간을 3배로 한 번 더 (실행 불가·오류 종료는 재시도 없이 즉시 None)
    t = TIMEOUT if timeout is None else timeout
    for limit in (t, t * 3):
        try:
            r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=limit, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            continue
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout if r.returncode == 0 else None
    return None


def detect(path) -> Dict:
    """path 에서 위로 올라가며 표식을 찾는다 — 종류별 가장 가까운 루트 · 도구 실행 가능 여부 · 근거."""
    p = Path(path)
    out: Dict = {"path": str(p), "kind": "unknown", "roots": {}, "tools": {}, "tool_ok": {}, "reasons": []}
    try:
        cur = p.resolve()
        if not cur.exists():
            out["reasons"].append("경로 없음")
            return out
        if cur.is_file():
            cur = cur.parent
    except OSError as e:
        out["reasons"].append("경로 확인 실패: %s" % e.__class__.__name__)
        return out
    denied = False
    while True:
        for mark, kind, _tool in MARKERS:
            if kind in out["roots"]:
                continue
            try:
                if (cur / mark).exists():          # .git 은 폴더(일반)·파일(worktree·submodule) 둘 다
                    out["roots"][kind] = str(cur)
            except PermissionError:
                denied = True
        if cur.parent == cur:
            break
        cur = cur.parent
    for _mark, kind, tool in MARKERS:
        if kind in out["roots"]:
            exe = shutil.which(tool)
            out["tools"][kind] = exe
            ok = bool(exe) and _run([exe, "--version"], out["roots"][kind]) is not None
            out["tool_ok"][kind] = ok
            if not ok:
                out["reasons"].append("%s 표식은 있으나 도구 %s" % (kind, "실행 실패" if exe else "없음"))
    kinds = [k for _m, k, _t in MARKERS if k in out["roots"]]
    if kinds:
        out["kind"] = "+".join(kinds)
    elif denied:
        out["kind"] = "unknown"
        out["reasons"].append("상위 폴더 권한 거부 — 형상관리 여부 미확인")
    else:
        out["kind"] = "none"
    return out


def owner(det: Dict, file) -> Optional[str]:
    """파일을 관리하는 종류 — 파일을 포함하는 루트 중 가장 깊은(가까운) 것 · 같은 깊이 둘 = 'ambiguous' · 없음 = None."""
    try:
        f = Path(file).resolve()
    except OSError:
        return None
    cands = []
    for kind, root in det.get("roots", {}).items():
        try:
            f.relative_to(Path(root))
        except ValueError:
            continue
        cands.append((len(Path(root).parts), kind))
    if not cands:
        return None
    cands.sort(reverse=True)
    if len(cands) > 1 and cands[0][0] == cands[1][0]:
        return "ambiguous"
    return cands[0][1]


def wc_identity(det: Dict, kind: str) -> Optional[Dict]:
    """버전 증거 식별 — 종류마다 다른 증거 유형으로 (섞지 않음). 도구 실패 = None."""
    root = det.get("roots", {}).get(kind)
    if not root or not det.get("tool_ok", {}).get(kind):
        return None
    exe = det["tools"][kind]
    if kind == "git":
        sha = _run([exe, "rev-parse", "HEAD"], root)
        return {"type": "git", "head": sha.strip()} if sha else None
    if kind == "svn":
        uuid = _run([exe, "info", "--show-item", "repos-uuid", "--non-interactive"], root)
        rev = _run([exe, "info", "--show-item", "revision", "--non-interactive"], root)
        url = _run([exe, "info", "--show-item", "relative-url", "--non-interactive"], root)
        if not (uuid and rev):
            return None
        return {"type": "svn", "uuid": uuid.strip(), "revision": rev.strip(), "path": (url or "").strip()}
    return None


def svn_modified(det: Dict) -> Optional[List[str]]:
    """SVN 작업본의 수정·추가·교체 파일 (로컬 조회만 · 루트 기준 '/' 경로). 도구 없음·실패 = None (빈 목록과 구분)."""
    root = det.get("roots", {}).get("svn")
    if not root or not det.get("tool_ok", {}).get("svn"):
        return None
    out = _run([det["tools"]["svn"], "status", "-q", "--non-interactive"], root)
    if out is None:
        return None
    files = []
    for ln in out.splitlines():
        if len(ln) > 8 and ln[0] in "MAR":
            files.append(ln[8:].strip().replace("\\", "/"))
    return files


def manifest(root, files, max_bytes: int = 8 * 1024 * 1024) -> Dict[str, str]:
    """파일 내용 증거 — {저장소/루트 상대 경로: sha256 앞 16} (읽기 실패 '' · 상한 초과 'skip:size'). audit_file_write._sha16 과 같은 계산."""
    out = {}
    for rel in files:
        fp = Path(root) / rel
        try:
            if fp.stat().st_size > max_bytes:
                out[rel] = "skip:size"
                continue
            out[rel] = hashlib.sha256(fp.read_bytes()).hexdigest()[:16]
        except OSError:
            out[rel] = ""
    return out
