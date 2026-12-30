"""12-11 사용자 지시 — 물리 RAM 사용률별 서브에이전트·멀티에이전트 동시 실행 수 (16GB 기준 · 큰/작은 RAM 환산).
정본: lib/repair_sandbox.agent_counts_by_memory · 표: .claude/config/sandbox-policy.json agent_counts_by_memory."""
import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import repair_sandbox as rs  # noqa: E402

POL = rs._policy()


def cm(pct, total=15.69, free_gb=8.0, phys_free=4.0):
    return {"measured": True, "percent": 50.0, "used_gb": 10, "limit_gb": 20, "free_gb": free_gb,
            "phys_free_gb": phys_free, "phys_total_gb": total, "phys_percent": pct}


def rng(kind, pct, total=15.69):
    r = rs.agent_counts_by_memory(kind, cm(pct, total), POL)
    assert r["measured"]
    return r["min"], r["max"]


# 사용자 원문 표 그대로 (16GB · OS 가 보는 15.69GB 도 16GB 로)
SUB16 = [(0, (6, 10)), (49.9, (6, 10)), (50, (4, 6)), (55, (4, 6)), (64.9, (4, 6)), (65, (2, 3)), (79.9, (2, 3)),
         (80, (1, 1)), (89.9, (1, 1)), (90, (0, 0)), (100, (0, 0))]
MULTI16 = [(0, (4, 6)), (40, (4, 6)), (40.1, (3, 4)), (49.9, (3, 4)), (50, (2, 3)), (59.9, (2, 3)), (60, (1, 2)),
           (69.9, (1, 2)), (70, (1, 1)), (79.9, (1, 1)), (80, (0, 0)), (95, (0, 0))]   # 공용 표 (이 PC 90 은 sandbox-policy.local.json · 시험 중 무시)


@pytest.mark.parametrize("pct,want", SUB16)
def test_subagent_table_16gb(pct, want, monkeypatch):
    monkeypatch.setattr(rs.os, "cpu_count", lambda: 64)
    assert rng("subagent", pct) == want


@pytest.mark.parametrize("pct,want", MULTI16)
def test_multiagent_table_16gb(pct, want, monkeypatch):
    monkeypatch.setattr(rs.os, "cpu_count", lambda: 64)
    assert rng("multiagent", pct) == want


def test_scaling_by_total_ram_monotonic_and_safety_zero_kept(monkeypatch):
    """8GB 는 줄이고 32·64·128·256 은 늘림 (64 이상 상한 4배) · 대기/제한 구간은 모든 크기에서 0 · 0 아닌 구간은 최소 1."""
    monkeypatch.setattr(rs.os, "cpu_count", lambda: 512)
    sizes = [7.8, 15.69, 31.7, 63.6, 127.5, 255.0]
    for kind, pcts in (("subagent", [30, 60, 70, 85, 95]), ("multiagent", [30, 45, 55, 65, 75, 85, 95])):
        for pct in pcts:
            maxes = [rng(kind, pct, t)[1] for t in sizes]
            assert maxes == sorted(maxes), (kind, pct, maxes)
            if rng(kind, pct)[1] == 0:
                assert set(maxes) == {0}, (kind, pct, maxes)
            else:
                assert min(maxes) >= 1
    assert rng("subagent", 30, 7.8) == (3, 5) and rng("subagent", 30, 31.7) == (12, 20) and rng("subagent", 30, 255.0) == (24, 40)
    assert rng("multiagent", 95, 255.0) == (0, 0) and rng("subagent", 95, 255.0) == (0, 0)


def test_cpu_cores_cap(monkeypatch):
    monkeypatch.setattr(rs.os, "cpu_count", lambda: 4)
    assert rng("subagent", 30, 127.5) == (4, 4)


def test_unmeasured_or_bad_policy_is_conservative_one():
    for bad in ({}, {"measured": False}, cm(float("nan")), cm(50, total=0)):
        r = rs.agent_counts_by_memory("subagent", bad, POL)
        assert (r["measured"], r["min"], r["max"]) == (False, 1, 1)
    r = rs.agent_counts_by_memory("subagent", cm(30), {"agent_counts_by_memory": {}})
    assert (r["measured"], r["max"]) == (False, 1)


