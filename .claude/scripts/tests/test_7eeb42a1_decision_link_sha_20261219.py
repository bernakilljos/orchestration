"""R375 7eeb42a1: 결정 ID 에 결과·검증 SHA 사후 연결 (log-decision.link_result · CLI link) — write-once ·
같은 값 재기록 무변화 · 다른 값 거부(감사 기록 덮어쓰기 금지) · 옛 형식·손상·형식 아닌 SHA 거부 · 다른 필드 불변 ·
연결 뒤 replay 가 SHA 를 보여 줌. 운영 DB 는 건드리지 않는다 (임시 DB)."""
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / ".claude/scripts/log-decision.py"
R = "a" * 40
V = "b" * 12


def _mod(tmp_path):
    spec = importlib.util.spec_from_file_location("ld_link_t", str(SCRIPT))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.DB_PATH = tmp_path / "orca.db"
    return m


def _rec(m, did):
    c = sqlite3.connect(str(m.DB_PATH))
    try:
        return json.loads(c.execute("SELECT replay_json FROM decisions WHERE id=?", (did,)).fetchone()[0])
    finally:
        c.close()


def test_link_once_then_replay_shows(tmp_path):
    m = _mod(tmp_path)
    did = m.log("작업 지시", "claude", 0, {"rationale": "근거", "external_side_effect": False})["decision_id"]
    before = _rec(m, did)
    r = m.link_result(did, result_sha=R, verification_sha=V)
    assert r["ok"] and set(r["linked"]) == {"result_sha", "verification_sha"}
    after = _rec(m, did)
    assert after["result_sha"] == R and after["verification_sha"] == V
    assert {k: v for k, v in after.items() if k not in ("result_sha", "verification_sha")} == before   # 다른 필드 불변
    shown = m.replay(did)["record"]
    assert shown["result_sha"] == R and shown["verification_sha"] == V


def test_same_value_idempotent_other_value_rejected(tmp_path):
    m = _mod(tmp_path)
    did = m.log("지시", "claude", 0, {"rationale": "x"})["decision_id"]
    assert m.link_result(did, result_sha=R)["ok"]
    again = m.link_result(did, result_sha=R.upper())          # 대소문자만 다른 같은 값
    assert again["ok"] and again["linked"] == {} and again["unchanged"] == ["result_sha"]
    bad = m.link_result(did, result_sha="c" * 40)
    assert not bad["ok"] and bad["existing"] == {"result_sha": R}
    assert _rec(m, did)["result_sha"] == R                     # 덮어쓰지 않음
    assert m.link_result(did, verification_sha=V)["ok"]        # 빈 필드는 나중에 채울 수 있음


def test_rejects_legacy_missing_corrupt_and_bad_sha(tmp_path):
    m = _mod(tmp_path)
    legacy = m.log("옛 호출")["decision_id"]                  # replay_json NULL
    assert not m.link_result(legacy, result_sha=R)["ok"]
    assert not m.link_result(999, result_sha=R)["ok"]
    did = m.log("지시", "claude", 0, {"rationale": "x"})["decision_id"]
    for v in ("xyz", "12345", "g" * 40, "a" * 41, "HEAD"):
        assert not m.link_result(did, result_sha=v)["ok"], v
    assert not m.link_result(did)["ok"]                        # 연결할 값 없음
    c = sqlite3.connect(str(m.DB_PATH))
    c.execute("UPDATE decisions SET replay_json='{깨짐' WHERE id=?", (did,))
    c.commit(); c.close()
    assert "손상" in m.link_result(did, result_sha=R)["reason"]
    assert not _mod(tmp_path / "none").link_result(1, result_sha=R)["ok"]   # DB 없음


def test_cli_link(tmp_path):
    m = _mod(tmp_path)
    did = m.log("지시", "claude", 0, {"rationale": "x"})["decision_id"]
    # log-decision 은 스크립트 위치 기준 DB → 사본을 임시 프로젝트에 두고 실행 (운영 orca.db 를 읽거나 쓰지 않게)
    proj = tmp_path / "proj"
    db = proj / ".claude" / "state" / "orca.db"
    db.parent.mkdir(parents=True)
    db.write_bytes(m.DB_PATH.read_bytes())
    cp = proj / ".claude" / "scripts" / "log-decision.py"
    cp.parent.mkdir(parents=True)
    cp.write_bytes(SCRIPT.read_bytes())
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(proj)}
    out = subprocess.run([sys.executable, "-X", "utf8", str(cp), "link", str(did), "--result-sha", R],
                         capture_output=True, text=True, encoding="utf-8", env=env, timeout=60)
    assert out.returncode == 0 and json.loads(out.stdout)["ok"], out.stdout + out.stderr
    c = sqlite3.connect(str(db))
    assert json.loads(c.execute("SELECT replay_json FROM decisions WHERE id=?", (did,)).fetchone()[0])["result_sha"] == R
    c.close()
    assert m.DB_PATH.exists() and "result_sha" not in _rec(m, did)   # 시험 원본 DB 무변경 (CLI 는 지정 프로젝트만)
