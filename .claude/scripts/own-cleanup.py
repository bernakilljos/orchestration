"""자기 작업 산출물 자동 정리 + 불필요한 자기 승인 요청 자동 취소 (2026-11-16 R258).

사용자 지시: "Claude 가 만든 임시 파일·불필요한 승인 요청을 사용자에게 정리하라고 떠넘기지 마라 ·
자동 승인 X · 자기 요청 자동 취소 O · 소유를 확인한 산출물만 삭제 · rm -rf 무조건 실행 X".

정리 대상 (셋 다 «임시 폴더(tempfile.gettempdir()) 안» 이어야 하고 사용 중이 아니어야 한다):
  ① kit 코드가 만드는 이름의 임시 폴더 (KIT_TEMP_PREFIXES · 근거 = kit 안의 mkdtemp(prefix=…) 호출) — 1시간 넘게 안 쓴 것
  ② 끝난 세션의 Claude 작업 폴더 <TEMP>/claude/<프로젝트>/<세션>/scratchpad — 지금 세션과 같은 프로젝트의 다른 세션 · 24시간 넘게 안 쓴 것
  ③ register 로 등록한 산출물 — 10분 넘게 안 쓴 것 (등록 = 생성 시점 추적)
지키는 것: 임시 폴더 밖 · 임시 폴더 자체 · kit·대상 프로젝트 · 링크·정션이 가리키는 곳(링크 자체만 지움) · 지금 세션 작업 폴더.

승인 요청 자동 취소: 대기 중인 게이트 요청 중 «임시 폴더 안만 지우는 명령» (data_loss · 절대 경로가 전부 임시 폴더 안 ·
  홈·프로젝트 변수·명령 치환 없음) 은 이 정리가 대신하므로 취소한다 (approval-gate.withdraw = 대기 → 만료 · 승인 아님).
  그 밖의 요청은 손대지 않고 «남은 승인 요청» 으로 기록만 한다.

사용:
  python own-cleanup.py run [--session <id>] [--dry]     (Stop·SessionEnd 훅 입력 JSON 을 stdin 으로 받아도 됨)
  python own-cleanup.py register <경로> [--session <id>]
결과: .claude/state/own-cleanup.json (마지막 결과) · .claude/logs/own-cleanup.log (1줄씩)
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[2])
STATE = ROOT / ".claude" / "state" / "own-cleanup.json"
REG = ROOT / ".claude" / "state" / "own-artifacts.json"
PROG = ROOT / ".claude" / "state" / "own-cleanup-progress.json"   # 지우기 시작한 끝난 세션 폴더 (예산 초과로 남은 것 이어 지우기)
LOG = ROOT / ".claude" / "logs" / "own-cleanup.log"

# kit 안 mkdtemp(prefix=…) 호출에서 온 이름 (시험 test_kit_prefixes_match_kit_code 가 대조)
KIT_TEMP_PREFIXES = ("r256-kit-", "agd-kit-", "tgt-iso-", "regress-base-", "orca-vertical-",
                     "r325-tpl-")   # 12-25: test_r325 템플릿 저장소 껍데기 (TEMP 1,847개 잔존 · 저장소가 «작업 폴더» 한 단계 아래)
IDLE_PREFIX_SEC = 3600
IDLE_SCRATCH_SEC = 24 * 3600
IDLE_REG_SEC = 600
sys.path.insert(0, str(Path(__file__).resolve().parent / "lib"))
from claude_env import env_num  # noqa: E402

BUDGET_SEC = env_num("OWN_CLEANUP_BUDGET_SEC", 6.0, 0, 600)   # Stop 훅 제한(10초) 안 · 확인·삭제가 함께 쓰는 예산
_PROTECT_ENV = ("CLAUDE_PROJECT_DIR",)


def _temp_root() -> Path:
    return Path(os.path.realpath(tempfile.gettempdir()))


def _real(p) -> Path:
    return Path(os.path.realpath(str(p)))


def _inside(child: Path, parent: Path) -> bool:
    try:
        c, p = os.path.normcase(str(child)), os.path.normcase(str(parent))
        return os.path.commonpath([c, p]) == p and c != p
    except ValueError:
        return False


def _is_link(p: str) -> bool:
    try:
        if os.path.islink(p) or (hasattr(os.path, "isjunction") and os.path.isjunction(p)):
            return True
        # Python 3.11 이하엔 os.path.isjunction 이 없어 Windows 정션이 일반 폴더로 보이고 _entries 가 그 안으로 들어갔다
        #   (2026-11-18 병합 실측 · 3.11.9: islink False · is_dir(nofollow) True · reparse 속성 True). 재분석 지점이면 전부 링크로 본다.
        return bool(getattr(os.lstat(p), "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
    except OSError:
        return False


def _protected() -> list:
    out = [_real(ROOT)]
    for k in _PROTECT_ENV:
        if os.environ.get(k):
            out.append(_real(os.environ[k]))
    return out


def _entries(top: str, errs: list | None = None):
    """(경로, 링크·정션 여부, 폴더 여부) 를 아래에서 위 순서로. 링크·정션 안으로는 절대 들어가지 않는다.
    R258 실측: os.walk(followlinks=False) 는 Windows 정션 안으로 들어가 바깥 원본 파일까지 지웠다 (시험이 잡음).
    R375 4차 검토: 읽기 실패를 조용히 건너뛰면 «안 본 곳» 이 «변경 없음» 이 된다 → errs 에 모아 부르는 쪽이 보존 판정."""
    try:
        with os.scandir(top) as sc:
            it = list(sc)
    except OSError as e:
        if errs is not None:
            errs.append(f"폴더 읽기 실패 ({type(e).__name__}) {top}")
        return
    for e in it:
        link = _is_link(e.path)
        try:
            isdir = (not link) and e.is_dir(follow_symlinks=False)
        except OSError as ex:
            isdir = False
            if errs is not None:
                errs.append(f"폴더 판정 실패 ({type(ex).__name__}) {e.path}")
        if isdir:
            yield from _entries(e.path, errs)
        yield e.path, link, isdir


_WINFI: dict = {}   # Windows ChangeTime 조회 도구 (처음 한 번만 준비)


def _change_time(q: str, st) -> str:
    """내용·메타데이터가 바뀔 때마다 바뀌는 시각 — 같은 크기로 덮어쓰고 mtime 을 되돌려도 달라진다 (R375 6차 검토 P0).
    POSIX = st_ctime_ns (쓰기·utime 때 커널이 갱신) · Windows = ChangeTime (os.stat 의 ctime 은 생성 시각이라 못 씀 ·
    실측 2026-11-26: 덮어쓰기+mtime 복원 후 os.stat 전 필드 동일, ChangeTime 만 다름 · 파일당 약 25µs).
    못 읽으면 매번 다른 값 → 지문 불일치 → 재개하지 않고 보존 (fail-closed)."""
    if os.name != "nt":
        return str(st.st_ctime_ns)
    try:
        if "k" not in _WINFI:
            import ctypes
            import ctypes.wintypes as w
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateFileW.restype = w.HANDLE
            k.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]

            class _FBI(ctypes.Structure):
                _fields_ = [("c", ctypes.c_int64), ("a", ctypes.c_int64), ("wr", ctypes.c_int64),
                            ("ch", ctypes.c_int64), ("attr", w.DWORD)]
            _WINFI.update(k=k, fbi=_FBI, bad=w.HANDLE(-1).value, ct=ctypes)
        k, ct = _WINFI["k"], _WINFI["ct"]
        # FILE_READ_ATTRIBUTES · 공유 읽기/쓰기/삭제 · OPEN_EXISTING · BACKUP_SEMANTICS | OPEN_REPARSE_POINT (링크는 그 자체)
        h = k.CreateFileW(q, 0x80, 7, None, 3, 0x02000000 | 0x00200000, None)
        if h is None or h == _WINFI["bad"]:
            raise OSError
        try:
            b = _WINFI["fbi"]()
            if not k.GetFileInformationByHandleEx(h, 0, ct.byref(b), ct.sizeof(b)):
                raise OSError
            return str(b.ch)
        finally:
            k.CloseHandle(h)
    except (OSError, AttributeError, ValueError):
        return "?" + os.urandom(4).hex()


def _digest(top: str, q: str, st, link: bool) -> str:
    """항목 하나의 식별 지문 — 상대 경로·파일 식별자·크기·수정 시각(ns)·링크 대상.
    R375 5차 검토 P0: 폴더 식별자·mtime 만 보면 «오래된 mtime 을 보존한 복사·이름 바꾸기·링크 대상 변경» 을 놓친다 →
    복사(식별자 바뀜)·이름 바꾸기(경로 바뀜)·링크 변경(대상 바뀜) 모두 지문이 달라진다."""
    import hashlib
    tgt = ""
    if link:
        try:
            tgt = os.readlink(q)
        except OSError:
            tgt = "?"             # 대상 못 읽음 = 지문이 매번 같지 않을 수 있어 보존 쪽으로 기운다
    rel = os.path.relpath(q, top).replace(os.sep, "/")
    raw = f"{rel}|{st.st_ino}|{st.st_size}|{st.st_mtime_ns}|{int(link)}|{tgt}|{_change_time(q, st)}"
    return hashlib.blake2b(raw.encode("utf-8", "surrogatepass"), digest_size=10).hexdigest()


def _newest_mtime(p: Path, errs: list | None = None, deadline: float | None = None, files_only: bool = False,
                  manifest: list | None = None) -> float:
    """폴더 안 가장 최근 수정 시각 (링크·정션은 따라가지 않고 그 자체 시각도 세지 않음) — 사용 중 판정.
    읽기 실패·시간 예산 초과는 errs 에 사유를 넣고 «지금» 을 돌려준다 (확인 못 한 것 = 최근 사용으로 · 보존).
    files_only: 폴더 시각 제외 (지우는 중에는 폴더 시각이 삭제 때문에 바뀐다).
    manifest: 주면 폴더가 아닌 항목(파일·링크) 지문을 모은다 — 같은 순회 1번으로 (R375 5차 검토 · 추가 탐색 없음)."""
    errs = [] if errs is None else errs
    try:
        newest = 0.0 if files_only else os.lstat(p).st_mtime
    except OSError as e:
        errs.append(f"시각 확인 실패 ({type(e).__name__}) {p}")
        return time.time()
    if p.is_dir() and not _is_link(str(p)):
        for q, link, isdir in _entries(str(p), errs):
            if deadline is not None and time.monotonic() > deadline:
                errs.append("시간 예산 소진 (변경 확인 미완료 · 다음 실행)")
                return time.time()
            if isdir and files_only:
                continue
            if link and manifest is None:
                continue
            try:
                st = os.lstat(q)
            except FileNotFoundError:
                continue                  # 확인 사이 사라진 항목 = 잃을 것 없음
            except OSError as e:
                errs.append(f"시각 확인 실패 ({type(e).__name__}) {q}")
                continue
            if manifest is not None and not isdir:
                manifest.append(_digest(str(p), q, st, link))
            if not link:
                newest = max(newest, st.st_mtime)
    return time.time() if errs else newest


def safe_target(p: Path) -> str | None:
    """지워도 되는지 — 안 되면 사유 문자열, 되면 None."""
    tmp = _temp_root()
    rp = _real(p)
    if not _inside(rp, tmp):
        return "임시 폴더 밖"
    for pr in _protected():
        if rp == pr or _inside(pr, rp) or _inside(rp, pr):
            return "보호 대상(프로젝트) 포함·내부"
    return None


def harness_reason(p: Path, session: str = "") -> str | None:
    """등록(명시 대상) 산출물이 Claude 하네스 자기 폴더를 통째로 가리키면 사유 (R375 1265565e · 없으면 None).
    <TEMP>/claude (모든 프로젝트·세션) · <TEMP>/claude/<프로젝트> (모든 세션) · 지금 세션 폴더 통째 · 그 폴더를 품은 상위는 등록·정리 불가.
    지금 세션 작업 폴더 «안» 의 하위 폴더(예: 촬영 run 폴더)는 정상 대상. 실측: 등록만 하면 10분 미사용 판정으로 살아 있는 세션 폴더까지 지워졌다."""
    croot = _real(_temp_root() / "claude")
    rp = _real(p)
    if rp == croot:
        return "하네스 루트 (<임시 폴더>/claude)"
    if _inside(rp, croot) and len(rp.relative_to(croot).parts) <= 1:
        return "하네스 프로젝트 폴더 (모든 세션 포함)"
    if session and croot.is_dir():
        try:
            for proj in croot.iterdir():
                cur = _real(proj / session)
                if cur.is_dir() and (rp == cur or rp == cur / "scratchpad" or _inside(cur, rp)):
                    return "지금 세션 폴더 (통째·작업 폴더 자체·상위 포함)"
        except OSError:
            return "하네스 폴더 확인 실패 (보존)"
    return None


def _session_last_active(sid: str) -> float | None:
    if not sid:
        return None
    """R391 (2026-11-24 디스크 22% 남음 · 끝난 세션 복제본 24.8GB 4일째 남음): 세션이 끝났는지 = 그 세션 대화 기록
    (<설정 폴더>/projects/*/<sid>.jsonl) 의 마지막 수정 시각. 폴더 안 최신 파일 시각은 바깥 도구가 복제본 안 git 객체를
    건드리기만 해도 갱신돼 끝난 세션이 영원히 «사용 중» 이 됐다. 기록을 못 찾으면 None (= 종전 판정)."""
    bases = []
    for env in ("CLAUDE_CONFIG_DIR",):
        if os.environ.get(env):
            bases.append(Path(os.environ[env]))
    bases.append(Path.home() / ".claude")
    best = None
    for b in bases:
        try:
            for f in (b / "projects").glob(f"*/{sid}.jsonl"):
                m = os.lstat(f).st_mtime
                best = m if best is None else max(best, m)
        except OSError:
            continue
    return best


# R375 2차 검토 P0 (2026-11-25): 대화 기록이 오래됐다는 것만으로 끝난 세션이라 단정하면 그 폴더를 아직 쓰는
#   워커·외부 도구·미Push 작업을 지울 수 있다 → 아래 넷 중 하나라도 해당하거나 확인이 불확실하면 보존하고,
#   지우기 직전에 한 번 더 확인한다. (대화 기록 판정은 그대로 — 바깥 도구의 1회 접촉이 영원히 보존시키던 R391 결함 방지)
RECENT_WRITE_SEC = env_num("OWN_CLEANUP_RECENT_WRITE_SEC", 3600, 0, 30 * 86400, int)   # 이 시간 안 파일 변경 = 사용 중
# 12-23 Fable 호출 계약 검증 5: 종전 열림 = ("pending","implemented") 만 → 원장 정본(닫힘 4개 외 전부 열림)과 달라 verified 243건이
#   «열린 요청 없음» 으로 판정됨 · 정본 request-ledger.GATE_PASS_STATUS 와 같은 값 (시험 test_ledger_closed_status_sync 가 대조)
_LEDGER_CLOSED = ("completed", "deferred", "out_of_scope", "invalid_registration")


def _birth(p: Path) -> float:
    st = os.stat(p)
    return getattr(st, "st_birthtime", None) or st.st_ctime


_PROCS: tuple | None = None   # run() 1차 판정 동안만 쓰는 프로세스 목록 (삭제 직전 재확인은 항상 새로 읽음)


def _proc_snapshot() -> tuple:
    import psutil
    nd = object()
    return (psutil.Process().username(),
            list(psutil.process_iter(["pid", "name", "cmdline", "cwd", "username", "create_time", "exe"], ad_value=nd)), nd)


# 12-26 결함 점검 영역0: 작업 위치를 못 읽는 같은 사용자 프로세스(관리자 권한 Taskmgr·TabTip·ctfmon·taskhostw·Defender 도우미)가
#   하나라도 폴더 뒤에 뜨면 전부 보존해 정리가 매번 0건 (17:39 보존 305 · r325-tpl- 실측 1,828개 누적).
# 53차 설계 검증 D1~D4: «셸·도구 목록에 없는 이름이면 제외» 는 폴더 안 실행 파일·이름 위장·svn/robocopy 같은 세션 도구까지 빼 버림
#   → 거꾸로 좁힘: 알려진 OS 구성 요소 이름 + 그 이름의 정해진 OS 폴더 + 대상 폴더 밖일 때만 제외 · 그 밖은 종전처럼 보존.
# 54차 D1·D2: OS 폴더를 앞부분 일치로 보면 사용자가 쓸 수 있는 ProgramData\x·Windows\Temp 의 위장 exe 도 제외됨
#   → 이름마다 실행 파일이 있어야 하는 정확한 상위 폴더(환경 변수 기준) · D3 실행 파일은 실제 경로로 푼 뒤 비교.
# 설정 OWN_CLEANUP_OS_UI (쉼표 구분 · «이름» = System32 바로 아래 구성 요소 추가 · «-이름» = 기본에서 뺌 · .exe 는 떼고 봄)
_OS_UI_DEFAULT = {
    "taskmgr": (("SystemRoot", "System32"),),
    "ctfmon": (("SystemRoot", "System32"),),
    "taskhostw": (("SystemRoot", "System32"),),
    "tabtip": (("CommonProgramFiles", "microsoft shared", "ink"), ("CommonProgramW6432", "microsoft shared", "ink")),
    # Defender 플랫폼은 버전 폴더 아래 (…\Platform\4.18.x\) → 상위의 상위가 Platform
    "defendersessionhelper": (("ProgramData", "Microsoft", "Windows Defender", "Platform", "*"),),
}


# 55차 #3: 설정으로 셸·해석기·세션 도구를 «OS 구성 요소» 로 넣으면 세션이 띄운 프로세스까지 제외된다 → 추가 금지
_OS_UI_DENY = frozenset(("cmd", "powershell", "pwsh", "conhost", "openconsole", "bash", "sh", "wsl", "mintty", "python", "pythonw",
                         "py", "pyw", "node", "git", "ssh", "svn", "robocopy", "xcopy", "msedge", "chrome", "explorer",
                         "code", "claude", "java", "javaw", "dotnet", "msbuild", "rundll32", "wscript", "cscript", "mshta",
                         # 56차 D3: System32 에 있는 셸·파일 도구 (작업 위치를 못 읽어도 폴더를 쓰는 중일 수 있음 · 설정으로 추가 금지)
                         "tar", "curl", "certutil", "findstr", "find", "sort", "more", "where", "forfiles", "icacls", "attrib",
                         "takeown", "fsutil", "expand", "extrac32", "makecab", "compact", "cipher", "bitsadmin", "msiexec",
                         "reg", "regsvr32", "schtasks", "sc", "net", "netsh", "wmic", "wsl", "wslhost", "scp", "sftp",
                         "ftp", "tftp", "replace", "comp", "fc", "diskpart", "mountvol", "subst", "timeout", "choice",
                         "tasklist", "runas", "cmdkey", "pnputil", "dism", "sfc", "wevtutil", "hh", "mmc"))


# 57차 결함 3: 거부 목록은 빠진 이름(esentutl 파일 복사·notepad 편집기·cacls·clip·certreq·print·label)이 생긴다
#   → 설정으로 넣을 수 있는 이름은 폴더를 쓰지 않는 화면·세션 호스트 허용 목록 안에서만 (거부 목록은 이중 안전장치로 유지)
_OS_UI_SYSTEMAPPS = frozenset(("lockapp", "searchhost", "shellexperiencehost", "startmenuexperiencehost", "textinputhost"))
_OS_UI_ALLOW = frozenset(set(_OS_UI_DEFAULT) | {"sihost", "dwm", "runtimebroker", "searchhost", "startmenuexperiencehost",
                                              "textinputhost", "shellexperiencehost", "applicationframehost",
                                              "securityhealthsystray", "lockapp", "smartscreen", "widgets",
                                              "phoneexperiencehost", "fontdrvhost"})


def _os_ui_table() -> dict:
    tab = dict(_OS_UI_DEFAULT)
    for raw in os.environ.get("OWN_CLEANUP_OS_UI", "").split(","):
        x = raw.strip().lower()
        if x.endswith(".exe"):
            x = x[:-4]
        if x.startswith("-"):
            tab.pop(x[1:].strip(), None)
        elif x in _OS_UI_ALLOW and x not in _OS_UI_DENY:
            # 60차 O1: lockapp·searchhost 등은 실제 exe 가 SystemApps\<패키지>\ 아래라 System32 만 인정하면 넣어도 효과 없음
            tab.setdefault(x, (("SystemRoot", "SystemApps", "*"),) if x in _OS_UI_SYSTEMAPPS else (("SystemRoot", "System32"),))
    return tab


def _norm(path: str) -> str:
    # 경로 비교 정본 = lib/paths.real (링크 풀기 + 대소문자 통일 · 직접 normcase·realpath 금지 래칫 test_paths_no_direct_handling)
    import paths as _paths
    return _paths.real(path)


def _os_dir_ok(parent: str, spec: tuple) -> bool:
    env = os.environ.get(spec[0]) or (os.environ.get("windir") if spec[0] == "SystemRoot" else None)
    if not env or not os.path.isabs(env):
        return False                                       # 기준 폴더를 모르거나 상대 경로(55차 #2)면 판정 안 함 (보존 쪽)
    parts = list(spec[1:])
    if parts and parts[-1] == "*":
        parts, parent = parts[:-1], os.path.dirname(parent)
    return parent == _norm(os.path.join(env, *parts))


def _is_os_component(exe: str, key: str) -> bool:
    """대상 폴더와 무관한 OS 구성 요소인가 — 셋 다 맞을 때만 True (하나라도 아니면·판정 못 하면 보존 쪽)."""
    try:
        e = _norm(exe)
        k = _norm(key)
    except Exception:  # noqa: BLE001
        return False
    if e == k or _inside(Path(e), Path(k)) or e == key or _inside(Path(e), Path(key)):
        return False                                       # 폴더 안 실행 파일 = 가장 강한 사용 증거
    specs = _os_ui_table().get(os.path.splitext(os.path.basename(e))[0])
    if not specs:
        return False                                       # 세션이 띄운 다른 도구는 종전처럼 보존
    try:
        parent = os.path.dirname(e)
        return any(_os_dir_ok(parent, sp) for sp in specs)
    except Exception:  # noqa: BLE001
        return False


def _still_running(pr) -> bool:
    try:
        return bool(pr.is_running())
    except Exception:  # noqa: BLE001 — 확인 불가 = 살아 있다고 본다 (보존 쪽)
        return True


def _users_of(p: Path, sid: str) -> str | None:
    """그 폴더를 작업 위치·인자로 쓰거나 세션 번호를 인자로 가진 실행 중 프로세스. 확인 불가 = 사유 문자열(보존).
    R375 3차 검토: 작업 위치·인자를 못 읽는 프로세스를 «안 씀» 으로 치지 않는다 — 같은 사용자 프로세스가 그 폴더가 생긴 뒤에
    시작됐는데 못 읽으면 그 세션이 띄운 것일 수 있어 보존 (로그인 때 뜬 상주 프로세스는 폴더보다 먼저라 제외 · 실측 186개 중 6개)."""
    try:
        import psutil
    except ImportError:
        return "프로세스 확인 불가 (psutil 없음)"
    key = os.path.normcase(str(_real(p)))
    try:
        born = _birth(p)
        me, procs, nd = _PROCS if _PROCS else _proc_snapshot()
    except Exception as e:  # noqa: BLE001
        return f"프로세스 확인 불가 ({type(e).__name__})"
    unknown = []
    for pr in procs:
        info = pr.info
        cwd, cmd = info.get("cwd"), info.get("cmdline")
        if isinstance(cwd, str) and cwd and (os.path.normcase(cwd) == key or _inside(Path(os.path.normcase(cwd)), Path(key))):
            return f"사용 중 프로세스 (작업 위치 · pid {info.get('pid')} {info.get('name')})"
        args = " ".join(cmd) if isinstance(cmd, list) else ""
        if args and (key in os.path.normcase(args).replace("/", os.sep) or (sid and sid in args)):
            return f"사용 중 프로세스 (인자 · pid {info.get('pid')} {info.get('name')})"
        exe = info.get("exe")
        if (cwd is nd or cmd is nd) and isinstance(exe, str) and exe and _is_os_component(exe, key):
            continue                                       # 영역0: 실행 파일이 보이는 OS 구성 요소 = 그 폴더를 작업 위치로 쓸 일 없음
        if (cwd is nd or cmd is nd) and info.get("username") == me:   # 사용자를 못 읽는 것 = 다른 계정·시스템 (실측 · 우리 임시 폴더 밖)
            ct = info.get("create_time")
            if not isinstance(ct, (int, float)) or ct >= born:
                unknown.append(pr)
    unknown = [pr for pr in unknown if _still_running(pr)]   # 그새 끝난 프로세스는 폴더를 쓸 수 없다 (짧게 뜬 find·bash 등)
    if unknown:
        unknown = [f"{pr.info.get('pid')} {pr.info.get('name')}" for pr in unknown]
        return f"프로세스 확인 불가 (폴더 생성 뒤 시작 · 작업 위치 못 읽음 {unknown[:3]})"
    return None


def _open_ledger(sid: str) -> str | None:
    f = ROOT / ".claude" / "state" / "request-ledger.json"
    if not sid or not f.exists():   # 세션 모름 = 원장으로 묶을 근거 없음 (빈 세션 번호가 무관한 요청과 맞지 않게)
        return None
    try:
        reqs = json.loads(f.read_text(encoding="utf-8")).get("requests") or []
    except (OSError, ValueError, AttributeError):
        return "작업 원장 읽기 실패"
    open_ = [r.get("id") for r in reqs if r.get("session_id") == sid and r.get("status") not in _LEDGER_CLOSED]
    return f"그 세션의 열린 요청 {open_[:3]}" if open_ else None


SCAN_SEC = env_num("OWN_CLEANUP_SCAN_SEC", 20.0, 0, 600)   # 저장소 찾기 상한 — 넘으면 «탐색 미완료» 로 보존
# 무시(ignored) 파일 중 다시 만들 수 있는 캐시 — «이름=증거» 쌍 (환경 변수로 바꿈). 그 밖의 무시 파일(.env·로컬 설정 등)은 보존 사유.
# R375 4차 검토: 이름만 맞으면 지우던 것을 «다시 만들 수 있다는 증거» 까지 요구 — 증거는 그 폴더 기준 상대 경로 glob
#   (../*.py = 옆에 원본 소스 · ../package.json = 패키지 정의 · CACHEDIR.TAG = 도구가 남기는 캐시 표식). 증거 없으면 보존.
REGENERABLE = tuple(tuple(x.split("=", 1)) for x in os.environ.get(
    "OWN_CLEANUP_REGENERABLE",
    "__pycache__=../*.py,node_modules=../package.json,.pytest_cache=CACHEDIR.TAG,.mypy_cache=CACHEDIR.TAG,"
    ".ruff_cache=CACHEDIR.TAG").split(",") if "=" in x)


def _git_repos(p: Path, deadline: float | None = None):
    """폴더 안 git 저장소 전부 (깊이 제한 X · 저장소 안의 중첩 저장소도 · 링크는 따라가지 않음).
    (경로, None) 또는 탐색이 불완전하면 (경로, 사유) — 사유가 있으면 부르는 쪽이 보존한다 (R375 3차 검토)."""
    t0 = time.monotonic()
    stack = [str(p)]
    while stack:
        if time.monotonic() - t0 > SCAN_SEC:
            yield p, f"탐색 미완료 ({SCAN_SEC:g}초 초과)"
            return
        if deadline is not None and time.monotonic() > deadline:
            yield p, "시간 예산 소진 (저장소 탐색 미완료 · 다음 실행)"
            return
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                ents = list(it)
        except OSError as e:
            yield d, f"폴더 읽기 실패 ({type(e).__name__})"
            continue
        if any(e.name == ".git" for e in ents):
            yield d, None
        for e in ents:
            if e.name == ".git":
                continue
            try:
                if e.is_dir(follow_symlinks=False) and not _is_link(e.path):
                    stack.append(e.path)
            except OSError as ex:
                yield e.path, f"폴더 판정 실패 ({type(ex).__name__})"


_PYC_RX = re.compile(r"^(?P<mod>[^.]+)(?:\.[A-Za-z0-9_-]+)*\.pyc$")


def _pycache_regenerable(base: str, rel_inside: list) -> bool:
    """R375 원장 [C] (2026-12-01): __pycache__ 는 «옆에 .py 가 하나라도 있으면» 폴더째 캐시로 봤다 → 원본 소스 없는 .pyc·
    .pyc 가 아닌 파일(사용자가 둔 파일)까지 «소스 같다는 주장» 만으로 지워졌다. 이제 폴더 안 파일 하나하나가
    `<모듈>.<태그>.pyc` 이고 상위 폴더에 `<모듈>.py` 원본이 실제로 있을 때만 재생성 가능 (하위 폴더·링크·읽기 실패 = 보존)."""
    src_dir = os.path.dirname(base)
    try:
        if _is_link(base) or not stat.S_ISDIR(os.lstat(base).st_mode):
            return False                                 # 57차: 캐시 폴더 자체가 링크·정션·파일이면 보존
        if rel_inside:                                   # 상태가 폴더 안 파일 하나를 가리킴 → 그 파일만 판정 (같은 검사 적용)
            names = ["/".join(rel_inside)]
        else:
            with os.scandir(base) as it:
                names = [e.name for e in it]
    except OSError:
        return False
    if not names:
        return True                                      # 빈 캐시 폴더
    for n in names:
        m = _PYC_RX.fullmatch(n) if "/" not in n else None
        if not m or not _pyc_pairs_source(os.path.join(base, n), os.path.join(src_dir, m.group("mod") + ".py")):
            return False
    return True


def _regular_file(p: str):
    """링크·정션·디렉터리가 아닌 일반 파일이면 lstat 결과 · 아니면 None (os.path.isfile 은 링크를 따라가 쓰지 않음)."""
    try:
        st = os.lstat(p)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode) or _is_link(p):
        return None
    return st