def test_table_comes_from_policy_not_code(monkeypatch):
    """위반 주입: 정책 표를 바꾸면 결과가 따라 바뀌어야 한다 (코드에 경계 숫자 하드코딩 X)."""
    monkeypatch.setattr(rs.os, "cpu_count", lambda: 64)
    pol = copy.deepcopy(POL)
    pol["agent_counts_by_memory"]["subagent"][0] = {"lt": 50, "range": [9, 9]}
    assert rs.agent_counts_by_memory("subagent", cm(30), pol)["max"] == 9
    pol["agent_counts_by_memory"]["subagent"][0] = {"lt": 20, "range": [6, 10]}
    assert rs.agent_counts_by_memory("subagent", cm(30), pol)["max"] == 6      # 30% 가 다음 구간(4~6)으로


def test_memory_admission_uses_multiagent_table(monkeypatch):
    """멀티에이전트 동시 실행 수를 실제로 정하는 정본 memory_admission 에 연결 — 물리 RAM 표가 max_parallel 을 정함 ·
    80%↑ = 신규 실행 제한(blocked · 0) · 물리 % 가 없는 옛 측정값은 종전 판정 그대로."""
    monkeypatch.setattr(rs.os, "cpu_count", lambda: 64)
    pol = copy.deepcopy(POL)
    pol["agent_est_gb"] = 0.1
    low = rs.memory_admission(cm(30, free_gb=20, phys_free=12), pol)
    assert low["level"] == "normal" and low["max_parallel"] == 6 and "RAM 표" in low["reason"]
    mid = rs.memory_admission(cm(65, free_gb=20, phys_free=6), pol)
    assert mid["max_parallel"] == 2
    hi = rs.memory_admission(cm(92, free_gb=20, phys_free=3), pol)   # 공용 80↑ = 0
    assert hi["level"] == "blocked" and hi["max_parallel"] == 0
    old = cm(30, free_gb=20, phys_free=12)
    del old["phys_percent"]
    assert rs.memory_admission(old, pol)["max_parallel"] == rs.admission_thresholds(pol)["max_parallel"]


@pytest.mark.parametrize("n,minutes", [(1, 120), (2, 120), (3, 120), (4, 120), (0, 120), (None, 120), (50, 120)])
def test_gate_timeout_by_session_count(n, minutes, monkeypatch):
    """12-15 사용자 결정(종전 12-11 40분+세션당 20분 대체): 회귀 제한 = 세션 수와 무관하게 120분 · 측정 불가도 120분 · 상한 120분."""
    monkeypatch.setattr(rs, "active_claude_sessions", lambda: None)
    assert rs.gate_timeout_sec(POL, sessions=n)["sec"] == minutes * 60


def test_gate_timeout_policy_and_env_override(monkeypatch):
    """위반 주입: 정책 값을 바꾸면 따라 바뀐다 · REGRESSION_GATE_TIMEOUT_SEC 명시는 그대로 우선 (종전 계약)."""
    pol = copy.deepcopy(POL)
    pol["gate_timeout"]["per_extra_session_sec"] = 600
    pol["gate_timeout"]["max_sec"] = 14400
    assert rs.gate_timeout_sec(pol, sessions=3)["sec"] == 7200 + 1200
    assert rs.gate_timeout_sec({"gate_timeout": {}}, sessions=3)["sec"] == 7200   # 키 누락 = 정책과 같은 120분
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import independent_verifier as iv
    monkeypatch.setattr(rs, "active_claude_sessions", lambda: 4)
    monkeypatch.delenv("REGRESSION_GATE_TIMEOUT_SEC", raising=False)
    assert iv._gate_timeout() == 7200
    monkeypatch.setenv("REGRESSION_GATE_TIMEOUT_SEC", "900")
    assert iv._gate_timeout() == 900


