"""R375 86cf991b·b6b4e284 (12-20): 전파 실행마다 kit 원장(append-only)에 대상별 정본/설치 SHA·예상 대비 실제 수·단계 상태를 남긴다.
종전: 대상 kit-merge-provenance.json 하나를 실행마다 덮어써 사건 타임라인이 사라짐. 격리: kit·대상·원장 모두 tmp_path (merge_pin 하네스 재사용)."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

_P = Path(__file__).resolve().parents[1] / "merge-to-target.py"
REL = ".claude/rules/a.md"


def _load():
    spec = importlib.util.spec_from_file_location("merge_to_target_ledger", _P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def env(tmp_path, monkeypatch):
    m = _load()
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    (kit / ".claude" / "rules").mkdir(parents=True)
    (kit / REL).write_text("kit 판\n", encoding="utf-8")
    (tgt / ".claude" / "rules").mkdir(parents=True)
    (tgt / ".claude" / "state").mkdir(parents=True)
    ledger = tmp_path / "kitstate" / ".claude" / "state" / "propagation-ledger.jsonl"
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setenv("KIT_MERGE_WORKTREE", "1")
    monkeypatch.setenv("ORCH_PROPAGATION_LEDGER", str(ledger))
    monkeypatch.setattr(m, "TREES", [".claude/rules"])
    monkeypatch.setattr(m, "three_way", lambda rel, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda rel, target: False)

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--only", REL, *extra])
        return m.main()

    def lines():
        return [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines() if x.strip()] if ledger.exists() else []
    return m, tgt, run, lines


def test_apply_appends_one_line_with_stages_and_counts(env):
    m, tgt, run, lines = env
    assert run("--apply") == 0
    rows = lines()
    assert len(rows) == 1
    r = rows[0]
    assert r["event"] == "propagation" and r["target"] == str(tgt) and r["status"] == "complete" and r["rc"] == 0
    assert r["counts"] == {"considered": 1, "written": 1, "target_custom": 0, "matched": 1, "mismatch": 0, "held": 0}
    assert r["stages"]["installed"]["state"] == "DONE"
    assert r["stages"]["released"]["state"] == "UNKNOWN"   # 가짜 kit = 비Git → 정본 SHA 없음 (DONE 으로 꾸미지 않음)
    for k in ("loaded", "executed", "verified"):        # 대상 세션 관측 전 = UNKNOWN + 사유 (PENDING·DONE 로 꾸미지 않음)
        assert r["stages"][k]["state"] == "UNKNOWN" and r["stages"][k]["reason"]
    prov = json.loads((tgt / ".claude/state/kit-merge-provenance.json").read_text(encoding="utf-8"))
    assert r["run_id"] == prov["run_id"]                # 대상 기록과 같은 실행


def test_repeated_runs_keep_timeline(env):
    m, tgt, run, lines = env
    assert run("--apply") == 0
    assert run("--apply") == 0                          # 두 번째 = 쓸 것 없음
    rows = lines()
    assert [r["status"] for r in rows] == ["complete", "no-change"]
    assert rows[0]["run_id"] != rows[1]["run_id"]
    assert rows[1]["counts"]["written"] == 0 and rows[1]["stages"]["installed"]["state"] == "DONE"


def test_preview_without_apply_writes_nothing(env):
    m, tgt, run, lines = env
    run()
    assert lines() == []


def test_held_file_counted_and_installed_not_done(env):
    m, tgt, run, lines = env
    (tgt / REL).write_text("사용자가 고친 판\n", encoding="utf-8")      # kit 소유 기록 없는 대상 파일 = 덮지 않고 보류
    rc = run("--apply")
    rows = lines()
    assert len(rows) == 1 and rows[0]["rc"] == rc
    c = rows[0]["counts"]
    assert c["held"] + c["target_custom"] >= 1 and c["written"] == 0 and c["considered"] >= 1
    assert rows[0]["stages"]["installed"]["state"] in ("HELD", "PARTIAL") and rows[0]["stages"]["installed"]["sha"] == ""


def test_temp_target_without_override_not_recorded(env, monkeypatch):
    m, tgt, run, lines = env
    monkeypatch.delenv("ORCH_PROPAGATION_LEDGER")
    assert m._propagation_ledger_path(tgt) is None     # tmp_path = 시험 대상 → kit 원장 오염 X


def test_ledger_write_failure_does_not_change_rc(env, monkeypatch, capsys):
    m, tgt, run, lines = env
    monkeypatch.setattr(m, "_recovery_append", lambda lp, rec: False)
    assert run("--apply") == 0
    assert "전파 원장 기록 실패" in capsys.readouterr().err
