"""R375 8785569513028f8d — 독립 판단 학습: 독립 승인 사실만 학습 · decisions↔problem_solutions 연결 · 구현 전 사례 검색 ·
holdout 최초 성공률.

격리: 임시 sqlite(운영 orca.db 의 PRAGMA 와 같은 열로 만든 표) · 임시 원장(.ai-collab/state.json) · 임시 결과 파일만 쓴다.
운영 orca.db 는 열 비교·holdout 집계만 읽기 전용(mode=ro)으로 열고 쓰지 않는다."""
import hashlib
import importlib.util
import json
import sqlite3
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
import _common  # noqa: E402
import inject_experience as ie  # noqa: E402

# 운영 orca.db PRAGMA table_info 와 같은 열·기본값 (2026-12-14 읽기 전용 실측)
DDL = {
    "problem_solutions": (
        "CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP, "
        "session_id TEXT, problem TEXT NOT NULL, category TEXT, keywords TEXT, approach TEXT, solution TEXT, files_modified TEXT, "
        "commands_run TEXT, verified INTEGER DEFAULT 0, reusable_score INTEGER DEFAULT 5, problem_hash TEXT, "
        "hit_count INTEGER DEFAULT 0, last_hit_ts TIMESTAMP, experience_type TEXT, apply_count INTEGER DEFAULT 0, last_apply_ts TEXT)"),
    "decisions": (
        "CREATE TABLE decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP, user_msg TEXT, "
        "ai_classified TEXT, memory_hits INTEGER DEFAULT 0, keywords TEXT, status TEXT DEFAULT 'logged', replay_json TEXT)"),
    "conversations": (
        "CREATE TABLE conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, turn INTEGER NOT NULL, "
        "role TEXT NOT NULL, content TEXT NOT NULL, content_hash TEXT, tokens INTEGER, ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP, tags TEXT)"),
}
LAZY_COLS = {"problem_solutions": {"experience_type", "apply_count", "last_apply_ts"}, "decisions": {"replay_json"}}   # 실행 중 ALTER 로 붙는 열
SHA_OK = "c0ffee12" + "0" * 32
SHA_OTHER = "bead5678" + "1" * 32


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _ledger(root: Path, approvals, done=None, gen=None):
    (root / ".ai-collab").mkdir(parents=True, exist_ok=True)
    (root / ".ai-collab" / "state.json").write_text(json.dumps({
        "review_items_done": done if done is not None else {a["key"]: {"rid": a["rid"]} for a in approvals},
        "review_items_gen": gen or {}, "review_approvals": approvals}, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def proj(tmp_path, monkeypatch):
    p = tmp_path / "proj"
    st = p / ".claude" / "state"
    st.mkdir(parents=True)
    db = st / "orca.db"
    c = sqlite3.connect(db)
    for ddl in DDL.values():
        c.execute(ddl)
    c.commit()
    c.close()
    monkeypatch.setattr(_common, "ROOT", p)
    monkeypatch.setattr(ie, "DB", db)
    ss = _load("ss8785", ".claude/scripts/save_solution.py")
    monkeypatch.setattr(ss, "DB", db)
    monkeypatch.setattr(ss, "ROOT", p)
    return p, db, ss


def test_ddl_mirrors_real_schema_readonly():
    """시험 표 = 운영 표 열 (운영 DB 가 있을 때만 · mode=ro 로 열 이름·순서만 비교)."""
    real = ROOT / ".claude" / "state" / "orca.db"
    if not real.is_file():
        pytest.skip("운영 orca.db 없음 (다른 PC)")
    r = sqlite3.connect(f"file:{real.as_posix()}?mode=ro", uri=True)                     # 읽기 전용 (다른 세션 훅이 쓰는 중일 수 있어 해시 비교 X)
    t = sqlite3.connect(":memory:")
    for name, ddl in DDL.items():
        t.execute(ddl)
        real_cols = [x[1] for x in r.execute(f"PRAGMA table_info({name})")]
        test_cols = [x[1] for x in t.execute(f"PRAGMA table_info({name})")]
        # 운영 DB 는 실행 중 ALTER 로 열이 늘어남 (adaptive-schema-migrate·mark-applied) — 새로 만든 DB(격리 게이트 폴더)엔
        # 지연 추가 열이 아직 없다 (12-14 게이트 bd9ceae3 실측) → 빠진 것은 지연 추가 열만 허용
        if not real_cols:                                                              # 표 자체가 아직 없음 (새 DB) → 비교 대상 없음
            continue
        # 열 순서는 표를 만든 초기화 경로마다 다름 (게이트 새 DB conversations: ts 가 2번째) · 코드는 열 이름으로 씀 → 집합 비교
        assert set(real_cols) <= set(test_cols), (name, sorted(set(real_cols) - set(test_cols)))
        assert set(test_cols) - set(real_cols) <= LAZY_COLS.get(name, set()), (name, sorted(set(test_cols) - set(real_cols)))
    r.close()


# ---- 독립승인사실만학습 ----
def test_independent_approvals_validity_window(tmp_path):
    a = lambda k, sha=SHA_OK, rid="R1", g=0: {"rid": rid, "key": k, "evidence_sha": sha, "commit": "f" * 40, "gen": g}   # noqa: E731
    _ledger(tmp_path, [a("k-ok"), a("k-reopened"), a("k-oldgen"), a("k-otherrid", rid="R2"), a("k-nosha", sha="")],
            done={"k-ok": {"rid": "R1"}, "k-oldgen": {"rid": "R1"}, "k-otherrid": {"rid": "R9"}, "k-nosha": {"rid": "R1"}},
            gen={"k-oldgen": 1})
    got = _common.independent_approvals(tmp_path / ".ai-collab" / "state.json")
    assert [x["key"] for x in got] == ["k-ok"]              # 재개(완료 해제)·세대 바뀜·다른 요청·증거 SHA 없음 = 무효
    assert _common.independent_approvals(tmp_path / "없음.json") == []                  # 원장 없음 = 승인 0 (fail-closed)
    (tmp_path / "bad.json").write_text("{깨짐", encoding="utf-8")
    assert _common.independent_approvals(tmp_path / "bad.json") == []


def test_approval_link_requires_every_commit_approved_and_ignores_mentions():
    ap = [{"key": "k1", "rid": "R1", "evidence_sha": SHA_OK}]
    link = _common.experience_approval
    assert link("해결", "a.py", f"commits {SHA_OK}", [], ap)["key"] == "k1"              # 자동 캡처 커밋 = 승인 커밋
    assert link("해결", "a.py", f"commits {SHA_OK},{SHA_OTHER}", [], ap) is None        # 15개 중 1개만 승인 (#2042 실측 반례)
    assert link(f"{SHA_OK} 해결", "a.py", "", [], ap) is None                            # 해결책 자유 글 SHA = 주장 → 연결 X
    assert link("k1 해결 c0ffee", "a.py", "pytest", [], ap) is None                      # key 이름·짧은 16진 언급 = 연결 X
    fp = _common.content_fingerprint("해결", "a.py", "pytest")
    ok = {"fingerprint": fp, "result": "success", "evidence": "재사용 통과 c0ffee12"}
    stale = {"fingerprint": "다른판", "result": "success", "evidence": "c0ffee12"}
    assert link("해결", "a.py", "pytest", [ok], ap)["evidence_sha"] == SHA_OK            # 이 판 성공 근거 커밋 = 승인 커밋
    assert link("해결", "a.py", "pytest", [stale], ap) is None                           # 다른 판 성공은 상속 X
    assert link("해결", "a.py", f"commits {SHA_OK}", [], []) is None


def test_tier_self_report_stays_candidate_until_independent_approval():
    t = _common.experience_tier
    fp = _common.content_fingerprint("고침", "a.py", f"commits {SHA_OK}")
    other = {"fingerprint": fp, "result": "success", "session_id": "s-2", "evidence": "pytest 통과"}
    ap = [{"key": "k1", "rid": "R1", "evidence_sha": SHA_OK}]
    assert t(1, "문제", "고침", "a.py", f"commits {SHA_OK}", 5, outcomes=[other], origin_session="s-1", approvals=[]) == "evidence"
    assert t(0, "문제", "고침", "a.py", f"commits {SHA_OK}", 0, outcomes=[], origin_session="s-1", approvals=ap) == "verified"
    fail = {"fingerprint": fp, "result": "fail", "session_id": "s-3", "evidence": "재현 실패"}
    assert t(0, "문제", "고침", "a.py", f"commits {SHA_OK}", 0, outcomes=[other, fail], approvals=ap) == "candidate"   # 반례 우선
    assert t(0, '<pasted_content id="1">x</pasted_content>', "고침", "a.py", f"commits {SHA_OK}", 0, approvals=ap) is None


def test_improvement_db_ingest_reads_ledger_of_that_project(proj, monkeypatch, tmp_path):
    p, db, _ss = proj
    monkeypatch.setenv("ORCH_IMPROVEMENT_DB", str(tmp_path / "imp" / "improvement.db"))
    m = _load("imp8785", ".claude/scripts/lib/improvement_db.py")
    c0 = sqlite3.connect(db)
    c0.execute("INSERT INTO problem_solutions (id, session_id, problem, solution, files_modified, commands_run) VALUES "
               "(1, 's-1', '훅 잠금 지연 문제', '잠금 대기 상한', 'lib/x.py', ?)", (f"commits {SHA_OK}",))
    c0.commit()
    c0.close()
    isc = lambda s: s == SHA_OK                                                          # noqa: E731
    c = m.connect(m.db_path(p))
    m.ingest_problem_solutions(c, db, outcomes_of=lambda e: [], commit_exists=isc)     # 원장 없음 = 후보
    st = lambda: c.execute("SELECT status, evidence_sha FROM improvements WHERE source_ref='orca:problem_solutions:1'").fetchone()   # noqa: E731
    assert st()[0] == "proposed"
    _ledger(p, [{"rid": "R1", "key": "k1", "evidence_sha": SHA_OK, "commit": "f" * 40, "gen": 0}])
    m.ingest_problem_solutions(c, db, outcomes_of=lambda e: [], commit_exists=isc)
    assert st() == ("verified", SHA_OK)                                                  # 출처 SHA = 검토자가 대조한 커밋
    c.close()


# ---- 구현전사례검색 · decisions_problem_solutions연결 ----
def _seed(db):
    c = sqlite3.connect(db)
    rows = [
        # 겹침 많은 자기 보고 후보 (다른 세션 성공 기록 있음 · 승인 없음)
        (1, "s-a", "회귀 게이트 메모리 분할 대기 실행 문제", "기한 단일화", "lib/a.py", "commits " + SHA_OTHER, 9),
        # 겹침 적은 독립 승인 사례
        (2, "s-b", "회귀 게이트 메모리 문제", "정확 nodeid 비교", "lib/b.py", "commits " + SHA_OK, 5),
    ]
    for r in rows:
        c.execute("INSERT INTO problem_solutions (id, session_id, problem, solution, files_modified, commands_run, reusable_score, "
                  "category, keywords) VALUES (?,?,?,?,?,?,?, 'dev', '회귀,게이트,메모리')", r)
    for i, (sid, msg, ts) in enumerate([("s-b", "회귀 게이트 메모리 문제 고쳐", "2026-12-14 01:00:00"),
                                        ("s-b", "시험도 돌려", "2026-12-14 01:05:00"),
                                        ("s-a", "회귀 게이트 메모리 분할 대기 실행 문제", "2026-12-14 02:00:00")], 1):
        c.execute("INSERT INTO conversations (session_id, turn, role, content, ts) VALUES (?, ?, 'user', ?, ?)", (sid, i, msg, ts))
    for did, msg, ts in [(11, "회귀 게이트 메모리 문제 고쳐", "2026-12-14 01:00:02"),
                         (12, "시험도 돌려", "2026-12-14 01:05:01"),
                         (13, "회귀 게이트 메모리 문제 고쳐", "2026-12-14 09:00:00"),       # 같은 글 · 8시간 뒤 = 다른 세션 지시
                         (14, "무관한 지시", "2026-12-14 01:00:01")]:
        c.execute("INSERT INTO decisions (id, ts, user_msg) VALUES (?, ?, ?)", (did, ts, msg))
    c.commit()
    c.close()
    p = db.parents[1] / "state" / "experience-outcomes.jsonl"
    rec = {"id": 1, "fingerprint": _common.content_fingerprint("기한 단일화", "lib/a.py", "commits " + SHA_OTHER),
           "result": "success", "session_id": "s-z", "origin_session": "s-a", "evidence": "pytest 통과"}
    p.write_text(json.dumps(rec, ensure_ascii=False) + "\n", encoding="utf-8")


def test_pre_implementation_search_returns_approved_case_first_with_links(proj):
    p, db, ss = proj
    _seed(db)
    _ledger(p, [{"rid": "R1", "key": "8785569513028f8d", "evidence_sha": SHA_OK, "commit": "f" * 40, "at": "2026-12-14T00:00:00", "gen": 0}])
    got = ss.search("회귀 게이트 메모리 분할 대기", top_k=5, current_project=p)
    assert [(r["id"], r["tier"]) for r in got] == [(2, "verified"), (1, "evidence")]   # 승인 사례 먼저 · 자기 보고 성공 = 후보
    assert got[0]["approval"] == {"key": "8785569513028f8d", "rid": "R1", "evidence_sha": SHA_OK, "at": "2026-12-14T00:00:00"}
    assert got[0]["decisions"] == [11, 12] and got[1]["approval"] is None               # 같은 세션 결정만 (5분 · 앞 200자)
    rows = ie._find_experiences(["회귀", "게이트", "메모리", "분할", "대기"], top=3, current_project=str(p))
    assert [(r[0], r[-1]) for r in rows] == [(2, "verified"), (1, "evidence")]          # 훅 주입도 같은 순서 (겹침 5 > 3 이어도)
    out = ie.run(SimpleNamespace(payload={"prompt": "회귀 게이트 메모리 분할 대기 실행 문제 다시"}, project_dir=str(p)))
    assert "독립 승인 87855695@c0ffee12" in out and out.index("정확 nodeid") < out.index("기한 단일화")


def test_search_without_ledger_has_no_verified_and_failed_case_is_counterexample(proj):
    p, db, ss = proj
    _seed(db)
    got = ss.search("회귀 게이트 메모리", top_k=5, current_project=p)
    assert all(r["tier"] != "verified" for r in got)                                    # 원장 없음 = 승인 0
    _ledger(p, [{"rid": "R1", "key": "k1", "evidence_sha": SHA_OK, "gen": 0}])
    with (p / ".claude" / "state" / "experience-outcomes.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"id": 2, "fingerprint": _common.content_fingerprint("정확 nodeid 비교", "lib/b.py", "commits " + SHA_OK),
                            "result": "fail", "session_id": "s-q", "evidence": "다른 PC 재현 실패"}, ensure_ascii=False) + "\n")
    got = {r["id"]: r for r in ss.search("회귀 게이트 메모리", top_k=5, current_project=p)}
    assert got[2]["tier"] == "candidate" and got[2]["counterexample"] == "다른 PC 재현 실패"   # 승인 있어도 최근 실패 = 반례


