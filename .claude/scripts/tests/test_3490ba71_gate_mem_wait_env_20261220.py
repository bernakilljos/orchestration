"""R375 3490ba71 2차 (2026-12-20): 게이트 메모리 대기 상한(GATE_MEM_WAIT_SEC)·절대 여유 판정(GATE_MEM_ABSOLUTE)을
orch_names 정본(ORCH_)으로 읽기 — 정본 우선 · 정본 없을 때 레거시 · 시험 자식 환경에서는 두 이름 모두 제거."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402
import orch_names as names  # noqa: E402
import repair_sandbox as sb  # noqa: E402

MIG2 = ("GATE_MEM_WAIT_SEC", "GATE_MEM_ABSOLUTE")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for s in MIG2:
        monkeypatch.delenv(names.env_name(s), raising=False)
        monkeypatch.delenv(names.legacy_env_name(s), raising=False)
    monkeypatch.setattr(iv, "_gate_conditions", lambda: {"top_rss_mb": []})


def test_moved_out_of_pending():
    assert set(MIG2) <= set(names.ENV_MIGRATED) and not set(MIG2) & set(names.ENV_PENDING)


def test_operator_env_strips_both_names():
    for s in MIG2:
        assert names.env_name(s) in iv.GATE_OPERATOR_ENV and names.legacy_env_name(s) in iv.GATE_OPERATOR_ENV
    assert len(set(iv.GATE_OPERATOR_ENV)) == len(iv.GATE_OPERATOR_ENV)


def _always_high(monkeypatch):
    monkeypatch.setattr(sb, "commit_memory", lambda: {"measured": True, "percent": 95})


def test_canonical_wait_sec_read(monkeypatch):
    _always_high(monkeypatch)
    monkeypatch.setenv(names.env_name("GATE_MEM_WAIT_SEC"), "0.3")
    res = {}
    assert "보류" in (iv._wait_memory_for_heavy(res) or "")
    assert res["memory_wait"]["waited_sec"] < 20                           # 기본 300초가 아니라 정본 값으로 끝남


def test_canonical_wins_over_legacy_wait_sec(monkeypatch):
    _always_high(monkeypatch)
    monkeypatch.setenv(names.legacy_env_name("GATE_MEM_WAIT_SEC"), "9999")
    monkeypatch.setenv(names.env_name("GATE_MEM_WAIT_SEC"), "0.3")
    res = {}
    assert "보류" in (iv._wait_memory_for_heavy(res) or "")
    assert res["memory_wait"]["waited_sec"] < 20


def test_legacy_wait_sec_still_honored(monkeypatch):
    _always_high(monkeypatch)
    monkeypatch.setenv(names.legacy_env_name("GATE_MEM_WAIT_SEC"), "0.3")
    res = {}
    assert "보류" in (iv._wait_memory_for_heavy(res) or "")
    assert res["memory_wait"]["waited_sec"] < 20


def test_absolute_flag_read_under_both_names(monkeypatch):
    for s in MIG2:
        monkeypatch.delenv(names.legacy_env_name(s), raising=False)
    import os
    for n in (names.env_name("GATE_MEM_ABSOLUTE"), names.legacy_env_name("GATE_MEM_ABSOLUTE")):
        monkeypatch.setenv(n, "1")
        assert names.env_get("GATE_MEM_ABSOLUTE") == "1"
        monkeypatch.delenv(n)
    assert names.env_get("GATE_MEM_ABSOLUTE") is None and "ORCH_GATE_MEM_ABSOLUTE" not in os.environ


# ── 3차: GATE_WORKERS (명시 일꾼 수) ──
def test_gate_workers_moved_and_stripped():
    assert "GATE_WORKERS" in names.ENV_MIGRATED and "GATE_WORKERS" not in names.ENV_PENDING
    assert names.env_name("GATE_WORKERS") in iv.GATE_OPERATOR_ENV
    assert names.legacy_env_name("GATE_WORKERS") in iv.GATE_OPERATOR_ENV


@pytest.mark.parametrize("canon,legacy,expect", [("0", None, "0"), (None, "0", "0"), ("2", "0", "2")])
def test_gate_workers_canonical_first_legacy_fallback(monkeypatch, tmp_path, canon, legacy, expect):
    monkeypatch.delenv(names.env_name("GATE_WORKERS"), raising=False)
    monkeypatch.delenv(names.legacy_env_name("GATE_WORKERS"), raising=False)
    if canon is not None:
        monkeypatch.setenv(names.env_name("GATE_WORKERS"), canon)
    if legacy is not None:
        monkeypatch.setenv(names.legacy_env_name("GATE_WORKERS"), legacy)
    assert names.env_get("GATE_WORKERS") == expect