def test_worker_cap_is_min_of_config_and_ram(tmp_path, monkeypatch):
    """12-11 사용자 결정: codex 2 · gemini 1 · 자원 상황에 따라 더 낮춤 — 실제 수 = 설정과 RAM 표 multiagent 상한 중 작은 값 ·
    80%↑ = 0(시작 안 함) · RAM 측정 불가 = 1 이하 · 설정 없는 모델 = RAM 표 값."""
    import json as _j
    monkeypatch.setattr(rs.os, "cpu_count", lambda: 64)
    cfg = tmp_path / "w.json"
    cfg.write_text(_j.dumps({"workers": {"codex": 2, "gemini": 1}}), encoding="utf-8")
    w = lambda m, c: rs.worker_cap(m, c, POL, cfg)["workers"]
    assert (w("codex", cm(30)), w("gemini", cm(30))) == (2, 1)          # 여유 = 설정값
    assert (w("codex", cm(75)), w("gemini", cm(75))) == (1, 1)          # 70~80% = 1
    assert (w("codex", cm(92)), w("gemini", cm(92))) == (0, 0)          # 공용 80%↑ = 신규 실행 제한
    assert w("codex", {}) == 1 and w("haiku", cm(30)) == 6               # 측정 불가 = 1 · 설정 없음 = RAM 표
    real = _j.loads((ROOT / ".claude" / "orca-workers-config.json").read_text(encoding="utf-8"))["workers"]
    assert (real["codex"], real["gemini"]) == (2, 1)                      # kit 설정 = 사용자 결정 값


# ── R375 7d3f2f6a (12-13): 볼륨 동적 감지 — 드라이브 문자·개수 하드코딩 없이 경로별 볼륨·여유·조회 실패 분리 ──
from collections import namedtuple  # noqa: E402

_U = namedtuple("_U", "total used free")
GB = 1024 ** 3


