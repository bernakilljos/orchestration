"""12-25 사용자 «90프로로 하자 · 회사에 없으니 계속 90» + 임시 검토자 «이 PC 에만»:
공용 sandbox-policy.json 은 80 유지 · 이 PC 만 sandbox-policy.local.json {"mem_block_phys_pct": 90} ·
로컬 파일 있음/없음/깨짐 · 90 초과·공용보다 낮은 값 거부 · 회귀 게이트 중엔 공용 값 · git 제외(전파는 커밋 트리만)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import repair_sandbox as rs  # noqa: E402


def _edge(pol):
    return [b for b in pol["agent_counts_by_memory"]["multiagent"] if b["range"][1] > 0][-1]["lt"]


def _cm(pct, total=15.69):
    return {"measured": True, "phys_total_gb": total, "phys_percent": pct, "phys_free_gb": round(total * (100 - pct) / 100, 2)}


@pytest.fixture
def local(tmp_path, monkeypatch):
    p = tmp_path / "sandbox-policy.local.json"
    monkeypatch.setenv(rs.LOCAL_POLICY_ENV, str(p))
    monkeypatch.setattr(rs, "_gate_running_now", lambda now=None: False)
    return p


def test_public_policy_stays_80():
    pub = json.loads((ROOT / ".claude" / "config" / "sandbox-policy.json").read_text(encoding="utf-8"))
    assert _edge(pub) == 80


def test_local_90_applies(local):
    local.write_text(json.dumps({"mem_block_phys_pct": 90}), encoding="utf-8")
    pol = rs._policy()
    assert _edge(pol) == 90 and rs._LOCAL_STATE["applied"] is True
    assert rs.agent_counts_by_memory("multiagent", _cm(85.0), pol)["max"] >= 1
    assert rs.agent_counts_by_memory("multiagent", _cm(90.0), pol)["max"] == 0


def test_no_local_file_uses_public(local):
    assert _edge(rs._policy()) == 80 and rs._LOCAL_STATE["applied"] is False


@pytest.mark.parametrize("body", ["{깨짐", json.dumps({"mem_block_phys_pct": "90"}), json.dumps({"mem_block_phys_pct": True}),
                                  json.dumps({"mem_block_phys_pct": 95}), json.dumps({"mem_block_phys_pct": 70})])
def test_broken_or_out_of_range_rejected(local, body):
    local.write_text(body, encoding="utf-8")
    assert _edge(rs._policy()) == 80 and rs._LOCAL_STATE["applied"] is False


def test_gate_running_uses_public(local, monkeypatch):
    local.write_text(json.dumps({"mem_block_phys_pct": 90}), encoding="utf-8")
    monkeypatch.setattr(rs, "_gate_running_now", lambda now=None: True)
    assert _edge(rs._policy()) == 80 and "게이트" in rs._LOCAL_STATE["reason"]


def test_default_path_ignored_under_pytest(monkeypatch):
    monkeypatch.delenv(rs.LOCAL_POLICY_ENV, raising=False)
    assert _edge(rs._policy()) == 80


def test_local_file_is_git_ignored_so_never_propagated():
    r = subprocess.run(["git", "check-ignore", "-q", ".claude/config/sandbox-policy.local.json"], cwd=ROOT)
    assert r.returncode == 0