def test_decision_links_old_schema_returns_empty(tmp_path):
    ss = _load("ss8785b", ".claude/scripts/save_solution.py")
    c = sqlite3.connect(tmp_path / "old.db")
    c.execute(DDL["problem_solutions"])
    assert ss.decision_links(c, ["s-1"]) == {}                                         # decisions·conversations 없음 = 빈 연결


def test_decision_links_reads_decisions_once_and_keeps_rules():
    """R798 실측(2027-01-01): 세션마다 두 표를 통째로 이어 검색 1회가 8~9초 → 결정 표는 한 번만 읽는다 · 5분·앞 200자·사용자 말 규칙은 그대로."""
    ss = _load("ss8785c", ".claude/scripts/save_solution.py")
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE decisions (id INTEGER PRIMARY KEY, ts TEXT, user_msg TEXT)")
    c.execute("CREATE TABLE conversations (session_id TEXT, role TEXT, content TEXT, ts TEXT)")
    head = "가" * 200
    c.executemany("INSERT INTO decisions VALUES (?,?,?)", [
        (1, "2027-01-01 00:04:59", head + "뒤가 달라도 같다"), (2, "2027-01-01 00:05:02", head), (3, "2027-01-01 00:00:00", "다른 말"),
        (4, None, head), (5, "2027-01-01 00:00:00", None), (6, "2027-01-01 00:00:10", "둘째")])
    c.executemany("INSERT INTO conversations VALUES (?,?,?,?)", [
        ("s1", "user", head + "x", "2027-01-01 00:00:00"), ("s1", "user", head, "2027-01-01 00:00:01"), ("s1", "assistant", "다른 말", "2027-01-01 00:00:00"),
        ("s2", "user", "둘째", "2027-01-01T00:00:00"), ("s3", "user", "없음", "2027-01-01 00:00:00")])
    seen = []
    c.set_trace_callback(seen.append)
    assert ss.decision_links(c, ["s2", "s1", "s3", "", None]) == {"s1": [1], "s2": [6]}
    assert sum("decisions" in q for q in seen) == 1, seen


