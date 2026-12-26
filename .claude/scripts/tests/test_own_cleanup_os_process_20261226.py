"""12-26 결함 점검 영역0: own-cleanup 이 작업 위치를 못 읽는 같은 사용자 OS 구성 요소(관리자 권한 Taskmgr·ctfmon·TabTip 등)가
폴더 뒤에 하나라도 뜨면 «프로세스 확인 불가» 로 전부 보존해 정리가 매번 0건이었다 (17:39 보존 305).
알려진 OS 구성 요소 이름 + 그 이름의 정해진 OS 폴더(환경 변수 기준) + 대상 폴더 밖일 때만 제외 · 그 밖(셸·세션 도구·위장·실행 파일 못 읽음)은
종전처럼 보존 (53·54차 설계 검증). 설정 OWN_CLEANUP_OS_UI. 옛 판 지정: OC_SRC."""
import importlib.util
import os
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = os.environ.get("OC_SRC") or str(ROOT / ".claude" / "scripts" / "own-cleanup.py")
psutil = pytest.importorskip("psutil")


def _oc():
    spec = importlib.util.spec_from_file_location("oc_osproc", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._PROCS = None
    return m


class P:
    def __init__(self, info):
        self.info = info

    def is_running(self):
        return True


_SYS = os.environ.get("SystemRoot") or os.environ.get("windir") or ""
pytestmark = pytest.mark.skipif(not _SYS, reason="SystemRoot 없음 (Windows 아님)")


def _with(monkeypatch, exe):
    me = psutil.Process().username()

    def fake_iter(attrs, ad_value=None):
        info = {"pid": 7, "name": "x", "cmdline": ad_value, "cwd": ad_value, "username": me,
                "create_time": time.time() + 9, "exe": ad_value if exe is None else exe}
        return [P(info)]
    monkeypatch.setattr(psutil, "process_iter", fake_iter)


def test_os_component_with_visible_exe_does_not_block(tmp_path, monkeypatch):
    _with(monkeypatch, os.path.join(_SYS, "System32", "Taskmgr.exe"))
    assert _oc()._users_of(tmp_path, "") is None


@pytest.mark.parametrize("exe", [os.path.join(_SYS, "System32", "cmd.exe"), r"C:\tools\py\python.exe", None])
def test_shell_or_unreadable_exe_still_kept(tmp_path, monkeypatch, exe):
    _with(monkeypatch, exe)
    assert "확인 불가" in (_oc()._users_of(tmp_path, "") or "")


# 53차 설계 검증 D1~D3: 이름만으로 제외하면 폴더 안 실행 파일·이름 위장·OS 폴더의 세션 도구까지 빠짐 → 셋 다 보존이어야 함
def test_exe_inside_folder_kept_even_with_os_name(tmp_path, monkeypatch):
    _with(monkeypatch, str(tmp_path / "Taskmgr.exe"))
    assert "확인 불가" in (_oc()._users_of(tmp_path, "") or "")


def test_os_name_outside_os_folder_kept(tmp_path, monkeypatch):
    _with(monkeypatch, r"C:\tools\fake\ctfmon.exe")
    assert "확인 불가" in (_oc()._users_of(tmp_path, "") or "")


@pytest.mark.parametrize("name", ["robocopy.exe", "svn.exe", "msedge.exe"])
def test_session_tool_in_os_folder_kept(tmp_path, monkeypatch, name):
    _with(monkeypatch, os.path.join(_SYS, "System32", name))
    assert "확인 불가" in (_oc()._users_of(tmp_path, "") or "")


def test_extra_os_name_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("OWN_CLEANUP_OS_UI", "sihost")
    _with(monkeypatch, os.path.join(_SYS, "System32", "sihost.exe"))
    assert _oc()._users_of(tmp_path, "") is None


# 54차 D1·D2·D5: 사용자가 쓸 수 있는 OS 폴더 아래 위장 exe 는 보존 · 기본 이름은 «-이름» 으로 뺄 수 있음
@pytest.mark.parametrize("sub", [("Temp",), ("System32", "spool", "drivers", "color")])
def test_spoof_in_writable_os_subdir_kept(tmp_path, monkeypatch, sub):
    _with(monkeypatch, os.path.join(_SYS, *sub, "ctfmon.exe"))
    assert "확인 불가" in (_oc()._users_of(tmp_path, "") or "")


def test_spoof_in_programdata_kept(tmp_path, monkeypatch):
    pd = os.environ.get("ProgramData") or str(tmp_path / "pd")
    _with(monkeypatch, os.path.join(pd, "x", "Taskmgr.exe"))
    assert "확인 불가" in (_oc()._users_of(tmp_path, "") or "")


def test_default_name_removed_by_config(tmp_path, monkeypatch):
    monkeypatch.setenv("OWN_CLEANUP_OS_UI", "-taskmgr")
    _with(monkeypatch, os.path.join(_SYS, "System32", "Taskmgr.exe"))
    assert "확인 불가" in (_oc()._users_of(tmp_path, "") or "")


# 55차 #2·#3: 환경 변수 상대 경로는 기준으로 안 씀 · 설정으로 셸·세션 도구를 OS 구성 요소로 넣을 수 없음
def test_relative_env_value_not_trusted(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SystemRoot", "fakewin")
    monkeypatch.delenv("windir", raising=False)
    _with(monkeypatch, str(tmp_path / "fakewin" / "System32" / "Taskmgr.exe"))
    assert "확인 불가" in (_oc()._users_of(tmp_path / "other", "") or "")


@pytest.mark.parametrize("name", ["cmd", "powershell.exe", "svn", "python3.12",
                                  # 57차 결함 3: 거부 목록에 빠졌던 System32 파일·셸 도구
                                  "esentutl", "notepad", "cacls", "clip", "certreq", "print", "label"])
def test_config_cannot_add_shell_or_session_tool(tmp_path, monkeypatch, name):
    monkeypatch.setenv("OWN_CLEANUP_OS_UI", name)
    exe = name if name.endswith(".exe") else name + ".exe"
    _with(monkeypatch, os.path.join(_SYS, "System32", exe))
    assert "확인 불가" in (_oc()._users_of(tmp_path, "") or "")


def test_61_systemapps_name_effective_when_configured(tmp_path, monkeypatch):
    """60차 O1: SystemApps\\<패키지>\\ 아래 exe(SearchHost 등)는 설정에 넣어도 System32 만 인정해 효과가 없었다."""
    monkeypatch.setenv("OWN_CLEANUP_OS_UI", "searchhost")
    _with(monkeypatch, os.path.join(_SYS, "SystemApps", "MicrosoftWindows.Client.CBS_cw5n1h2txyewy", "SearchHost.exe"))
    assert _oc()._users_of(tmp_path, "") is None


def test_61_systemapps_spoof_in_system32_subdir_kept(tmp_path, monkeypatch):
    monkeypatch.setenv("OWN_CLEANUP_OS_UI", "searchhost")
    _with(monkeypatch, os.path.join(_SYS, "Temp", "x", "SearchHost.exe"))
    assert "확인 불가" in (_oc()._users_of(tmp_path, "") or "")

