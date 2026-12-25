"""R375 eef8804a — 사용자 보고 «commit 71.3% · 재개 기준 75% 이하 · 물리 80% 인데 중지 표시» 인과 고정 (정본 정책 · 순수 함수 재생).

기록(evidence/R375/R824_c1f33f5f_resource_control_20261218.md:73): 14:31:31 commit 71.3% · 여유 7.36GB · 물리 80.0%.
판정: commit 축(75% 재개 기준)은 통과지만 물리 RAM 표(사용자 12-11 표 · 80%↑ 신규 0)가 막은 것 = 정책상 맞는 차단 (임계값 완화·우회 X).
이 시험은 ① 그 원인이 이유 문구에 «물리 RAM» 으로 드러나는지 ② 79.9% 는 풀리는지(경계) ③ 회복 경로의 히스테리시스·
UNKNOWN 이 더 느슨해지지 않는지를 운영 정책 파일(.claude/config/sandbox-policy.json) 그대로 재생한다."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import repair_sandbox as rs  # noqa: E402

TOTAL = 15.69                     # 이 PC OS 기준 물리 RAM (증거 §1.1)
LIMIT = 25.69                     # commit 한도 GiB (증거 §1.1)


# 12-25 사용자 «90프로로 하자»: 신규 0 경계는 정책 표에서 읽는다 (12-19 기록 당시 80 · 지금 90 · 숫자 고정 X)
EDGE = float([b for b in rs._policy()["agent_counts_by_memory"]["multiagent"] if (b.get("range") or [0, 0])[1] > 0][-1]["lt"])


def rec(commit_pct, phys_pct, free_gb=None):
    used = round(LIMIT * commit_pct / 100, 2)
    return {"measured": True, "percent": commit_pct, "used_gb": used, "limit_gb": LIMIT,
            "free_gb": round(LIMIT - used, 2) if free_gb is None else free_gb,
            "phys_total_gb": TOTAL, "phys_percent": phys_pct, "phys_free_gb": round(TOTAL * (100 - phys_pct) / 100, 2)}


def test_713_80_blocked_by_physical_ram_table_and_reason_says_so():
    t = rs.admission_thresholds(rs._policy())
    assert 71.3 < t["resume_pct"]                       # commit 축만 보면 재개 조건 충족 (사용자 관찰 그대로)
    a = rs.memory_admission(rec(71.3, EDGE, free_gb=7.36), prior="normal")
    assert a["level"] == "blocked" and a["max_parallel"] == 0
    assert f"물리 RAM {EDGE}%" in a["reason"]                # 원인 = 물리 RAM 표 (commit 아님)이 화면 문구에 드러남
    assert a["ram_table"]["measured"] and a["ram_table"]["max"] == 0


def test_boundary_799_releases_and_80_blocks():
    lo = rs.memory_admission(rec(71.3, 79.9), prior="normal")
    hi = rs.memory_admission(rec(71.3, EDGE), prior="normal")
    assert lo["level"] != "blocked" and lo["max_parallel"] >= 1
    assert hi["level"] == "blocked" and hi["max_parallel"] == 0


def test_recovery_from_physical_block_follows_ram_table_not_commit_hysteresis():
    """물리 표로 막힌 뒤 물리 79.9% 로 내려오면 commit 이 낮으므로 commit 히스테리시스(block_pct-gap)는 붙잡지 않음 ·
    commit 이 block 근처면 그대로 붙잡음 (회복 경로가 두 축을 섞지 않음)."""
    t = rs.admission_thresholds(rs._policy())
    rec_ok = rs.memory_admission(rec(71.3, 79.9), prior="blocked")
    assert rec_ok["level"] != "blocked" and rec_ok["max_parallel"] >= 1
    near = min(t["block_pct"] - 0.1, t["block_pct"] - t["gap"] + 0.5)
    held = rs.memory_admission(rec(near, 50.0, free_gb=6.0), prior="blocked")
    assert held["level"] == "blocked" and "회복 대기" in held["reason"]


@pytest.mark.parametrize("bad,val", [("phys_percent", float("nan")), ("phys_percent", None), ("phys_percent", 180.0),
                                     ("phys_free_gb", float("nan"))])
def test_unknown_physical_field_never_looser_than_measured_block(bad, val):
    """실측 빈틈(수정 전 fail): phys_percent 가 NaN·None·범위 밖이면 단계 normal · 선택 작업 안 미룸 → 측정 불완전(unknown) 으로."""
    m = rec(71.3, 80.0, free_gb=7.36)
    m[bad] = val
    a = rs.memory_admission(m, prior="normal")
    assert a["max_parallel"] <= rs.admission_thresholds(rs._policy())["constrained_parallel"]
    assert a["level"] in ("blocked", "unknown") and a["defer_optional"] is True


def test_missing_phys_percent_keeps_legacy_contract():
    m = rec(71.3, 80.0, free_gb=7.36)
    del m["phys_percent"]
    assert rs.memory_admission(m, prior="normal")["level"] != "unknown"   # 옛 측정값(키 없음) = 종전 판정
