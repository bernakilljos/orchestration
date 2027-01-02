"""R375 87차 — 경험 기록 신뢰성 잔여 P0: 해결책 판 분리 · 독립 성공 기록 · 공통 소비자 계약 · 세션 커밋 확정/불확실 · 자동 후보 검색.
격리 임시 DB·임시 저장소·임시 결과 파일만 사용 (운영 orca.db·experience-outcomes.jsonl 미사용)."""
import hashlib
import importlib.util
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
import _common  # noqa: E402
import inject_experience as ie  # noqa: E402

COLS = ("CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT DEFAULT CURRENT_TIMESTAMP, session_id TEXT, "
        "problem TEXT, category TEXT, keywords TEXT, approach TEXT, solution TEXT, files_modified TEXT, commands_run TEXT, "
        "verified INTEGER DEFAULT 0, reusable_score INTEGER DEFAULT 5, problem_hash TEXT UNIQUE, hit_count INTEGER DEFAULT 0, "
        "last_hit_ts TEXT, experience_type TEXT, apply_count INTEGER DEFAULT 0, last_apply_ts TEXT)")


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def iso(tmp_path, monkeypatch):
    """격리 프로젝트 루트: tmp/proj/.claude/state/orca.db + 결과 파일 위치 · _common.ROOT 도 격리."""
    proj = tmp_path / "proj"
    st = proj / ".claude" / "state"
    st.mkdir(parents=True)
    db = st / "orca.db"
    c = sqlite3.connect(db)
    c.execute(COLS)
    c.execute("CREATE TABLE recurrence_improvements (improvement_id INTEGER, rule_id TEXT, pre_metric REAL, post_metric REAL, "
              "status TEXT, verified INTEGER)")                                        # promote-experience 가 함께 읽는 표 (빈 표)
    c.commit()
    c.close()
    monkeypatch.setattr(_common, "ROOT", proj)
    ss = _load("ss87", ".claude/scripts/save_solution.py")
    monkeypatch.setattr(ss, "DB", db)
    monkeypatch.setattr(ss, "ROOT", proj)
    monkeypatch.setattr(ie, "DB", db)
    return proj, db, ss


_APPROVED_SHA = "c0ffee12" + "0" * 32


def _approve(proj, sha=_APPROVED_SHA):
    """8785569513028f8d: 독립 검토자 승인 원장(review_approvals · 유효 세대) — 검증완료는 승인 커밋에 묶인 해결책만."""
    (proj / ".ai-collab").mkdir(parents=True, exist_ok=True)
    (proj / ".ai-collab" / "state.json").write_text(json.dumps({
        "review_items_done": {"k8785": {"rid": "R1"}},
        "review_approvals": [{"rid": "R1", "key": "k8785", "evidence_sha": sha, "gen": 0}]}), encoding="utf-8")


def _outcome(proj, eid, sol, files, cmds, result="success", session="s-2", evidence="pytest 통과 c0ffee12"):
    _approve(proj)
    p = proj / ".claude" / "state" / "experience-outcomes.jsonl"
    rec = {"id": eid, "fingerprint": _common.content_fingerprint(sol, files, cmds), "result": result,
           "session_id": session, "origin_session": "s-1", "evidence": evidence}
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ---- P0 해결책 판 분리 (save UPSERT) ----
def test_different_solution_does_not_inherit_verification(iso):
    proj, db, ss = iso
    base = {"session_id": "s-1", "problem": "같은 문제 분할 실행", "solution": "첫 해결 A", "files_modified": "a.py", "commands_run": "pytest a"}
    rid = ss.save(base, verified=1, reusable_score=9)
    c = sqlite3.connect(db)
    c.execute("UPDATE problem_solutions SET apply_count=3, hit_count=7 WHERE id=?", (rid,))
    c.commit()
    rid2 = ss.save({**base, "session_id": "s-9", "solution": "다른 해결 B", "files_modified": "b.py", "commands_run": ""}, verified=0)
    rows = c.execute("SELECT id, solution, files_modified, commands_run, verified, apply_count, hit_count FROM problem_solutions ORDER BY id").fetchall()
    assert rid2 != rid
    assert rows[0] == (rid, "첫 해결 A", "a.py", "pytest a", 1, 3, 7)                 # 검증된 원본·이력 그대로
    assert rows[1][1:] == ("다른 해결 B", "b.py", "", 0, 0, 0)                          # 새 판 = 0 에서 시작 · 빈 칸 섞지 않음
    assert ss.save({**base, "solution": "다른 해결 B", "files_modified": "b.py", "commands_run": ""}) == rid2   # 같은 판 재저장 = 같은 행


