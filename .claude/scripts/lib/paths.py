"""경로 처리 정본 (뿌리 2 첫 항목 · 12-24 사용자 «경로 보정을 매번 따로 하지 않기»).

kit 안 경로 정규화·Git Bash 변환·사용자 폴더 계산은 이 모듈만 쓴다 (다른 곳 직접 처리 = 금지 시험 대상).
- canon(p)            비교용 정본 문자열 (절대 · 구분자 통일 · \\\\?\\ 제거 · Windows 대소문자 무시)
- from_bash(p)        /c/a/b → C:\\a\\b (Windows 에서만 · 그 밖은 그대로)
- to_bash(p)          C:\\a\\b → /c/a/b
- is_under(p, root)   p 가 root 안(같음 포함)인가 · 링크·정션은 실제 위치로 풀어서
- home() · project_root() · state_dir()   하드코딩 없이 찾음
- long_ok(p)          Windows 260자 한계 안인가 (긴 경로 허용이 켜져 있으면 항상 True)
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


if __name__ == "__main__":   # 진단: python paths.py doctor
    if sys.argv[1:2] == ["doctor"]:
        import subprocess
        g = subprocess.run(["git", "config", "--global", "core.longpaths"], capture_output=True, text=True)
        print(f"LongPathsEnabled={long_paths_enabled()} · git core.longpaths={g.stdout.strip() or '(없음)'} · project_root={project_root()}")
