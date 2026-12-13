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
           (69.9, (1, 2)), (70, (1, 1)), (79.9, (1, 1)), (80, (0, 0)), (95, (0, 0))]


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
    for kind, pcts in (("subagent", [30, 60, 70, 85, 95]), ("multiagent", [30, 45, 55, 65, 75, 85])):
        for pct in pcts:
            maxes = [rng(kind, pct, t)[1] for t in sizes]
            assert maxes == sorted(maxes), (kind, pct, maxes)
            if rng(kind, pct)[1] == 0:
                assert set(maxes) == {0}, (kind, pct, maxes)
            else:
                assert min(maxes) >= 1
    assert rng("subagent", 30, 7.8) == (3, 5) and rng("subagent", 30, 31.7) == (12, 20) and rng("subagent", 30, 255.0) == (24, 40)
    assert rng("multiagent", 85, 255.0) == (0, 0) and rng("subagent", 95, 255.0) == (0, 0)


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
    hi = rs.memory_admission(cm(82, free_gb=20, phys_free=3), pol)
    assert hi["level"] == "blocked" and hi["max_parallel"] == 0
    old = cm(30, free_gb=20, phys_free=12)
    del old["phys_percent"]
    assert rs.memory_admission(old, pol)["max_parallel"] == rs.admission_thresholds(pol)["max_parallel"]


@pytest.mark.parametrize("n,minutes", [(1, 40), (2, 60), (3, 80), (4, 100), (0, 40), (None, 40), (50, 240)])
def test_gate_timeout_by_session_count(n, minutes, monkeypatch):
    """12-11 사용자 지시: 회귀 제한 = 1세션 40분 + 세션 하나마다 20분 (4개 100분) · 측정 불가 = 기준 40분 · 상한 정책 max_sec."""
    monkeypatch.setattr(rs, "active_claude_sessions", lambda: None)
    assert rs.gate_timeout_sec(POL, sessions=n)["sec"] == minutes * 60


def test_gate_timeout_policy_and_env_override(monkeypatch):
    """위반 주입: 정책 값을 바꾸면 따라 바뀐다 · REGRESSION_GATE_TIMEOUT_SEC 명시는 그대로 우선 (종전 계약)."""
    pol = copy.deepcopy(POL)
    pol["gate_timeout"]["per_extra_session_sec"] = 600
    assert rs.gate_timeout_sec(pol, sessions=3)["sec"] == 2400 + 1200
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import independent_verifier as iv
    monkeypatch.setattr(rs, "active_claude_sessions", lambda: 4)
    monkeypatch.delenv("REGRESSION_GATE_TIMEOUT_SEC", raising=False)
    assert iv._gate_timeout() == 6000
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
    assert (w("codex", cm(85)), w("gemini", cm(85))) == (0, 0)          # 80%↑ = 신규 실행 제한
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