# ---- M02 사례 재사용 · holdout최초성공률 ----
def _m02(root: Path, table_rows):
    ev = root / ".ai-collab" / "evidence" / "RX" / "m02-cases"
    ev.mkdir(parents=True, exist_ok=True)
    cases = [{"case_id": f"M02-{i:02d}", "review_key": f"{i:016x}", "input_instruction": instr,
              "actual_output": {"commit": f"{i:08x}"}} for i, instr in enumerate(
                  ["세션 쓰기 잠금 예약 실패 처리", "세션 쓰기 잠금 인계", "그래프 경로 측정", "세션 잠금 쓰기 무관"], 1)]
    (ev / "cases.json").write_text(json.dumps({"metric": "M02", "n": 4, "cases": cases}, ensure_ascii=False), encoding="utf-8")
    (root / ".ai-collab" / "reviews").mkdir(parents=True, exist_ok=True)
    old = "| 사례 | F | A | R | 근거 |\n|---|---|---|---|---|\n|01|1|U|1|옛 판정|\n"
    new = "| 사례 | F | A | R | 근거 |\n|---|---|---|---|---|\n" + "".join(f"|{n:02d}|{f}|U|{r}|{b}|\n" for n, f, r, b in table_rows)
    (root / ".ai-collab" / "reviews" / "RX.md").write_text("## 옛 판정\n" + old + "\n## INDEPENDENT 최신\n" + new + "끝\n",
                                                        encoding="utf-8")


