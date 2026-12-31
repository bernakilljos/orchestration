"""경로 처리 정본 (뿌리 2 첫 항목 · 12-24 사용자 «경로 보정을 매번 따로 하지 않기»).

kit 안 경로 정규화·Git Bash 변환·사용자 폴더 계산은 이 모듈만 쓴다 (다른 곳 직접 처리 = 금지 시험 대상).
- canon(p)            비교용 정본 문자열 (절대 · 구분자 통일 · \\\\?\\ 제거 · Windows 대소문자 무시)
- from_bash(p)        /c/a/b → C:\\a\\b (Windows 에서만 · 그 밖은 그대로)
- to_bash(p)          C:\\a\\b → /c/a/b
- is_under(p, root)   p 가 root 안(같음 포함)인가 · 링크·정션은 실제 위치로 풀어서
- home() · project_root() · state_dir()   하드코딩 없이 찾음
- long_ok(p)          Windows 260자 한계 안인가 (긴 경로 허용이 켜져 있으면 항상 True)
- is_kit_repo(root)   키트 저장소 자체인가 (전파 대상 아님)
- registered_targets(kit)  등록된 전파 대상 전부 (state/merge-targets.txt 정본 · 이름·경로를 코드에 쓰지 않음)
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

IS_WIN = os.name == "nt"
MAX_PATH = 260
_BASH_DRIVE_RX = re.compile(r"^/([a-zA-Z])(?=/|$)")
_WIN_DRIVE_RX = re.compile(r"^([a-zA-Z]):[\\/]?")
_LONG_PREFIX = ("\\\\?\\UNC\\", "\\\\?\\", "//?/")


def _strip_long_prefix(s: str) -> str:
    for pre in _LONG_PREFIX:
        if s.startswith(pre):
            rest = s[len(pre):]
            return ("\\\\" + rest) if pre.endswith("UNC\\") else rest
    return s


def from_bash(p) -> str:
    """Git Bash·MSYS 경로(/c/a) → Windows 경로(C:\\a). Windows 가 아니면 그대로."""
    s = os.fspath(p)
    if not IS_WIN:
        return s
    m = _BASH_DRIVE_RX.match(s)
    if not m:
        return s
    rest = s[m.end():].replace("/", "\\")
    return f"{m.group(1).upper()}:" + (rest if rest else "\\")


def undo_msys_route(value: str) -> str:
    """Git Bash 가 «/orders» 같은 웹 주소 인자를 «<Git 설치 폴더>/orders» 로 바꿔 넘긴 것을 되돌린다 (12-31).
    Git Bash 에서 부른 Windows 실행이고 그 설치 폴더 아래일 때만 — 설치 폴더를 모르거나 다른 경로면 그대로."""
    s = str(value)
    if not (IS_WIN and os.environ.get("MSYSTEM")):
        return s
    base = os.environ.get("EXEPATH") or os.path.dirname(os.environ.get("SHELL", "").replace("\\", "/"))
    root = re.sub(r"(?:/usr|/mingw(?:32|64))?/bin/?$", "", base.replace("\\", "/"), flags=re.I).rstrip("/")
    norm = s.replace("\\", "/")
    if not _WIN_DRIVE_RX.match(root) or not norm.lower().startswith(root.lower() + "/"):
        return s
    return norm[len(root):]


def to_bash(p) -> str:
    """Windows 경로(C:\\a · c:/a · \\\\?\\C:\\a) → /c/a. 드라이브 없는 경로는 구분자만 /."""
    s = _strip_long_prefix(os.fspath(p)).replace("\\", "/")
    m = _WIN_DRIVE_RX.match(s)
    if not m:
        return s
    rest = s[m.end():]
    return f"/{m.group(1).lower()}" + ("/" + rest if rest else "")


def canon(p, *, base=None) -> str:
    """비교용 정본: 절대 경로 · 구분자 통일 · 끝 구분자 제거 · Windows 는 소문자.
    파일 존재 여부와 무관 (링크를 풀지 않음 → 링크까지 풀려면 is_under·real 사용)."""
    s = _strip_long_prefix(from_bash(os.fspath(p)))
    if base is not None and not os.path.isabs(s):
        s = os.path.join(from_bash(os.fspath(base)), s)
    s = os.path.abspath(s)
    s = os.path.normcase(s) if IS_WIN else os.path.normpath(s)
    return s


def real(p) -> str:
    """링크·정션을 푼 실제 위치의 정본 (없는 경로는 있는 부분까지)."""
    s = _strip_long_prefix(from_bash(os.fspath(p)))
    return canon(os.path.realpath(s))


def is_under(p, root) -> bool:
    """p 가 root 와 같거나 그 안인가 — 둘 다 실제 위치로 풀어 비교 (..·링크로 밖에 나가는 것 거부)."""
    a, b = real(p), real(root)
    if a == b:
        return True
    try:
        return os.path.commonpath([a, b]) == b
    except ValueError:      # 드라이브가 다름
        return False


def same(a, b) -> bool:
    return canon(a) == canon(b)


def home() -> Path:
    return Path(os.path.expanduser("~"))


def project_root() -> Path:
    """kit 루트: CLAUDE_PROJECT_DIR → 이 파일 위치(.claude/scripts/lib 의 세 단계 위)."""
    env = os.environ.get("CLAUDE_PROJECT_DIR") or os.environ.get("ORCHESTRATION_ROOT")
    if env:
        return Path(from_bash(env))
    return Path(__file__).resolve().parents[3]


def state_dir() -> Path:
    return project_root() / ".claude" / "state"


KIT_MANIFEST_REL = (".claude", "state", "kit-merge-manifest.json")


def is_kit_repo(root) -> bool:
    """키트 저장소 자체인가 = setup/modules 있음(키트에만) + kit-merge-manifest.json 없음(전파 대상에만 생김).
    12-25 검토자 B12: .claude-plugin/plugin.json·plugins/exec_orch 는 전파 대상(IFRS·ICMAI)에도 복사돼 그것으로 판정하면 대상도 키트로 봄
    (independent_verifier._configured_test_dirs 실측) · install-git-hooks.sh pre-push 와 같은 기준 (CLI: python paths.py is-kit <폴더> · 종료 코드 0=키트)."""
    r = Path(from_bash(str(root)))
    return (r / "setup" / "modules").is_dir() and not r.joinpath(*KIT_MANIFEST_REL).exists()


def has_kit_files(root) -> bool:
    """키트에서 받은 파일이 있는가 (.claude-plugin/plugin.json + plugins/exec_orch) — 키트 자신과 전파 대상 모두 참."""
    r = Path(from_bash(str(root)))
    return (r / ".claude-plugin" / "plugin.json").is_file() and (r / "plugins" / "exec_orch").is_dir()


def is_propagated_target(root) -> bool:
    """키트를 받은 전파 대상인가 = 키트 아님 + (전파 기록 있음 또는 키트 파일 있음).
    12-25 B12 설계 검증 D1: «키트가 아니면 전부 대상» 으로 보면 키트와 무관한 저장소(시험용 임시 저장소 포함)까지 가벼운 게이트가 된다
    → 키트를 받은 흔적이 있는 저장소만 대상 (manifest 는 git 제외라 다른 PC 새 클론엔 없음 → 키트 파일로도 판정)."""
    r = Path(from_bash(str(root)))
    return (not is_kit_repo(r)) and (r.joinpath(*KIT_MANIFEST_REL).exists() or has_kit_files(r))


TARGETS_FILE_ENV = "ORCH_MERGE_TARGETS_FILE"   # 등록 목록 경로 덮기 (시험·다른 목록 · 운영 목록을 건드리지 않고 전파·점검을 실제로 돌릴 때)


def targets_file(kit=None) -> Path:
    """등록 목록 파일 정본 경로 = <kit>/.claude/state/merge-targets.txt (환경 변수 ORCH_MERGE_TARGETS_FILE 이 있으면 그것)."""
    env = os.environ.get(TARGETS_FILE_ENV)
    if env:
        return Path(from_bash(env))
    reg = Path(from_bash(str(kit))) if kit else project_root()
    return reg / ".claude" / "state" / "merge-targets.txt"


def registered_targets(kit=None) -> list:
    """등록된 전파 대상 경로 전부 (정본 <kit>/.claude/state/merge-targets.txt · 중복 제거 · 주석·빈 줄 제외 · BOM 허용 · 없는 폴더도 포함
    = 호출부가 «건너뜀(경로 없음)» 으로 센다). 12-25 사용자 «전파는 모든 솔루션에 동적으로» — 솔루션 이름·경로를 코드에 쓰지 않는다."""
    reg = targets_file(kit)
    try:
        lines = reg.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return []
    out, seen = [], set()
    for ln in lines:
        t = ln.strip()
        if not t or t.startswith("#"):
            continue
        p = Path(from_bash(t))
        k = canon(p)
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def long_paths_enabled() -> bool | None:
    """Windows 레지스트리 LongPathsEnabled (None = 읽을 수 없음 · Windows 아님 = True)."""
    if not IS_WIN:
        return True
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\FileSystem") as k:
            return bool(winreg.QueryValueEx(k, "LongPathsEnabled")[0])
    except OSError:
        return None


def long_ok(p) -> bool:
    """Windows 260자 한계 안인가 · 긴 경로 허용이 켜져 있으면 True (git 은 core.longpaths 가 별도)."""
    if not IS_WIN or long_paths_enabled():
        return True
    return len(canon(p)) < MAX_PATH


if __name__ == "__main__":   # 진단: python paths.py doctor · 키트 판정: python paths.py is-kit <폴더> (0=키트 · 1=아님)
    if sys.argv[1:2] == ["is-kit"]:
        sys.exit(0 if is_kit_repo(sys.argv[2] if len(sys.argv) > 2 else project_root()) else 1)
    if sys.argv[1:2] == ["doctor"]:
        import subprocess
        g = subprocess.run(["git", "config", "--global", "core.longpaths"], capture_output=True, text=True)
        print(f"LongPathsEnabled={long_paths_enabled()} · git core.longpaths={g.stdout.strip() or '(없음)'} · project_root={project_root()}")