def test_same_content_resave_keeps_history_and_no_mixing_without_history(iso):
    proj, db, ss = iso
    base = {"session_id": "s-1", "problem": "이력 보존 문제", "solution": "해결 X", "files_modified": "x.py"}
    rid = ss.save(base, verified=0)
    c = sqlite3.connect(db)
    c.execute("UPDATE problem_solutions SET hit_count=5 WHERE id=?", (rid,))
    c.commit()
    assert ss.save({**base, "session_id": "s-3"}) == rid
    assert c.execute("SELECT session_id, hit_count FROM problem_solutions WHERE id=?", (rid,)).fetchone() == ("s-3", 5)
    # 이력 없는 행 + 다른 내용 = 한 출처로 통째 교체 (새 파일 빈 값을 옛 x.py 와 섞지 않음)
    assert ss.save({**base, "solution": "해결 Y", "files_modified": ""}) == rid
    assert c.execute("SELECT solution, files_modified FROM problem_solutions WHERE id=?", (rid,)).fetchone() == ("해결 Y", "")
    # 빈 해결책 자동 재저장 = 기존 근거 유지
    assert ss.save({**base, "solution": "", "files_modified": ""}) == rid
    assert c.execute("SELECT solution FROM problem_solutions WHERE id=?", (rid,)).fetchone() == ("해결 Y",)


# ---- P0 등급: apply_count·수동 verified·같은 세션 성공은 검증완료 아님 ----
@pytest.mark.parametrize("mark, change, verified, found", [
    ("STALE", {}, 1, True),                                  # 다시 검증해 저장
    ("STALE", {}, 0, False),                                 # 검증 없는 재저장은 표시 유지
    ("STALE", {"solution": "새 해결"}, 0, True),             # 이력 없는 행을 새 내용으로 교체
    ("ARCHIVED", {"solution": "새 해결"}, 0, True),
    ("ARCHIVED", {"solution": ""}, 0, False),                # 빈 재저장은 옛 내용 그대로
])
def test_expired_mark_is_cleared_only_by_reverify_or_new_content(iso, mark, change, verified, found):
    """설계 169회차: 오래돼 붙은 STALE·ARCHIVED 표시를 지우는 곳이 없어, 다시 검증하거나 새 내용으로 바꿔도 검색에서 계속 빠지던 결함."""
    _, db, ss = iso
    base = {"session_id": "s-1", "problem": "쿼츠파서 오류", "keywords": "쿼츠파서", "solution": "핸들 닫기", "files_modified": "a.py",
            "commands_run": "pytest a"}
    rid = ss.save(base)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE problem_solutions SET experience_type=?, ts='2020-01-01 00:00:00' WHERE id=?", (mark, rid))
    assert ss.save(dict(base, **change), verified=verified) == rid
    with sqlite3.connect(db) as c:
        kept, saved, hit = c.execute("SELECT experience_type, ts, last_hit_ts FROM problem_solutions WHERE id=?", (rid,)).fetchone()
    assert (bool(ss.search("쿼츠파서")), kept, saved > "2021", hit) == (found, None if found else mark, found, None)   # 저장은 조회로 세지 않는다


def test_version_row_reverify_and_replaced_content_age(iso):
    """설계 170회차: 판 행(원 해시~지문)은 검증해 다시 저장해도 STALE·verified 가 그대로였고, 표시 전의 오래된 행은 새 내용으로 바꿔도
    옛 나이로 남아 다음 만료 처리에서 바로 보관되던 결함."""
    _, db, ss = iso
    base = {"session_id": "s-1", "problem": "쿼츠파서 오류", "keywords": "쿼츠파서", "solution": "A", "files_modified": "a.py", "commands_run": "pytest a"}
    ss.save(base, verified=1)
    other = dict(base, solution="B")
    vid = ss.save(other)
    plain = ss.save(dict(base, problem="표시 전 행"))
    with sqlite3.connect(db) as c:
        c.execute("UPDATE problem_solutions SET experience_type='STALE' WHERE id=?", (vid,))
        c.execute("UPDATE problem_solutions SET ts='2020-01-01 00:00:00', last_hit_ts='2020-01-01 00:00:00' WHERE id=?", (plain,))
    assert ss.save(other, verified=1) == vid
    assert ss.save(dict(base, problem="표시 전 행", solution="새 해결")) == plain
    with sqlite3.connect(db) as c:
        mark, ver = c.execute("SELECT experience_type, verified FROM problem_solutions WHERE id=?", (vid,)).fetchone()
        age = c.execute("SELECT ts FROM problem_solutions WHERE id=?", (plain,)).fetchone()[0]
    assert (mark, ver, age > "2021") == (None, 1, True)