def test_m02_case_search_uses_latest_independent_table_and_orders(proj):
    p, db, ss = proj
    _m02(p, [(1, "0", "0", "예약 실패 통과 잔여"), (2, "1", "1", "인계 통과"), (3, "U", "U", "미대조")])
    j = ss.m02_independent_judgments(p)
    assert j["M02-01"]["F"] == "0" and j["M02-01"]["basis"] == "예약 실패 통과 잔여"     # 마지막(최신) 표만
    assert j["M02-04"]["F"] == "U" and j["M02-04"]["basis"] == "독립 판정 없음"          # 표에 없는 사례 = UNKNOWN 그대로
    got = ss.case_search("세션 쓰기 잠금")
    assert [g["case_id"] for g in got] == ["M02-02", "M02-01", "M02-04"]               # 첫 통과 → 반례(실패 원인) → UNKNOWN
    assert got[1]["basis"] == "예약 실패 통과 잔여" and got[1]["commit"] == "00000001"


def test_holdout_first_success_labels_unknown_and_never_fabricates(proj):
    p, db, ss = proj
    _m02(p, [(1, "0", "0", "x"), (2, "1", "1", "y"), (3, "U", "U", "z")])
    c = sqlite3.connect(db)
    for i in range(1, 41):
        c.execute("INSERT INTO problem_solutions (id, problem, solution, files_modified, commands_run) VALUES (?, ?, ?, 'a.py', '')",
                  (i, f"문제 {i}", f"해결 {i}"))
    c.commit()
    c.close()
    r = ss.holdout_first_success(p, db)
    a, b = r["A_m02_independent"], r["B_problem_solutions"]
    assert (a["n"], a["success"], a["fail"], a["unknown"]) == (4, 1, 1, 2)
    assert a["rate_decided"] == "1/2" and a["rate_all"] == "UNKNOWN" and a["bounds_all"] == ["1/4", "3/4"]
    hold = [i for i in range(1, 41) if int(hashlib.sha256(str(i).encode()).hexdigest()[:8], 16) % 5 == 0]
    assert b["holdout_rows"] == len(hold) and b["rate"] == "UNKNOWN" and "0건" in b["reason"]   # 결과 기록 없음 = UNKNOWN
    out = p / ".claude" / "state" / "experience-outcomes.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for k, i in enumerate(hold):
            fp = _common.content_fingerprint(f"해결 {i}", "a.py", "")
            first = "success" if k % 2 == 0 else "fail"
            f.write(json.dumps({"id": i, "fingerprint": fp, "result": first, "session_id": "s"}) + "\n")
            f.write(json.dumps({"id": i, "fingerprint": fp, "result": "success", "session_id": "s"}) + "\n")   # 재작업 후 성공
        non_hold = next(i for i in range(1, 41) if i not in hold)                        # holdout 밖 기록은 세지 않음
        f.write(json.dumps({"id": non_hold, "fingerprint": _common.content_fingerprint(f"해결 {non_hold}", "a.py", ""),
                            "result": "success", "session_id": "s"}) + "\n")
    b = ss.holdout_first_success(p, db)["B_problem_solutions"]
    assert b["with_outcome"] == len(hold) and b["rate"] == f"{(len(hold) + 1) // 2}/{len(hold)}"   # 최초 결과만 · 재작업 성공 제외