def _pyc_pairs_source(pyc: str, src: str) -> bool:
    """57차 검토: .pyc 가 그 원본 .py 에서 만들어진 캐시라는 증거 — 둘 다 일반 파일(링크 X) + pyc 머리(PEP 552)의 원본 정보가 일치.
    시각 기반(flags 0) = 원본 mtime·크기(각 32비트) 일치 · 해시 기반(flags bit0) = importlib.util.source_hash 일치.
    머리를 못 읽음·불일치(원본이 바뀐 낡은 캐시 포함) = 증거 부족 → 보존."""
    import importlib.util
    pst, sst = _regular_file(pyc), _regular_file(src)
    if not pst or not sst:
        return False
    # 61차 P1: 머리 magic·허용 flags·본문(code 객체)까지 확인 — 임의 파일이 mtime/크기·해시만 맞춰 통과하던 것.
    #   지금 인터프리터의 cache_tag 이름(…cpython-3XX.pyc)일 때만 판정 (다른 버전 캐시 = magic 대조 불가 → 증거 부족 → 보존)
    tag = getattr(sys.implementation, "cache_tag", None)
    if not tag or not os.path.basename(pyc).endswith("." + tag + ".pyc") and not os.path.basename(pyc).endswith("." + tag + ".opt-1.pyc") \
            and not os.path.basename(pyc).endswith("." + tag + ".opt-2.pyc"):
        return False
    try:
        with open(pyc, "rb") as f:
            data = f.read(8 * 1024 * 1024 + 1)
    except OSError:
        return False
    head = data[:16]
    if len(head) < 16 or len(data) <= 16 or len(data) > 8 * 1024 * 1024:
        return False                                   # 머리만 있음·지나치게 큼 = 증거 부족
    if head[:4] != importlib.util.MAGIC_NUMBER:
        return False
    flags = int.from_bytes(head[4:8], "little")
    if flags not in (0, 1, 3):                         # PEP 552: bit0 해시 기반 · bit1 check_source · 그 밖 = 알 수 없는 형식
        return False
    try:
        with open(src, "rb") as f:
            text = f.read()
    except OSError:
        return False
    if flags == 0:
        mt, sz = int.from_bytes(head[8:12], "little"), int.from_bytes(head[12:16], "little")
        if mt != (int(sst.st_mtime) & 0xFFFFFFFF) or sz != (sst.st_size & 0xFFFFFFFF):
            return False
    elif importlib.util.source_hash(text) != head[8:16]:
        return False
    opt = re.search(r"\.opt-([12])\.pyc$", pyc)
    return _pyc_body_from_source(data[16:], text, os.path.basename(src), int(opt[1]) if opt else 0)