@pytest.mark.parametrize("race", [False, True])
def test_reverified_old_row_survives_expiry(iso, monkeypatch, race):
    """설계 171회차: 표시 전의 오래된 행은 검증해 다시 저장해도 다음 만료 처리에서 STALE 이 됐고, 후보를 고른 뒤 표시하기 전에
    검증 저장이 끼어들면 verified=1 인 행이 0점으로 보관됐다."""
    _, db, ss = iso
    ex = _load("ex87", ".claude/scripts/expire-stale.py")
    monkeypatch.setattr(ex, "DB", str(db))
    base = {"session_id": "s-1", "problem": "쿼츠파서 오류", "keywords": "쿼츠파서", "solution": "A", "files_modified": "a.py", "commands_run": "pytest a"}
    rid = ss.save(base)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE problem_solutions SET ts='2020-01-01 00:00:00', last_hit_ts='2020-01-02 00:00:00' WHERE id=?", (rid,))
    if race:
        real, connect = ex._candidates, sqlite3.connect
        monkeypatch.setattr(ss.sqlite3, "connect", lambda p, **k: connect(p, timeout=0.2))   # 잠금이면 기다리지 않고 저장 실패로

        def picked(*a):
            found = real(*a)
            picked.saved = ss.save(base, verified=1)
            return found
        monkeypatch.setattr(ex, "_candidates", picked)
        ex.cmd_apply(["--confirm"])
        with sqlite3.connect(db) as c:
            row = c.execute("SELECT verified, reusable_score, experience_type FROM problem_solutions").fetchone()
        assert (picked.saved, row) == (None, (0, 0, "ARCHIVED"))      # 저장은 잠금 오류로 알려지고, 검증된 행이 보관되지는 않는다
        return
    assert ss.save(base, verified=1) == rid
    ex.cmd_apply(["--confirm"])
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT experience_type, last_hit_ts FROM problem_solutions").fetchone() == (None, "2020-01-02 00:00:00")


def test_expiry_cannot_slip_into_reverify(iso, monkeypatch):
    """설계 172회차: 저장이 행을 읽은 뒤 갱신하기 전에 만료 처리가 끼어들면, 검증해 저장한 행이 ARCHIVED 로 남아 검색에서 빠졌다."""
    _, db, ss = iso
    ex = _load("ex87b", ".claude/scripts/expire-stale.py")
    monkeypatch.setattr(ex, "DB", str(db))
    base = {"session_id": "s-1", "problem": "쿼츠파서 오류", "keywords": "쿼츠파서", "solution": "A", "files_modified": "a.py", "commands_run": "pytest a"}
    ss.save(base)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE problem_solutions SET ts='2020-01-01 00:00:00'")
    cm, connect, blocked = ss._common_mod(), sqlite3.connect, []
    real = cm.content_fingerprint

    def compare(*a):
        if a[0] == "A" and compare.calls == 1:           # 두 번째 호출 = 기존 행을 읽은 직후
            with monkeypatch.context() as m:
                m.setattr(sqlite3, "connect", lambda p, **k: connect(p, timeout=0.2))
                try:
                    ex.cmd_apply(["--confirm"])
                except sqlite3.OperationalError as e:
                    blocked.append(str(e))
        compare.calls += 1
        return real(*a)
    compare.calls = 0
    monkeypatch.setattr(cm, "content_fingerprint", compare)
    ss.save(base, verified=1)
    with sqlite3.connect(db) as c:
        row = c.execute("SELECT verified, experience_type FROM problem_solutions").fetchone()
    assert (row, blocked) == ((1, None), ["database is locked"])