def test_holdout_on_repo_evidence_is_readonly_and_consistent():
    """저장소에 커밋된 M02 사례 + 독립 검토 표 (있을 때만) — 분모 유지 · 합계 일치 · 운영 orca.db 는 mode=ro 로만."""
    ss = _load("ss8785c", ".claude/scripts/save_solution.py")
    j = ss.m02_independent_judgments(ROOT)
    if not j:
        pytest.skip("M02 사례 없음")
    real = ROOT / ".claude" / "state" / "orca.db"
    r = ss.holdout_first_success(ROOT, real if real.is_file() else ROOT / "없음.db")["A_m02_independent"]
    assert r["n"] == len(j) and r["success"] + r["fail"] + r["unknown"] == r["n"]
    assert r["rate_all"] == "UNKNOWN" or r["unknown"] == 0


def test_holdout_b_reports_unobserved_count_and_bounds(proj):
    """12-14 독립 판정: 관측된 행만 분모로 쓰지 않는다 — 미관측 수와 전체 가능 범위를 같이 낸다."""
    p, db, ss = proj
    c = sqlite3.connect(db)
    for i in range(1, 41):
        c.execute("INSERT INTO problem_solutions (id, problem, solution, files_modified, commands_run) VALUES (?, ?, ?, 'a.py', '')",
                  (i, f"문제 {i}", f"해결 {i}"))
    c.commit()
    c.close()
    hold = [i for i in range(1, 41) if int(hashlib.sha256(str(i).encode()).hexdigest()[:8], 16) % 5 == 0]
    b = ss.holdout_first_success(p, db)["B_problem_solutions"]
    n = len(hold)
    assert b["unobserved"] == n and b["bounds_all"] == [f"0/{n}", f"{n}/{n}"]
    fp = _common.content_fingerprint(f"해결 {hold[0]}", "a.py", "")
    (p / ".claude" / "state" / "experience-outcomes.jsonl").write_text(
        json.dumps({"id": hold[0], "fingerprint": fp, "result": "success", "session_id": "s"}) + "\n", encoding="utf-8")
    b = ss.holdout_first_success(p, db)["B_problem_solutions"]
    assert (b["with_outcome"], b["unobserved"], b["rate"]) == (1, n - 1, "1/1")
    assert b["bounds_all"] == [f"1/{n}", f"{n}/{n}"]               # 관측 1/1 이어도 전체는 범위로만