def _pyc_body_from_source(body: bytes, text: bytes, name: str, optimize: int) -> bool:
    """12-17 M02-13: 본문이 «이 원본을 다시 컴파일한 결과» 와 바이트까지 같은가. 종전은 본문을 marshal 로 풀어 봤다 —
    공식 문서가 신뢰할 수 없는 입력에 쓰지 말라고 한 함수이고, 풀리기만 하면 원본과 다른 내용도 통과했다.
    컴파일 때 적힌 파일 이름은 본문에서 «길이 + 글자» 모양으로만 찾는다(해석 X) · 원본은 컴파일만 하고 실행하지 않음 · 다르면 보존.
    실측: 이 저장소의 유효한 캐시 367개 전부 일치."""
    import marshal
    import warnings
    end_name, names, i = name.encode("utf-8"), [], -1
    while (i := body.find(end_name, i + 1)) >= 0:
        end = i + len(end_name)
        for n in range(len(end_name), min(4096, end - 1)):
            s = end - n
            if (n < 256 and body[s - 1] == n and body[s - 2] & 0x7F in b"zZ") or (
                    s >= 5 and int.from_bytes(body[s - 4:s], "little") == n and body[s - 5] & 0x7F in b"aAu"):
                names.append(body[s:end].decode("utf-8", "replace"))
    for fn in list(dict.fromkeys(names))[:8]:          # 이름 후보가 비정상적으로 많은 파일 = 앞 8개만 (나머지는 보존 쪽)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                code = compile(text, fn, "exec", dont_inherit=True, optimize=optimize)
            if marshal.dumps(code) == body:            # 변수로 잡고 저장해야 파이썬이 캐시를 쓸 때와 참조 표시(FLAG_REF)가 같다
                return True
        except (SyntaxError, ValueError, OverflowError, RecursionError, MemoryError):
            return False
    return False