def test_tier_requires_independent_success_with_evidence():
    t = _common.experience_tier
    fp = _common.content_fingerprint("해결", "a.py", "")
    succ = lambda sess, ev="pytest 통과 c0ffee12": {"fingerprint": fp, "result": "success", "session_id": sess, "evidence": ev}
    ap = [{"key": "k8785", "rid": "R1", "evidence_sha": _APPROVED_SHA}]
    t = lambda *a, **k: _common.experience_tier(*a, **{"approvals": ap, **k})   # 8785: 승인 원장 고정 (아래 승인 없음 반례 별도)
    assert _common.experience_tier(0, "문제", "해결", "a.py", "", 0, origin_session="s-1", outcomes=[succ("s-2")],
                                   approvals=[]) == "evidence"                    # 8785: 다른 세션 성공도 독립 승인 없으면 후보
    assert t(1, "문제", "해결", "a.py", "", 9, outcomes=[]) == "evidence"                       # 수동 verified + 적용 9 = 후보
    assert t(1, "문제", "해결", "a.py", "", 0, origin_session="s-1", outcomes=[succ("s-1", "pytest 통과")]) == "evidence"   # 만든 세션 자기 성공
    assert t(1, "문제", "해결", "a.py", "", 0, origin_session="s-1", outcomes=[succ("s-1")]) == "verified"   # 8785: 근거 커밋이 독립 승인됨
    assert t(0, "문제", "해결", "a.py", "", 0, origin_session="s-1", outcomes=[succ("s-2", "")]) == "evidence"  # 근거 없는 성공
    assert t(0, "문제", "해결", "a.py", "", 0, origin_session="s-1", outcomes=[succ("s-2")]) == "verified"
    fail = {"fingerprint": fp, "result": "fail", "session_id": "s-3", "evidence": "재현 실패"}
    assert t(0, "문제", "해결", "a.py", "", 0, origin_session="s-1", outcomes=[succ("s-2"), fail]) == "candidate"   # 최근 실패
    old = {"fingerprint": _common.content_fingerprint("옛 해결", "a.py", ""), "result": "success", "session_id": "s-2", "evidence": "x"}
    assert t(0, "문제", "해결", "a.py", "", 0, origin_session="s-1", outcomes=[old]) == "evidence"        # 다른 판 성공 상속 X
    assert t(1, '<pasted_content id="1">x</pasted_content>', "해결", "a.py", "", 9, "CORE", outcomes=[succ("s-2")]) is None


# ---- 소비자 공통 계약: search · 경험 주입(자동 후보 포함) · promote · lookup_history ----
def _seed(db):
    c = sqlite3.connect(db)
    rows = [
        (1, "s-1", "회귀 게이트 메모리 분할 대기", "기한 단일화로 수정", "lib/x.py", "", 0, 5, None),        # 자동 후보 (근거 O)
        (2, "s-1", "회귀 게이트 메모리 분할 보관", "옛 방식", "lib/y.py", "", 1, 9, "ARCHIVED"),           # 보관
        (3, "s-1", "회귀 게이트 메모리 분할 모델", "claude | codex", "", "", 1, 10, None),               # 모델 나열
        (4, "s-1", "회귀 게이트 메모리 분할 검증", "정확 nodeid 비교", "lib/z.py", "pytest z", 0, 8, None),  # 성공 기록 받을 것
        (5, "betasvc-sess", "betasvc 회귀 게이트 메모리 분할", "다른 프로젝트 해결", "q.py", "", 0, 9, None),  # 다른 프로젝트 후보
    ]
    for r in rows:
        c.execute("INSERT INTO problem_solutions (id, session_id, problem, solution, files_modified, commands_run, verified, "
                  "reusable_score, experience_type, category, keywords) VALUES (?,?,?,?,?,?,?,?,?, 'dev', '회귀,게이트,메모리,분할')", r)
    c.commit()
    c.close()


def test_search_applies_common_contract(iso):
    proj, db, ss = iso
    (proj / ".claude" / "state" / "merge-targets.txt").write_text("D:/x/BetaSvc\n", encoding="utf-8")
    _seed(db)
    _outcome(proj, 4, "정확 nodeid 비교", "lib/z.py", "pytest z")
    got = ss.search("회귀 게이트 메모리 분할", top_k=10, current_project=proj)
    ids = [r["id"] for r in got]
    assert 2 not in ids and 3 not in ids and 5 not in ids                              # 보관·모델 나열·다른 프로젝트 후보 제외
    assert got[0]["id"] == 4 and got[0]["tier"] == "verified"                          # 검증 먼저
    assert {r["id"]: r["tier"] for r in got}[1] == "evidence"


