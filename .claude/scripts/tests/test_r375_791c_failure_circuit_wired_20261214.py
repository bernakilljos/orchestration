"""R375 791cb106 배선 시험 — 실제 호출 경로 2곳에 생성 실패 주입.

1) statusline_context._git_porcelain (렌더마다 git status · 실패는 캐시 안 해 매번 재실행되던 경로)
2) tool-dispatch._spawn_start → _spawn_collect → _spawn_with_circuit (위임 훅 bash 실행 · rc 0xC0000142 가 «ok» 로 기록되던 경로)

모두 tmp_path 안에서만 (실제 kit state·log 미사용). 가짜 실행기는 프로세스를 만들지 않는다.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent
LIB = SCRIPTS / "lib"
HOOK = SCRIPTS.parent / "hooks" / "tool-dispatch.py"
DLL_RC = 3221225794            # 0xC0000142 STATUS_DLL_INIT_FAILED (Windows 가 돌려주는 부호 없는 값)
DLL_RC_SIGNED = -1073741502

sys.path.insert(0, str(LIB))
import failure_circuit as fc  # noqa: E402


def _log_lines(p: Path):
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


# ── 분류 (종전 결함 반례 포함) ─────────────────────────────────────────
def test_classify_ntstatus_signed_and_unsigned():
    assert fc.classify(DLL_RC)["class"] == "dll_init"
    assert fc.classify(DLL_RC_SIGNED)["class"] == "dll_init"
    assert fc.classify(0xC000012D)["class"] == "resource_exhausted"
    assert fc.classify(0xC0000135)["class"] == "environment"


def test_classify_oserror_winerror_and_errno():
    e = OSError(12, "페이징 파일이 너무 작습니다")
    e.winerror = 1455                       # Windows 가 채우는 속성 (다른 OS 에서도 같은 판정이 되게 직접 지정)
    assert fc.classify(exc=e)["class"] == "resource_exhausted"
    e5 = OSError(13, "액세스가 거부되었습니다")
    e5.winerror = 5
    assert fc.classify(exc=e5)["class"] == "permission"
    assert fc.classify(exc=FileNotFoundError(2, "no file"))["class"] == "not_found"
    assert fc.classify(exc=subprocess.TimeoutExpired(["git"], 3))["class"] == "timeout"


def test_classify_small_exit_codes_are_not_spawn_failures():
    """종전 결함: rc 2 = not_found · rc 5 = permission · 'room' 안의 oom = 자원 부족 → 프로그램 종료 코드를 생성 실패로 오판."""
    assert fc.classify(2)["class"] == "other"          # tool-dispatch rc 2 = 정책 차단
    assert fc.classify(5)["class"] == "other"
    assert fc.classify(1, "no room left in the meeting")["class"] == "other"
    assert fc.classify(128, "fatal: not a git repository")["class"] == "other"


# ── 1) 상태줄 git status ─────────────────────────────────────────────
def _load_statusline():
    spec = importlib.util.spec_from_file_location("sl_791c", SCRIPTS / "statusline_context.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _proj(tmp_path: Path) -> Path:
    p = tmp_path / "proj"
    (p / ".git").mkdir(parents=True)
    (p / ".claude").mkdir()
    return p


def test_statusline_git_dll_init_bounded_retry_circuit_and_single_summary(tmp_path, monkeypatch):
    m = _load_statusline()
    proj = _proj(tmp_path)
    calls = []

    def fail(argv, **kw):
        calls.append(list(argv))
        return subprocess.CompletedProcess(argv, DLL_RC, "", "")
    monkeypatch.setattr(subprocess, "run", fail)

    def render():
        m._MEMO.clear()                     # 렌더 1회 = 새 프로세스 (실제로는 렌더마다 python 새로 기동)
        return m._git_porcelain(str(proj))

    log = proj / ".claude" / "logs" / "failure-circuit.log"
    assert render() is None and len(calls) == 2           # 1회차: 1번 + DLL 실패 재시도 1번 (상한)
    assert len(_log_lines(log)) == 1 and "dll_init" in _log_lines(log)[0]
    assert render() is None and len(calls) == 3           # 2회차: 같은 지문 연속 → 차단 시작 · 재시도 없음
    assert len(_log_lines(log)) == 2 and "차단 시작" in _log_lines(log)[1]
    for _ in range(5):                                     # 차단 중: git 을 다시 띄우지 않음 · 기록도 없음
        assert render() is None
    assert len(calls) == 3 and len(_log_lines(log)) == 2
    assert all(c[:2] == ["git", "--no-optional-locks"] for c in calls)

    # 대기 끝(시계 이동) + git 회복 → 탐침 1회 성공 · 결과 종전과 같음 · 회복 1줄 · 상태 정리
    st = json.loads((proj / ".claude" / "state" / "failure-circuit.json").read_text(encoding="utf-8"))
    for e in st.values():
        e["opened_at"] = 0
    (proj / ".claude" / "state" / "failure-circuit.json").write_text(json.dumps(st), encoding="utf-8")
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append(list(argv)) or
                        subprocess.CompletedProcess(argv, 0, " M a.py\n", ""))
    assert render() == [" M a.py"] and len(calls) == 4
    assert "회복" in _log_lines(log)[-1] and len(_log_lines(log)) == 3
    assert json.loads((proj / ".claude" / "state" / "failure-circuit.json").read_text(encoding="utf-8")) == {}


def test_statusline_git_oserror_1455_retried_once(tmp_path, monkeypatch):
    m = _load_statusline()
    proj = _proj(tmp_path)
    calls = []

    def boom(argv, **kw):
        calls.append(1)
        e = OSError(12, "페이징 파일이 너무 작습니다")
        e.winerror = 1455
        raise e
    monkeypatch.setattr(subprocess, "run", boom)
    m._MEMO.clear()
    assert m._git_porcelain(str(proj)) is None and len(calls) == 2
    assert "resource_exhausted" in _log_lines(proj / ".claude" / "logs" / "failure-circuit.log")[0]


def test_statusline_git_non_transient_not_retried(tmp_path, monkeypatch):
    """정상 재시도 보존: rc 128(저장소 아님 등) 은 재시도 없이 종전처럼 None · 렌더마다 1회 (차단은 3회 연속 뒤)."""
    m = _load_statusline()
    proj = _proj(tmp_path)
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append(1) or
                        subprocess.CompletedProcess(argv, 128, "", "fatal: not a git repository"))
    for n in (1, 2):
        m._MEMO.clear()
        assert m._git_porcelain(str(proj)) is None and len(calls) == n


def test_statusline_git_success_path_unchanged(tmp_path, monkeypatch):
    m = _load_statusline()
    proj = _proj(tmp_path)
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append(kw) or
                        subprocess.CompletedProcess(argv, 0, "?? new.txt\n M b.py\n", ""))
    m._MEMO.clear()
    assert m._git_porcelain(str(proj)) == ["?? new.txt", " M b.py"]
    assert len(calls) == 1 and calls[0]["timeout"] == 3 and calls[0]["cwd"] == str(proj)
    assert not (proj / ".claude" / "state" / "failure-circuit.json").exists()   # 성공 경로는 회로 상태를 만들지 않음
    assert not (proj / ".claude" / "logs" / "failure-circuit.log").exists()


# ── 2) tool-dispatch 위임 훅 ─────────────────────────────────────────
def _load_dispatch():
    sys.path.insert(0, str(HOOK.parent))
    spec = importlib.util.spec_from_file_location("td_791c", HOOK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class _FakeProc:
    """프로세스를 만들지 않는 Popen 대역 — 지정 종료 코드로 즉시 끝남."""
    pid = 0

    def __init__(self, rc, out=b""):
        self.returncode, self._out = rc, out

    def communicate(self, data=None, timeout=None):
        return self._out, b""

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        pass


def _run_spawn(m, common, rcs, problems, name="pre-commit-secrets"):
    """실제 _spawn_start → _spawn_collect → _spawn_with_circuit 1회 (본 루프와 같은 순서)."""
    sp = common.Spawn("hook.sh")
    sb = m._spawn_start(sp, b"{}")
    res, perr = m._spawn_collect(sb, 5)
    return m._spawn_with_circuit(name, sp, sb, res, perr, b"{}", __import__("time").perf_counter() + 5, problems)


def test_tool_dispatch_dll_init_retry_bounded_circuit_and_summary(tmp_path, monkeypatch):
    m = _load_dispatch()
    import _common
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    monkeypatch.setattr(m, "SPAWN_RETRY_BACKOFF_SEC", 0.0)
    popens = []

    def fake_popen(argv, **kw):
        popens.append(argv)
        return _FakeProc(DLL_RC)
    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    p1: list = []
    res, perr, _sb, sfail = _run_spawn(m, _common, None, p1)
    assert len(popens) == 2 and sfail["class"] == "dll_init" and res.rc == DLL_RC   # 1회 + 재시도 1회 (상한)
    assert len([x for x in p1 if x.startswith("FAILCIRCUIT")]) == 1                   # 새 지문 요약 1줄
    p2: list = []
    _run_spawn(m, _common, None, p2)
    assert len(popens) == 3 and len(p2) == 1 and "차단 시작" in p2[0]                 # 연속 → 차단 · 재시도 멈춤
    for _ in range(3):
        p3: list = []
        res, perr, _sb, sfail = _run_spawn(m, _common, None, p3)
        assert p3 == [] and sfail["class"] == "dll_init"                              # 같은 원인 반복 = 기록 없음
    assert len(popens) == 6            # 회로가 열려도 필수 검사 훅 자체는 1회씩 실행 (건너뛰면 판정이 바뀜) · 재시도만 멈춤

    # 필수 검사 비정상 종료는 기존 fail-closed 그대로 (통과로 바뀌지 않음)
    closed = m._close_required([("pre-commit-secrets", res)], [])
    assert closed[0][1].rc == 2

    # 회복: 성공 → 회복 1줄 · 상태 정리
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kw: popens.append(argv) or _FakeProc(0, b"ok"))
    p4: list = []
    res, perr, _sb, sfail = _run_spawn(m, _common, None, p4)
    assert sfail is None and res.rc == 0 and len(popens) == 7
    assert len(p4) == 1 and "회복" in p4[0]
    assert json.loads((tmp_path / ".claude" / "state" / "failure-circuit.json").read_text(encoding="utf-8")) == {}


def test_tool_dispatch_retry_success_after_one_dll_failure(tmp_path, monkeypatch):
    m = _load_dispatch()
    import _common
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    monkeypatch.setattr(m, "SPAWN_RETRY_BACKOFF_SEC", 0.0)
    seq = [DLL_RC, 0]
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kw: _FakeProc(seq.pop(0), b"{}"))
    p: list = []
    res, perr, _sb, sfail = _run_spawn(m, _common, None, p)
    assert sfail is None and res.rc == 0 and perr is None and seq == []                # 2번째 시도 결과가 쓰임
    assert any("재시도 1회 성공" in x for x in p)


def test_tool_dispatch_policy_block_and_normal_exit_untouched(tmp_path, monkeypatch):
    """rc 2(정책 차단)·rc 1 은 생성 실패가 아님 → 재시도·회로·기록 없음 · 상태 파일도 만들지 않음."""
    m = _load_dispatch()
    import _common
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    for rc in (2, 1, 0):
        popens = []
        monkeypatch.setattr(subprocess, "Popen", lambda argv, **kw: popens.append(1) or _FakeProc(rc))
        p: list = []
        res, perr, _sb, sfail = _run_spawn(m, _common, None, p)
        assert (res.rc, perr, sfail, p, len(popens)) == (rc, None, None, [], 1)
    assert not (tmp_path / ".claude" / "state" / "failure-circuit.json").exists()


def test_tool_dispatch_popen_oserror_1455_classified_and_retried(tmp_path, monkeypatch):
    m = _load_dispatch()
    import _common
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    monkeypatch.setattr(m, "SPAWN_RETRY_BACKOFF_SEC", 0.0)
    n = []

    def boom(argv, **kw):
        n.append(1)
        e = OSError(12, "페이징 파일이 너무 작습니다")
        e.winerror = 1455
        raise e
    monkeypatch.setattr(subprocess, "Popen", boom)
    p: list = []
    res, perr, _sb, sfail = _run_spawn(m, _common, None, p)
    assert len(n) == 2 and res is None and perr.startswith("SPAWN-FAIL") and sfail["class"] == "resource_exhausted"
    assert len(p) == 1 and "resource_exhausted" in p[0]
