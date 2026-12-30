"""형상관리 capability 탐지 — 대상 PC·프로젝트는 Git만 · SVN만 · 둘 다 · 둘 다 없음일 수 있다 (R375 88차 · 사용자 지시).

계약 (최소):
  detect(path)               → 어떤 형상관리가 이 경로를 관리하나 + 도구 실행 가능 여부 + 판정 근거
  owner(path, file)          → 그 파일을 관리하는 쪽 (중첩·동일 경로 복수 관리면 가장 가까운 루트 · 같은 깊이 둘이면 ambiguous)
  wc_identity(det)           → 버전 증거 식별 (git = HEAD SHA · svn = 저장소 UUID + 리비전 + 경로 · 없음 = None)
  changes(root)              → 커밋 안 된 변경 목록 + known(목록을 아는가)·complete(빠짐없는가) · «모름» 을 «변경 0» 으로 읽지 않게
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
try:
    from . import orch_names as _orch_names
except ImportError:
    import os as _os_on, sys as _sys_on
    _sys_on.path.insert(0, _os_on.path.dirname(_os_on.path.abspath(__file__)))
    try:
      import orch_names as _orch_names
    except ImportError:  # 단독 사본(orch_names.py 없이 복사) — 정본 lib/orch_names 와 같은 값 (R375 1c068c37)
      class _orch_names:
        @staticmethod
        def state_db_filename():
          return "orca.db"
        @staticmethod
        def state_db_path(root):
          from pathlib import Path as _P
          return _P(root) / ".claude" / "state" / _orch_names.state_db_filename()

# 표식 표 (종류 추가 = 한 줄) — (표식 이름, 종류, 도구 실행 파일)
MARKERS = ((".git", "git", "git"), (".svn", "svn", "svn"))
TIMEOUT = float(os.environ.get("VCS_CAP_TIMEOUT", "10"))  # 3초는 부하 때 svn 첫 실행이 넘겨 «도구 없음» 오판 (회귀 게이트 실측 2026-12-04)


def _run(args: List[str], cwd: str, timeout: Optional[float] = None, meta: Optional[Dict] = None) -> Optional[str]:
    # 2026-12-04 회귀 게이트 실측: 전체 시험 직후 PC 가 바쁠 때 svn 한 번이 10초를 넘겨 «결과 없음» = «도구 없음» 으로 오판 →
    #   시간 초과는 «느림» 이지 «없음» 이 아니다: 그때만 시간을 3배로 한 번 더 (실행 불가·오류 종료는 재시도 없이 즉시 None)
    t = TIMEOUT if timeout is None else timeout
    for limit in (t, t * 3):
        try:
            r = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=limit, stdin=subprocess.DEVNULL)
        except subprocess.TimeoutExpired:
            if meta is not None:
                meta["timeouts"] = meta.get("timeouts", 0) + 1     # 6f0a: 재시도로 성공 = degraded (느림 · 없음 아님)
            continue
        except (OSError, subprocess.SubprocessError):
            return None
        return r.stdout if r.returncode == 0 else None
    return None


def _marker_present(p: Path) -> bool:
    """R375 6f0ad2d3 (공식 pathlib 3.14 «Querying file type and status»: exists() 등은 OSError 를 False 로 처리 · 3.14.2 실측):
    존재 확인을 os.stat 으로 직접 — 없음(FileNotFoundError·NotADirectoryError)만 False · 권한 거부·그 밖의 OS 오류는 그대로 올려
    호출부가 «미관측» 으로 기록 (부재로 단정하지 않음)."""
    try:
        os.stat(p)
    except (FileNotFoundError, NotADirectoryError):
        return False
    return True


def detect(path) -> Dict:
    """path 에서 위로 올라가며 표식을 찾는다 — 종류별 가장 가까운 루트 · 도구 실행 가능 여부 · 근거."""
    p = Path(path)
    out: Dict = {"path": str(p), "kind": "unknown", "roots": {}, "tools": {}, "tool_ok": {}, "reasons": [], "observed_at": _now()}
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
    unobserved: List[str] = []                     # 6f0ad2d3: 권한 거부·OS 오류로 못 본 표식 (발견과 함께 보존)
    while True:
        for mark, kind, _tool in MARKERS:
            if kind in out["roots"]:
                continue
            try:
                if _marker_present(cur / mark):    # .git 은 폴더(일반)·파일(worktree·submodule) 둘 다
                    out["roots"][kind] = str(cur)
            except OSError as e:                   # 종전 exists()+except PermissionError = 3.14 에서 실행 안 되는 분기 → none 오판
                unobserved.append("%s (%s)" % (cur / mark, e.__class__.__name__))
        if cur.parent == cur:
            break
        cur = cur.parent
    for _mark, kind, tool in MARKERS:
        if kind in out["roots"]:
            exe = shutil.which(tool)
            out["tools"][kind] = exe
            meta: Dict = {}
            ok = bool(exe) and _run([exe, "--version"], out["roots"][kind], meta=meta) is not None
            out["tool_ok"][kind] = ok
            out.setdefault("caps", {})[kind] = _cap(kind, exe, ok, meta)
            if not ok:
                out["reasons"].append("%s 표식은 있으나 도구 %s" % (kind, "실행 실패" if exe else "없음"))
    kinds = [k for _m, k, _t in MARKERS if k in out["roots"]]
    if unobserved:
        out["unobserved"] = unobserved[:20]
    if kinds:
        out["kind"] = "+".join(kinds)
        if unobserved:
            out["reasons"].append("일부 미관측 — 권한 거부 등으로 못 본 표식 %d개 (발견한 종류 외 형상관리 여부 미확인)" % len(unobserved))
    elif unobserved:
        out["kind"] = "unknown"
        out["reasons"].append("상위 폴더 권한 거부 — 형상관리 여부 미확인")
    else:
        out["kind"] = "none"
    # 6f0ad2d3: 사용자 기대 설정 검사를 none·unknown 에도 (종전 = 표식이 하나라도 있을 때만 호출)
    mis = _setting_mismatch(kinds, out.get("caps", {}), bool(unobserved))
    if mis:
        out["setting_mismatch"] = mis
    return out


def _now() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _csv_env(name: str) -> List[str]:
    return [x.strip().lower() for x in os.environ.get(name, "").split(",") if x.strip()]


def _cap(kind: str, exe: Optional[str], ok: bool, meta: Dict) -> Dict:
    """R375 6f0ad2d3: 종류별 capability — 상태(available·degraded·unavailable) · 관측 시각 · 축 분리.
    local_read = 실행 확인 결과 · remote_write = 이 모듈은 원격에 쓰지도 조회하지도 않음 → 항상 unknown(미관측 · 추측 X) ·
    user_allowed = 사용자 설정 ORCH_VCS_DENY(쉼표 목록)에 있으면 denied · 없으면 «설정 없음 = 기본 허용» (사용 가능과 별개 축)."""
    if not exe:
        state, why = "unavailable", "도구 없음(PATH)"
    elif not ok:
        state, why = "unavailable", "도구 실행 실패"
    elif meta.get("timeouts"):
        state, why = "degraded", "시간 초과 %d회 뒤 재시도 성공 (느림)" % meta["timeouts"]
    else:
        state, why = "available", "도구 실행 확인(--version)"
    denied = kind in _csv_env("ORCH_VCS_DENY")
    return {"state": state, "reason": why, "observed_at": _now(), "local_read": state,
            # 6f0ad2d3 (46d2b9f6 subprocess·git-status 원문 대조): local_read 는 도구 실행 가능(--version)까지만 — 저장소 실제 조회는
            #   changes()·wc_identity()·svn_modified() 가 따로 하고 실패 = None(UNKNOWN) · 이 값을 «조회 성공» 으로 쓰지 않음
            "local_read_basis": "도구 실행 확인(--version)만 · 저장소 실제 조회 아님",
            "remote_write": {"state": "unknown", "reason": "미관측 — 원격 쓰기·권한은 이 탐지에서 시도·조회하지 않음"},
            "user_allowed": {"state": "denied" if denied else "allowed",
                             "reason": "ORCH_VCS_DENY 설정" if denied else "설정 없음 = 기본 허용"}}


def _setting_mismatch(kinds: List[str], caps: Dict, unobserved: bool = False) -> List[str]:
    """사용자 명시 설정 ORCH_VCS_EXPECT(쉼표 목록: 이 경로에 있어야 할 형상관리)와 실제 capability 대조 → 불일치 이유 목록.
    unobserved = 권한 거부 등으로 못 본 표식이 있음 → 기대한 종류를 못 찾아도 «표식 없음» 이 아니라 «미관측» (6f0ad2d3)."""
    out = []
    for k in _csv_env("ORCH_VCS_EXPECT"):
        if k not in kinds:
            out.append("%s 기대(설정) — %s" % (k, "미관측(권한 거부 · 부재 단정 X)" if unobserved else "표식 없음"))
        elif (caps.get(k) or {}).get("state") not in ("available", "degraded"):
            out.append("%s 기대(설정) — %s" % (k, (caps.get(k) or {}).get("reason", "상태 미확인")))
    for k in kinds:
        if k in _csv_env("ORCH_VCS_DENY"):
            out.append("%s 사용 중인 경로이나 사용자 설정이 거부(ORCH_VCS_DENY)" % k)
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


def _svn_incomplete(exe: str, root: str) -> Optional[bool]:
    """update 가 전송 중 끊겨 «받다 만» 폴더가 있는가 (로컬 조회만) · 조회·해석 실패 = None (모름)."""
    import xml.etree.ElementTree as ET
    out = _run([exe, "status", "-q", "--xml", "--non-interactive"], root)
    if out is None:
        return None
    try:
        return any(x.get("item") == "incomplete" for x in ET.fromstring(out).iter("wc-status"))
    except ET.ParseError:
        return None


def wc_identity(det: Dict, kind: str) -> Optional[Dict]:
    """버전 증거 식별 — 종류마다 다른 증거 유형으로 (섞지 않음). 도구 실패 = None.
    svn 의 complete: True = 그 리비전을 다 받음 · False = update 가 끊겨 일부가 없음(리비전 번호만으로 완전한 판이라 말할 수 없음) · None = 모름."""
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
        return {"type": "svn", "uuid": uuid.strip(), "revision": rev.strip(), "path": (url or "").strip(),
                "complete": None if (inc := _svn_incomplete(exe, root)) is None else not inc}
    return None


def svn_modified(det: Dict, uncommitted: bool = False) -> Optional[List[str]]:
    """SVN 작업본의 수정·추가·교체 파일 (로컬 조회만 · 루트 기준 '/' 경로). 도구 없음·실패 = None (빈 목록과 구분).
    uncommitted=True: 삭제·사라짐·충돌·속성 변경까지 = «커밋하지 않은 것» 전부 (추적하지 않는 새 파일은 git 판정과 같이 제외)."""
    root = det.get("roots", {}).get("svn")
    if not root or not det.get("tool_ok", {}).get("svn"):
        return None
    import xml.etree.ElementTree as ET
    out = _run([det["tools"]["svn"], "status", "-q", "--xml", "--non-interactive"], root)   # 일반 출력은 콘솔 코드페이지라 한글 이름이 깨진다
    if out is None:
        return None
    try:
        entries = list(ET.fromstring(out).iter("entry"))
    except ET.ParseError:
        return None
    items = ("modified", "added", "replaced") + (("deleted", "missing", "conflicted", "obstructed", "incomplete") if uncommitted else ())
    return [e.get("path", "").replace("\\", "/") for e in entries
            if any(s.get("item") in items or uncommitted and (s.get("props") in ("modified", "conflicted") or s.get("tree-conflicted") == "true")
                   for s in e.findall("wc-status"))]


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


# ── «무엇이 바뀌었나» 공통 답 (R375 환경 묶음 · 2026-12-11) ─────────────────────────────────────
#   종전: 소비자마다 git 에 직접 묻고 실패를 «변경 0» 으로 읽어, git 없는 대상에서 검사 0건이 통과로 보였다.
#   known=False  → 목록을 모름 (빈 목록을 «변경 없음» 으로 읽지 말 것)
#   complete=False → 아는 범위만 (형상관리 없음 = 편집 도구 기록 기준 · 셸·외부 편집은 빠질 수 있음)
SKIP_DIRS = {".git", ".svn", "node_modules", "__pycache__", ".venv", "venv"}
RUNTIME_DIRS = tuple(".claude/%s/" % d for d in ("state", "logs", "backups", "context-cache"))   # 실행 기록 = 사용자 변경 아님
EXPAND_MAX = 5000


def _rel(root: Path, p) -> Optional[str]:
    try:
        return Path(p).resolve().relative_to(root).as_posix()
    except (OSError, ValueError):
        return None


def _own_repo(p: Path) -> bool:
    """폴더 자체가 다른 저장소의 루트인가 (표식 확인 실패 = 아님으로 보고 펼침 — 변경을 숨기지 않는 쪽)."""
    try:
        return any(_marker_present(p / m) for m, _k, _t in MARKERS)
    except OSError:
        return False


def _expand(root: Path, rel: str, out: List[str]) -> bool:
    """통째로 새 폴더면 안의 파일로 펼침 · 상한을 넘으면 False (목록이 완전하지 않음).
    a56dc4a2 (12-17 실측): SVN 작업본 안에 따로 둔 git 저장소의 파일이 바깥 프로젝트의 변경으로 섞였다 →
    안쪽 저장소는 git status 와 같게 폴더 이름만 남기고 펼치지 않는다 (그 파일의 주인은 안쪽 저장소 · owner 계약).
    12-17 30798f94 F2: svn 이 «.claude/state» 폴더 자체를 새 항목으로 주면 하위 폴더 거르기를 지나쳐 실행 기록이 변경으로 섞였다 → 시작 폴더도 거른다."""
    p = root / rel
    if (rel.rstrip("/") + "/").startswith(RUNTIME_DIRS) and p.is_dir():
        return True
    if not p.is_dir():
        out.append(rel)
        return True
    for base, dirs, names in os.walk(p):
        at = Path(base).relative_to(root).as_posix()
        if _own_repo(Path(base)):
            dirs[:] = []
            out.append(at)
            continue
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and "%s/%s/" % (at, d) not in RUNTIME_DIRS]
        for n in names:
            if len(out) >= EXPAND_MAX:
                return False
            out.append("%s/%s" % (at, n))
    return True


def _drop_kit_copies(root: Path, files: List[str]) -> List[str]:
    """SVN 에 안 올린 kit 사본은 사용자 변경이 아님 — 전파 기록(kit-merge-manifest.json · md5)과 내용이 같은 것만 뺀다 (고친 사본은 남음)."""
    import json
    try:
        man = json.loads((root / ".claude" / "state" / "kit-merge-manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return files
    out = []
    for f in files:
        try:
            if isinstance(man.get(f), str) and hashlib.md5((root / f).read_bytes().replace(b"\r\n", b"\n")).hexdigest() == man[f]:
                continue
        except OSError:
            pass
        out.append(f)
    return out


def _git_changes(exe: str, root: Path, files: Optional[List[str]]) -> Optional[List[str]]:
    top = _run([exe, "rev-parse", "--show-toplevel"], str(root))
    out = _run([exe, "--no-optional-locks", "status", "--porcelain=v1", "-z", "--untracked-files=all", "--",
                *(files or ["."])], str(root))
    if top is None or out is None:
        return None
    parts, res, i = out.split("\0"), [], 0
    while i < len(parts):
        e = parts[i]
        i += 1
        if len(e) < 4:
            continue
        if e[0] in "RC":                                   # 이름 변경: 다음 칸이 옛 이름
            i += 1
        rel = _rel(root, Path(top.strip()) / e[3:])
        if rel:
            res.append(rel)
    return res


def _svn_changes(exe: str, root: Path, files: Optional[List[str]]) -> Optional[tuple]:
    """(목록, 완전 여부, 미완성 작업본 여부) — XML 출력이라 한글 이름이 콘솔 코드페이지와 무관."""
    import xml.etree.ElementTree as ET
    out = _run([exe, "status", "--xml", "--non-interactive", *(files or ["."])], str(root))
    if out is None:
        return None
    try:
        tree = ET.fromstring(out)
    except ET.ParseError:
        return None
    res, full, partial = [], True, False
    for e in tree.iter("entry"):
        st = e.find("wc-status")
        if st is None:
            continue
        item = st.get("item")
        partial = partial or item == "incomplete"
        if item in ("modified", "added", "replaced", "conflicted", "deleted", "missing", "unversioned", "obstructed") \
                or st.get("props") in ("modified", "conflicted"):
            rel = _rel(root, root / e.get("path", ""))
            if rel and rel != ".":
                full = _expand(root, rel, res) and full
    return _drop_kit_copies(root, res), full, partial


def audited_files(root, since: Optional[str] = None) -> Optional[List[str]]:
    """편집 도구 기록(orca.db file_audit)에 있는 이 폴더 안 파일 · since 는 UTC 'YYYY-MM-DD HH:MM:SS' · 기록 없음·오류 = None."""
    import sqlite3
    root = Path(root).resolve()
    db = _orch_names.state_db_path(root)
    if not db.is_file():
        return None
    try:
        c = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True, timeout=3)
        try:
            rows = c.execute("SELECT DISTINCT path FROM file_audit WHERE ts >= ?", (since or "",)).fetchall()
        finally:
            c.close()
    except sqlite3.Error:
        return None
    return sorted({r for r in (_rel(root, root / p) for (p,) in rows if p) if r})


def last_edit_at(root, session: str, rel: str) -> Optional[str]:
    """그 세션이 그 파일을 편집 도구로 마지막에 고친 시각 (UTC ISO) · 없거나 못 읽으면 None — 후보 착수의 실제 heartbeat (e76cb853)."""
    import sqlite3
    root = Path(root).resolve()
    if not session or not rel:
        return None
    try:
        c = sqlite3.connect("file:%s?mode=ro" % _orch_names.state_db_path(root).as_posix(), uri=True, timeout=1)
        try:
            # 파일별 최신 시각을 먼저 고른 뒤 비교 — 최근 N행으로 자르면 다른 파일 편집이 많을 때 놓친다 (2f8b24c0)
            rows = c.execute("SELECT MAX(ts), path FROM file_audit WHERE substr(session_id, 1, 36) = ? GROUP BY path",
                             (session[:36],)).fetchall()
        finally:
            c.close()
    except sqlite3.Error:
        return None
    ts = max((t for t, p in rows if t and p and _rel(root, root / p) == rel), default=None)
    return "%s+00:00" % str(ts).replace(" ", "T") if ts else None


def changes(root, files: Optional[List[str]] = None, since: Optional[str] = None) -> Dict:
    """root 아래 커밋 안 된 변경 — 관리하는 형상관리 전부에 묻고 합침 (둘 다면 합집합 · 하나라도 실패하면 known=False)."""
    root = Path(root).resolve()
    det = detect(root)
    res: Dict = {"kind": det["kind"], "known": True, "complete": True, "files": [], "source": [],
                 "reasons": list(det["reasons"])}
    got: set = set()
    if det["kind"] == "unknown":
        res.update(known=False, complete=False)
    elif det["kind"] == "none":
        a = audited_files(root, since)
        res["complete"] = False
        if a is None:
            res["known"] = False
            res["reasons"].append("형상관리 없음 · 편집 기록도 없음")
        else:
            want = None if files is None else {_rel(root, root / f) for f in files}
            got |= {f for f in a if want is None or f in want}
            res["source"].append("audit")
            res["reasons"].append("형상관리 없음 — 편집 도구 기록 기준 (셸·외부 편집은 빠질 수 있음)")
    for kind in det["roots"]:
        r = None
        if det["tool_ok"].get(kind):
            fn = _git_changes if kind == "git" else _svn_changes
            r = fn(det["tools"][kind], root, files)
            if kind == "svn" and r is not None:
                r, full, partial = r
                if partial:          # 변경 목록(known·complete)은 맞고, 작업본이 그 리비전을 다 받지 못한 것 — 둘을 섞지 않는다
                    res["wc_complete"] = False
                    res["reasons"].append("svn 작업본이 미완성 (update 가 중간에 끊김) — 리비전 번호를 완전한 판의 증거로 쓰지 말 것 · svn update 로 이어받기")
                if not full:
                    res["complete"] = False
                    res["reasons"].append("새 파일이 %d개를 넘어 목록이 잘림" % EXPAND_MAX)
        if r is None:
            res.update(known=False, complete=False)
            if det["tool_ok"].get(kind):
                res["reasons"].append("%s 변경 조회 실패" % kind)
        else:
            got |= set(r)
            res["source"].append(kind)
    res["files"] = sorted(f for f in got if not SKIP_DIRS & set(f.split("/")))
    return res


def _main(argv: List[str]) -> int:
    """CLI (셸 훅용): changed <root> [-z] → 변경 파일 · 끝 코드 0 = 완전 · 4 = 아는 범위만 · 3 = 모름 (사유는 stderr)."""
    import sys
    if len(argv) < 3 or argv[1] not in ("changed", "kind"):
        print("usage: vcs_capability.py changed <root> [-z] | kind <root>", file=sys.stderr)
        return 2
    if argv[1] == "kind":
        print(detect(argv[2])["kind"])
        return 0
    r = changes(argv[2])
    sep = "\0" if "-z" in argv else "\n"
    sys.stdout.buffer.write("".join(f + sep for f in r["files"]).encode("utf-8", "surrogateescape"))
    if r["reasons"]:
        print("[%s] %s" % (r["kind"], " · ".join(r["reasons"])), file=sys.stderr)
    return 3 if not r["known"] else 0 if r["complete"] else 4


if __name__ == "__main__":
    import sys
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass
    sys.exit(_main(sys.argv))