def test_inject_includes_auto_candidates_from_own_db_only(iso):
    proj, db, ss = iso
    (proj / ".claude" / "state" / "merge-targets.txt").write_text("D:/x/BetaSvc\n", encoding="utf-8")
    _seed(db)
    got = {r[0]: r[-1] for r in ie._find_experiences(["회귀", "게이트", "메모리", "분할"], top=10, current_project=str(proj))}
    assert got.get(1) == "evidence" and got.get(4) == "evidence"                       # verified=0·score5 자동 후보도 검색됨
    assert 2 not in got and 3 not in got and 5 not in got
    other = {r[0] for r in ie._find_experiences(["회귀", "게이트", "메모리", "분할"], top=10, current_project=str(proj.parent / "다른곳"))}
    assert not other                                                                   # 다른 프로젝트 DB 의 소속 불명 후보 = 노출 X
    c = sqlite3.connect(db)                                                            # 해결책 칸에만 낱말이 있는 후보 = 노출 X (오염 차단)
    c.execute("INSERT INTO problem_solutions (id, session_id, problem, solution, files_modified, verified, reusable_score, category) "
              "VALUES (6, 's-1', '전혀 다른 요청 문장', 'fix 회귀 게이트 · fix 메모리 분할 커밋 제목들', 'k.py', 0, 5, 'dev')")
    c.commit()
    assert 6 not in {r[0] for r in ie._find_experiences(["회귀", "게이트", "메모리", "분할"], top=10, current_project=str(proj))}


def test_mark_applied_records_outcome_and_promote_uses_tier(iso, monkeypatch):
    proj, db, ss = iso
    _seed(db)
    ma = _load("ma87", ".claude/scripts/mark-applied.py")
    monkeypatch.setattr(ma, "DB", str(db))
    monkeypatch.setattr(ma, "ROOT", str(proj))
    out = proj / ".claude" / "state" / "experience-outcomes.jsonl"
    assert ma.mark(4, "success", "") == 2 and not out.exists()                          # 근거 없는 성공 기록 거부
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s-1")
    assert ma.mark(4, "success", "pytest z 통과") == 0                                  # 만든 세션 자기 성공 = 기록은 하되 독립 아님
    pe = _load("pe87", ".claude/scripts/promote-experience.py")
    monkeypatch.setattr(pe, "DB", str(db))
    monkeypatch.setattr(pe, "ROOT", str(proj))
    assert [r[0] for r in pe._candidates()[0]] == []
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s-2")
    assert ma.mark(4, "success", "다른 세션 pytest z 통과 sha c0ffee12") == 0
    assert [r[0] for r in pe._candidates()[0]] == []                                    # 8785: 다른 세션 성공(자기 보고)만 = 후보
    _approve(proj)                                                                      # 독립 검토자가 그 커밋을 승인
    assert [r[0] for r in pe._candidates()[0]] == [4]                                   # 독립 승인 + score≥8 = 승격 후보
    with pytest.raises(SystemExit):
        pe.cmd_mark(["1"])                                                             # 근거 없는 수동 승격 차단
    rec = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert [r["session_id"] for r in rec] == ["s-1", "s-2"] and all(r["origin_session"] == "s-1" for r in rec)
    assert sqlite3.connect(db).execute("SELECT apply_count FROM problem_solutions WHERE id=4").fetchone() == (2,)


def test_lookup_history_uses_tier_contract():
    src = (ROOT / ".claude" / "hooks" / "prompt" / "lookup_history.py").read_text(encoding="utf-8")
    assert "experience_tier(" in src and "'ARCHIVED','STALE'" in src and '"검증" if (ver and ok)' not in src


# ---- P0 세션 커밋 귀속: 확정(해시 일치) vs 불확실 ----
def _repo(tmp):
    repo = tmp / "repo"
    repo.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True)
    g("init", "-q")
    g("config", "user.email", "t@t")
    g("config", "user.name", "t")
    g("config", "core.autocrlf", "false")
    return repo, g


