"""R375 7ae27bbd 비교 실행기의 비용 원장 — 모의 출력만 쓴다 (모델 호출 0 · 비용 0 · 운영 원장 미사용)."""
import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[3] / ".ai-collab/evidence/R375/7ae27bbd_holdout_20261229/run_20261230.py"


@pytest.fixture
def run(tmp_path, monkeypatch):
    """costs 를 차례로 돌려주는 가짜 실행기로 main 을 돌린다 → (모델 호출 수, 원장, 멈춘 사유)."""
    if not SRC.exists():
        pytest.skip("비교 실행기 없음 (전파 대상)")
    spec = importlib.util.spec_from_file_location("holdout_run", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "SPENT", tmp_path / "spent.json")
    monkeypatch.setattr(m, "learned", lambda _: "주입문")
    monkeypatch.setattr(m.shutil, "which", lambda _: "claude")

    def go(costs, start=None):
        if start is not None:
            m.SPENT.write_text(start, encoding="utf-8")
        calls = []

        def fake(cmd, **k):
            cost = costs[len(calls)] if len(calls) < len(costs) else 0.0
            calls.append(cost)
            if cost == "강제 종료":
                raise KeyboardInterrupt
            if cost == "시간 초과":
                raise subprocess.TimeoutExpired("claude", 300)
            e = {"type": "result", "subtype": "success", "result": "답", "modelUsage": {"claude-haiku-5-5": {}}}
            if cost != "없음":
                e["total_cost_usd"] = cost
            return subprocess.CompletedProcess(cmd, 0, json.dumps(e), "")
        monkeypatch.setattr(m.subprocess, "run", fake)
        why = ""
        try:
            m.main(tmp_path / "work")
        except (SystemExit, KeyboardInterrupt) as e:
            why = str(e)
        return len(calls), m.SPENT.read_text(encoding="utf-8") if m.SPENT.exists() else "", why
    go.work = tmp_path / "work"
    return go


@pytest.mark.parametrize("cost", [-0.5, float("nan"), float("inf"), "0.1", True, None, "없음", "시간 초과"])
def test_unusable_cost_stops_and_keeps_the_reservation(run, cost):
    """음수면 누적이 줄고 NaN 이면 상한 비교가 늘 거짓이라 계속 실행됐다 · 금액을 모르면 1회 상한을 쓴 것으로 두고 멈춘다."""
    calls, ledger, why = run([0.02, cost])
    assert (calls, json.loads(ledger)["usd"], "비용" in why) == (2, pytest.approx(0.12), True), (ledger, why)
    assert [k["cost"] for k in json.loads((run.work / "key.json").read_text(encoding="utf-8"))] == [0.02, None]      # 답은 남기고 금액은 UNKNOWN
    again = run([])
    assert (again[0], again[1]) == (0, ledger) and "원장" in again[2]        # 금액을 모르는 채로는 이어 실행하지 않는다 (사람이 확인한 뒤에만)


@pytest.mark.parametrize("start", ['{"usd": -1}', '{"usd": NaN}', '{"usd": "0.1"}', "{}", "깨짐"])
def test_broken_ledger_stops_before_any_call(run, start):
    calls, ledger, why = run([], start=start)
    assert (calls, ledger) == (0, start) and "원장" in why                 # 임의로 0 부터 다시 세지 않는다


def test_killed_call_blocks_resume(run):
    """호출 중 강제 종료 = 예약만 남고 실제 금액은 모른다."""
    calls, ledger, _ = run(["강제 종료"])
    assert (calls, json.loads(ledger)["usd"]) == (1, pytest.approx(0.1))
    assert run([])[0] == 0


def test_normal_costs_run_all_and_cap_stops_early(run):
    calls, ledger, why = run([0.0, 0.01])
    assert (calls, json.loads(ledger)["usd"], why) == (42, pytest.approx(0.01), "")


def test_over_limit_cost_blocks_the_next_call_and_resume(run):
    calls, ledger, _ = run([0.35], start='{"usd": 0.7}')
    assert (calls, json.loads(ledger)["usd"]) == (1, pytest.approx(1.05))
    assert run([])[0] == 0                                                 # 이어 실행해도 상한을 넘긴 원장이면 호출하지 않는다