def _regenerable(rel: str, repo: str = "") -> bool:
    """무시된 경로 rel 이 «이름 + 다시 만들 수 있다는 증거» 를 둘 다 갖춘 캐시 안에 있나."""
    import fnmatch
    import glob
    parts = rel.rstrip("/").split("/")
    for i, x in enumerate(parts):
        for pat, ev in REGENERABLE:
            if not fnmatch.fnmatch(x, pat):
                continue
            base = os.path.join(repo, *parts[:i + 1])
            if not glob.glob(os.path.join(glob.escape(base), *ev.split("/"))):
                continue
            if x == "__pycache__":                       # [C]: 이름+옆 소스만으로는 부족 — 파일별 원본 짝 확인
                return _pycache_regenerable(base, parts[i + 1:])
            return True
    return False


def _git(repo: str, *args, inp: str | None = None, timeout: float = 5):
    import subprocess
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_ASKPASS="", SSH_ASKPASS="")
    if args and args[0] == "ls-remote":      # 응답 없는 원격이면 손자(git-remote-http)가 출력 통로를 쥐어 시간 제한이 듣지 않는다 → 나무째 종료하는 공용 헬퍼 (12-29 a56dc4a2)
        from runner import run_tree
        return run_tree(["git", "--no-optional-locks", "-C", repo, *args], timeout, env=env)
    # --no-optional-locks: status 가 .git/index 를 고쳐 쓰면 삭제 직전 재확인이 «최근 변경» 으로 오판 (CI 실측)
    return subprocess.run(["git", "--no-optional-locks", "-C", repo, *args], input=inp, capture_output=True, text=True,
                          timeout=timeout, encoding="utf-8", errors="replace", env=env)


_REMOTE_TIPS: dict = {}   # 한 번의 run 안에서만 쓰는 원격 끝 커밋 (원격 주소 → sha 집합) — 같은 원격 복제본 여럿의 중복 조회 통합


class _OutOfTime(Exception):
    pass


def _over(deadline: float | None) -> bool:
    return deadline is not None and time.monotonic() > deadline


def _left(deadline: float | None, want: float) -> float:
    if deadline is None:
        return want
    rem = deadline - time.monotonic()
    if rem <= 0.2:
        raise _OutOfTime()
    return min(want, rem)


def _repo_reason(repo: str, deadline: float | None = None) -> str | None:
    """저장소 하나 — 지우면 잃는 것이 있으면 사유 (확인 실패·시간 예산 소진도 사유 = 보존).
    R375 4차 검토: 모든 git 호출이 run 전체 예산(deadline)을 공유 · remote/cat-file 종료 코드도 확인 (실패 = 보존)."""
    import subprocess
    try:
        return _repo_reason_inner(repo, deadline)
    except _OutOfTime:
        return f"시간 예산 소진 (git 확인 미완료 · 다음 실행) {repo}"
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"git 확인 실패 ({type(e).__name__}) {repo}"