def _git(repo, *a, email="impl@example.invalid"):
    import subprocess
    env = {**__import__("os").environ, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_EMAIL": email,
           "GIT_AUTHOR_NAME": "x", "GIT_COMMITTER_NAME": "x"}
    subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True, env=env)


def test_review_first_pass_since_uses_only_independent_verdicts_after_improvement(tmp_path):
    """신규 최초 성공률 = since(개선 커밋) 이후 독립 저자(구현자 email 아님) 판정의 key별 첫 판정만.
    반례: 구현자 본인 커밋의 partial · since 이전 판정 · 판정 없음 = 분모 제외(미관측) · 한 줄 여러 key 부정 = 모두 재작업."""
    ss = _load("ss8785d", ".claude/scripts/save_solution.py")
    repo = tmp_path / "r"
    (repo / ".ai-collab" / "reviews").mkdir(parents=True)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "impl@example.invalid")
    rv = repo / ".ai-collab" / "reviews" / "R1.md"
    keys = {n: f"{n}" * 8 + "abcdef01" for n in "abcdef"}    # 8자 접두사가 서로 다른 key 6개
    rv.write_text("", encoding="utf-8")
    since = "2026-06-01T00:00:00+00:00"
    def add(text, email, date):
        rv.write_text(rv.read_text(encoding="utf-8") + text, encoding="utf-8")
        _git(repo, "add", "-A")
        e = {**__import__("os").environ, "GIT_COMMITTER_DATE": date, "GIT_AUTHOR_DATE": date}
        import subprocess
        subprocess.run(["git", "-C", str(repo), "-c", f"user.email={email}", "commit", "-q", "-m", "v"], check=True,
                       capture_output=True, env={**e, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_EMAIL": email,
                                                 # T11(12-17) CI 실측 «git user.name=없음» → commit rc 128: 이름은 PC 전역 설정에 기대지 않고 _git 과 같이 준다
                                                 "GIT_AUTHOR_NAME": "x", "GIT_COMMITTER_NAME": "x"})
    add(f"1. {keys['e'][:8]} partial: 이전 판정\n", "rev@example.invalid", "2026-01-01T00:00:00+00:00")   # since 이전
    add(f"2. {keys['b'][:8]} partial: 근거 부족\n", "rev@example.invalid", "2026-07-01T00:00:00+00:00")
    add(f"3. {keys['c'][:8]} changes_requested (구현자 자기 표기)\n", "impl@example.invalid", "2026-07-02T00:00:00+00:00")
    add(f"4. {keys['f'][:8]}·{keys['b'][:8]} 부분 인정\n", "rev@example.invalid", "2026-07-03T00:00:00+00:00")
    seen = {k: {"rid": "R1"} for k in keys.values()}
    appr = [{"rid": "R1", "key": keys["a"], "at": "2026-07-05T00:00:00+00:00"},
            {"rid": "R1", "key": keys["b"], "at": "2026-07-06T00:00:00+00:00"},       # 부정 뒤 승인 = 재작업
            {"rid": "R1", "key": keys["e"], "at": "2026-01-02T00:00:00+00:00"}]       # since 이전 승인 = 제외
    (repo / ".ai-collab" / "state.json").write_text(json.dumps({"review_items_seen": seen, "review_approvals": appr}),
                                                    encoding="utf-8")
    r = ss.review_first_pass_since(repo, "R1", since)
    # a 승인(최초 성공) · b 부정→승인(재작업) · f 부정(재작업) · c 구현자 표기만 · d 없음 · e since 이전 → 미관측 3
    assert (r["decided"], r["first_pass"], r["rework"], r["unobserved"]) == (3, 1, 2, 3)
    assert r["rate"] == "1/3" and r["search_used"].startswith("UNKNOWN")
    # bd1da889: 미관측 3 을 분모에서 빼지 않음 → 전체 범위 1/6~4/6 · 전체 성공률은 UNKNOWN
    assert r["bounds_all"] == ["1/6", "4/6"] and r["rate_all"] == "UNKNOWN"
    empty = ss.review_first_pass_since(repo, "R1", "2027-01-01T00:00:00+00:00")
    assert empty["rate"] == "UNKNOWN" and empty["decided"] == 0 and empty["unobserved"] == 6
    assert empty["bounds_all"] == ["0/6", "6/6"] and empty["rate_all"] == "UNKNOWN"
