"""R375 12-05 사용자 합의 24·25 — 개선 전용 DB + RAG (lib/improvement_db.py) 시험.

실제 SQLite/FTS5 경로 · 측정 수집 FIFO·ACK 재사용(잠금 중 스풀 → 재생) · 미측정 NULL · 비밀 가림 · verified 근거 필수 ·
실패 개선 재추천 방지 · 검색 = verified 만 추천 / 실패는 피할 것 / 무효 제외 · current_pass 항상 False · 비활성 스위치 ·
적중·오적용 측정 · 재시작 · 백업 · 명시 prune · 특수문자 질의.
"""
import importlib.util
import os
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests._gitkit
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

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
    assert "after_ref" in m.set_result(c, a, "verified", after_ref="", evidence_sha="")            # 근거 없는 verified 거부
    assert "커밋 SHA" in m.set_result(c, a, "verified", after_ref="r", evidence_sha="")             # SHA·결과 참조 둘 다 없음
    assert "SHA(7~40" in m.set_result(c, a, "verified", after_ref="r", evidence_sha="outcome:1")    # SHA 칸에 다른 것 X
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


def test_27_day_seq_kst_boundary_idempotent_event_and_replay(tmp_path, monkeypatch):
    """27: day = KST 발생일 · day_seq = 그날 기록 순 1,2,3 · 날짜 경계(UTC 15:00 = KST 다음날 0시) · 같은 event_id 재기록 = 1행 ·
    잠금 중 스풀 → 재생 + 같은 event_id 직접 기록 = 1행 (중복 0) · 발생 시각(at)과 기록 시각(recorded_at) 분리."""
    import calendar
    m, p = _m(), _db(tmp_path, monkeypatch)
    t0 = calendar.timegm((2026, 12, 5, 14, 59, 0))                       # KST 12-05 23:59
    t1 = calendar.timegm((2026, 12, 5, 15, 0, 1))                        # KST 12-06 00:00:01
    for i in range(3):
        assert m.record_measure("k", i, path=p, budget=2.0, occurred=t0).startswith("ok")
    assert m.record_measure("k", 9, path=p, budget=2.0, occurred=t1).startswith("ok")
    assert m.record_measure("k", 1, path=p, budget=2.0, occurred=t0, event_id="E1").startswith("ok")
    assert m.record_measure("k", 1, path=p, budget=2.0, occurred=t0, event_id="E1").startswith("ok")   # 재시도
    rows = sqlite3.connect(str(p)).execute("SELECT day, day_seq, event_id, at, recorded_at FROM measurements ORDER BY id").fetchall()
    assert [(r[0], r[1]) for r in rows] == [(20261205, 1), (20261205, 2), (20261205, 3), (20261206, 1), (20261205, 4)]
    assert sum(1 for r in rows if r[2] == "E1") == 1 and rows[0][3] == "2026-12-05 14:59:00" and rows[0][4]
    lock = sqlite3.connect(str(p), timeout=0, isolation_level=None)
    lock.execute("BEGIN IMMEDIATE")
    try:
        assert m.record_measure("k", 2, path=p, budget=0.2, occurred=t1, event_id="E2") == "spooled"
    finally:
        lock.rollback()
        lock.close()
    assert m.record_measure("k", 2, path=p, budget=3.0, occurred=t1, event_id="E2").startswith("ok")   # 같은 ID 직접 기록 + 재생
    import importlib.util as iu
    spec = iu.spec_from_file_location("sdb_imp27", LIB / "state_db.py")
    sdb = iu.module_from_spec(spec)
    spec.loader.exec_module(sdb)
    sdb.spool_drain(p, budget=5)
    c = sqlite3.connect(str(p))
    assert c.execute("SELECT COUNT(*) FROM measurements WHERE event_id='E2'").fetchone()[0] == 1
    assert c.execute("SELECT day_seq FROM measurements WHERE event_id='E2'").fetchone()[0] == 2


