"""R375 7eeb42a1 Decision Replay — log-decision.py replay 오프라인 검증 (임시 DB 만 사용)."""
import importlib.util
import json
import os
import socket
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / ".claude/scripts/log-decision.py"


def _mod(tmp_path):
    spec = importlib.util.spec_from_file_location("ld_replay_t", str(SCRIPT))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.DB_PATH = tmp_path / "orca.db"
    return m


def _rows(db, sql="SELECT * FROM decisions"):
    c = sqlite3.connect(str(db))
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def test_legacy_call_unchanged_and_old_row_compat(tmp_path):
    m = _mod(tmp_path)
    # 옛 스키마 (replay_json 없음) 의 DB + 옛 행
    c = sqlite3.connect(str(m.DB_PATH))
    c.executescript("CREATE TABLE decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP,"
                    "user_msg TEXT, ai_classified TEXT, memory_hits INTEGER DEFAULT 0, keywords TEXT, status TEXT DEFAULT 'logged');"
                    "INSERT INTO decisions (user_msg, ai_classified) VALUES ('old', 'claude');")
    c.commit(); c.close()
    r = m.log("새 호출")  # 옛 시그니처
    assert r["logged"] is True and r["decision_id"] == 2
    assert _rows(m.DB_PATH, "SELECT replay_json FROM decisions WHERE id=2") == [(None,)]
    # 옛 행 replay = legacy (재현 불가 표시, 오류 아님)
    assert m.replay(1)["verdict"] == "legacy"
    assert m.replay(2)["verdict"] == "legacy"


def test_identical_then_env_changed_reevaluate(tmp_path):
    m = _mod(tmp_path)
    r = m.log("질문 A", replay={"rationale": "근거", "candidates": [{"name": "x", "chosen": True, "reason": "빠름"},
                                                                 {"name": "y", "chosen": False, "reason": "비쌈"}],
                                "result_sha": "ab" * 8, "external_side_effect": False})
    did = r["decision_id"]
    same = m.replay(did)
    assert same["verdict"] == "identical" and same["differences"] == []
    env = dict(m.current_env()); env["python"] = "0.0.0"
    diff = m.replay(did, now_env=env)
    assert diff["verdict"] == "reevaluate"
    assert any(d["field"] == "env.python" for d in diff["differences"])
    env2 = dict(m.current_env()); env2["policy_version"] = "other"
    assert m.replay(did, now_env=env2)["verdict"] == "reevaluate"


def test_missing_corrupt_and_unreadable(tmp_path):
    m = _mod(tmp_path)
    assert m.replay(1)["verdict"] == "missing"  # DB 없음
    did = m.log("x", replay={"rationale": "r"})["decision_id"]
    assert m.replay(999)["verdict"] == "missing"
    c = sqlite3.connect(str(m.DB_PATH))
    c.execute("UPDATE decisions SET replay_json='{깨짐' WHERE id=?", (did,)); c.commit()
    assert m.replay(did)["verdict"] == "corrupt"
    c.execute("UPDATE decisions SET replay_json='{\"rationale\":\"r\"}' WHERE id=?", (did,)); c.commit(); c.close()
    assert m.replay(did)["verdict"] == "corrupt"  # env/input_fp 누락
    bad = tmp_path / "bad.db"; bad.write_bytes(b"not a sqlite file" * 50)
    assert m.replay(1, db_path=bad)["verdict"] == "unreadable"


def test_masking_and_no_raw_secret_stored(tmp_path):
    m = _mod(tmp_path)
    secret = "ghp_" + "A1b2C3d4E5" * 4
    did = m.log("토큰 " + secret, replay={"rationale": "key=" + secret, "candidates": [{"reason": secret}]})["decision_id"]
    raw = _rows(m.DB_PATH, "SELECT replay_json FROM decisions")[0][0]
    assert secret not in raw
    # 비밀 키 이름 필드는 출력 시 가림
    c = sqlite3.connect(str(m.DB_PATH))
    rec = json.loads(raw); rec["api_key"] = "supersecretvalue"
    c.execute("UPDATE decisions SET replay_json=?", (json.dumps(rec),)); c.commit(); c.close()
    out = json.dumps(m.replay(did), ensure_ascii=False)
    assert "supersecretvalue" not in out and secret not in out and "[MASKED]" in out
    assert "user_msg" in out and m.input_fingerprint("x") == m.input_fingerprint("x") and len(m.input_fingerprint("x")) == 16


