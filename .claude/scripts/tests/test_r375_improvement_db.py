"""R375 12-05 사용자 합의 24·25 — 개선 전용 DB + RAG (lib/improvement_db.py) 시험.

실제 SQLite/FTS5 경로 · 측정 수집 FIFO·ACK 재사용(잠금 중 스풀 → 재생) · 미측정 NULL · 비밀 가림 · verified 근거 필수 ·
실패 개선 재추천 방지 · 검색 = verified 만 추천 / 실패는 피할 것 / 무효 제외 · current_pass 항상 False · 비활성 스위치 ·
적중·오적용 측정 · 재시작 · 백업 · 명시 prune · 특수문자 질의.
"""
import importlib.util
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"


def _m():
    spec = importlib.util.spec_from_file_location("improvement_db_t", LIB / "improvement_db.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _db(tmp_path, monkeypatch):
    p = tmp_path / "state" / "improvement" / "improvement.db"
    monkeypatch.setenv("ORCH_IMPROVEMENT_DB", str(p))
    return p


def test_schema_migration_idempotent_and_separate_location(tmp_path, monkeypatch):
    m = _m()
    monkeypatch.delenv("ORCH_IMPROVEMENT_DB", raising=False)
    assert m.db_path(tmp_path).parts[-3:] == ("state", "improvement", "improvement.db")   # orca.db 와 다른 폴더(스풀 분리)
    p = _db(tmp_path, monkeypatch)
    c = m.connect(p)
    assert m.init(c) == m.SCHEMA_VERSION and m.init(c) == m.SCHEMA_VERSION
    c.close()


def test_measure_reuses_fifo_ack_null_unmeasured_and_masks_secret(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    assert m.record_measure("hook_ms", 12.5, "ms", task_type="edit", wall_sec=1.0, task_sec=0.4, path=p,
                            budget=2.0).startswith("ok")
    assert m.record_measure("cpu", float("nan"), "%", path=p, budget=2.0).startswith("ok")          # NaN → 미측정
    assert m.record_measure("x", None, note="token ghp_" + "A" * 30, path=p, budget=2.0).startswith("ok")
    rows = sqlite3.connect(str(p)).execute("SELECT kind, value, wall_sec, task_sec, note FROM measurements ORDER BY id").fetchall()
    assert rows[0][:4] == ("hook_ms", 12.5, 1.0, 0.4) and rows[1][1] is None and rows[2][1] is None
    assert "ghp_" not in rows[2][4] and "[MASKED]" in rows[2][4]
    lock = sqlite3.connect(str(p), timeout=0, isolation_level=None)                                 # 잠금 중 = 내구 접수
    lock.execute("BEGIN IMMEDIATE")
    try:
        assert m.record_measure("y", 1.0, path=p, budget=0.2) == "spooled"
    finally:
        lock.rollback()
        lock.close()
    import importlib.util as iu
    spec = iu.spec_from_file_location("sdb_imp", LIB / "state_db.py")
    sdb = iu.module_from_spec(spec)
    spec.loader.exec_module(sdb)
    assert sdb.spool_drain(p, budget=5)["status"] in ("drained", "empty")
    assert sqlite3.connect(str(p)).execute("SELECT COUNT(*) FROM measurements WHERE kind='y'").fetchone()[0] == 1


def test_improvement_lifecycle_rag_and_failed_not_recommended(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    a, _ = m.add_improvement(c, "훅 DB 스풀 순번", "순서 의존 흐름 FIFO", "흐름 잠금 + 순번", "windows python3.14")
    b, _ = m.add_improvement(c, "스풀 전체 직렬화", "단일 writer 로 전부 직렬", "전역 잠금", "windows python3.14")
    d, _ = m.add_improvement(c, "스풀 오래된 근거", "옛 방식", "x", "")
    assert "증거 SHA" in m.set_result(c, a, "verified", after_ref="", evidence_sha="")             # 근거 없는 verified 거부
    assert m.set_result(c, a, "verified", after_ref="test_r375_fifo_ack 3회", effect="순서 위반 0",
                        evidence_sha="c4f11ce3") == ""
    assert m.set_result(c, b, "failed", reason="p95 2배 · 개발 직렬화") == ""
    assert m.set_result(c, d, "verified", after_ref="r", evidence_sha="abcdef1") == ""
    assert m.invalidate(c, d, "상충 근거 — 새 측정으로 대체", superseded_by=a) == ""
    iid, err = m.add_improvement(c, "스풀 전체 직렬화", "다시", "전역 잠금", "Windows  Python3.14")    # 같은 조건 재등록
    assert iid is None and "재등록 거부" in err
    iid2, err2 = m.add_improvement(c, "스풀 전체 직렬화", "다른 조건", "전역 잠금", "linux 저부하")
    assert iid2 and not err2
    r = m.search(c, "스풀 순번 직렬화 근거")
    assert [x["id"] for x in r["recommend"]] == [a]                                                 # verified 만 · 무효 제외
    assert [x["id"] for x in r["avoid"]] == [b]
    assert all(x["current_pass"] is False for x in r["recommend"] + r["avoid"])
    assert r["recommend"][0]["evidence_sha"] == "c4f11ce3"
    s0 = m.stats(c)
    assert s0["hit_rate"] is None                                                                  # 판정 전 = 미측정
    m.mark_applied(c, r["retrieval_id"], [a])
    s1 = m.stats(c)
    assert s1["hit_rate"] == 1.0 and s1["misapply_rate"] == 0.0 and s1["retrievals"] == 1
    assert m.search(c, '"; DROP TABLE improvements; --')["recommend"] == []                       # 특수문자 질의 안전
    monkeypatch.setenv("ORCH_IMPROVEMENT_RAG", "0")
    assert m.search(c, "스풀")["disabled"] is True
    c.close()
    c2 = m.connect(p)                                                                              # 재시작 뒤 그대로
    monkeypatch.delenv("ORCH_IMPROVEMENT_RAG")
    assert [x["id"] for x in m.search(c2, "스풀 순번")["recommend"]] == [a]
    bk = m.backup(c2, tmp_path / "bk" / "imp.db")
    assert sqlite3.connect(str(bk)).execute("SELECT COUNT(*) FROM improvements").fetchone()[0] == 4
    c2.close()


def test_prune_only_explicit_and_measurements_only(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    for i in range(10):
        c.execute("INSERT INTO measurements (at, kind, value) VALUES ('t', 'k', ?)", (i,))
    m.add_improvement(c, "보존", "", "", "")
    c.commit()
    assert m.prune(c, max_rows=20) == 0
    assert m.prune(c, max_rows=4) == 6
    assert [r[0] for r in c.execute("SELECT value FROM measurements ORDER BY id")] == [6, 7, 8, 9]
    assert c.execute("SELECT COUNT(*) FROM improvements").fetchone()[0] == 1
    c.close()


def test_cli_roundtrip(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    assert m.main(["init"]) == 0
    assert m.main(["add", "CLI 개선", "--hypothesis", "h", "--conditions", "c"]) == 0
    assert m.main(["result", "1", "verified", "--after", "r", "--evidence", "1234567"]) == 0
    assert m.main(["result", "1", "verified"]) == 1
    assert m.main(["search", "CLI"]) == 0 and m.main(["stats"]) == 0
    assert os.path.exists(p)