def test_27_migration_from_v1_keeps_rows(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    p.parent.mkdir(parents=True)
    c = sqlite3.connect(str(p))
    for s in m._DDL:
        c.execute(s)
    c.execute("INSERT INTO meta VALUES('schema_version', '1')")
    c.execute("INSERT INTO measurements (at, kind, value) VALUES ('t', 'old', 1)")
    c.commit()
    c.close()
    c = m.connect(p)
    assert c.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()[0] == str(m.SCHEMA_VERSION)   # 1판 → 최신판
    assert c.execute("SELECT kind, value, day FROM measurements").fetchall() == [("old", 1.0, None)]
    c.close()
    assert m.record_measure("new", 2, path=p, budget=2.0).startswith("ok")


_W27 = r"""
import importlib.util, sys
spec = importlib.util.spec_from_file_location("imp_w", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
for i in range(int(sys.argv[3])):
    r = m.record_measure("c", i, path=sys.argv[2], occurred=1764900000.0)
    print(r)
"""


def test_27_concurrent_writers_unique_contiguous_day_seq(tmp_path, monkeypatch):
    import subprocess
    import sys
    m, p = _m(), _db(tmp_path, monkeypatch)
    m.connect(p).close()
    nowin = 0x08000000 if os.name == "nt" else 0
    env = {k: v for k, v in os.environ.items() if k != "ORCH_HOOK_DB_TIMEOUT"}
    ps = [subprocess.Popen([sys.executable, "-c", _W27, str(LIB / "improvement_db.py"), str(p), "20"], stdout=subprocess.PIPE,
                           text=True, creationflags=nowin, env=env) for _ in range(4)]
    outs = [x.communicate(timeout=180)[0].split() for x in ps]
    assert all(r.startswith("ok") or r == "spooled" for o in outs for r in o)
    import importlib.util as iu
    spec = iu.spec_from_file_location("sdb_imp27c", LIB / "state_db.py")
    sdb = iu.module_from_spec(spec)
    spec.loader.exec_module(sdb)
    sdb.spool_drain(p, budget=10)
    seqs = sorted(r[0] for r in sqlite3.connect(str(p)).execute("SELECT day_seq FROM measurements WHERE kind='c'"))
    assert seqs == list(range(1, 81))


def test_30_ingest_problem_solutions_readonly_dedupe_verified_split_and_no_evidence_note(tmp_path, monkeypatch):
    """30: 기존 이력(orca.db problem_solutions) -> 개선 DB · 원본 읽기 전용(바이트 불변) · 등급 = 기존 정본 experience_tier
    (근거 + 다른 세션의 근거 있는 성공 기록만 verified · 수동 verified 깃발만으로는 X) ·
    나머지 proposed(미검증 분리 · 추천 X) · 재실행 중복 0 · 비밀 가림 · 검색 없음 = 근거 부족 표시."""
    import hashlib
    m, p = _m(), _db(tmp_path, monkeypatch)
    orca = tmp_path / "orca.db"
    s = sqlite3.connect(str(orca))
    s.execute("CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY, problem TEXT, category TEXT, approach TEXT, solution TEXT, "
              "commands_run TEXT, files_modified TEXT, verified INTEGER, apply_count INTEGER, experience_type TEXT, session_id TEXT)")
    s.execute("INSERT INTO problem_solutions VALUES (1, '훅 DB 잠금 지연', 'perf', '스풀', '고침 c4f11ce3 커밋', 'git log', "
              "'.claude/scripts/lib/state_db.py', 1, 2, NULL, 'S-A')")
    s.execute("INSERT INTO problem_solutions VALUES (2, '검증 없는 해결', 'x', 'a', '그냥 고침', '', '', 0, 0, NULL, 'S-A')")
    s.execute("INSERT INTO problem_solutions VALUES (3, '검증 표시만', 'x', 'a', '수동 깃발만 있음 c4f11ce3', '', "
              "'.claude/scripts/lib/state_db.py', 1, 0, NULL, 'S-A')")
    s.execute("INSERT INTO problem_solutions VALUES (4, '토큰 노출 ghp_" + "B" * 30 + "', 'sec', 'a', 'b 해결', '', '', 0, 0, NULL, 'S-A')")
    s.commit()
    s.close()
    before = hashlib.sha256(orca.read_bytes()).hexdigest()
    c = m.connect(p)
    cm = m._tier_mod()
    fp1 = cm.content_fingerprint("고침 c4f11ce3 커밋", ".claude/scripts/lib/state_db.py", "git log")

    def outcomes(eid):                                                     # 다른 세션(S-B)의 근거 있는 성공 = 1번만
        return [{"fingerprint": fp1, "result": "success", "evidence": "test 3/3 c4f11ce3", "session_id": "S-B"}] if eid == 1 else []
    isc = lambda s: s == "c4f11ce3"                                        # noqa: E731 — 실제 커밋으로 인정할 SHA (시험 주입)
    ap = [{"key": "k8785", "rid": "R1", "evidence_sha": "c4f11ce3" + "0" * 32}]   # 8785: 독립 검토자 승인 커밋
    assert cm.experience_tier(1, "훅 DB 잠금 지연", "고침 c4f11ce3 커밋", ".claude/scripts/lib/state_db.py", "git log", 2,
                              eid=1, origin_session="S-A", outcomes=outcomes(1), approvals=[]) == "evidence"   # 승인 없음 = 후보
    r = m.ingest_problem_solutions(c, orca, outcomes_of=outcomes, commit_exists=isc, approvals=ap)
    assert r["seen"] == 4 and r["verified"] == 1 and r["added"] + r["excluded"] == 4
    r2 = m.ingest_problem_solutions(c, orca, outcomes_of=outcomes, commit_exists=isc, approvals=ap)
    assert r2["added"] == 0 and r2["unchanged"] == r["added"]                                        # 중복 0
    assert hashlib.sha256(orca.read_bytes()).hexdigest() == before                                   # 원본 불변
    st = dict(c.execute("SELECT source_ref, status FROM improvements").fetchall())
    assert st["orca:problem_solutions:1"] == "verified" and st["orca:problem_solutions:3"] == "proposed"   # 수동 깃발만 = 미검증
    assert "ghp_" not in " ".join(x[0] for x in c.execute("SELECT title FROM improvements"))
    hit = m.search(c, "훅 DB 잠금 지연")
    assert [x["source_ref"] for x in hit["recommend"]] == ["orca:problem_solutions:1"] and hit["recommend"][0]["evidence_sha"] == "c4f11ce3"
    assert m.search(c, "검증 없는 해결")["recommend"] == []
    assert "근거 부족" in m.search(c, "전혀 없는 주제 zzqq")["note"]
    c.close()


def test_28_29_regression_and_cause_candidates_are_candidates_with_sample_floor(tmp_path, monkeypatch):
    """29: 기준 대비 최근 중앙값 1.5배 = 회귀 후보 · 표본 부족 = 미측정 · 변화 없음 = 후보 0(오탐 0) · 감지 비용 기록.
    28: 느린 쪽에 몰린 env 값 = 상관관계 후보 · 표본 부족 = 판정 안 함 · 모두 «확정 아님» 표기."""
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    ins = "INSERT INTO measurements (kind, value, env, at, version_sha, task_type) VALUES (?, ?, ?, ?, 'v1', 'Bash')"
    for i in range(30):
        c.execute(ins, ("hook_ms", 10 + (i % 3), "pcA", f"t{i:03d}"))           # 기준 (오래된 것 먼저)
    for i in range(20):
        c.execute(ins, ("hook_ms", 30 + (i % 3), "pcA", f"t{100 + i:03d}"))     # 최근 3배 (같은 조건)
    for i in range(50):
        c.execute(ins, ("steady", 5, "pcA", f"t{i:03d}"))                       # 변화 없음
    for i in range(3):
        c.execute(ins, ("rare", 1, "pcA", f"t{i:03d}"))                         # 표본 부족
    for i in range(40):                                                          # 원인 후보용: 느린 쪽에 pcB 몰림
        c.execute(ins, ("mix", 50 if i % 4 == 0 else 10 + (i % 3), "pcB" if i % 4 == 0 else "pcA", f"t{i:03d}"))
    c.commit()
    r = m.detect_regressions(c)
    assert [x["kind"] for x in r["candidates"]] == ["hook_ms"] and r["candidates"][0]["ratio"] >= 2.5
    assert "확정 아님" in r["candidates"][0]["status"] and any(u["group"]["kind"] == "rare" for u in r["unmeasured"]) and r["ms"] >= 0
    cc = m.cause_candidates(c, "mix")
    assert any(x["field"] == "env" and x["value"] == "pcB" for x in cc["candidates"]) and "확정 원인 아님" in cc["note"]
    assert m.cause_candidates(c, "rare")["candidates"] == [] and "판정 안 함" in m.cause_candidates(c, "rare")["note"]
    c.close()


def test_24_ingest_existing_hook_resource_idempotent_bad_line_counted(tmp_path, monkeypatch):
    """24: 기존 계측 hook-resource.jsonl -> measurements · 지표 2개(total_ms·peak_rss_mb) · 깨진 줄은 세고 건너뜀 · 재실행 중복 0 ·
    day = KST · 명령 원문 저장 X."""
    import json as _j
    m, p = _m(), _db(tmp_path, monkeypatch)
    src = tmp_path / "hook-resource.jsonl"
    lines = [_j.dumps({"at": 1764946799.0, "event": "pre", "tool": "Bash", "total_ms": 90.5, "peak_rss_mb": 22.0, "cmd": "secret-ish"}),
             "{깨진 줄",
             _j.dumps({"at": 1764946801.0, "event": "post", "tool": "Edit", "total_ms": 120.0})]
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")
    c = m.connect(p)
    r1 = m.ingest_hook_resource(c, src)
    assert (r1["lines"], r1["added"], r1["dup"], r1["bad"]) == (3, 3, 0, 1)
    r2 = m.ingest_hook_resource(c, src)                                   # 체크포인트: 새 줄 없음 = 읽은 줄 0
    assert (r2["lines"], r2["added"]) == (0, 0)
    rows = c.execute("SELECT kind, task_type, value, day FROM measurements ORDER BY id").fetchall()
    assert rows[0] == ("hook_total_ms:pre", "Bash", 90.5, 20251205) and rows[2][0] == "hook_total_ms:post"
    assert rows[0][3] == 20251205 and rows[2][3] == 20251206                   # UTC 14:59:59 / 15:00:01 = KST 23:59 / 다음날
    assert "secret-ish" not in str(c.execute("SELECT * FROM measurements").fetchall())
    c.close()


# ── 21043f78 검토 반례 ─────────────────────────────────────────────────────────────


def _orca(tmp_path, rows):
    orca = tmp_path / "orca_r.db"
    s = sqlite3.connect(str(orca))
    s.execute("CREATE TABLE IF NOT EXISTS problem_solutions (id INTEGER PRIMARY KEY, problem TEXT, category TEXT, approach TEXT, "
              "solution TEXT, commands_run TEXT, files_modified TEXT, verified INTEGER, apply_count INTEGER, experience_type TEXT, "
              "session_id TEXT)")
    s.executemany("INSERT OR REPLACE INTO problem_solutions VALUES (?, ?, 'c', 'a', ?, 'git log', '.claude/scripts/lib/state_db.py', "
                  "0, 1, NULL, 'S-A')", rows)
    s.commit()
    s.close()
    return orca


def test_review_30_incremental_promote_demote_invalidate_manual_kept_batches(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    cm = m._tier_mod()
    sol = "고침 abcdef1 커밋"
    orca = _orca(tmp_path, [(1, "증분 승격 대상 문제", sol), (2, "수동 결과 보존 문제", sol)])
    fp = cm.content_fingerprint(sol, ".claude/scripts/lib/state_db.py", "git log")
    res = {"o": []}
    outc = lambda eid: res["o"] if eid == 1 else []                                  # noqa: E731
    isc = lambda s: s == "abcdef1"                                                     # noqa: E731
    c = m.connect(p)
    r = m.ingest_problem_solutions(c, orca, outcomes_of=outc, commit_exists=isc)
    st = lambda: dict(c.execute("SELECT source_ref, status FROM improvements").fetchall())   # noqa: E731
    assert st()["orca:problem_solutions:1"] == "proposed"
    iid2 = c.execute("SELECT id FROM improvements WHERE source_ref='orca:problem_solutions:2'").fetchone()[0]
    assert m.set_result(c, iid2, "failed", reason="수동 확인: 재현 실패") == ""          # 수동 결과
    res["o"] = [{"fingerprint": fp, "result": "success", "evidence": "3/3 abcdef1", "session_id": "S-B"}]
    r = m.ingest_problem_solutions(c, orca, outcomes_of=outc, commit_exists=isc, approvals=[])
    assert st()["orca:problem_solutions:1"] == "proposed"                              # 8785: 다른 세션 성공만 = 승인 없음 = 후보
    ap = [{"key": "k8785", "rid": "R1", "evidence_sha": "abcdef1" + "0" * 33}]
    r = m.ingest_problem_solutions(c, orca, outcomes_of=outc, commit_exists=isc, approvals=ap)
    assert st()["orca:problem_solutions:1"] == "verified" and r["promoted"] == 1 and r["manual_kept"] == 1
    row = c.execute("SELECT evidence_sha, after_ref FROM improvements WHERE source_ref='orca:problem_solutions:1'").fetchone()
    assert row[0] == "abcdef1" and row[1].startswith("outcome:1:") and m.verified_contract(row[0], row[1]) == ""
    assert st()["orca:problem_solutions:2"] == "failed"                                # 수동 실패 보존
    res["o"] = res["o"] + [{"fingerprint": fp, "result": "fail", "evidence": "회귀", "session_id": "S-C"}]
    r = m.ingest_problem_solutions(c, orca, outcomes_of=outc, commit_exists=isc, approvals=ap)
    assert st()["orca:problem_solutions:1"] == "proposed" and r["demoted"] == 1         # 최근 실패 = 강등 (승인 있어도 반례 우선)
    assert m.search(c, "증분 승격 대상 문제")["recommend"] == []
    s = sqlite3.connect(str(orca))
    s.execute("DELETE FROM problem_solutions WHERE id=1")
    s.commit()
    s.close()
    r = m.ingest_problem_solutions(c, orca, outcomes_of=outc, commit_exists=isc)
    assert st()["orca:problem_solutions:1"] == "invalidated" and r["invalidated"] == 1   # 원본 삭제 = 무효화 (행 보존)
    many = _orca(tmp_path / "x" if (tmp_path / "x").mkdir() is None else tmp_path,
                 [(i, f"대량 문제 {i} 해결 기록", f"해결 {i} 기록 내용") for i in range(1, 2501)])
    monkeypatch.setattr(m, "INGEST_BATCH", 1000)
    r = m.ingest_problem_solutions(c, many, outcomes_of=lambda e: [], commit_exists=isc)
    assert r["seen"] == 2500                                                             # 5000·1000 경계 없이 끝까지
    c.close()


def test_review_30_hex_that_is_not_commit_is_not_evidence(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    cm = m._tier_mod()
    sol = "값 deadbeef1234 를 바꿈"
    orca = _orca(tmp_path, [(1, "16진이지만 커밋 아님 문제", sol)])
    fp = cm.content_fingerprint(sol, ".claude/scripts/lib/state_db.py", "git log")
    c = m.connect(p)
    m.ingest_problem_solutions(c, orca, commit_exists=lambda s: False,
                               approvals=[{"key": "k8785", "rid": "R1", "evidence_sha": "c0ffee12" + "0" * 32}],
                               outcomes_of=lambda e: [{"fingerprint": fp, "result": "success", "evidence": "ok c0ffee12",
                                                       "session_id": "S-B"}])
    row = c.execute("SELECT status, evidence_sha, after_ref FROM improvements").fetchone()
    assert row[0] == "verified" and row[1] is None and row[2].startswith("outcome:1:")   # 결과 기록 참조로만 · SHA 칸 비움
    c.close()


def test_review_24_checkpoint_resume_truncate_rotate_partial_bad_values_rollback(tmp_path, monkeypatch):
    import json as _j
    m, p = _m(), _db(tmp_path, monkeypatch)
    src = tmp_path / "hr.jsonl"
    line = lambda at, ev="pre", ms=10.0: _j.dumps({"at": at, "event": ev, "tool": "Bash", "total_ms": ms}) + "\n"   # noqa: E731
    base = 1764900000.0
    src.write_text(line(base) + line(base + 1), encoding="utf-8")
    c = m.connect(p)
    assert m.ingest_hook_resource(c, src)["added"] == 2
    with open(src, "a", encoding="utf-8") as f:                                         # 이어 쓰기 + 쓰는 중 줄
        f.write(line(base + 2) + '{"at": ' + str(base + 3))
    r = m.ingest_hook_resource(c, src)
    assert (r["lines"], r["added"], r["partial"]) == (1, 1, 1)                          # 새 1줄만 · 미완성 줄 위치 전진 X
    with open(src, "a", encoding="utf-8") as f:
        f.write(', "event": "pre", "total_ms": 5}\n')
    assert m.ingest_hook_resource(c, src)["added"] == 1                                 # 완성되면 그때 1건
    src.write_text(line(base), encoding="utf-8")                                         # 잘림 (같은 첫 줄 · 크기 작아짐)
    r = m.ingest_hook_resource(c, src)
    assert r["restart"] is True and r["added"] == 0 and r["dup"] == 1                   # 처음부터 · 멱등 = 중복 0
    bad = ("[1, 2]\n" + _j.dumps({"at": float("nan"), "total_ms": 1}).replace("NaN", "NaN") + "\n"
           + line(base + 10 ** 9) + line(1000.0) + line(base + 5, ev="DROP TABLE x", ms=float("inf")) + line(base + 6, ev="Weird!"))
    src.write_text(bad, encoding="utf-8")                                                # 회전(첫 4KB 다름)
    r = m.ingest_hook_resource(c, src)
    assert r["restart"] is True and r["bad"] == 4 and r["added"] == 1                  # 비객체·NaN·미래·2020 이전 / inf 지표 생략
    assert c.execute("SELECT kind FROM measurements WHERE kind LIKE 'hook_total_ms:other'").fetchone() is not None
    assert "DROP" not in str(c.execute("SELECT kind FROM measurements").fetchall())
    src.write_text(line(base + 100) + line(base + 101), encoding="utf-8")
    before = (c.execute("SELECT COUNT(*) FROM measurements").fetchone()[0], c.execute("SELECT v FROM meta WHERE k='hook_resource_ckpt'").fetchone())
    real = m._clean
    calls = {"n": 0}

    def boom(*a, **k):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("디스크 오류 시험")
        return real(*a, **k)
    monkeypatch.setattr(m, "_clean", boom)
    try:
        m.ingest_hook_resource(c, src)
        assert False, "예외가 나야 함"
    except OSError:
        pass
    monkeypatch.setattr(m, "_clean", real)
    after = (c.execute("SELECT COUNT(*) FROM measurements").fetchone()[0], c.execute("SELECT v FROM meta WHERE k='hook_resource_ckpt'").fetchone())
    assert after == before                                                               # 롤백: 행·체크포인트 그대로
    c.close()


def test_review_28_29_ties_env_mix_late_replay_missing_meta(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    ins = "INSERT INTO measurements (kind, value, env, version_sha, task_type, at) VALUES (?, ?, ?, ?, 'Bash', ?)"
    for i in range(50):
        c.execute(ins, ("same", 50, "pcA", "v1", f"t{i:03d}"))                          # 동일값 50건
    for i in range(60):                                                                  # 환경 혼합: pcB 는 원래 3배 느림
        c.execute(ins, ("envmix", 10, "pcA", "v1", f"t{i:03d}"))
    for i in range(60):
        c.execute(ins, ("envmix", 30, "pcB", "v1", f"t{100 + i:03d}"))
    for i in range(60):                                                                  # 늦은 재생: 옛 발생(느림)이 나중에 기록됨
        c.execute(ins, ("late", 10, "pcA", "v1", f"t{100 + i:03d}"))
    for i in range(30):
        c.execute(ins, ("late", 40, "pcA", "v1", f"t{i:03d}"))
    for i in range(60):
        c.execute(ins, ("nometa", 10 if i < 40 else 50, "pcA", None, f"t{i:03d}"))
    c.commit()
    assert "판정 안 함" in m.cause_candidates(c, "same")["note"]                           # 동률 = 미측정 (허위 후보 0)
    r = m.detect_regressions(c)
    kinds = [x["kind"] for x in r["candidates"]]
    assert "envmix" not in kinds and "late" not in kinds and "same" not in kinds        # 조건별·발생 시각 순 = 오인 0
    assert any(u["group"]["kind"] == "nometa" and "메타데이터" in u["why"] for u in r["unmeasured"])
    r2 = m.detect_regressions(c, require_meta=False)
    assert any(x["kind"] == "nometa" and x["meta_complete"] is False for x in r2["candidates"])
    plan = " ".join(str(x) for x in c.execute(
        "EXPLAIN QUERY PLAN SELECT value FROM measurements WHERE kind='late' AND task_type IS 'Bash' AND env IS 'pcA' "
        "AND version_sha IS 'v1' AND value IS NOT NULL ORDER BY at DESC, id DESC LIMIT 120").fetchall())
    assert "ix_meas_group" in plan                                                       # 조건+시각 인덱스 사용
    c.close()


_INIT = r"""
import importlib.util, sys
spec = importlib.util.spec_from_file_location("imp_i", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
c = m.connect(sys.argv[2]); print(c.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()[0]); c.close()
"""


def test_review_init_concurrent_first_connect_future_schema_and_rollback(tmp_path, monkeypatch):
    import subprocess
    import sys
    m, p = _m(), _db(tmp_path, monkeypatch)
    p.parent.mkdir(parents=True, exist_ok=True)
    nowin = 0x08000000 if os.name == "nt" else 0
    ps = [subprocess.Popen([sys.executable, "-c", _INIT, str(LIB / "improvement_db.py"), str(p)], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, text=True, creationflags=nowin) for _ in range(5)]
    res = [x.communicate(timeout=120) for x in ps]
    assert all(x.returncode == 0 for x in ps), [" | ".join(r[1].splitlines()[-6:]) for r in res]   # 12-06: 예외 줄까지 한 줄로 (요약이 첫 줄바꿈에서 잘림)
    assert {r[0].strip() for r in res} == {str(m.SCHEMA_VERSION)}                         # 동시 최초 연결 · 중복 ALTER 오류 0
    c = sqlite3.connect(str(p))
    c.execute("UPDATE meta SET v=? WHERE k='schema_version'", (str(m.SCHEMA_VERSION + 1),))
    c.commit()
    c.close()
    try:
        m.connect(p)
        assert False, "미래 스키마는 거부"
    except m.FutureSchema:
        pass
    q = tmp_path / "rb.db"
    monkeypatch.setattr(m, "_MIGRATIONS", m._MIGRATIONS + [(m.SCHEMA_VERSION + 1, [
        "ALTER TABLE measurements ADD COLUMN zz INTEGER", "THIS IS NOT SQL"])])
    monkeypatch.setattr(m, "SCHEMA_VERSION", m.SCHEMA_VERSION + 1)
    try:
        m.connect(q)
        assert False, "중간 실패"
    except sqlite3.OperationalError:
        pass
    cols = [r[1] for r in sqlite3.connect(str(q)).execute("PRAGMA table_info(measurements)")]
    assert "zz" not in cols                                                              # 중간 실패 = 전체 롤백


def test_34_36_export_artifacts_whitelist_block_secret_path_idempotent(tmp_path, monkeypatch):
    """34~36: 허용 필드만 · verified·실패 반례만(proposed·invalidated X) · 비밀·사용자 경로 = 차단(fail closed) ·
    같은 내용 = 같은 ID = 1회 · 비식별 대상 ID · 원자 기록(.tmp 잔여 0)."""
    import json as _j
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    a, _ = m.add_improvement(c, "스풀 순번 공통 지식", "흐름 잠금 순번", "흐름 잠금 + 순번", "windows")
    m.set_result(c, a, "verified", after_ref="test 3/3", effect="순서 위반 0", evidence_sha="c4f11ce3")
    b, _ = m.add_improvement(c, "전역 직렬화 반례", "", "전역 잠금", "windows")
    m.set_result(c, b, "failed", reason="p95 2배")
    d, _ = m.add_improvement(c, "미검증 제안", "", "x", "")
    e, _ = m.add_improvement(c, "경로 노출 지식", "", r"C:\Users\someone\proj 에서 실행", "")
    m.set_result(c, e, "verified", after_ref="r", evidence_sha="abcdef1")
    c.execute("UPDATE improvements SET effect=? WHERE id=?", ("토큰 ghp_" + "C" * 30, b))     # 원본에 비밀이 섞인 경우
    c.commit()
    ob = tmp_path / "outbox"
    r = m.export_artifacts(c, ob, engine_sha="7f82ccdc", tid="t1")
    assert r["seen"] == 3 and r["queued"] == 1 and r["blocked"] == 2                       # d(proposed) 제외 · b 비밀 · e 경로
    files = list(ob.glob("*.json"))
    art = _j.loads(files[0].read_text(encoding="utf-8"))
    assert set(art) >= {"event_id", "content_sha256", "schema", "target", "day", "day_seq", "title", "status", "evidence_sha"}
    assert art["target"] == "t1" and art["evidence_kind"] == "commit" and "hypothesis" not in art and "source_ref" not in art
    assert m.export_artifacts(c, ob, tid="t1")["exists"] == 1 and len(list(ob.glob("*.json"))) == 1   # 멱등
    assert not list(ob.glob("*.tmp"))
    assert len(m.target_id()) == 16
    c.close()


def test_37_40_import_untrusted_candidates_only_dedupe_conflict_reject(tmp_path, monkeypatch):
    """37~40: 다른 대상이 내보낸 산물 수신 → 원격 verified 도 proposed(자동 승격 X · 추천 X) · 같은 내용 1회 ·
    같은 제목 다른 상태 = 충돌 표시 · 변조(해시 불일치)·허용 밖 키·비밀·스키마 판 다름 = 기각(격리 보존 + 사유)."""
    import json as _j
    m = _m()
    src_db = tmp_path / "a" / "improvement.db"
    monkeypatch.setenv("ORCH_IMPROVEMENT_DB", str(src_db))
    ca = m.connect(src_db)
    a, _ = m.add_improvement(ca, "공통 스풀 순번 지식", "", "흐름 잠금", "windows")
    m.set_result(ca, a, "verified", after_ref="3/3", evidence_sha="c4f11ce3", effect="순서 위반 0")
    b, _ = m.add_improvement(ca, "공통 반례 지식", "", "전역 잠금", "windows")
    m.set_result(ca, b, "failed", reason="느림")
    inc = tmp_path / "incoming"
    pa = inc / "pcA"                                                                     # 대상 폴더 의무 (7abc19b0)
    m.export_artifacts(ca, pa, engine_sha="300f7617", tid="pcA")
    ca.close()
    good = sorted(pa.glob("*.json"))
    assert len(good) == 2
    t = _j.loads(good[0].read_text(encoding="utf-8"))
    t["effect"] = "변조된 효과"
    (pa / "tampered.json").write_text(_j.dumps(t, ensure_ascii=False), encoding="utf-8")
    (pa / "extra.json").write_text(_j.dumps({**t, "cmd": "rm -rf /"}), encoding="utf-8")
    (pa / "schema.json").write_text(_j.dumps({**_j.loads(good[1].read_text(encoding="utf-8")), "schema": 99}), encoding="utf-8")
    dst = tmp_path / "b" / "improvement.db"
    cb = m.connect(dst)
    pre, _ = m.add_improvement(cb, "공통 반례 지식", "", "로컬", "")
    m.set_result(cb, pre, "verified", after_ref="r", evidence_sha="abcdef1")              # 같은 제목 · 다른 상태(로컬 verified)
    r = m.import_artifacts(cb, inc, rejected_dir=tmp_path / "rejected")
    assert r["seen"] == 5 and r["candidate"] == 1 and r["conflict"] == 1 and r["rejected"] == 3
    assert set(r["reasons"]) == {"내용 해시 불일치(변조·손상)", "허용 밖 키·객체 아님", "스키마 판 다름(99)"}
    st = [x[0] for x in cb.execute("SELECT status FROM improvements WHERE source_ref LIKE 'ka:%'")]
    assert st == ["proposed", "proposed"]                                                  # 원격 verified 도 후보
    assert not [x for x in m.search(cb, "공통 스풀 순번 지식")["recommend"] if str(x["source_ref"] or "").startswith("ka:")]   # 수신 후보는 추천 X
    assert len(list((tmp_path / "rejected").glob("*.reason.txt"))) == 3 and len(list(pa.glob("*.json"))) == 2
    r2 = m.import_artifacts(cb, inc, rejected_dir=tmp_path / "rejected")
    assert r2["skipped_known"] == 2 and r2["seen"] == 0                                  # 멱등 (원장으로 건너뜀 · 7abc19b0)
    # ee9331af 보류(6c231a9e): 같은 크기·같은 수정 시각으로 내용만 바뀐 파일 — 기본은 건너뜀(한계) · 재검사는 거부
    import os as _os
    f0 = good[0]
    st0 = _os.stat(f0)
    raw0 = f0.read_bytes()
    i = raw0.index(b'"title"') + 10
    swapped = raw0[:i] + (b"X" if raw0[i:i + 1] != b"X" else b"Y") + raw0[i + 1:]       # 같은 길이 · 내용만 다름
    f0.write_bytes(swapped)
    _os.utime(f0, ns=(st0.st_atime_ns, st0.st_mtime_ns))
    assert _os.stat(f0).st_size == st0.st_size and _os.stat(f0).st_mtime_ns == st0.st_mtime_ns
    r3 = m.import_artifacts(cb, inc, rejected_dir=tmp_path / "rejected")
    assert r3["skipped_known"] == 2 and r3["rejected"] == 0                              # 기본 = 크기·시각만 봄 (한계 그대로)
    r4 = m.import_artifacts(cb, inc, rejected_dir=tmp_path / "rejected", recheck_known=True)
    assert r4["rejected"] == 1 and r4["duplicate"] == 1                                  # 재검사 = 내용 바뀐 파일 거부 · 안 바뀐 파일은 중복
    cb.close()


def test_41_43_stage_and_ack_only_after_remote_has_same_content(tmp_path, monkeypatch):
    """41~43: 대기열 → 저장소 knowledge/incoming/<대상> 복사 · 원격(origin/main)에 같은 내용이 커밋·push 되기 전엔 ACK X(대기 유지) ·
    push 뒤에만 sent/ 로 · 재실행 멱등 · 원격 내용이 다르면 ACK X."""
    import subprocess as sp
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    a, _ = m.add_improvement(c, "송신 시험 지식", "", "방법", "")
    m.set_result(c, a, "verified", after_ref="r", evidence_sha="abcdef1")
    ob = tmp_path / "outbox"
    m.export_artifacts(c, ob, tid="pcX")
    c.close()
    remote = tmp_path / "remote.git"
    work = tmp_path / "work"
    g = lambda *a, cwd=None: sp.run(["git", *a], cwd=str(cwd) if cwd else None, capture_output=True, text=True, check=True)   # noqa: E731
    g("init", "-q", "--bare", "-b", "main", str(remote))
    g("clone", "-q", str(remote), str(work))
    for k, v in (("user.email", "t@example.invalid"), ("user.name", "t")):
        g("config", k, v, cwd=work)
    (work / "README").write_text("x", encoding="utf-8")
    g("add", "README", cwd=work)
    g("commit", "-qm", "init", cwd=work)
    g("push", "-q", "origin", "main", cwd=work)
    U = str(remote)
    assert m.stage_outbox(ob, work, tid="pcX")["refused"]                               # 승인 원격 미설정 = 복사도 안 함 (7abc19b0)
    assert m.stage_outbox(ob, work, tid="pcX", approved_url=U)["staged"] == 1
    assert m.stage_outbox(ob, work, tid="pcX", approved_url=U)["same"] == 1
    assert m.ack_outbox(ob, work, tid="pcX")["refused"]                                 # 승인 원격 미설정 = ACK 거부
    r0 = m.ack_outbox(ob, work, tid="pcX", approved_url=U)
    assert (r0["acked"], r0["pending"]) == (0, 1)                                       # 커밋 전 = 대기
    g("add", "knowledge", cwd=work)
    g("commit", "-qm", "knowledge", cwd=work)
    assert m.ack_outbox(ob, work, tid="pcX", approved_url=U)["pending"] == 1            # 로컬 커밋만 = fetch 해도 원격 없음 → 대기
    g("push", "-q", "origin", "main", cwd=work)
    g("fetch", "-q", cwd=work)
    r1 = m.ack_outbox(ob, work, tid="pcX", approved_url=U)
    assert (r1["acked"], r1["pending"]) == (1, 0)                                       # 원격 확인 뒤 ACK
    assert len(list((ob / "sent").glob("*.json"))) == 1 and not list(ob.glob("*.json"))
    r2 = m.ack_outbox(ob, work, tid="pcX", approved_url=U)
    assert (r2["acked"], r2["pending"]) == (0, 0)                                       # 멱등


def test_44_45_analyze_incoming_common_conflict_incremental_no_promotion(tmp_path, monkeypatch):
    """44~45: 대상 2곳이 같은 verified = 공통 후보 · 대상별 상태가 갈림 = 충돌 · 1곳 = 단일 · 승격 X ·
    증분: 다시 돌리면 새 후보 0 · 늦게 온 3번째 대상 자료 = 다음 분석에서 그 제목만."""
    import json as _j
    m = _m()

    def make(tid, title, status):
        d = tmp_path / f"src_{tid}_{abs(hash(title)) % 1000}" / "improvement.db"
        c = m.connect(d)
        i, _ = m.add_improvement(c, title, "", "방법", "")
        if status == "verified":
            m.set_result(c, i, "verified", after_ref="r", evidence_sha="abcdef1")
        else:
            m.set_result(c, i, status, reason="x")
        ob = tmp_path / "in" / tid                                      # 대상별 하위 폴더 (knowledge/incoming/<대상>)
        m.export_artifacts(c, ob, tid=tid)
        c.close()
    make("pcA", "공통 지식 갑", "verified")
    make("pcB", "공통 지식 갑", "verified")
    make("pcA", "충돌 지식 을", "verified")
    make("pcB", "충돌 지식 을", "failed")
    make("pcA", "단일 지식 병", "verified")
    dst = m.connect(tmp_path / "dst" / "improvement.db")
    m.import_artifacts(dst, tmp_path / "in")
    r = m.analyze_incoming(dst)
    assert [x["title"] for x in r["common"]] == ["공통 지식 갑"] and r["common"][0]["targets"] == 2
    assert [x["title"] for x in r["conflict"]] == ["충돌 지식 을"] and r["single"] == 1
    assert {x[0] for x in dst.execute("SELECT status FROM improvements")} == {"proposed"}      # 승격 X
    assert m.analyze_incoming(dst)["new_rows"] == 0                                            # 증분
    make("pcC", "단일 지식 병", "verified")                                                     # 늦게 도착
    m.import_artifacts(dst, tmp_path / "in")
    r2 = m.analyze_incoming(dst)
    assert r2["groups"] == 1 and [x["title"] for x in r2["common"]] == ["단일 지식 병"]
    dst.close()


# ── 44c85183 검토 반례 ─────────────────────────────────────────────────────────────


def test_review44_stage_rejects_bad_tid_other_target_conflict_and_search_filters(tmp_path, monkeypatch):
    import json as _j
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    a, _ = m.add_improvement(c, "송신 반례 지식", "", "방법 갑", "")
    m.set_result(c, a, "verified", after_ref="r", evidence_sha="abcdef1")
    ob = tmp_path / "ob"
    m.export_artifacts(c, ob, tid="pcX")
    import subprocess as _sp
    repo = tmp_path / "repo"
    repo.mkdir()
    U = "https://example.invalid/Org/Repo.git"
    init_repo(repo, user=None)
    _sp.run(["git", "-C", str(repo), "remote", "add", "origin", U], check=True, capture_output=True)
    import pytest as _pt
    with _pt.raises(ValueError):
        m.stage_outbox(ob, repo, tid="../x", approved_url=U)                            # 대상 ID 형식 오류
    f = next(ob.glob("*.json"))
    other = ob / "other.json"                                                            # 다른 대상 산물(재검증 실패)
    art = _j.loads(f.read_text(encoding="utf-8"))
    other.write_text(_j.dumps({**art, "target": "pcY"}), encoding="utf-8")
    dst = repo / "knowledge" / "incoming" / "pcX"
    dst.mkdir(parents=True)
    (dst / f.name).write_text("다른 내용", encoding="utf-8")                            # 같은 이름·다른 내용
    r = m.stage_outbox(ob, repo, tid="pcX", approved_url=U)
    assert r["conflict"] == 1 and r["invalid"] == 1 and r["staged"] == 0
    assert (dst / f.name).read_text(encoding="utf-8") == "다른 내용"                    # 덮어쓰기 X
    assert (ob / "conflict" / f.name).exists() and (ob / "invalid" / "other.json").exists()
    assert not list(dst.glob("*.tmp"))
    # 검색: 상태별 조회 · 조건 불일치 구분
    for i in range(12):
        m.add_improvement(c, f"후보 많은 주제 {i}", "", "주제 방법", "")              # 미검증 후보 다수
    v, _ = m.add_improvement(c, "후보 많은 주제 검증본", "", "주제 방법", "", env="pcA")
    m.set_result(c, v, "verified", after_ref="r", evidence_sha="abcdef2")
    assert [x["id"] for x in m.search(c, "후보 많은 주제", k=1)["recommend"]] == [v]     # 후보가 밀어내지 않음
    s = m.search(c, "후보 많은 주제", env="pcB")
    assert s["recommend"] == [] and s["excluded_by_condition"] == 1 and "조건 불일치" in s["note"]
    assert "근거 부족" in m.search(c, "전혀 없는 zzqq")["note"]
    c.close()


def test_review44_import_folder_target_mismatch_legacy_migration_method_fp_and_state_change(tmp_path, monkeypatch):
    import json as _j
    m = _m()

    def export(tid, title, method, status, sha="abcdef1"):
        d = m.connect(tmp_path / f"s_{tid}_{abs(hash(title + method + status)) % 10000}" / "improvement.db")
        i, _ = m.add_improvement(d, title, "", method, "")
        if status == "verified":
            m.set_result(d, i, "verified", after_ref="r", evidence_sha=sha)
        else:
            m.set_result(d, i, status, reason="x")
        m.export_artifacts(d, tmp_path / "in" / tid, tid=tid)
        d.close()
    export("pcA", "같은 제목 지식", "방법 하나", "verified")
    export("pcB", "같은 제목 지식", "방법 둘", "verified")                              # 같은 제목 · 다른 방법
    export("pcC", "상태 바뀌는 지식", "방법", "verified")
    export("pcD", "상태 바뀌는 지식", "방법", "verified")
    f = next((tmp_path / "in" / "pcA").glob("*.json"))
    wrong = tmp_path / "in" / "pcZ"
    wrong.mkdir()
    (wrong / f.name).write_bytes(f.read_bytes())                                         # 폴더 ≠ 산물 target
    dst = m.connect(tmp_path / "dst" / "improvement.db")
    art = _j.loads(next((tmp_path / "in" / "pcD").glob("*.json")).read_text(encoding="utf-8"))
    dst.execute("INSERT INTO improvements (created_at, title, status, source_ref) VALUES ('t', 'x', 'proposed', ?)", (art["event_id"],))
    dst.commit()                                                                         # 옛 키(event_id 만) 행
    r = m.import_artifacts(dst, tmp_path / "in", rejected_dir=tmp_path / "rej")
    assert r["rejected"] == 1 and "대상 경로 불일치(폴더 ≠ 산물 target)" in r["reasons"] and r["migrated"] == 1
    assert dst.execute("SELECT COUNT(*) FROM improvements WHERE source_ref=?", (art["event_id"],)).fetchone()[0] == 0
    a1 = m.analyze_incoming(dst)
    assert not [x for x in a1["common"] if x["title"] == "같은 제목 지식"]               # 다른 방법 = 공통 후보 X
    export("pcC", "상태 바뀌는 지식", "방법", "failed")                                  # 같은 대상의 상태 변경(최신 = failed)
    m.import_artifacts(dst, tmp_path / "in", rejected_dir=tmp_path / "rej")
    a2 = m.analyze_incoming(dst)
    assert any(x["title"] == "상태 바뀌는 지식" for x in a2["conflict"])               # pcC 최신 failed vs pcD verified
    saved = dst.execute("SELECT v FROM meta WHERE k='incoming_analysis_last'").fetchone()[0]
    assert "상태 바뀌는 지식" in saved                                                  # 결과 저장 = 커서와 같은 트랜잭션
    dst.close()


# ── 7abc19b0 검토 반례 (검색·가벼운 연결) ─────────────────────────────────────────────


def test_review7abc_search_sql_condition_prefilter_unscoped_conflict_and_log(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    for i in range(8):                                                                   # 다른 환경 · 강하게 맞는 상위 8건
        a, _ = m.add_improvement(c, f"잠금 순번 흐름 잠금 순번 {i}", "", "잠금 순번 흐름", "", env="pcB")
        m.set_result(c, a, "verified", after_ref="r", evidence_sha="abcdef1")
    ok, _ = m.add_improvement(c, "잠금 해결", "", "", "", env="pcA")                    # 같은 환경 · 약한 일치 1건
    m.set_result(c, ok, "verified", after_ref="r", evidence_sha="abcdef2")
    r = m.search(c, "잠금 순번 흐름", env="pcA", k=2)
    assert [x["id"] for x in r["recommend"]] == [ok] and r["excluded_by_condition"] == 8      # 상위 불일치가 밀어내지 않음
    assert r["recommend"][0]["condition_match"] == "일치"
    un, _ = m.add_improvement(c, "잠금 미기록 조건", "", "", "")                            # 조건 미기록 = 별도 표시 · 일치 뒤
    m.set_result(c, un, "verified", after_ref="r", evidence_sha="abcdef3")
    r = m.search(c, "잠금", env="pcA", k=5)
    assert [x["id"] for x in r["recommend"]][:1] == [ok] and {x["id"]: x["condition_match"] for x in r["recommend"]}[un] == "미기록"
    # 같은 제목·같은 조건 실패 이력 = 추천 X (conflicted)
    v, _ = m.add_improvement(c, "캐시 무효화 순서", "", "", "조건X")
    m.set_result(c, v, "verified", after_ref="r", evidence_sha="abcdef4")
    c.execute("INSERT INTO improvements (created_at, title, conditions, status) VALUES ('t', '캐시 무효화 순서', '조건X', 'failed')")
    c.commit()
    r = m.search(c, "캐시 무효화 순서")
    assert v not in [x["id"] for x in r["recommend"]] and [x["id"] for x in r["conflicted"]] == [v] and "동일 조건 실패" in r["note"]
    c.close()
    # 기록 쓰기 실패(읽기 전용) = 추천은 유지 · log_error 로 구분
    ro = sqlite3.connect(f"file:{p.resolve().as_posix()}?mode=ro", uri=True)
    r = m.search(ro, "잠금", env="pcA", k=1)
    assert [x["id"] for x in r["recommend"]] == [ok] and r["retrieval_id"] is None and r["log_error"]
    ro.close()
    # 기록 상한 (100건마다 정리)
    monkeypatch.setattr(m, "RETRIEVAL_KEEP", 5)
    c = m.connect(p)
    for _ in range(120):
        m.search(c, "잠금")
    assert c.execute("SELECT COUNT(*) FROM retrieval_log").fetchone()[0] <= 5 + 99
    c.close()


def test_review7abc_connect_light_no_create_bad_schema_closed_and_long_prompt(tmp_path, monkeypatch):
    import os as _os
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    a, _ = m.add_improvement(c, "스풀 순번 흐름", "", "", "")
    m.set_result(c, a, "verified", after_ref="r", evidence_sha="abcdef1")
    c.close()
    gone = tmp_path / "gone" / "improvement.db"
    gone.parent.mkdir()
    monkeypatch.setattr(m.Path, "is_file", lambda self: True)                            # is_file 직후 파일이 사라진 경합
    import pytest as _pt
    with _pt.raises(sqlite3.Error):
        m.connect_light(gone)
    assert not gone.exists()                                                             # 빈 DB 를 만들지 않음
    monkeypatch.undo()
    bad = tmp_path / "bad.db"
    b = sqlite3.connect(str(bad))
    b.execute("CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT)")
    b.execute("INSERT INTO meta VALUES ('schema_version', 'abc')")
    b.commit()
    b.close()
    with _pt.raises(RuntimeError):
        m.connect_light(bad)
    _os.remove(bad)                                                                      # 연결이 닫혔어야 Windows 에서 삭제 가능
    c = m.connect(p)
    long_q = "가나다 " * 120 + "스풀 순번"                                                # 앞 300자 뒤에 핵심 낱말
    assert [x["id"] for x in m.search(c, long_q)["recommend"]] == [a]
    c.close()


# ── 7abc19b0 검토 반례 (송수신·분석) ──────────────────────────────────────────────────


def _exp(m, tmp_path, tid, title, status, method="방법", cond="", sent_at=None, sub="in"):
    import json as _j
    d = m.connect(tmp_path / f"s_{tid}_{abs(hash((title, status, method, cond, sent_at))) % 100000}" / "improvement.db")
    i, _ = m.add_improvement(d, title, "", method, cond)
    if status == "verified":
        m.set_result(d, i, "verified", after_ref="r", evidence_sha="abcdef1")
    else:
        m.set_result(d, i, status, reason="x")
    ob = tmp_path / sub / tid
    before = set(ob.glob("*.json")) if ob.is_dir() else set()
    m.export_artifacts(d, ob, tid=tid)
    d.close()
    new = sorted(set(ob.glob("*.json")) - before)
    if sent_at is not None:
        for f in new:                                                                    # 발신 시각은 내용 해시 밖 (순서 시험용)
            a = _j.loads(f.read_text(encoding="utf-8"))
            a["created_at"] = sent_at
            f.write_text(_j.dumps(a, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    return new


def test_review7abc_import_no_starvation_ledger_targets_and_unique_reject(tmp_path, monkeypatch):
    import json as _j
    m = _m()
    for i in range(4):
        _exp(m, tmp_path, "pcA", f"기아 시험 지식 {i}", "verified")
    for i in range(3):
        _exp(m, tmp_path, "pcB", f"기아 시험 지식 {i}", "verified")                     # 같은 제목·같은 내용 = 같은 파일 이름, 다른 대상
    dst = m.connect(tmp_path / "dst" / "improvement.db")
    inc = tmp_path / "in"
    seen = []
    for _ in range(4):
        r = m.import_artifacts(dst, inc, rejected_dir=tmp_path / "rej", max_files=3)
        seen.append(r["seen"])
    assert seen == [3, 3, 1, 0]                                                          # 5001번째 기아 X (처리분은 상한에 안 셈)
    assert dst.execute("SELECT COUNT(*) FROM improvements WHERE remote_meta IS NOT NULL").fetchone()[0] == 7
    names_a = {f.name for f in (inc / "pcA").glob("*.json")}
    assert names_a & {f.name for f in (inc / "pcB").glob("*.json")}                     # 두 대상 같은 이름 둘 다 반영
    f0 = sorted((inc / "pcA").glob("*.json"))[0]
    f0.write_bytes(f0.read_bytes() + b" ")                                               # 바뀐 파일 = 다시 봄
    assert m.import_artifacts(dst, inc, rejected_dir=tmp_path / "rej")["seen"] == 1
    # 승인 대상 밖 · 대상 폴더 없음 · 같은 이름 기각 고유 보존
    bad = _j.loads(f0.read_text(encoding="utf-8"))
    for sub in ("pcZ", "pcY"):
        (inc / sub).mkdir()
        (inc / sub / "same.json").write_text(_j.dumps({**bad, "target": sub, "effect": "변조"}), encoding="utf-8")
    (inc / "root.json").write_bytes(f0.read_bytes())
    _exp(m, tmp_path, "pcQ", "승인 밖 대상 지식", "verified")
    r = m.import_artifacts(dst, inc, rejected_dir=tmp_path / "rej", allowed_targets={"pcA", "pcB", "pcZ", "pcY"})
    assert r["reasons"].get("승인 대상 아님") == 1 and r["reasons"].get("대상 폴더 없음(knowledge/incoming/<대상>/ 만 허용)") == 1
    assert len(list((tmp_path / "rej").glob("same.json*"))) == 4                         # 같은 이름 2건 + 사유 2건 · 덮어쓰기 X
    dst.close()


def test_review7abc_legacy_meta_and_analyze_order_invalidation_weak(tmp_path, monkeypatch):
    import json as _j
    m = _m()
    _exp(m, tmp_path, "pcA", "순서 지식", "verified", sent_at="2026-12-06 10:00:00")
    _exp(m, tmp_path, "pcB", "순서 지식", "verified", sent_at="2026-12-06 10:00:00")
    dst = m.connect(tmp_path / "dst" / "improvement.db")
    m.import_artifacts(dst, tmp_path / "in")
    a1 = m.analyze_incoming(dst)
    assert [x["title"] for x in a1["common"]] == ["순서 지식"] and a1["common"][0]["evidence_kinds"] == ["commit"]
    _exp(m, tmp_path, "pcA", "순서 지식", "failed", sent_at="2000-01-01 00:00:00")      # 늦게 도착한 «옛» 산물
    m.import_artifacts(dst, tmp_path / "in")
    a2 = m.analyze_incoming(dst)
    assert not a2["conflict"] and [x["title"] for x in a2["common"]] == ["순서 지식"]   # 옛 상태를 최신으로 오인 X
    vid = dst.execute("SELECT id FROM improvements WHERE json_extract(remote_meta,'$.target')='pcA' "
                      "AND json_extract(remote_meta,'$.status')='verified'").fetchone()[0]
    m.invalidate(dst, vid, "재현 실패")
    a3 = m.analyze_incoming(dst)
    assert a3["new_rows"] == 1 and not a3["conflict"] and a3["single"] == 1             # 무효화 = 커서가 봄 · 옛 failed 부활 X
    _exp(m, tmp_path, "pcA", "근거 없음 지식", "failed")
    _exp(m, tmp_path, "pcB", "근거 없음 지식", "failed")
    m.import_artifacts(dst, tmp_path / "in")
    assert m.analyze_incoming(dst)["weak"] == 1                                          # 근거 없는 동일 상태 = 공통 X
    # 옛 키 이관 = 메타 채움 + 분석 다시
    new = _exp(m, tmp_path, "pcC", "이관 지식", "verified", sub="in2")
    art = _j.loads(new[0].read_text(encoding="utf-8"))
    dst.execute("INSERT INTO improvements (created_at, title, status, source_ref) VALUES ('t', '이관 지식', 'proposed', ?)",
                (art["event_id"],))
    dst.commit()
    r = m.import_artifacts(dst, tmp_path / "in2")
    assert r["migrated"] == 1
    meta = dst.execute("SELECT remote_meta FROM improvements WHERE source_ref=?", (art["event_id"] + "@pcC",)).fetchone()[0]
    assert _j.loads(meta)["target"] == "pcC" and m.analyze_incoming(dst)["new_rows"] == 1
    dst.close()


def test_review7abc_ack_requires_fetch_push_url_and_junction_rejected(tmp_path, monkeypatch):
    import os as _os
    import subprocess as sp
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    a, _ = m.add_improvement(c, "송신 반례 지식 둘", "", "방법", "")
    m.set_result(c, a, "verified", after_ref="r", evidence_sha="abcdef1")
    ob = tmp_path / "ob"
    m.export_artifacts(c, ob, tid="pcX")
    c.close()
    repo = tmp_path / "repo"
    U = "https://example.invalid/Org/Repo.git"
    init_repo(repo, user=None)
    sp.run(["git", "-C", str(repo), "remote", "add", "origin", U], check=True, capture_output=True)
    assert "fetch 없이" in m.ack_outbox(ob, repo, tid="pcX", approved_url=U, fetch=False)["refused"]
    assert m._norm_url("HTTPS://Example.INVALID/Org/Repo.git") == m._norm_url(U)          # host 대소문자만 무시
    assert m._norm_url("https://example.invalid/org/repo") != m._norm_url(U)              # 경로 대소문자는 구분
    sp.run(["git", "-C", str(repo), "remote", "set-url", "--push", "origin", "https://example.invalid/Other/X.git"], check=True,
           capture_output=True)
    assert "push" in m.stage_outbox(ob, repo, tid="pcX", approved_url=U)["refused"]       # fetch·push URL 다르면 복사 X
    assert "push" in m.ack_outbox(ob, repo, tid="pcX", approved_url=U)["refused"]
    sp.run(["git", "-C", str(repo), "remote", "set-url", "--push", "origin", U], check=True, capture_output=True)
    if _os.name == "nt":                                                                  # 정션(재분석 지점) = 링크로 거부
        target = tmp_path / "elsewhere"
        target.mkdir()
        r = sp.run(["cmd", "/c", "mklink", "/J", str(repo / "knowledge"), str(target)], capture_output=True,
                   creationflags=0x08000000)
        assert r.returncode == 0, r.stderr
        import pytest as _pt
        with _pt.raises(ValueError):
            m.stage_outbox(ob, repo, tid="pcX", approved_url=U)
        assert not list(target.rglob("*.json"))
    # 같은 이름 충돌 2회 = conflict/ 에 둘 다 보존
    d2 = tmp_path / "plain"
    d2.mkdir()
    (d2 / "a.json").write_text("1", encoding="utf-8")
    (d2 / "conflict").mkdir()
    (d2 / "conflict" / "a.json").write_text("0", encoding="utf-8")
    m._move_aside(d2 / "a.json", "conflict")
    assert len(list((d2 / "conflict").glob("a.json*"))) == 2


# ── 00470769 검토 반례 ──────────────────────────────────────────────────────────────
import pytest as _pytest  # noqa: E402


@_pytest.fixture(autouse=True)
def _approved_targets(monkeypatch):
    # 00470769: 승인 대상 미설정 = 수신 안 함(fail closed) — 이 파일의 시험 대상 ID 만 승인 (pcQ 는 일부러 제외)
    monkeypatch.setenv("ORCH_KNOWLEDGE_ALLOWED_TARGETS", "pcA,pcB,pcC,pcD,pcX,pcY,pcZ")


def test_review0047_import_fail_closed_link_before_known_and_changed_during_read(tmp_path, monkeypatch):
    m = _m()
    _exp(m, tmp_path, "pcA", "승인 시험 지식", "verified")
    dst = m.connect(tmp_path / "dst" / "improvement.db")
    monkeypatch.delenv("ORCH_KNOWLEDGE_ALLOWED_TARGETS")
    r = m.import_artifacts(dst, tmp_path / "in")
    assert r["refused"] and r["seen"] == 0                                               # 승인 목록 없음 = 수신 X
    monkeypatch.setenv("ORCH_KNOWLEDGE_ALLOWED_TARGETS", "pcA")
    assert m.import_artifacts(dst, tmp_path / "in")["candidate"] == 1
    # 같은 이벤트 ID · 다른 내용 = 해시 불일치로 기각 (duplicate 로 묻히지 않음)
    import json as _j
    f = next((tmp_path / "in" / "pcA").glob("*.json"))
    a = _j.loads(f.read_text(encoding="utf-8"))
    (tmp_path / "in" / "pcA" / "same_id_other.json").write_text(_j.dumps({**a, "effect": "다른 내용"}), encoding="utf-8")
    r = m.import_artifacts(dst, tmp_path / "in", rejected_dir=tmp_path / "rej")
    assert r["rejected"] == 1 and "내용 해시 불일치(변조·손상)" in r["reasons"] and r["duplicate"] == 0
    # 읽는 사이 크기가 바뀜 = 이번 회차 건너뜀 · 원장 기록 X
    g = _exp(m, tmp_path, "pcA", "읽는 중 변경 지식", "verified")[0]
    real_open = open

    def grow_open(path, mode="r", *a2, **k2):
        if str(path) == str(g) and "b" in mode:
            with real_open(path, "ab") as w:
                w.write(b" ")
        return real_open(path, mode, *a2, **k2)
    monkeypatch.setattr("builtins.open", grow_open)
    r = m.import_artifacts(dst, tmp_path / "in")
    monkeypatch.undo()
    monkeypatch.setenv("ORCH_KNOWLEDGE_ALLOWED_TARGETS", "pcA")
    assert r.get("changed_during_read") == 1
    assert not dst.execute("SELECT 1 FROM received_files WHERE path LIKE ?", ("%" + g.name,)).fetchone()
    assert m.import_artifacts(dst, tmp_path / "in")["candidate"] == 1                   # 다음 회차 반영
    dst.close()


def test_review0047_search_scans_past_conflicts_method_version_and_avoid_condition(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    for i in range(6):                                                                   # 상위 충돌 6건 (k=2 → 첫 쪽 4건 모두 충돌)
        t = f"순번 잠금 순번 잠금 충돌 {i}"
        v, _ = m.add_improvement(c, t, "", "방법A", "")
        m.set_result(c, v, "verified", after_ref="r", evidence_sha="abcdef1")
        c.execute("INSERT INTO improvements (created_at, title, method, status) VALUES ('t', ?, '방법A', 'failed')", (t,))
    good, _ = m.add_improvement(c, "순번 해결", "", "방법B", "")
    m.set_result(c, good, "verified", after_ref="r", evidence_sha="abcdef2")
    c.commit()
    r = m.search(c, "순번 잠금", k=2)
    assert good in [x["id"] for x in r["recommend"]] and len(r["conflicted"]) == 6        # 뒤 적합 지식 누락 X
    # 방법이 다르면 같은 제목 실패여도 충돌 아님
    t = "방법 다른 지식"
    v, _ = m.add_improvement(c, t, "", "새 방법", "")
    m.set_result(c, v, "verified", after_ref="r", evidence_sha="abcdef3")
    c.execute("INSERT INTO improvements (created_at, title, method, status) VALUES ('t', ?, '옛 방법', 'failed')", (t,))
    c.commit()
    assert v in [x["id"] for x in m.search(c, "방법 다른 지식")["recommend"]]
    # 피할 것도 조건 적용: 다른 환경 실패는 avoid 에 안 나옴
    c.execute("INSERT INTO improvements (created_at, title, status, env) VALUES ('t', '환경 실패 지식', 'failed', 'pcB')")
    c.execute("INSERT INTO improvements (created_at, title, status, env) VALUES ('t', '환경 실패 지식', 'failed', 'pcA')")
    c.commit()
    for iid in [x[0] for x in c.execute("SELECT id FROM improvements WHERE title='환경 실패 지식'")]:
        m._fts_sync(c, iid)
    c.commit()
    av = m.search(c, "환경 실패 지식", env="pcA")["avoid"]
    assert [x["env"] for x in av] == ["pcA"]
    c.close()


def test_review_def4400d_handle_identity_and_scan_capped(tmp_path, monkeypatch):
    """def4400d: lstat 과 열린 핸들의 정체(ino·dev·크기·시각)가 다르면 보류(원장 X) · 검색 조회 상한 도달을 scan_capped·note 로 표시."""
    m = _m()
    f = _exp(m, tmp_path, "pcA", "정체 시험 지식", "verified")[0]
    dst = m.connect(tmp_path / "dst" / "improvement.db")
    real_fstat = m.os.fstat

    class Fake:
        def __init__(self, s):
            self.st_size, self.st_mtime_ns, self.st_dev = s.st_size, s.st_mtime_ns, s.st_dev
            self.st_ino = s.st_ino + 1                                                     # 다른 파일로 바뀌었다고 가정
    monkeypatch.setattr(m.os, "fstat", lambda fd: Fake(real_fstat(fd)))
    r = m.import_artifacts(dst, tmp_path / "in")
    assert r.get("changed_during_read") == 1 and r["candidate"] == 0
    monkeypatch.setattr(m.os, "fstat", real_fstat)
    assert m.import_artifacts(dst, tmp_path / "in")["candidate"] == 1
    c = m.connect(tmp_path / "s" / "improvement.db")
    for i in range(5):
        t = f"상한 충돌 {i}"
        v, _ = m.add_improvement(c, t, "", "", "")
        m.set_result(c, v, "verified", after_ref="r", evidence_sha="abcdef1")
        c.execute("INSERT INTO improvements (created_at, title, status) VALUES ('t', ?, 'failed')", (t,))
    c.commit()
    monkeypatch.setattr(m, "SEARCH_SCAN_MAX", 2)
    r = m.search(c, "상한 충돌", k=1)
    assert r["recommend"] == [] and r["scan_capped"] is True and "조회 상한 도달" in r["note"]
    c.close()
    dst.close()


def test_review6468_old_same_condition_failure_beyond_limit_held(tmp_path, monkeypatch):
    """6468f2a4: 실패 대조 상한을 넘으면(오래된 같은 조건 실패를 못 볼 수 있음) 추천 보류 · env 다른 실패는 SQL 에서 미리 제외."""
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)
    monkeypatch.setattr(m, "FAIL_SCAN_MAX", 5)
    t = "상한 넘는 실패 지식"
    v, _ = m.add_improvement(c, t, "", "", "조건A", env="pcA")                              # 검증본 먼저 (같은 조건 실패가 있으면 등록 거부 계약)
    m.set_result(c, v, "verified", after_ref="r", evidence_sha="abcdef1")
    c.execute("INSERT INTO improvements (created_at, title, conditions, status, env) VALUES ('t', ?, '조건A', 'failed', 'pcA')", (t,))
    for i in range(6):
        c.execute("INSERT INTO improvements (created_at, title, conditions, status, env) VALUES ('t', ?, ?, 'failed', 'pcA')", (t, f"다른{i}"))
    c.commit()
    r = m.search(c, t, env="pcA")
    assert v not in [x["id"] for x in r["recommend"]] and "대조 불완전" in r["conflicted"][0]["reason"]
    t2 = "다른 환경 실패만 지식"
    v2, _ = m.add_improvement(c, t2, "", "", "조건A", env="pcA")
    m.set_result(c, v2, "verified", after_ref="r", evidence_sha="abcdef2")
    for i in range(7):
        c.execute("INSERT INTO improvements (created_at, title, conditions, status, env) VALUES ('t', ?, '조건A', 'failed', 'pcB')", (t2,))
    c.commit()
    assert v2 in [x["id"] for x in m.search(c, t2, env="pcA")["recommend"]]                 # pcB 실패는 미리 제외 → 상한 X
    c.close()


def test_37211dd4_recheck_cursor_rotates_so_last_file_tamper_is_found(tmp_path, monkeypatch):
    """37211dd4: recheck_known 이 매번 처음부터 max_files 까지만 봐 뒤쪽 파일 영구 기아 → 영속 커서로 순환 ·
    작은 max_files 로 반복 호출하면 마지막 파일의 같은 크기·시각 변조도 결국 거부 · 정상 파일은 중복으로만 · 한 바퀴 뒤 커서 비움."""
    import json as _j
    import os as _os
    m, p = _m(), _db(tmp_path, monkeypatch)
    ca = m.connect(tmp_path / "a" / "improvement.db")
    for i in range(5):
        x, _ = m.add_improvement(ca, f"순환 지식 {i}", "", f"방법 {i}", "")
        m.set_result(ca, x, "verified", after_ref="r", evidence_sha="abcdef1")
    inc = tmp_path / "incoming"
    m.export_artifacts(ca, inc / "pcR", engine_sha="300f7617", tid="pcR")
    ca.close()
    cb = m.connect(p)
    monkeypatch.setenv("ORCH_KNOWLEDGE_ALLOWED_TARGETS", "pcR")
    first = m.import_artifacts(cb, inc, rejected_dir=tmp_path / "rej")
    assert first["candidate"] == 5
    files = sorted((inc / "pcR").glob("*.json"))
    last = files[-1]
    st0 = _os.stat(last)
    raw = last.read_bytes()
    i = raw.index(b'"title"') + 10
    last.write_bytes(raw[:i] + (b"X" if raw[i:i + 1] != b"X" else b"Y") + raw[i + 1:])
    _os.utime(last, ns=(st0.st_atime_ns, st0.st_mtime_ns))
    rejected = 0
    cursors = []
    for _ in range(4):                                                     # max_files 2 · 파일 5 → 3번이면 한 바퀴
        r = m.import_artifacts(cb, inc, rejected_dir=tmp_path / "rej", max_files=2, recheck_known=True)
        rejected += r["rejected"]
        cursors.append(r.get("recheck_cursor"))
    assert rejected == 1                                                   # 마지막 파일 변조가 순환으로 발견됨
    assert "" in cursors                                                   # 한 바퀴 끝나면 커서 비움
    assert not last.exists()                                               # 거부된 파일은 rejected 로 이동 (원장 보존)
    cb.close()


def test_37211dd4_cli_import_recheck_is_a_real_caller(tmp_path, monkeypatch, capsys):
    """37211dd4: recheck_known 실제 호출 경로 없음 → CLI `import <incoming> --recheck` 로 연결 · 같은 크기·시각 변조를 CLI 로 거부."""
    import json as _j
    import os as _os
    m, p = _m(), _db(tmp_path, monkeypatch)
    ca = m.connect(tmp_path / "a" / "improvement.db")
    x, _ = m.add_improvement(ca, "CLI 재검사 지식", "", "방법", "")
    m.set_result(ca, x, "verified", after_ref="r", evidence_sha="abcdef1")
    inc = tmp_path / "incoming"
    m.export_artifacts(ca, inc / "pcC", engine_sha="300f7617", tid="pcC")
    ca.close()
    monkeypatch.setenv("ORCH_IMPROVEMENT_DB", str(p))
    monkeypatch.setenv("ORCH_KNOWLEDGE_ALLOWED_TARGETS", "pcC")
    assert m.main(["import", str(inc)]) == 0
    assert _j.loads(capsys.readouterr().out.strip().splitlines()[-1])["candidate"] == 1
    f = sorted((inc / "pcC").glob("*.json"))[0]
    st0 = _os.stat(f)
    raw = f.read_bytes()
    i = raw.index(b'"title"') + 10
    f.write_bytes(raw[:i] + (b"X" if raw[i:i + 1] != b"X" else b"Y") + raw[i + 1:])
    _os.utime(f, ns=(st0.st_atime_ns, st0.st_mtime_ns))
    assert m.main(["import", str(inc)]) == 0                               # 재검사 없이 = 크기·시각 같아 건너뜀
    assert _j.loads(capsys.readouterr().out.strip().splitlines()[-1])["rejected"] == 0
    assert m.main(["import", str(inc), "--recheck"]) == 0                  # CLI 재검사 = 변조 거부
    assert _j.loads(capsys.readouterr().out.strip().splitlines()[-1])["rejected"] == 1


def test_l4_ingest_keeps_producer_provenance_and_old_rows_stay_unknown(tmp_path, monkeypatch):
    """결정 30798f94: 출처는 생산자가 남긴 값만 · 옛 줄·이상한 값은 NULL(미측정) — 지금 판으로 채우지 않는다."""
    import json as _j
    m, p = _m(), _db(tmp_path, monkeypatch)
    e, v = "e:" + "a" * 12, "c:" + "b" * 12
    rows = [{"at": 1764946799.0, "env": e, "code": v}, {"at": 1764946800.0}, {"at": 1764946801.0, "env": "C:/Users/x", "code": v + "z"},
            {"at": 1764946802.0, "env": e, "code": None}]
    src = tmp_path / "hook-resource.jsonl"
    src.write_text("".join(_j.dumps({**r, "event": "pre", "tool": "Bash", "total_ms": 1.0}) + "\n" for r in rows), encoding="utf-8")
    c = m.connect(p)
    m.ingest_hook_resource(c, src)
    assert c.execute("SELECT env, version_sha FROM measurements ORDER BY at").fetchall() == [(e, v), (None, None), (None, None), (e, None)]
    c.close()


def test_l4_compare_versions_same_env_only_and_unmeasured_when_short(tmp_path, monkeypatch):
    m, p = _m(), _db(tmp_path, monkeypatch)
    c = m.connect(p)

    def put(kind, env, ver, value, n, hour):
        for i in range(n):
            c.execute("INSERT INTO measurements (at, kind, task_type, env, version_sha, value) VALUES (?,?,?,?,?,?)",
                      (f"2026-12-17 {hour:02d}:{i:02d}:00", kind, "Bash", env, ver, value))
    put("slow", "e1", "v1", 10, 6, 1)
    put("slow", "e1", "v2", 30, 6, 2)
    put("slow", "e2", "v1", 99, 6, 3)                                  # 다른 환경은 비교 상대가 아님
    put("same", "e1", "v1", 10, 6, 1)
    put("same", "e1", "v2", 11, 6, 2)
    put("few", "e1", "v1", 10, 6, 1)
    put("few", "e1", "v2", 90, 2, 2)
    put("nometa", None, None, 10, 9, 1)
    r = m.compare_versions(c)
    (x,) = r["candidates"]
    assert (x["kind"], x["env"], x["previous_version"], x["version_sha"], x["ratio"]) == ("slow", "e1", "v1", "v2", 3.0)
    assert "확정 아님" in x["status"] and [u["group"]["kind"] for u in r["unmeasured"]] == ["few"]
    c.close()


def test_recheck_import_does_not_report_rows_rolled_back_by_full_disk(tmp_path):
    """커서 저장에서 디스크 가득이 나면 SQLite 가 앞의 수신 기록까지 되돌리는데 «candidate 1건» 으로 보고하던 결함 (설계 117회차)."""
    m = _m()
    _exp(m, tmp_path, "pcA", "디스크 가득 시험 지식", "verified")
    dst = m.connect(tmp_path / "dst" / "improvement.db")

    class FullOnCursor:                                                # 커서 저장 순간에만 쪽 상한을 걸어 실제 SQLITE_FULL 을 낸다
        def execute(self, q, *a):
            if q.startswith("INSERT") and "recheck_cursor" in q:
                dst.execute("PRAGMA max_page_count=1")
                a = (("x" * 200_000,),)
            return dst.execute(q, *a)

        def __getattr__(self, name):
            return getattr(dst, name)

    try:
        out = m.import_artifacts(FullOnCursor(), tmp_path / "in", rejected_dir=tmp_path / "rej", allowed_targets=["pcA"], recheck_known=True)
        reported = out["candidate"]
    except sqlite3.OperationalError as e:
        assert "full" in str(e)
        reported = 0
    assert reported == dst.execute("SELECT COUNT(*) FROM improvements").fetchone()[0]
    dst.close()


def test_expire_stale_archives_untyped_rows_and_reports_changed_rows(tmp_path):
    """종류가 NULL 인 행은 보관되지 않는데 «Archive 1건» 으로 출력하던 결함 (설계 117회차) — 보고 건수 = 실제로 바뀐 행 수.
    118회차: 다시 실행하면 이미 처리한 행을 또 세지 않는다 · verified=1 은 보관하지 않는다(폐기 정책).
    119회차: 조회 기록이 없는 새 지식은 저장 시각으로 나이를 잰다 · 이미 표시한 행이 100건 상한을 차지하지 않는다."""
    import subprocess
    db = tmp_path / ".claude" / "state" / _m_state_name()
    db.parent.mkdir(parents=True)
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE problem_solutions(id INTEGER PRIMARY KEY, problem TEXT, reusable_score INTEGER, hit_count INTEGER DEFAULT 0, "
              "last_hit_ts TEXT, verified INTEGER DEFAULT 0, experience_type TEXT, ts TEXT DEFAULT '2020-01-01 00:00:00')")
    c.execute("INSERT INTO problem_solutions(id, problem, reusable_score, ts) VALUES (900, '오늘 저장', 5, datetime('now'))")
    c.executemany("INSERT INTO problem_solutions(id, problem, reusable_score, verified) VALUES (?, '오래된 지식', 9, 1)", [(i,) for i in range(1000, 1100)])
    c.executemany("INSERT INTO problem_solutions(id, problem, reusable_score, experience_type, verified) VALUES (?,?,?,?,?)",
                  [(1, "종류 없음", 3, None, 0), (2, "승격됨", 3, "PROMOTED", 0), (3, "검증됨", 3, None, 1), (4, "재검증 대상", 9, None, 0)])
    c.commit()
    first, again = (subprocess.run([sys.executable, "-X", "utf8", str(LIB.parent / "expire-stale.py"), "apply", "--confirm"], capture_output=True,
                       text=True, encoding="utf-8", timeout=60, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))).stdout.strip() for _ in range(2))
    rows = c.execute("SELECT experience_type, reusable_score FROM problem_solutions WHERE id < 1000 ORDER BY id").fetchall()
    left = c.execute("SELECT COUNT(*) FROM problem_solutions WHERE id >= 1000 AND experience_type IS NULL").fetchone()[0]
    c.close()
    assert (rows, left, first, again) == ([("ARCHIVED", 0), ("PROMOTED", 3), (None, 3), ("STALE", 9), (None, 5)], 0,
                                          "[OK] 재검증 마크 100건 · Archive 1건", "[OK] 재검증 마크 1건 · Archive 0건")


def test_expire_stale_works_on_fresh_database_without_type_column(tmp_path):
    """state_db 가 새로 만든 DB 에는 experience_type 열이 없어 scan·apply 가 오류로 끝나던 것 (설계 120회차)."""
    import subprocess
    db = tmp_path / ".claude" / "state" / _m_state_name()
    db.parent.mkdir(parents=True)
    spec = importlib.util.spec_from_file_location("state_db_t", LIB / "state_db.py")
    sdb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sdb)
    c = sqlite3.connect(db)
    sdb.ensure_history_tables(c)
    c.execute("INSERT INTO problem_solutions(problem, reusable_score, ts) VALUES ('오래된 지식', 3, '2020-01-01 00:00:00')")
    c.commit()
    scan, apply = (subprocess.run([sys.executable, "-X", "utf8", str(LIB.parent / "expire-stale.py"), *a], capture_output=True, text=True,
                                  encoding="utf-8", timeout=60, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(tmp_path))) for a in (["scan"], ["apply", "--confirm"]))
    row = c.execute("SELECT * FROM problem_solutions").fetchone()
    c.close()
    assert (scan.returncode, apply.stdout.strip(), row[-1]) == (0, "[OK] 재검증 마크 0건 · Archive 1건", "ARCHIVED"), scan.stderr + apply.stderr


def _m_state_name():
    spec = importlib.util.spec_from_file_location("orch_names_t", LIB / "orch_names.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.state_db_filename()