def _linked_worktree(repo: str, deadline: float | None) -> bool:
    """본 저장소가 임시 폴더 밖에 있는 연결 worktree 인가 — 커밋·stash 는 본 저장소에 있어 이 폴더를 지워도 남는다."""
    if not os.path.isfile(os.path.join(repo, ".git")):
        return False
    r = _git(repo, "rev-parse", "--git-common-dir", timeout=_left(deadline, 5))
    common = r.stdout.strip()
    if r.returncode != 0 or not common:
        return False
    common = _real(os.path.join(repo, common))
    return common.is_dir() and not _inside(common, _temp_root())


def _gate_baseline(repo: str) -> bool:
    """회귀 게이트가 만든 <임시 폴더>/regress-base-*/… 바로 아래 작업본인가."""
    parent = _real(repo).parent
    return parent.name.startswith("regress-base-") and parent.parent == _temp_root()


def _repo_reason_inner(repo: str, deadline: float | None) -> str | None:
    if True:
        # R375 7차 P1 (2026-11-27 실측): dry N16 5.5초 중 git 81회가 3.85초(회당 ~48ms · Windows 프로세스 생성) →
        #   status 를 porcelain v2 + --show-stash 로 받아 stash 확인을 같은 호출에 합침 (stash list 1회 제거 · 판정 기준 동일)
        r = _git(repo, "status", "--porcelain=v2", "--show-stash", "--untracked-files=all", "--ignored=matching",
                 "--ignore-submodules=none", timeout=_left(deadline, 5))
        if r.returncode != 0:
            return f"git 확인 실패 (종료 {r.returncode}) {repo}"
        lines = [x for x in r.stdout.splitlines() if x.strip()]
        stash = any(x.startswith("# stash ") and x.split()[-1] != "0" for x in lines)
        lines = [x for x in lines if not x.startswith("# ")]           # 머리 줄(branch·stash) 제외 = 항목 줄만
        if any(not x.startswith("! ") for x in lines):                # v2: 변경 1·2·u · 미추적 ? · 무시 !
            return f"커밋 안 한 변경 {repo}"
        keep = [x[2:] for x in lines if not _regenerable(x[2:].strip('"'), repo)]
        # 2026-12-11: 기준선 worktree 의 무시 파일은 전부 시험이 남긴 것(.claude/logs·state)이다 — 게이트가 강제로 끊기면
        #   이것 때문에 267MB 씩 영영 남았다. 게이트만 쓰는 폴더라 사람 파일이 없다 (추적·미추적 변경은 위에서 그대로 보존).
        if keep and not (_gate_baseline(repo) and _linked_worktree(repo, deadline)):
            return f"무시된 파일 (다시 못 만들 수 있음 {keep[:3]}) {repo}"
        # 2026-12-11: 회귀 시험 기준선 worktree(regress-base-* 267MB)는 rev-list --all 이 본 저장소의 모든 브랜치를 세어
        #   늘 «원격에 없는 커밋» 으로 남았다 → 연결 worktree 는 지금 커밋이 본 저장소 ref 에 들어 있는지만 본다.
        if _linked_worktree(repo, deadline):
            fr = _git(repo, "for-each-ref", "--count=1", "--contains", "HEAD", timeout=_left(deadline, 5))
            if fr.returncode != 0:
                return f"git 확인 실패 (종료 {fr.returncode}) {repo}"
            return None if fr.stdout.strip() else f"어느 브랜치에도 없는 커밋 (worktree HEAD) {repo}"
        if stash:
            return f"stash 있음 {repo}"
        # 원격 추적 ref 는 오래됐을 수 있다 → 원격에 실제로 물어본 끝 커밋만 «올라간 증거» 로 친다 (detached HEAD·태그 포함)
        pos = ["--all"]   # HEAD(detached 포함)·브랜치·태그·원격 추적 ref 전부 — 원격이 실제로 가진 커밋만 빼고 남으면 보존
        # R375 5차 검토 P0: 예전엔 remote -v 의 (fetch)·(push) 행을 같은 키로 덮어써 «실제로 조회한 fetch 주소» 와 캐시 키(push
        #   주소)가 어긋날 수 있었다 → 설정 1회 조회로 원격별 fetch 주소(remote.<이름>.url 첫 값 = git 이 fetch·ls-remote 에 쓰는 값)와
        #   주소를 바꾸거나 인증·전송에 영향을 주는 설정(url.*.insteadOf·credential.*·http.*·core.sshCommand)을 함께 읽는다.
        #   캐시 키 = (원래 fetch 주소, 그 설정 전체) → 재작성 규칙·인증 맥락이 다르면 같은 주소라도 공유하지 않는다 (보수적).
        #   ls-remote 는 원격 이름으로 (git 이 같은 규칙으로 재작성한 바로 그 주소를 조회 · 조회 대상 = 키의 주소).
        #   한 번의 호출로 remote -v + config 2회를 대신한다 (속도 · 검증 약화 없음).
        cf = _git(repo, "config", "--get-regexp",
                  r"^(remote\..*\.url|core\.sshcommand|http\..*|credential\..*|url\..*)$", timeout=_left(deadline, 5))
        if cf.returncode not in (0, 1):    # 1 = 해당 설정 없음 (원격 없음)
            return f"git 확인 실패 (config 종료 {cf.returncode}) {repo}"
        urls, ctx = {}, []
        for ln in cf.stdout.splitlines():
            k, _, v = ln.partition(" ")
            kl = k.lower()
            if kl.startswith("remote.") and kl.endswith(".url"):
                urls.setdefault(k[7:-4], v.strip())   # 원격 이름 → 첫 url (fetch 주소)
            elif k:
                ctx.append(ln)
        ctx = chr(10).join(sorted(ctx))
        shas = set()
        for rm, url in sorted(urls.items()):
            # 네트워크 원격(scheme:// · user@host:)만 주소로 공유 · 로컬 경로 원격은 상대 경로일 수 있어 저장소별로 따로
            net = bool(re.match(r"^[a-z][a-z0-9+.-]*://|^[^/\\:]+@", url, re.I))
            key = (url, ctx, "" if net else os.path.normcase(repo))
            if key not in _REMOTE_TIPS:
                lr = _git(repo, "ls-remote", rm, timeout=_left(deadline, 15))
                if lr.returncode != 0:
                    return f"원격 확인 실패 ({rm} 종료 {lr.returncode}) {repo}"
                _REMOTE_TIPS[key] = {x.split()[0] for x in lr.stdout.splitlines() if x.strip()}
            shas |= _REMOTE_TIPS[key]
        # R375 7차 P1: 원격 끝 커밋 중 이 저장소에 있는 것만 고르던 cat-file --batch-check 1회 제거 →
        #   rev-list --ignore-missing 이 이 저장소에 없는 ^커밋 입력을 무시 (같은 결과 · 없는 커밋으로 오류 나지 않음)
        rl = _git(repo, "rev-list", "-1", *pos, "--ignore-missing", "--stdin",
                  inp="".join(f"^{h}\n" for h in sorted(shas)), timeout=_left(deadline, 5))
        if rl.returncode != 0:
            return f"git 확인 실패 (종료 {rl.returncode}) {repo}"
        if rl.stdout.strip():
            return f"원격에 없는 커밋 {rl.stdout.strip()[:8]} {repo}"
    return None


def _unpushed(p: Path, deadline: float | None = None) -> str | None:
    """안에 든 git 저장소에 잃을 것이 있거나 탐색·확인이 불완전하면 사유 (= 보존)."""
    for repo, err in _git_repos(p, deadline):
        if err:
            return f"{err} {repo}"
        why = _repo_reason(repo, deadline)
        if why:
            return why
    return None


def busy_reason(p: Path, sid: str, now: float, deadline: float | None = None, manifest: list | None = None) -> str | None:
    """끝난 세션 폴더를 지우면 안 되는 사유 (없으면 None). 지우기 직전에도 다시 부른다.
    deadline: run 전체 시간 예산 (time.monotonic 기준) — 모든 확인이 공유 · 못 끝낸 확인 = 보존하고 다음 실행에서 다시.
    manifest: 주면 같은 순회에서 삭제 대상 지문을 모은다 (재개 때 대조)."""
    if _over(deadline):
        return "시간 예산 소진 (확인 미완료 · 다음 실행)"
    act = _session_last_active(sid)
    if act is not None and now - act < IDLE_SCRATCH_SEC:
        return f"세션 활동 중 (대화 기록 {IDLE_SCRATCH_SEC // 60}분 안에 갱신)"
    errs: list = []
    last = _newest_mtime(p, errs, deadline, manifest=manifest)
    if errs:
        return f"변경 확인 불완전 ({errs[0]})"
    if act is None and now - last < IDLE_SCRATCH_SEC:
        return f"사용 중 ({IDLE_SCRATCH_SEC // 60}분 안에 수정)"
    if now - last < RECENT_WRITE_SEC:
        return f"최근 파일 변경 ({RECENT_WRITE_SEC // 60}분 안)"
    return _open_ledger(sid) or _users_of(p, sid) or _unpushed(p, deadline)