def _h16(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()[:16]


def test_session_commit_attribution_confirmed_vs_uncertain(tmp_path, iso):
    _p, _db, ss = iso
    repo, g = _repo(tmp_path)
    f = repo / "공 백 파일.py"                                                           # 경로 공백·비ASCII (따옴표 없이 파싱)
    f.write_bytes(b"mine = 1\n")
    mine_h = _h16(f.read_bytes())
    g("add", ".")
    g("commit", "-qm", "fix: 내 수정")
    f.write_bytes(b"mine = 1\nother = 2\n")                                            # 동시 세션이 같은 파일을 뒤에 고쳐 함께 커밋
    other_h = _h16(f.read_bytes())
    g("add", ".")
    g("commit", "-qm", "fix: 합친 커밋")
    rel = "공 백 파일.py"
    subj, files, shas, unc = ss._session_commits("2000-01-01 00:00:00", root=repo, touched={rel: {mine_h}})
    assert [s.split(" ", 1)[1] for s in subj] == ["fix: 내 수정"] and files == [rel] and len(shas[0]) == 40
    assert [t for _, t in unc] == ["fix: 합친 커밋"]                                    # 내 해시와 다른 내용 = 불확실
    s_other = ss._session_commits("2000-01-01 00:00:00", root=repo, touched={rel: {other_h}})
    assert [s.split(" ", 1)[1] for s in s_other[0]] == ["fix: 합친 커밋"]               # 다른 세션 기준으로는 그 커밋만 확정
    assert ss._session_commits("2000-01-01 00:00:00", root=repo, touched={rel: {"skip:size"}})[0] == []   # 해시 없음 = 불확실
    capped = ss._session_commits("2000-01-01 00:00:00", root=repo, touched={rel: {mine_h}}, max_blob_checks=0)
    assert capped[0] == [] and len(capped[3]) == 2                                     # 확인 상한 초과 = 불확실
    assert ss._session_commits("2000-01-01 00:00:00", root=tmp_path / "없음", touched={rel: {mine_h}}) == ([], [], [], [])


def test_failed_git_show_is_not_an_empty_file_match(tmp_path, iso, monkeypatch):
    """12-31 87855695: 삭제 커밋에서 git show 가 실패(rc 128)하면 출력이 빈 값인데, 빈 파일을 쓴 세션의 해시와 같다고 보아 삭제 커밋을 이 세션 것으로 확정했다."""
    _p, _db, ss = iso
    repo, g = _repo(tmp_path)
    (repo / "empty.py").write_bytes(b"")
    (repo / "full.py").write_bytes(b"x = 1\n")
    g("add", ".")
    g("commit", "-qm", "feat: 빈 파일")
    made = g("rev-parse", "HEAD").stdout.strip()
    g("rm", "-q", "empty.py")
    g("commit", "-qm", "chore: 빈 파일 삭제")
    gone = g("rev-parse", "HEAD").stdout.strip()
    empty, full = {_h16(b"")}, {_h16(b"x = 1\n")}
    got = {"빈 파일": ss._blob_matches(repo, made, "empty.py", empty, 30), "내용 있음": ss._blob_matches(repo, made, "full.py", full, 30),
           "내용 다름": ss._blob_matches(repo, made, "full.py", empty, 30), "삭제됨": ss._blob_matches(repo, gone, "empty.py", empty, 30),
           "없는 커밋": ss._blob_matches(repo, "0" * 40, "empty.py", empty, 30)}
    assert got == {"빈 파일": True, "내용 있음": True, "내용 다름": False, "삭제됨": False, "없는 커밋": False}
    _s, _f, shas, unc = ss._session_commits("2000-01-01 00:00:00", root=repo, touched={"empty.py": empty}, timeout=30)
    assert (shas, [h for h, _ in unc]) == ([made], [gone])                              # 삭제 커밋은 확정이 아니라 불확실

    def late(*a, **k):
        raise subprocess.TimeoutExpired("git", 1)
    monkeypatch.setattr(subprocess, "run", late)
    assert ss._blob_matches(repo, made, "empty.py", empty, 1) is False


def test_crlf_worktree_hash_matches_lf_blob(tmp_path, iso):
    _p, _db, ss = iso
    repo, g = _repo(tmp_path)
    (repo / "a.py").write_bytes(b"x = 1\n")
    g("add", ".")
    g("commit", "-qm", "fix: a")
    crlf_h = _h16(b"x = 1\r\n")                                                         # Windows 작업 트리(CRLF)에서 기록된 해시
    assert ss._session_commits("2000-01-01 00:00:00", root=repo, touched={"a.py": {crlf_h}})[2]