def test_replay_is_read_only_and_offline(tmp_path, monkeypatch):
    m = _mod(tmp_path)
    did = m.log("ro", replay={"result_sha": "00"})["decision_id"]
    before_rows = _rows(m.DB_PATH)
    before = (m.DB_PATH.stat().st_mtime_ns, m.DB_PATH.stat().st_size)

    def boom(*a, **k):
        raise AssertionError("네트워크·프로세스 호출 금지")
    monkeypatch.setattr(socket, "socket", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    for _ in range(3):
        m.replay(did)
        m.replay(12345)
    assert _rows(m.DB_PATH) == before_rows
    assert (m.DB_PATH.stat().st_mtime_ns, m.DB_PATH.stat().st_size) == before
    assert not list(tmp_path.glob("orca.db-*"))  # journal/wal 흔적 없음
    # 읽기 전용 연결은 쓰기 거부 (replay 가 쓰기를 시도해도 막힘)
    ro = sqlite3.connect("file:" + m.DB_PATH.as_posix() + "?mode=ro", uri=True)
    try:
        ro.execute("DELETE FROM decisions")
        assert False
    except sqlite3.OperationalError:
        pass
    finally:
        ro.close()


def test_cli_replay_exit_codes(tmp_path):
    m = _mod(tmp_path)
    # CLI 는 정본 DB_PATH 를 쓰므로 운영 DB 를 건드리지 않게 존재하지 않는 ID 만 조회 (읽기 전용)
    r = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), "replay", "not-int"], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 2 and "missing" in r.stdout


def test_7eeb42a1_real_hook_call_records_replay_fields(tmp_path, monkeypatch):
    """12-19 7eeb42a1 독립 판정 «실제 auto-planner hook 에서 replay 필드·결정 ID·후보 근거 연결 미구현» —
    훅 run() 을 그대로 돌려(분류·회상 모듈만 가짜 · log-decision 은 실제 모듈 + 임시 DB) 기록 행에
    근거·후보·외부 부작용 없음·입력 지문·환경이 남고, 그 결정 ID 로 replay 가 legacy 가 아닌 판정을 내는지 본다."""
    hooks = ROOT / ".claude" / "hooks" / "prompt"
    monkeypatch.syspath_prepend(str(hooks))
    sys.modules.pop("user_prompt_auto_planner", None)
    import user_prompt_auto_planner as up
    ld = _mod(tmp_path)

    class _Cls:
        @staticmethod
        def classify(_m):
            return {"ai": "claude", "task_type": "bugfix", "reason": "근거-시험", "matched_pattern": "고쳐"}

    class _Rec:
        @staticmethod
        def recall(_m):
            return [{"file": "x.md", "description": "d"}]

    fakes = {"classify-task": _Cls, "recall-memory": _Rec, "log-decision": ld}
    monkeypatch.setattr(up, "load_script", lambda name: fakes.get(name))
    monkeypatch.setenv("AUTO_GOAL_REGISTER", "0")

    class _Ctx:
        root = tmp_path
        payload = {"prompt": "이 함수 버그 고쳐줘 token=abc123secret"}

        def mark(self, _n):
            pass

    up.run(_Ctx())
    rows = _rows(ld.DB_PATH, "SELECT id, replay_json FROM decisions")
    assert len(rows) == 1 and rows[0][1], rows
    rec = json.loads(rows[0][1])
    assert rec["rationale"] == "근거-시험"
    assert rec["candidates"] == [{"ai": "claude", "task_type": "bugfix", "matched_pattern": "고쳐", "chosen": True}]
    assert rec["external_side_effect"] is False
    assert rec["input_fp"] and rec["env"]["policy_version"]
    assert "result_sha" not in rec and "verification_sha" not in rec   # 이 시점에 모르는 값은 추측 기록 X
    assert "abc123secret" not in rows[0][1]                            # 원문 비밀 미저장
    v = ld.replay(rows[0][0], db_path=ld.DB_PATH)
    assert v["verdict"] in ("identical", "reevaluate") and "note" not in v, v