def _identity(p: Path) -> dict:
    """같은 폴더인가 — 생성 시각을 주는 OS(Windows·macOS)만 birth 를 씀. Linux 의 st_ctime 은 «변경 시각» 이라 안의 파일이 하나만 바뀌어도
    달라져 같은 폴더를 «다른 폴더» 로 봤다 (0a5cc4bd CI 실측) → 없으면 None · 내용 대조는 manifest(항목별 ctime 포함)가 맡음."""
    st = os.stat(p)
    born = getattr(st, "st_birthtime", None) or (st.st_ctime if os.name == "nt" else None)
    return {"ino": int(st.st_ino), "birth": round(born, 3) if born else None}


def _mf_path(p: Path) -> Path:
    import hashlib
    h = hashlib.blake2b(os.path.normcase(str(p)).encode("utf-8", "surrogatepass"), digest_size=12).hexdigest()
    return PROG.with_name("own-cleanup-manifests") / f"{h}.txt"


def _save_manifest(p: Path, items: list) -> str | None:
    """삭제 대상 지문 목록을 원자적으로 저장 · 내용 해시 반환 (실패 = None → 부르는 쪽은 지우지 않는다)."""
    import hashlib
    body = "\n".join(sorted(set(items)))
    f = _mf_path(p)
    tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(body, encoding="utf-8")
        os.replace(tmp, f)
        return hashlib.blake2b(body.encode("utf-8"), digest_size=12).hexdigest()
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return None


def _load_manifest(p: Path, want_hash: str) -> set | None:
    import hashlib
    try:
        body = _mf_path(p).read_text(encoding="utf-8")
    except OSError:
        return None
    if hashlib.blake2b(body.encode("utf-8"), digest_size=12).hexdigest() != want_hash:
        return None                                   # 잘리거나 바뀐 manifest = 증거 아님
    return set(body.split("\n")) if body else set()


def _drop_manifest(p: Path) -> None:
    try:
        _mf_path(p).unlink()
    except OSError:
        pass


def resume_reason(p: Path, sid: str, rec, deadline: float | None = None) -> str | None:
    """지우기 시작했던 폴더를 이어서 지워도 되나 (R375 4차·5차 검토 P0). 일반 판정의 git 확인은 반쯤 지운 .git 때문에
    영원히 실패하므로 대신: 같은 폴더(식별자)인지 · 남은 항목이 전부 삭제 시작 때 manifest 에 있던 그대로인지
    (복사·이름 바꾸기·링크 변경·새 파일 = 지문 불일치) · 그 뒤 세션 활동·열린 요청이 없는지 · 쓰는 프로세스가 없는지.
    하나라도 아니거나 확인 불가(manifest 없음·손상 포함)면 보존. 기록이 무효(형식 불명·같은 경로 재생성)면 «일반 판정»."""
    if not isinstance(rec, dict) or "t" not in rec or "ino" not in rec:
        return "재개 기록 형식 불명 (일반 판정)"
    try:
        if _identity(p) != {"ino": rec["ino"], "birth": rec.get("birth")}:
            return "재개 대상이 다른 폴더 (같은 경로 재생성 · 일반 판정)"
    except OSError as e:
        return f"재개 대상 확인 실패 ({type(e).__name__})"
    if _over(deadline):
        return "재개 보류: 시간 예산 소진 (다음 실행)"
    started = float(rec["t"])
    act = _session_last_active(sid)
    if act is not None and act > started:
        return "재개 보류: 삭제 시작 뒤 세션 활동"
    known = _load_manifest(p, rec.get("mh", "")) if rec.get("mh") else None
    if known is None:
        return "재개 보류: 삭제 시작 때 목록(manifest) 없음·손상 (확인 불가 · 보존)"
    errs: list = []
    now_items: list = []
    newest = _newest_mtime(p, errs, deadline, files_only=True, manifest=now_items)
    if errs:
        return f"재개 보류: 변경 확인 불완전 ({errs[0]})"
    extra = [x for x in now_items if x not in known]
    if extra or newest > started:
        return f"재개 보류: 삭제 시작 뒤 새·바뀐 항목 ({len(extra)}개 · 복사·이름 바꾸기·링크 변경 포함)"
    return _open_ledger(sid) or _users_of(p, sid)


def _remove(p: Path, deadline: float | None = None) -> int:
    """링크를 따라가지 않고 지운다 · 읽기 전용 파일도 (git 객체). 지운 항목 수.
    deadline(time.monotonic 기준) 을 넘으면 거기서 멈춘다 — 큰 폴더는 다음 작업 종료 때 이어서 (Stop 훅 제한 안에서)."""
    n = 0
    sp = str(p)
    if _over(deadline):   # R375 5차 검토: 예산 넘은 뒤 새 삭제 시작 금지 (비디렉터리·링크 분기 포함)
        return 0
    if _is_link(sp):
        try:
            os.rmdir(sp) if os.path.isdir(sp) else os.unlink(sp)
            return 1
        except OSError:
            return 0
    if not p.is_dir():
        try:
            os.chmod(sp, stat.S_IWRITE)
            os.unlink(sp)
            return 1
        except OSError:
            return 0
    for q, link, isdir in _entries(sp):
        if deadline is not None and time.monotonic() > deadline:
            break
        # R391: Windows 260자 넘는 경로는 일반 경로로 지울 수 없다(WinError 3 · 실측 10개 남음) → 확장 경로(\\?\) 로
        if os.name == "nt" and len(q) >= 248 and not q.startswith("\\\\?\\"):
            q = "\\\\?\\" + os.path.abspath(q)
        try:
            if link:             # 링크·정션 = 그 자체만 제거 (가리키는 곳 X)
                try:
                    os.rmdir(q)
                except OSError:
                    os.unlink(q)
            elif isdir:
                os.rmdir(q)
            else:
                os.chmod(q, stat.S_IWRITE)
                os.unlink(q)
            n += 1
        except OSError:
            pass
    try:
        os.rmdir(sp)
        n += 1
    except OSError:
        pass
    return n


def _load_prog() -> dict:
    try:
        d = json.loads(PROG.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_prog(d: dict) -> bool:
    """원자적 저장 (임시 파일 → 교체) · 실패하면 False — 부르는 쪽은 기록 없이 지우지 않는다 (R375 4차 검토)."""
    tmp = PROG.with_name(f"{PROG.name}.{os.getpid()}.tmp")
    try:
        PROG.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, PROG)
        return True
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False


def _lock_path() -> Path:
    return PROG.with_name("own-cleanup.lock")


_LOCK_FD: int | None = None


def _os_lock(fd: int) -> bool:
    """비차단 배타 잠금 — 커널이 잡는 잠금이라 주인 프로세스가 죽으면 저절로 풀린다 (pid 판정·잠금 파일 삭제 불필요)."""
    #   정본 = lib/proc_lock.os_lock (R375 7차: ai-collab-report 갱신 잠금·merge-to-target 대상 잠금과 같은 구현 공유)
    name = "_kit_proc_lock"
    if name not in sys.modules:
        import importlib.util
        try:
            spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parent / "lib" / "proc_lock.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        except Exception:  # noqa: BLE001 — R375 8차: 정본 못 불러옴 = 잠금 실패 (정리·등록 변경 없음 · fail closed)
            return False
        sys.modules[name] = mod
    return sys.modules[name].os_lock(fd)


def _acquire_lock(wait: float = 0.0) -> bool:
    """정리 실행·등록은 하나씩 (동시 Stop·SessionEnd · 여러 창 · register 와 run 의 등록 목록 갱신).
    R375 5차 검토 P0: 예전 방식(O_EXCL 파일 + pid)은 ① pid 쓰기 전 빈 파일을 «주인 없음» 으로 보고 지우고
    ② 죽은 잠금을 둘이 동시에 지우면 한쪽이 다른 실행이 새로 잡은 잠금을 지울 수 있었다 → OS 잠금으로 교체:
    파일은 지우지 않고(상주) 잠금만 잡는다 · 주인이 죽으면 OS 가 푼다 · 잡지 못하면 False (= 이번엔 아무것도 바꾸지 않음).
    pid 는 진단용으로만 적는다."""
    global _LOCK_FD
    if _LOCK_FD is not None:
        return False                     # 같은 프로세스 안 중첩 획득 X (호출 순서 오류 = 보수적으로 실패)
    lp = _lock_path()
    end = time.monotonic() + max(0.0, wait)
    try:
        lp.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(lp), os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        return False
    while True:
        if _os_lock(fd):
            break
        if time.monotonic() >= end:
            os.close(fd)
            return False
        time.sleep(0.1)
    try:
        os.lseek(fd, 1, os.SEEK_SET)     # 잠근 0번 바이트 뒤에 진단용 pid (Windows 는 잠근 바이트에 쓰기만 막힘)
        os.ftruncate(fd, 1)
        os.write(fd, str(os.getpid()).encode())
    except OSError:
        pass
    _LOCK_FD = fd
    return True


def _release_lock() -> None:
    global _LOCK_FD
    fd, _LOCK_FD = _LOCK_FD, None
    if fd is None:
        return
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_UN)
    except OSError:
        pass
    finally:
        os.close(fd)


