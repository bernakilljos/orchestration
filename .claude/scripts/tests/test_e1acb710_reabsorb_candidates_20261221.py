"""R375 e1acb710 (12-21): 대상에서 고친 공통 파일(target-custom)을 역흡수 후보로 kit 원장에 남긴다 — 읽기 전용 수집 · 자동 역반영 X.
같은 대상·파일·대상 해시·kit 해시는 다시 적지 않음(동일 해시 skip) · 전파 원장 줄에 대상·kit 해시 기록 · 미리보기는 기록 없음.
격리: kit·대상·원장 모두 tmp_path (test_86cf991b 하네스와 같은 방식)."""
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

import pytest

_P = Path(__file__).resolve().parents[1] / "merge-to-target.py"
REL = ".claude/rules/a.md"


def _load():
    spec = importlib.util.spec_from_file_location("merge_to_target_reabsorb", _P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def env(tmp_path, monkeypatch):
    m = _load()
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    (kit / ".claude" / "rules").mkdir(parents=True)
    (kit / REL).write_bytes("kit 판\n".encode("utf-8"))   # 줄바꿈 변환 없이 (해시 대조)
    (tgt / ".claude" / "rules").mkdir(parents=True)
    (tgt / ".claude" / "state").mkdir(parents=True)
    st = tmp_path / "kitstate"
    ledger, cand = st / "propagation-ledger.jsonl", st / "reabsorb-candidates.jsonl"
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setenv("KIT_MERGE_WORKTREE", "1")
    monkeypatch.setenv("ORCH_PROPAGATION_LEDGER", str(ledger))
    monkeypatch.setenv("ORCH_REABSORB_LEDGER", str(cand))
    monkeypatch.setattr(m, "TREES", [".claude/rules"])
    monkeypatch.setattr(m, "three_way", lambda rel, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda rel, target: False)

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--only", REL, *extra])
        return m.main()

    def rows(p):
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []
    return m, tgt, run, lambda: rows(ledger), lambda: rows(cand)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def test_custom_common_file_becomes_candidate_once(env):
    m, tgt, run, led, cand = env
    body = "대상이 고친 공통 판\n".encode("utf-8")
    (tgt / REL).write_bytes(body)
    run("--apply")
    assert (tgt / REL).read_bytes() == body                     # 대상 수정본 보존 (역흡수 수집이 덮지 않음)
    c = cand()
    assert len(c) == 1 and c[0]["rel"] == REL and c[0]["state"] == "candidate"
    assert c[0]["target_sha256"] == _sha(body) and c[0]["kit_sha256"] == _sha("kit 판\n".encode("utf-8"))
    assert c[0]["target"] == str(tgt) and c[0]["run_id"] == led()[0]["run_id"]
    f = led()[0]["target_custom_files"]
    assert f == [{"rel": REL, "target_sha256": _sha(body), "kit_sha256": c[0]["kit_sha256"], "common": True}]
    run("--apply")                                              # 같은 해시 = 다시 적지 않음
    assert len(cand()) == 1 and len(led()) == 2


def test_changed_target_content_adds_new_candidate(env):
    m, tgt, run, led, cand = env
    (tgt / REL).write_bytes("수정 1\n".encode())
    run("--apply")
    (tgt / REL).write_bytes("수정 2\n".encode())
    run("--apply")
    assert [c["target_sha256"] for c in cand()] == [_sha("수정 1\n".encode()), _sha("수정 2\n".encode())]


def test_preview_and_identical_write_no_candidate(env):
    m, tgt, run, led, cand = env
    (tgt / REL).write_text("대상 수정\n", encoding="utf-8")
    run()                                                       # 미리보기 = 기록 없음
    assert cand() == [] and led() == []
    (tgt / REL).write_text("kit 판\n", encoding="utf-8")         # 같은 내용 = target-custom 아님
    assert run("--apply") == 0
    assert cand() == [] and "target_custom_files" not in led()[0]


def test_claude_md_and_retired_not_common(env, monkeypatch):
    m, tgt, run, led, cand = env
    (tgt / REL).write_text("x\n", encoding="utf-8")
    monkeypatch.setattr(m, "_retired_names", lambda: {"a.md"}, raising=False)
    run("--apply")
    assert cand() == [] and led()[0]["target_custom_files"][0]["common"] is False


def test_candidate_write_failure_keeps_rc(env, monkeypatch, capsys):
    m, tgt, run, led, cand = env
    (tgt / REL).write_text("y\n", encoding="utf-8")
    real = m._recovery_append
    monkeypatch.setattr(m, "_recovery_append",
                        lambda lp, rec: False if rec.get("event") == "reabsorb-candidate" else real(lp, rec))
    rc_fail = run("--apply")
    assert cand() == [] and "역흡수 후보 기록 실패" in capsys.readouterr().err
    monkeypatch.setattr(m, "_recovery_append", real)
    assert run("--apply") == rc_fail                            # 기록 실패가 전파 결과(rc)를 바꾸지 않음


def test_temp_target_without_override_not_recorded(env, monkeypatch):
    m, tgt, run, led, cand = env
    monkeypatch.delenv("ORCH_REABSORB_LEDGER")
    assert m._reabsorb_path(tgt) is None