def test_volume_guard_groups_paths_by_volume_and_flags_low(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    keys = {str(a): "VOL1", str(b): "VOL2"}
    orig = rs._volume_key
    try:
        rs._volume_key = lambda p: keys.get(str(p), "VOL1")
        sizes = {str(a): _U(100 * GB, 95 * GB, 5 * GB), str(b): _U(100 * GB, 10 * GB, 90 * GB)}
        r = rs.volume_guard([a, a / "x", b], pol={"min_free_gb": 10}, usage=lambda p: sizes[p])
    finally:
        rs._volume_key = orig
    by = {v["volume"]: v for v in r["volumes"]}
    assert set(by) == {"VOL1", "VOL2"} and len(by["VOL1"]["paths"]) == 2        # 같은 볼륨 경로는 한 번만 조회
    assert by["VOL1"]["status"] == "low" and by["VOL2"]["status"] == "ok"
    assert r["write_ok"] is False


def test_volume_guard_counts_expected_write_and_unknown_on_failure(tmp_path):
    def boom(p):
        raise PermissionError(13, "거부")
    r = rs.volume_guard([tmp_path], pol={"min_free_gb": 10}, usage=lambda p: _U(100 * GB, 85 * GB, 15 * GB))
    assert r["write_ok"] is True
    r = rs.volume_guard([tmp_path], est_write_bytes=8 * GB, pol={"min_free_gb": 10},
                        usage=lambda p: _U(100 * GB, 85 * GB, 15 * GB))
    assert r["write_ok"] is False                                                  # 예상 쓰기량 반영
    r = rs.volume_guard([tmp_path], pol={"min_free_gb": 10}, usage=boom)
    assert r["write_ok"] is None and r["volumes"][0]["status"] == "unknown"          # 조회 실패 = UNKNOWN (ok 아님)


def test_volume_guard_default_paths_real_machine():
    r = rs.volume_guard()                                                          # 실제 작업·임시·증거 경로가 속한 볼륨
    assert r["volumes"] and all(v["status"] in ("ok", "low", "unknown") for v in r["volumes"])


def test_volume_guard_path_specific_write_estimates(tmp_path):
    """path별 예상 쓰기량을 dict 로 받아 각 볼륨마다 합산."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    keys = {str(a): "VOL1", str(b): "VOL2"}
    orig = rs._volume_key
    try:
        rs._volume_key = lambda p: keys.get(str(p), "VOL1")
        sizes = {str(a): _U(100 * GB, 85 * GB, 15 * GB), str(b): _U(100 * GB, 85 * GB, 15 * GB)}
        # write_paths: a 에 8GB · b 에 4GB 쓸 거라고 예상
        write_paths = {str(a): 8 * GB, str(b): 4 * GB}
        r = rs.volume_guard([a, b], write_paths=write_paths, pol={"min_free_gb": 10},
                           usage=lambda p: sizes[p])
    finally:
        rs._volume_key = orig
    by = {v["volume"]: v for v in r["volumes"]}
    # VOL1: 15GB 여유 - 8GB 예상 = 7GB < 10GB 필수 → low
    # VOL2: 15GB 여유 - 4GB 예상 = 11GB > 10GB 필수 → ok
    assert by["VOL1"]["expected_write_gb"] == 8.0 and by["VOL1"]["status"] == "low"
    assert by["VOL2"]["expected_write_gb"] == 4.0 and by["VOL2"]["status"] == "ok"
    assert r["write_ok"] is False


def test_volume_guard_policy_validation_nan_negative_empty(tmp_path):
    """NaN·negative·non-numeric policy min_free_gb → unknown (ok 로 세지 않음)."""
    r = rs.volume_guard([tmp_path], pol={"min_free_gb": float("nan")},
                       usage=lambda p: _U(100 * GB, 85 * GB, 15 * GB))
    assert r["volumes"][0]["status"] == "unknown"
    assert r["write_ok"] is None                                                   # unknown 이므로 write_ok = None

    r = rs.volume_guard([tmp_path], pol={"min_free_gb": -5},
                       usage=lambda p: _U(100 * GB, 85 * GB, 15 * GB))
    assert r["volumes"][0]["status"] == "unknown"                                  # negative = unknown (not ok)
    assert r["write_ok"] is None

    r = rs.volume_guard([tmp_path], pol={"min_free_gb": "invalid"},
                       usage=lambda p: _U(100 * GB, 85 * GB, 15 * GB))
    assert r["volumes"][0]["status"] == "unknown"                                  # non-numeric = unknown (not ok)
    assert r["write_ok"] is None

    r = rs.volume_guard([tmp_path], pol={},
                       usage=lambda p: _U(100 * GB, 85 * GB, 15 * GB))
    assert r["write_ok"] is True                                                   # 정책 없음 = 기본값 10GB



# --- R375 7d3f 2차 (ebd05f41 판정): 실제 쓰기 admission(sandbox 생성) 연결 · 읽기 전용 유지 반례 ---
from collections import namedtuple  # noqa: E402

_DU = namedtuple("_DU", "total used free")


def _create_env(monkeypatch, tmp_path, usage):
    monkeypatch.setattr(rs, "SANDBOX_ROOT", tmp_path / "sb")
    monkeypatch.setattr(rs, "memory_gate", lambda pol=None, cm=None, est_gb=None: None)
    monkeypatch.setattr(rs, "_estimate_bytes", lambda base_ref, sparse: 1024 ** 3)
    monkeypatch.setattr(rs, "_live_reservations", lambda: {})
    monkeypatch.setattr(rs, "_load_state", lambda: {})
    monkeypatch.setattr(rs, "_policy", lambda: {"min_free_gb": 10, "estimate_margin": 1.0, "max_total_active_gb": 999})
    monkeypatch.setattr(rs.shutil, "disk_usage", usage)
    monkeypatch.setattr(rs, "_git", lambda *a, **k: (_ for _ in ()).throw(AssertionError("쓰기 거부면 git 까지 가면 안 됨")))


def test_create_denies_write_when_volume_low(monkeypatch, tmp_path):
    _create_env(monkeypatch, tmp_path, lambda p: _DU(100 * 1024 ** 3, 95 * 1024 ** 3, 5 * 1024 ** 3))
    r = rs.create("g-low")
    assert r["ok"] is False and r["retryable"] and "디스크 부족" in r["reason"]


@pytest.mark.parametrize("free_gb,made", [(10.9, False), (11.1, True)])
def test_default_disk_floor_is_10gb(monkeypatch, tmp_path, free_gb, made):
    """12-29: 하한 10GB 를 고정하는 시험이 없어 기본값을 1GB 로 낮춰도 통과했다. 예상 쓰기 1GB 를 뺀 여유가 9.9GB 면 거부, 10.1GB 면 만들기 시작."""
    class Began(Exception):
        pass

    def git(*a, **k):
        raise Began
    _create_env(monkeypatch, tmp_path, lambda p: _DU(100 * 1024 ** 3, int((100 - free_gb) * 1024 ** 3), int(free_gb * 1024 ** 3)))
    monkeypatch.delenv("REPAIR_SANDBOX_MIN_FREE_GB", raising=False)
    monkeypatch.delenv("REPAIR_SANDBOX_MAX_TOTAL_GB", raising=False)
    monkeypatch.setattr(rs, "RESERVATION_FILE", tmp_path / "reservations.json")
    monkeypatch.setattr(rs, "_policy", lambda: {"estimate_margin": 1.0, "max_total_active_gb": 999})      # 정책에 값이 없을 때의 기본값
    monkeypatch.setattr(rs, "_git", git)
    if made:
        with pytest.raises(Began):
            rs.create("g-edge")
    else:
        r = rs.create("g-edge")
        assert r["ok"] is False and "디스크 부족" in r["reason"]


def test_create_waits_when_volume_unknown(monkeypatch, tmp_path):
    def boom(p):
        raise OSError("조회 실패")
    _create_env(monkeypatch, tmp_path, boom)
    r = rs.create("g-unknown")                       # 종전: shutil.disk_usage 예외가 그대로 터짐 (UNKNOWN 구분 없음)
    assert r["ok"] is False and r["retryable"] and "UNKNOWN" in r["reason"] and "읽기 전용" in r["reason"]


def test_read_only_admission_unaffected_by_low_volume(monkeypatch):
    """읽기 전용(메모리 admission·agent 수)은 볼륨이 low/unknown 이어도 그대로 — 볼륨은 쓰기 admission 에만 쓴다."""
    pol = copy.deepcopy(rs._policy())
    base = rs.memory_admission(cm(40), pol, None, 0)
    monkeypatch.setattr(rs.shutil, "disk_usage", lambda p: _DU(100, 99, 1))
    assert rs.memory_admission(cm(40), pol, None, 0)["level"] == base["level"] == "normal"
    assert rs.memory_gate(pol, cm(40), 0) is None


def test_volume_guard_empty_path_and_unknown_key_are_unknown():
    r = rs.volume_guard(paths=[""], pol={"min_free_gb": 1}, usage=lambda p: _DU(100, 1, 99))
    assert r["write_ok"] is None and r["volumes"][0]["status"] == "unknown"


# R375 ce4fcf09: CPU 축 — cm 에 cpu_percent 가 실려 올 때만 · 미측정 = UNKNOWN 보수적 · 꽉 차도 1 유지 · RAM 0 구간은 0
@pytest.mark.parametrize("load,expect_max", [(10, None), (79, 1), (95, 1)])
def test_ce4f_cpu_axis_caps_parallel(load, expect_max):
    base = rs.agent_counts_by_memory("subagent", cm(30), POL)
    c = dict(cm(30), cpu_percent=load)
    r = rs.agent_counts_by_memory("subagent", c, POL)
    cap = rs.cpu_cap(load, rs.os.cpu_count() or 1, POL)["cap"]
    assert r["cpu"]["state"] == "measured"
    assert r["max"] == max(1, min(base["max"], cap))
    if expect_max is not None:
        assert r["max"] == expect_max
    assert r["min"] <= r["max"]


@pytest.mark.parametrize("bad", [None, float("nan"), -1, 101, "x", 10 ** 400])
def test_ce4f_cpu_unknown_is_conservative(bad):
    r = rs.agent_counts_by_memory("subagent", dict(cm(30), cpu_percent=bad), POL)
    assert r["cpu"]["state"] == "unknown" and "UNKNOWN" in r["reason"]
    assert r["max"] == r["min"]          # 구간 최소값 (최대 병렬 복귀 X)


def test_ce4f_no_cpu_key_keeps_ram_table_and_ram_zero_stays_zero():
    assert rs.agent_counts_by_memory("subagent", cm(30), POL)["cpu"] is None
    r = rs.agent_counts_by_memory("subagent", dict(cm(95), cpu_percent=5), POL)
    assert r["max"] == 0                 # RAM 대기 구간은 CPU 여유가 있어도 0


def test_ce4f_bad_cpu_target_policy_is_unknown():
    pol = copy.deepcopy(POL)
    pol["gate_cpu_target_pct"] = "abc"
    assert rs.cpu_cap(10, 16, pol)["state"] == "unknown"


# ── R375 7d59cb7b (12-17): AUTO_DEV 실제 실행 경로(setup/scripts/auto-dev-wrapper.bat)가 자원 상한(worker-cap)을 쓴다 ──
import os as _os  # noqa: E402
import shutil as _sh  # noqa: E402
import subprocess as _sp  # noqa: E402

_WRAP = ROOT / "setup" / "scripts" / "auto-dev-wrapper.bat"


def _run_wrapper(tmp_path, cap, flag=True, stop=None, claude_rc=0, hold=False):
    """래퍼를 설치 위치 모양(<대상>/.claude/scripts/)으로 복사해 실행 · python·claude 는 가짜(PATH 맨 앞)라 실제 Claude·예약 작업 없음.
    cap = 가짜 worker-cap 출력 («FAIL» = 출력 없이 실패). 반환 = (종료 코드, Claude 실행 여부, python 이 받은 인자, 로그)."""
    sdir = tmp_path / "t" / ".claude" / "scripts"
    sdir.mkdir(parents=True)
    _sh.copyfile(_WRAP, sdir / "auto-dev-wrapper.bat")
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    if flag:
        (tmp_path / "t" / ".claude" / "auto-dev-enabled").write_text("enabled", encoding="utf-8")
    if stop:
        ((home if stop == "NO-SCHTASKS" else tmp_path / "t") / ".claude" / stop).write_text("", encoding="utf-8")
    lock = tmp_path / "t" / ".claude" / "state" / "auto-dev.lock"
    lock.parent.mkdir()
    lock.write_text("stale", encoding="utf-8")         # 예전 실행이 남긴 파일 자체는 막지 않는다
    stub = tmp_path / "stub"
    stub.mkdir()
    (stub / "python.cmd").write_bytes(
        b'@echo off\r\necho %*> "%FAKE_ARGS%"\r\nif "%FAKE_CAP%"=="FAIL" (\r\n  echo stub-fail 1>&2\r\n  exit /b 1\r\n)\r\n'
        b'echo stub-reason 1>&2\r\necho %FAKE_CAP%\r\n')
    (stub / "claude.cmd").write_bytes(b'@echo off\r\ncd > "%FAKE_MARK%"\r\nexit /b %FAKE_RC%\r\n')
    sysroot = _os.environ.get("SystemRoot", r"C:\Windows")
    env = {k: v for k, v in _os.environ.items() if k.upper() != "PATH"}
    env.update(PATH=_os.pathsep.join([str(stub), str(Path(sysroot) / "System32")]), FAKE_CAP=str(cap),
               FAKE_ARGS=str(tmp_path / "args.txt"), FAKE_MARK=str(tmp_path / "ran.txt"), FAKE_RC=str(claude_rc), USERPROFILE=str(home))
    # 다른 실행이 잠금 파일을 쥔 상태 = 쓰기로 열어 둠 (cmd 의 «9>» 는 다른 쪽이 쓰기로 연 파일을 열지 못함 · 겹침 시험이 아닐 때는 아무도 열지 않음)
    held = open(lock, "r+") if hold else None
    try:
        r = _sp.run(["cmd", "/d", "/c", str(sdir / "auto-dev-wrapper.bat")], capture_output=True, env=env, timeout=120,
                    stdin=_sp.DEVNULL, creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
    finally:
        if held:
            held.close()
    args = (tmp_path / "args.txt").read_text(errors="replace") if (tmp_path / "args.txt").exists() else ""
    logs = "".join(f.read_text(encoding="utf-8", errors="replace") for f in (tmp_path / "t").rglob("auto-dev.log"))
    return r.returncode, (tmp_path / "ran.txt").exists(), args, logs


@pytest.mark.skipif(_os.name != "nt" or not _sh.which("cmd"), reason="Windows cmd 전용")
@pytest.mark.skipif(not _WRAP.is_file(), reason="auto-dev-wrapper.bat 없음 (kit 밖 대상 · setup/ 은 전파되지 않음)")
@pytest.mark.parametrize("cap,runs", [("2", True), ("1", True), ("0", False), ("FAIL", False)])
def test_7d59_autodev_wrapper_uses_worker_cap(tmp_path, cap, runs):
    """여유(2)·보수적(1 · 측정 불가 때 worker-cap 이 돌려주는 값) = 실행 · 부족(0) = 이번 회차 건너뜀(Claude 미실행·사유 로그) ·
    값을 못 받음(python·스크립트 실패) = 자원을 모르므로 실행하지 않고 실패 3 + «unknown» 사유 로그 (판정 30798f94 · 종전 = 실행하고 성공 0).
    정본 CLI = repair_sandbox.py worker-cap claude."""
    rc, ran, args, logs = _run_wrapper(tmp_path, cap)
    assert rc == (3 if cap == "FAIL" else 0)
    assert "worker-cap claude" in args and "repair_sandbox.py" in args and str(Path("scripts") / "lib") in args
    assert ran is runs
    if cap == "0":
        assert "skipped" in logs and "stub-reason" in logs and "completed" not in logs     # 사유(stderr)도 로그에 남는다
    if cap == "FAIL":
        assert "unknown" in logs and "stub-fail" in logs


@pytest.mark.skipif(_os.name != "nt" or not _sh.which("cmd"), reason="Windows cmd 전용")
@pytest.mark.skipif(not _WRAP.is_file(), reason="auto-dev-wrapper.bat 없음 (kit 밖 대상 · setup/ 은 전파되지 않음)")
@pytest.mark.parametrize("kw,rc,runs,log", [
    ({}, 0, True, "completed"), ({"claude_rc": 7}, 7, True, "FAILED: claude exit 7"), ({"flag": False}, 0, False, "no auto-dev-enabled flag"),
    ({"stop": "orca-stopped"}, 0, False, "orca-stopped"), ({"stop": "NO-SCHTASKS"}, 0, False, "NO-SCHTASKS"),
    ({"hold": True}, 0, False, "already running")], ids=["ok", "claude-fails", "flag-off", "stopped", "kill-switch", "locked"])
def test_7d59_autodev_wrapper_root_flags_lock_and_result(tmp_path, kw, rc, runs, log):
    """판정 30798f94: 프로젝트 루트에서 실행(종전 = .claude 안) · 끔 표시를 실제로 봄 · .cmd 뒤 단계도 실행 · 실패를 성공으로 알리지 않음 · 겹침 방지."""
    got, ran, _args, logs = _run_wrapper(tmp_path, "2", **kw)
    assert (got, ran) == (rc, runs) and log in logs
    assert not (tmp_path / "t" / ".claude" / ".claude").exists()             # 로그·상태가 안쪽 엉뚱한 폴더에 생기지 않음
    if runs:
        assert Path((tmp_path / "ran.txt").read_text(errors="replace").strip()) == tmp_path / "t"


def test_7d59_worker_cap_claude_by_resource_state():
    """같은 정본 함수가 자원 조건별로 다른 값을 낸다 (kit 실제 설정·정책): 여유 = 설정값 · RAM 80%↑ = 0 · CPU 포화 = 1 ·
    측정 불가 = 보수적 1 과 사유 · CPU 만 측정 불가 = 구간 최소값."""
    conf = rs.worker_cap("claude", cm(30))["config"]
    w = lambda c: rs.worker_cap("claude", c)
    assert isinstance(conf, int) and conf >= 1
    assert w(dict(cm(30), cpu_percent=5.0))["workers"] == conf
    assert w(dict(cm(92), cpu_percent=5.0))["workers"] == 0   # 공용 80%↑ = 0
    assert w(dict(cm(30), cpu_percent=99.0))["workers"] == 1
    u = w({"measured": False, "reason": "x"})
    assert u["workers"] == 1 and u["ram_measured"] is False and "측정 불가" in u["reason"]
    assert 1 <= w(dict(cm(30), cpu_percent=None))["workers"] <= conf


def test_7d59_worker_cap_honors_common_admission_blocked():
    """판정 3369 «공용 admission» (12-23 실측): commit 96%·물리 RAM 50% 에서 공용 memory_admission = blocked(새 작업 0) 인데
    worker_cap 은 RAM 표만 봐 2 → 자동 개발 래퍼·codex/gemini 워커가 commit 바닥에서 새로 시작. blocked 면 0 · 사유에 admission."""
    low_commit = dict(cm(50), percent=96.0, used_gb=24.7, limit_gb=25.69, free_gb=0.99, phys_free_gb=5.7, cpu_percent=10.0)
    assert rs.memory_admission(low_commit)["level"] == "blocked"
    r = rs.worker_cap("claude", low_commit)
    assert r["workers"] == 0 and "admission" in r["reason"]
    # 반례: 같은 물리 RAM·CPU 에서 commit 여유 있음 = 종전 값 그대로 (설정·RAM 표·CPU 중 작은 값)
    ok = dict(cm(50), cpu_percent=10.0)
    assert rs.memory_admission(ok)["level"] != "blocked"
    assert rs.worker_cap("claude", ok)["workers"] >= 1
    # 반례: commit 필드 없음(측정 불완전 · unknown) = 막지 않음 (종전 보수 동작 유지 · 필수 작업 계속)
    part = {"measured": True, "phys_percent": 50.0, "phys_total_gb": 15.69, "cpu_percent": 10.0}
    assert rs.worker_cap("claude", part)["workers"] >= 1


def test_7d59_worker_cap_cli_logs_policy_fingerprint(monkeypatch, capsys):
    """12-23 R375 7d59cb7b «정책 SHA 확인»: 실행기는 worker-cap 의 stderr 사유를 실행 기록(auto-dev.log)에 붙인다 →
    그 줄에 이 값을 정한 정책 파일 2개(워커 설정·sandbox-policy)의 sha256 앞 12자리가 있어야 기록만으로 정책 판을 확인할 수 있다
    (종전 = 사유만 · 정책 판 없음). 기대값은 이 시험이 파일을 직접 해시해 만든다 (모듈 함수 결과를 그대로 믿지 않음)."""
    import hashlib
    monkeypatch.setattr(rs, "worker_cap", lambda model: {"workers": 2, "reason": "stub-reason"})
    assert rs.main(["repair_sandbox.py", "worker-cap", "claude"]) == 0
    out, err = capsys.readouterr()
    assert out.strip() == "2" and "stub-reason" in err
    for p in (ROOT / ".claude" / "orca-workers-config.json", ROOT / ".claude" / "config" / "sandbox-policy.json"):
        want = hashlib.sha256(p.read_bytes()).hexdigest()[:12] if p.is_file() else "없음"
        assert f"{p.name}={want}" in err, (p.name, err)