def _registered() -> list:
    try:
        d = json.loads(REG.read_text(encoding="utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def _write_reg(items: list) -> bool:
    """등록 목록 원자적 저장 (임시 파일 → 교체) — 잠금 안에서만 부른다."""
    tmp = REG.with_name(f"{REG.name}.{os.getpid()}.tmp")
    try:
        REG.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, REG)
        return True
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return False


def register(path: str, session: str = "") -> dict:
    p = Path(path)
    why = safe_target(p) or harness_reason(p, session)
    if why:
        return {"error": f"등록 안 함 — {why}: {path}"}
    # R375 5차 검토 P0: register 와 run 이 같은 목록을 동시에 고쳐 쓰면 한쪽 갱신이 사라진다 → 같은 잠금 안에서 읽고·쓰기
    if not _acquire_lock(wait=BUDGET_SEC + 4):
        return {"error": f"등록 안 함 — 정리 실행이 잠금을 쥐고 있음 (재시도 필요): {path}"}
    try:
        items = [x for x in _registered() if x.get("path") != str(_real(p))]
        items.append({"path": str(_real(p)), "session": session, "registered_at": int(time.time())})
        if not _write_reg(items):
            return {"error": f"등록 안 함 — 목록 저장 실패: {path}"}
        return {"registered": str(_real(p))}
    finally:
        _release_lock()


def candidates(session: str, now: float, deadline: float | None = None, info: dict | None = None) -> list:
    """(경로, 종류, 최소 미사용 초) — 예산을 넘기면 거기까지만 (info["incomplete"]=True · 나머지는 다음 실행)."""
    tmp = _temp_root()
    out = []
    info = {} if info is None else info
    if _over(deadline):
        info["incomplete"] = True
        return out
    try:
        for e in os.scandir(tmp):
            if _over(deadline):
                info["incomplete"] = True
                return out
            if e.name.startswith(KIT_TEMP_PREFIXES):
                out.append((Path(e.path), "kit-temp", IDLE_PREFIX_SEC))
    except OSError:
        pass
    croot = tmp / "claude"
    # 끝난 세션 작업 폴더: 지금 세션을 알 때만 · 지금 세션과 같은 프로젝트 폴더의 다른 세션만 (다른 프로젝트 세션은 살아 있을 수 있음)
    projs = [p for p in croot.iterdir() if (p / session).is_dir()] if (session and croot.is_dir()) else []
    if projs:
        for proj in projs:
            if not proj.is_dir() or _is_link(str(proj)):
                continue
            try:
                sessions = list(proj.iterdir())
            except OSError:
                continue
            for s in sessions:
                sp = s / "scratchpad"
                if s.name != session and sp.is_dir() and not _is_link(str(sp)) and \
                        re.fullmatch(r"[0-9a-f-]{36}", s.name):
                    out.append((sp, "ended-scratchpad", IDLE_SCRATCH_SEC))
    for x in _registered():
        out.append((Path(x["path"]), "registered", IDLE_REG_SEC))
    return out


# ── 자기 승인 요청 자동 취소 ──────────────────────────────────────────
_RX_DELETE = re.compile(r"\brm\s+-[a-z]*r|\brmtree\b|\bremove-item\b|\brmdir\b|\brd\s+/s", re.I)
def _abs_rx(posix: bool):
    """명령 안의 절대 경로 — POSIX 는 모든 /경로 (종전: /c/ 같은 드라이브 꼴만 봐서 Linux 의 /tmp/… 를 못 읽음 · 0a5cc4bd)."""
    unix = r"(?<![\w.:/])/(?=[^\s/])" if posix else r"(?<![\w.])/[a-z]/"
    return re.compile(r"(?:[A-Za-z]:[\\/]|" + unix + r")[^\s\"';|&)]+")


_RX_ABS = _abs_rx(os.name != "nt")
_RX_DISQ = re.compile(r"\$HOME|\$\{?HOME|~[/\\]|(?<![\w])~(?=\s|$)|\$\{?CLAUDE_PROJECT_DIR|\$\{?USERPROFILE|%[A-Za-z_]+%|\$\(|`|\.\.[/\\]")


def _to_win(p: str) -> str:
    m = re.match(r"^/([a-z])/(.*)$", p) if os.name == "nt" else None
    return f"{m.group(1).upper()}:/{m.group(2)}" if m else p


def temp_only_delete(command: str) -> bool:
    """임시 폴더 안만 지우는 명령인가 (보수적: 하나라도 불확실하면 False)."""
    if not command or not _RX_DELETE.search(command) or _RX_DISQ.search(command):
        return False
    paths = _RX_ABS.findall(command)
    if not paths:
        return False
    tmp = _temp_root()
    return all(_inside(_real(_to_win(p)), tmp) for p in paths)


def _gate():
    spec = importlib.util.spec_from_file_location("approval_gate_oc", ROOT / ".claude" / "scripts" / "approval-gate.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def review_approvals(dry: bool, deadline: float | None = None, removed_paths: tuple = ()) -> dict:
    """R375 5차 검토 P0: «임시 폴더 안만 지운다» 는 범위 증거일 뿐 «이 정리가 대신 했다» 는 증거가 아니다 →
    취소는 대체 실행 증거가 있을 때만: 명령의 대상 경로가 전부 이미 없거나(할 일이 사라짐) 이번 실행에서 이 정리가 지운
    폴더 안. 대상이 아직 있으면 남은 승인으로 기록만. 예산을 넘기면 새 취소를 하지 않는다."""
    withdrawn, remaining = [], []
    try:
        g = _gate()
        waiting = g.list_waiting()
    except Exception as e:  # noqa: BLE001 — 조회 실패는 기록만 (정리를 막지 않음)
        return {"error": type(e).__name__, "withdrawn": [], "remaining": []}
    done = [_real(x) for x in removed_paths]
    for w in waiting:
        st = g.status(w["task_id"])
        cmd = ((st.get("risk_detail") or {}).get("command")) or ""
        if st.get("risk_category") == "data_loss" and temp_only_delete(cmd):
            targets = [_real(_to_win(x)) for x in _RX_ABS.findall(cmd)]
            pending = [t for t in targets if os.path.lexists(t) and not any(t == d or _inside(t, d) for d in done)]
            if pending:
                remaining.append({"task_id": w["task_id"], "category": w.get("category"),
                                  "why": f"대상이 아직 있음 (대체 실행 증거 없음) {pending[0]}"})
                continue
            if _over(deadline):
                remaining.append({"task_id": w["task_id"], "why": "시간 예산 소진 (취소 보류 · 다음 실행)"})
                continue
            if not dry:
                r = g.withdraw(w["task_id"], "임시 폴더 안 대상이 이미 없거나 own-cleanup 이 지움 — 대체 실행 증거 확인 (R258·R375)",
                               by="own-cleanup")
                if r.get("state") != "expired":
                    remaining.append({"task_id": w["task_id"], "why": r.get("error", "취소 실패")})
                    continue
            withdrawn.append(w["task_id"])
        else:
            remaining.append({"task_id": w["task_id"], "category": w.get("category"),
                              "command": (w.get("command_preview") or "")[:80]})
    return {"withdrawn": withdrawn, "remaining": remaining}


def run(session: str = "", dry: bool = False, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    global _PROCS
    _REMOTE_TIPS.clear()
    locked = (not dry) and _acquire_lock()
    try:
        return _run_body(session, dry, now, locked)
    finally:
        _PROCS = None
        _REMOTE_TIPS.clear()
        if locked:
            _release_lock()


def _is_husk(p: Path) -> bool:
    """kit 시험 저장소를 지우다 읽기 전용 git 객체만 남은 껍데기 (.git/objects 하나뿐 · HEAD·ref·작업 파일 없음).
    2026-12-11: 79개가 «git 확인 실패 (종료 128)» 로 영구 보존되며 매 실행의 예산을 먹었다. kit 이 만드는 이름에만 적용."""
    def _bare(q: Path) -> bool:
        # 12-25: 지우다 끊겨 빈 .git 만 남은 꼴도 껍데기 (종전: git 확인 실패 → 영구 보존)
        #   12-29: hooks·info·logs·refs 까지 남은 꼴(HEAD 없음)이 400여 개 쌓임 — refs·logs 에 파일이 없을 때만 (있으면 어느 커밋을 가리켰는지 알 수 있어 보존)
        def unread(e):
            raise e                            # 읽지 못한 폴더에 ref 가 있을 수 있다 → 바깥 except 에서 보존

        def empty(d):                          # 파일도 링크도 없는 폴더 나무 (Windows junction 은 is_dir 라 따로 확인)
            return not _is_link(str(d)) and d.is_dir() and not any(
                fs or any(_is_link(os.path.join(b, x)) for x in ds) for b, ds, fs in os.walk(d, onerror=unread))
        #   12-29 실측: 위 꼴이 실제로는 빈 .claude 폴더와 함께 남아 176개 가운데 하나도 안 걸렸다 → 나머지가 모두 빈 폴더면 같은 껍데기
        g = q / ".git"
        rest = set(os.listdir(q)) - {".git"}
        return (g.is_dir() and not _is_link(str(g)) and all(empty(q / x) for x in rest) and set(os.listdir(g)) <= {"objects", "hooks", "info", "logs", "refs"}
                and all(x.endswith(".sample") for x in (os.listdir(g / "hooks") if os.path.lexists(g / "hooks") else []))      # 직접 쓴 훅이 있으면 보존
                and set(os.listdir(g / "info") if os.path.lexists(g / "info") else []) <= {"exclude"}
                and not any(files for d in ("refs", "logs") if os.path.lexists(g / d) for _, _, files in os.walk(g / d, onerror=unread)))
    try:
        if not p.name.startswith(KIT_TEMP_PREFIXES):
            return False
        if _bare(p):
            return True
        kids = os.listdir(p)   # 12-25: 저장소를 하위 폴더 하나에 두는 시험(r325 «작업 폴더») — 하위가 정확히 하나이고 그 안이 껍데기일 때만
        return len(kids) == 1 and (p / kids[0]).is_dir() and not _is_link(str(p / kids[0])) and _bare(p / kids[0])
    except OSError:
        return False


def _owned_reason(p: Path, sid: str, now: float, idle: float, deadline: float | None,
                  manifest: list | None = None) -> str | None:
    """kit 임시·등록 산출물 판정 — 끝난 세션 폴더와 같은 보호 계약 (R375 4차·5차 검토):
    시각 확인 실패·최근 수정 = 보존 · 등록한 세션의 열린 요청 = 보존 · 쓰는 프로세스 = 보존 · 안의 git 저장소에 잃을 것 = 보존."""
    if _over(deadline):
        return "시간 예산 소진 (확인 미완료 · 다음 실행)"
    errs: list = []
    last = _newest_mtime(p, errs, deadline, manifest=manifest)
    if errs:
        return f"변경 확인 불완전 ({errs[0]})"
    if now - last < idle:
        return f"사용 중 ({int(idle) // 60}분 안에 수정)"
    return _open_ledger(sid) or _users_of(p, sid) or (
        _unpushed(p, deadline) if p.is_dir() and not _is_link(str(p)) and not _is_husk(p) else None)


def _load_cursor() -> str:
    try:
        return str(json.loads(STATE.read_text(encoding="utf-8")).get("cursor") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def _rotate(items: list, cursor: str, prog: dict) -> list:
    """지우다 만 것 먼저, 그다음 지난번에 마지막으로 본 폴더의 다음부터 한 바퀴.
    2026-12-11: 매번 같은 순서라 앞쪽 보존 폴더(agd-kit 42개)가 예산 6초를 다 써 뒤의 46개는 11-25 이후 한 번도 안 봤다."""
    items = sorted(items, key=lambda x: str(x[0]))
    return sorted(items, key=lambda x: (str(x[0]) not in prog, str(x[0]) <= cursor))


def _run_body(session: str, dry: bool, now: float, locked: bool) -> dict:
    global _PROCS
    t0 = time.monotonic()
    deadline = t0 + BUDGET_SEC   # 탐색·프로세스·git·승인·삭제가 모두 이 하나를 공유 (R375 4차·5차 검토)
    res = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "session": session, "dry": dry}
    if not dry and not locked:
        # R375 5차 검토 P0: 잠금을 못 잡은 실행은 아무것도 바꾸지 않는다 — 삭제·진행 기록·등록 목록·승인 취소·상태/로그 쓰기 모두 X
        kept = [{"path": str(p), "kind": kind, "why": "다른 정리 실행 중 (잠금)"}
                for p, kind, _ in candidates(session, now, deadline) if os.path.lexists(str(p))]
        return {**res, "locked": False, "removed": [], "kept": kept[:50], "kept_count": len(kept), "deferred": 0,
                "approvals": {"skipped": "잠금 없음 (변경 작업 안 함)", "withdrawn": [], "remaining": []}}
    removed, kept, deferred = [], [], 0
    prog = _load_prog()
    if not dry and any(not os.path.lexists(k) for k in prog):   # 다 지워진 것 정리
        for k in [k for k in prog if not os.path.lexists(k)]:
            prog.pop(k, None)
            _drop_manifest(Path(k))
        _save_prog(prog)
    regsid = {x.get("path"): x.get("session", "") for x in _registered()}
    scan: dict = {}
    cursor = _load_cursor()
    judged = 0
    for p, kind, idle in _rotate(candidates(session, now, deadline, scan), cursor, prog):
        if not os.path.lexists(str(p)):
            continue
        if _over(deadline):   # Stop 훅 제한(10초) 안에서 끝내고 나머지는 다음 작업 종료 때 (첫 실행 96개 10.4초 실측)
            deferred += 1
            continue
        if not judged:
            cursor = str(p)   # 첫 폴더 하나가 예산을 다 써도 다음 실행은 그 뒤부터 (한 폴더가 줄 전체를 막지 않게)
        why = safe_target(p) or (harness_reason(p, session) if kind == "registered" else None)
        sid = p.parent.name if kind == "ended-scratchpad" else (regsid.get(str(p), "") if kind == "registered" else "")
        resume = False
        if not why and str(p) in prog:
            # 이미 확인을 마치고 지우기 시작한 폴더 (종류 무관) — 반쯤 지운 .git 은 git 확인이 실패해 영원히 남는다 →
            #   같은 폴더·남은 항목이 시작 때 manifest 그대로·세션 활동 없음·열린 요청 없음·쓰는 프로세스 없음이면 이어서
            r = resume_reason(p, sid, prog[str(p)], deadline)
            if r and "일반 판정" in r:
                prog.pop(str(p), None)
                if not dry:
                    _drop_manifest(p)
                    _save_prog(prog)
            else:
                resume, why = True, r
        if not why and not resume:
            try:   # 1차 판정용 프로세스 목록은 실행당 1회 공유 (종류 무관 · CI 러너 첫 읽기 수 초 · 삭제 직전 재확인은 새로)
                _PROCS = _PROCS or _proc_snapshot()
            except Exception:  # noqa: BLE001 — 실패하면 _users_of 가 직접 읽다가 «확인 불가» 로 보존
                _PROCS = None
            if kind == "ended-scratchpad":
                why = busy_reason(p, sid, now, deadline)
            else:
                why = _owned_reason(p, sid, now, idle, deadline)
        mf: list = []
        if not why and not dry:
            _PROCS = None                                        # 재확인은 지금 프로세스 목록으로
            if resume:
                why = resume_reason(p, sid, prog[str(p)], deadline)
            elif kind == "ended-scratchpad":
                why = busy_reason(p, sid, time.time(), deadline, manifest=mf)   # 지우기 직전 재확인 + 같은 순회로 manifest
            else:
                why = _owned_reason(p, sid, time.time(), idle, deadline, manifest=mf)
            why = f"삭제 직전 재확인: {why}" if why else None
        if why and _over(deadline):
            # 예산 안에 확인을 못 끝낸 것 = «지우면 안 되는 사유 발견» 이 아니라 «다음 실행으로 미룸» (지우지 않는 것은 같음)
            #   CI run 45573136328: 느린 러너에서 kit 임시 폴더가 «시간 예산 소진» 보존으로 기록돼 미룸 수와 섞였다
            deferred += 1
            continue
        judged += 1
        cursor = str(p)
        if why:
            kept.append({"path": str(p), "kind": kind, "why": why})
            continue
        if not dry and not resume:
            mh = _save_manifest(p, mf)
            try:
                prog[str(p)] = {"t": time.time(), **_identity(p), "mh": mh}
            except OSError as e:
                kept.append({"path": str(p), "kind": kind, "why": f"재개 기록 준비 실패 ({type(e).__name__})"})
                continue
            if mh is None or not _save_prog(prog):   # 기록 없이 지우기 시작하면 반쯤 지운 폴더를 안전하게 이어 지울 수 없다
                prog.pop(str(p), None)
                _drop_manifest(p)
                kept.append({"path": str(p), "kind": kind, "why": "재개 기록 저장 실패 (지우지 않음)"})
                continue
        n = 0 if dry else _remove(p, deadline=deadline)
        left = bool(not dry and os.path.lexists(str(p)))
        if not dry and not left and prog.pop(str(p), None) is not None:
            _drop_manifest(p)
            _save_prog(prog)
        removed.append({"path": str(p), "kind": kind, "items": n, "partial": left})   # 남은 것은 다음 작업 종료 때 이어서
    _PROCS = None
    if not dry and not _over(deadline):   # 등록 목록에서 사라진 것 정리 (잠금 안 · 원자적 · 예산 안에서만)
        items = _registered()
        left_items = [x for x in items if os.path.lexists(x.get("path", ""))]
        if len(left_items) != len(items):
            _write_reg(left_items)
    appr = review_approvals(dry, deadline, tuple(r["path"] for r in removed if not r["partial"]))
    res.update({"removed": removed, "kept": kept[:50], "kept_count": len(kept), "deferred": deferred, "cursor": cursor,
                "scan_incomplete": bool(scan.get("incomplete")), "approvals": appr})
    if not dry:   # 결과 기록 (삭제·취소가 아닌 관측 기록이라 예산과 무관하게 남긴다 · 잠금 안)
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            STATE.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
            LOG.parent.mkdir(parents=True, exist_ok=True)
            with LOG.open("a", encoding="utf-8") as f:
                f.write(f"{res['at']} 정리 {len(removed)} · 보존 {len(kept)} · 승인 취소 {len(appr.get('withdrawn', []))} "
                        f"· 남은 승인 {len(appr.get('remaining', []))} {[r['task_id'] for r in appr.get('remaining', [])]}\n")
        except OSError:
            pass
    return res


def _arg(name: str) -> str:
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv[:-1] else ""


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    session = _arg("--session")
    if not session and not sys.stdin.isatty():
        try:
            session = (json.loads(sys.stdin.read() or "{}") or {}).get("session_id", "")
        except (ValueError, OSError):
            session = ""
    if cmd == "run":
        r = run(session, dry="--dry" in sys.argv)
        print(json.dumps({k: (v if k != "kept" else v[:5]) for k, v in r.items()}, ensure_ascii=False, indent=1))
        return 0
    if cmd == "register" and len(sys.argv) > 2:
        r = register(sys.argv[2], session)
        print(json.dumps(r, ensure_ascii=False))
        return 1 if "error" in r else 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
