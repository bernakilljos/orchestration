"""R375 eef8804a 반례 — 메모리 admission 경계 80.0% / 79.9% · 측정 UNKNOWN · 회복 후 재개 (가짜 측정 주입 · 운영 state 쓰기 없음).
기존 test_eef8804a_mem_713_80_replay 가 순수 함수 경계를 이미 본다 → 여기는 ① RAM 표(agent_counts_by_memory) 경계와 총 용량 배수
② 프로세스 간 히스테리시스(admission_now · 임시 state 파일)의 최소 유지 시간 ③ UNKNOWN 이 직전 단계를 지우지 않음 ④ 회복 뒤 재개."""
import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import repair_sandbox as rs  # noqa: E402

LIMIT = 25.69
# 12-25 사용자 «90프로로 하자»: 신규 0 경계를 숫자로 박지 않고 정책 표에서 읽는다 (마지막 0 아닌 구간의 상한)
EDGE = float([b for b in rs._policy()["agent_counts_by_memory"]["multiagent"] if (b.get("range") or [0, 0])[1] > 0][-1]["lt"])
BELOW = round(EDGE - 0.1, 1)


def rec(phys_pct, total=15.69, commit_pct=40.0):
    used = round(LIMIT * commit_pct / 100, 2)
    return {"measured": True, "percent": commit_pct, "used_gb": used, "limit_gb": LIMIT, "free_gb": round(LIMIT - used, 2),
            "phys_total_gb": total, "phys_percent": phys_pct, "phys_free_gb": round(total * (100 - phys_pct) / 100, 2)}


@pytest.fixture
def state(tmp_path, monkeypatch):
    p = tmp_path / "adm.json"
    monkeypatch.setenv("ORCH_MEM_ADMISSION_STATE", str(p))
    return p


def _seed(p, level, since_ago):
    now = time.time()
    p.write_text(json.dumps({"level": level, "percent": 50, "ts": now - 1, "since": now - since_ago}), encoding="utf-8")


@pytest.mark.parametrize("total", [8.0, 15.69, 32.0, 64.0])
def test_ram_table_boundary_80_zero_799_nonzero_all_sizes(total):
    """0 구간(신규 실행 제한)은 모든 RAM 크기에서 80.0 에서 0 · 79.9 에서 1 이상 (배수 환산이 0 구간을 흐리지 않음)."""
    hi = rs.agent_counts_by_memory("multiagent", rec(EDGE, total))
    lo = rs.agent_counts_by_memory("multiagent", rec(BELOW, total))
    assert hi["measured"] and hi["max"] == 0 and hi["min"] == 0
    assert lo["measured"] and lo["max"] >= 1 and lo["min"] >= 1


@pytest.mark.parametrize("total", [8.0, 15.69, 64.0])
def test_admission_boundary_exact(total):
    a80 = rs.memory_admission(rec(EDGE, total), prior="normal")
    a799 = rs.memory_admission(rec(BELOW, total), prior="normal")
    assert a80["level"] == "blocked" and a80["max_parallel"] == 0
    assert a799["ram_table"]["max"] >= 1                                    # RAM 표 축은 79.9 에서 풀림
    t = rs.admission_thresholds(rs._policy())
    if rec(BELOW, total)["phys_free_gb"] - t["task_est_gb"] * t["margin"] >= t["min_phys_free_gb"]:   # 작은 RAM 은 경계 바로 아래여도 «물리 여유 하한» 에 걸려 막히는 것이 정책상 맞음 (표 축 아님)
        assert a799["level"] != "blocked" and a799["max_parallel"] >= 1


def test_unknown_measure_is_not_looser_than_conservative_default():
    for bad in (None, {}, {"measured": False}):
        c = rs.agent_counts_by_memory("multiagent", bad)
        assert c["measured"] is False and c["max"] == 1
    cm = rec(79.9)
    cm["phys_total_gb"] = 0.0
    assert rs.agent_counts_by_memory("multiagent", cm)["measured"] is False
    cm = rec(79.9)
    cm["phys_percent"] = float("inf")
    assert rs.agent_counts_by_memory("multiagent", cm)["measured"] is False


def test_unknown_does_not_erase_blocked_prior_and_recovery_needs_min_hold(state):
    """blocked 직후(0초) 물리 79.9% 가 와도 최소 유지 시간 전에는 blocked 유지 · UNKNOWN 이 끼어도 직전 단계 기록은 그대로 ·
    유지 시간이 지난 뒤에야 재개(max_parallel ≥ 1)."""
    t = rs.admission_thresholds(rs._policy())
    hold = t["min_hold_sec"]
    assert hold > 0
    _seed(state, "blocked", since_ago=1)
    held = rs.admission_now(rec(79.9))
    assert held["level"] == "blocked" and held["max_parallel"] == 0 and "최소 유지" in held["reason"]
    before = json.loads(state.read_text(encoding="utf-8"))
    unk = rs.admission_now({"measured": False})
    assert unk["level"] == "unknown" and unk["state_written"] is False
    assert json.loads(state.read_text(encoding="utf-8")) == before          # UNKNOWN 은 직전 단계를 덮지 않음
    still = rs.admission_now(rec(79.9))
    assert still["level"] == "blocked" and still["max_parallel"] == 0
    _seed(state, "blocked", since_ago=hold + 5)
    back = rs.admission_now(rec(79.9))
    assert back["level"] != "blocked" and back["max_parallel"] >= 1          # 회복 뒤 재개


def test_blocked_again_at_80_even_after_recovery_and_resume_is_not_flapping(state):
    _seed(state, "blocked", since_ago=rs.admission_thresholds(rs._policy())["min_hold_sec"] + 5)
    ok = rs.admission_now(rec(79.9))
    assert ok["max_parallel"] >= 1
    bad = rs.admission_now(rec(EDGE))
    assert bad["level"] == "blocked" and bad["max_parallel"] == 0           # 재개 직후 경계값이면 즉시 다시 정지 (유지 시간은 느슨해질 때만)
