"""Q05 ④ (R795) — 메모리 개발 중지 판정 진동 재현·보완 시험.

실기록 (.ai-collab/evidence/post-R375/Q05_adaptive_concurrency_repro_20261224.md):
  dispatch-log 메모리 pause→resume 847쌍 중 809 가 60초 안 재개 (중앙 0.019초) · 원인 = 물리 RAM 표 80% 경계
  + Stop 판정 _memory_state 가 직전 단계(prior) 없이 memory_admission() 을 부름.
보완 B: _memory_state → admission_now (기존 직전 단계 기록 · 최소 유지 min_hold_sec 재사용 · 새 엔진 X).
역검증: HEAD 판 request-ledger.py 는 같은 측정 순서에서 blocked → normal 로 바로 풀린다.
"""
import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
LEDGER_PY = ROOT / ".claude" / "scripts" / "request-ledger.py"
PRE_FIX_COMMIT = "3ac3e174"   # _memory_state → admission_now 보완을 들여온 커밋 (git log -S admission_now)
sys.path.insert(0, str(LIB))
import repair_sandbox as rs  # noqa: E402


def _cm(phys_pct: float) -> dict:
    """commit 은 낮고(25%) 여유도 넉넉 · 물리 RAM % 만 바꾼다 (실기록 809쌍의 형태)."""
    return {"measured": True, "percent": 25.0, "free_gb": 20.0, "phys_free_gb": 3.3, "phys_total_gb": 15.7,
            "phys_percent": phys_pct, "used_gb": 5.0, "limit_gb": 26.0}


def _load(path: Path, name: str):
    sp = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def _states(mod, monkeypatch, tmp_path, seq) -> list:
    monkeypatch.setenv("ORCH_MEM_ADMISSION_STATE", str(tmp_path / "memory-admission.json"))
    it = iter(seq)
    monkeypatch.setattr(rs, "commit_memory", lambda *a, **k: _cm(next(it)))
    return [mod._memory_state() for _ in seq]


def test_ram_band_edge_flaps_without_prior():
    """재현: 직전 단계 없이 판정하면 80.1 ↔ 79.9 에서 blocked/normal 이 번갈아 나온다 (memory_admission 순수 함수)."""
    lv = [rs.memory_admission(_cm(p))["level"] for p in (80.1, 79.9, 80.2, 79.8)]
    assert lv == ["blocked", "normal", "blocked", "normal"]


def test_stop_memory_state_holds_blocked_across_edge(monkeypatch, tmp_path):
    """보완 B: Stop 판정이 직전 단계를 기록·사용 → 경계 아래로 잠깐 내려가도 최소 유지 시간 안에는 blocked 유지."""
    rl = _load(LEDGER_PY, "rl_q05_new")
    assert _states(rl, monkeypatch, tmp_path, (80.1, 79.9, 79.8)) == ["blocked", "blocked", "blocked"]


def test_stop_memory_state_reverse_head_flaps(monkeypatch, tmp_path):
    """역검증: 보완 전 판은 같은 측정 순서에서 바로 normal 로 풀린다 = 위 시험이 보완을 실제로 본다.
    12-25: 종전엔 «보완 전 판» 을 HEAD 에서 읽어, 보완이 커밋된 3ac3e174 부터 HEAD = 보완 판이 되어 영구 실패했다
    (CI Windows 3.14 12-24 5회 연속 실패 · 로컬 게이트 기준선 실패) → 보완을 들여온 커밋의 부모로 고정.
    얕은 복제(CI 기본 fetch-depth 1)에서 그 커밋이 없으면 skip."""
    src = subprocess.run(["git", "show", f"{PRE_FIX_COMMIT}^:.claude/scripts/request-ledger.py"], cwd=ROOT, capture_output=True,
                         text=True, encoding="utf-8", errors="replace")
    if src.returncode != 0:
        pytest.skip("보완 전 판을 읽지 못함 (얕은 복제)")
    head = tmp_path / "head" / "request-ledger.py"
    head.parent.mkdir()
    head.write_text(src.stdout, encoding="utf-8", newline="\n")
    rl = _load(head, "rl_q05_head")
    assert _states(rl, monkeypatch, tmp_path, (80.1, 79.9, 79.8)) == ["blocked", "normal", "normal"]


def test_stop_memory_state_releases_after_hold(monkeypatch, tmp_path):
    """최소 유지 시간이 지나면 풀린다 (영구 차단 X) — 기록의 since 를 유지 시간보다 과거로 돌려 확인."""
    import json
    rl = _load(LEDGER_PY, "rl_q05_rel")
    assert _states(rl, monkeypatch, tmp_path, (80.1,)) == ["blocked"]
    p = tmp_path / "memory-admission.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    hold = rs.admission_thresholds()["min_hold_sec"]
    d["since"] = d["ts"] = d["since"] - hold - 5
    p.write_text(json.dumps(d), encoding="utf-8")
    # 기존 계약(test_eef8804a_mem_713_80_replay:47 «회복 경로가 두 축을 섞지 않음»): 유지 시간이 지나면 RAM 표 그대로 79.9 = 풀림
    # (12-24 보완 A «경계 − gap 까지 유지» 는 이 계약과 정면 충돌 → 되돌림 · 깜빡임은 보완 B 의 최소 유지 시간이 막음)
    assert _states(rl, monkeypatch, tmp_path, (79.9,)) == ["normal"]
