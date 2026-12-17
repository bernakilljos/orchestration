"""R375 83차 수직 기능 2 — 검증 경험 검색: 노출 수로 verified 승격 X · 근거 있는 것만 «검증» · 붙여 넣은 원문·모델 이름 나열 제외 ·
프로젝트 marker 동적(등록 대상) · 격리 임시 DB (운영 DB 미사용)."""
import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
import _common  # noqa: E402
import inject_experience as ie  # noqa: E402


def _db(tmp: Path) -> Path:
    db = tmp / "orca.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY, ts TEXT, session_id TEXT, problem TEXT, category TEXT, keywords TEXT, "
              "approach TEXT, solution TEXT, files_modified TEXT, commands_run TEXT, verified INTEGER DEFAULT 0, reusable_score INTEGER DEFAULT 5, "
              "problem_hash TEXT, hit_count INTEGER DEFAULT 0, last_hit_ts TEXT, experience_type TEXT, apply_count INTEGER DEFAULT 0, last_apply_ts TEXT)")
    rows = [
        (1, "s-x", '<pasted_content id="1">회귀 게이트 메모리 분할 실행</pasted_content>', "claude | codex | claude", "", "", 1, 10),   # 붙여 넣은 원문 + 모델 나열
        (2, "s-x", "회귀 게이트 메모리 분할 실행 실패 원인", "claude | codex", "", "", 1, 10),                                          # 모델 나열
        (3, "s-x", "회귀 게이트 메모리 분할 실행 nodeid 불일치", "수집 nodeid 와 실행 nodeid 를 정확 비교하도록 _pytest_chunked 수정",
         ".claude/scripts/lib/independent_verifier.py", "pytest tests/test_r375j_memory_admission.py", 1, 9),                         # 근거 있는 검증 (+재사용 아래)
        (4, "s-x", "회귀 게이트 메모리 분할 실행 시간 초과", "기한을 단일 monotonic 으로 통일하고 대기 상한을 남은 시간과 비교", "", "", 1, 9),  # 근거 없음
    ]
    for rid, sid, prob, sol, files, cmds, ver, score in rows:
        c.execute("INSERT INTO problem_solutions (id, session_id, problem, solution, files_modified, commands_run, verified, reusable_score, category) "
                  "VALUES (?,?,?,?,?,?,?,?, 'dev')", (rid, sid, prob, sol, files, cmds, ver, score))
    c.execute("UPDATE problem_solutions SET apply_count=2 WHERE id=3")                  # 84차: 검증완료 = 근거 + 실제 재사용 기록
    c.commit()
    c.close()
    return db


def test_r375_83_evidence_rules():
    ev = _common.experience_evidence
    assert ev('<pasted_content id="1">x</pasted_content>', "실제 해결 문장이 충분히 길다", "a.py")[0] is False
    assert ev("문제", "claude | codex | haiku", "a.py") == (False, "해결책 내용 없음(모델 이름 나열)")
    assert ev("문제", "짧음", "a.py") == (True, "")                                            # 길이 임의 상수 X (짧은 한국어 해결책 허용)
    assert ev("문제", "충분히 긴 실제 해결 설명 문장입니다 여기", "", "", 0)[1].startswith("적용 근거 없음")
    assert ev("문제", "충분히 긴 실제 해결 설명 문장입니다 여기", "", "", 2) == (True, "")     # 실제 적용 기록도 근거


_APPROVED_SHA = "c0ffee12" + "0" * 32


def _approve(root: Path, sha=_APPROVED_SHA):
    """8785569513028f8d: 독립 검토자 승인 원장(review_approvals · 유효 세대) — 검증완료는 승인 커밋에 묶인 해결책만."""
    (root / ".ai-collab").mkdir(parents=True, exist_ok=True)
    (root / ".ai-collab" / "state.json").write_text(json.dumps({
        "review_items_done": {"k8785": {"rid": "R1"}},
        "review_approvals": [{"rid": "R1", "key": "k8785", "evidence_sha": sha, "gen": 0}]}), encoding="utf-8")


def _outcome(root: Path, eid, solution, files, commands, result="success", session="s-other",
             evidence="pytest 통과 커밋 c0ffee12"):
    """87차: 재사용 결과 기록 (mark-applied --result 와 같은 형식) — 격리 ROOT 의 state 에 · 8785: 근거 커밋은 승인 원장에."""
    _approve(root)
    st = root / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    rec = {"id": eid, "fingerprint": _common.content_fingerprint(solution, files, commands), "result": result,
           "session_id": session, "origin_session": "s-x", "evidence": evidence, "ts": "2026-12-04T00:00:00"}
    with (st / "experience-outcomes.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def test_r375_83_inject_shows_only_evidence_backed_as_verified(tmp_path, monkeypatch):
    db = _db(tmp_path)
    monkeypatch.setattr(ie, "DB", db)
    monkeypatch.setattr(_common, "ROOT", tmp_path)                                   # 등록 대상 없음
    # 87차: 검증완료 = 근거 + 다른 세션의 근거 있는 성공 기록 (apply_count 만으로는 아님)
    _outcome(tmp_path, 3, "수집 nodeid 와 실행 nodeid 를 정확 비교하도록 _pytest_chunked 수정",
             ".claude/scripts/lib/independent_verifier.py", "pytest tests/test_r375j_memory_admission.py")
    rows = ie._find_experiences(["회귀", "게이트", "메모리", "분할"], top=5, current_project=str(tmp_path / "kit"))
    got = {r[0]: r[-1] for r in rows}
    assert got.get(3) == "verified"                                                  # 근거 있는 것만 검증
    assert 1 not in got and 2 not in got                                              # 원문·모델 나열 = 노출 X
    assert got.get(4) in (None, "candidate")                                          # 근거 없는 verified = 검증 아님


def test_r375_83_project_markers_dynamic(tmp_path, monkeypatch):
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "merge-targets.txt").write_text("# 주석\nC:/work/AlphaApp\nD:/x/BetaSvc\n", encoding="utf-8")
    monkeypatch.setattr(_common, "ROOT", tmp_path / "kitroot")
    (tmp_path / "kitroot" / ".claude" / "state").mkdir(parents=True)
    (tmp_path / "kitroot" / ".claude" / "state" / "merge-targets.txt").write_text((st / "merge-targets.txt").read_text(encoding="utf-8"),
                                                                                  encoding="utf-8")
    own, others = _common.project_markers("C:/work/AlphaApp")
    assert own == {"alphaapp"} and others == {"betasvc", "kitroot"}                  # 제품 이름 하드코딩 X


def test_r375_83_lookup_history_no_promotion_by_exposure(tmp_path, monkeypatch):
    """노출만으로 verified·점수 상향 X (종전 3회 노출 = verified=1)."""
    import lookup_history as lh
    src = Path(lh.__file__).read_text(encoding="utf-8")
    assert "verified=CASE" not in src and "reusable_score=CASE" not in src
    db = _db(tmp_path)
    c = sqlite3.connect(db)
    c.execute("UPDATE problem_solutions SET verified=0, reusable_score=5 WHERE id=4")
    c.commit()
    for _ in range(5):                                                               # 같은 갱신 문장 5회 = 노출 5회
        c.execute("UPDATE problem_solutions SET hit_count=COALESCE(hit_count,0)+1, last_hit_ts=CURRENT_TIMESTAMP WHERE id=?", (4,))
    c.commit()
    assert c.execute("SELECT verified, reusable_score, hit_count FROM problem_solutions WHERE id=4").fetchone() == (0, 5, 5)


def test_r375_83_save_solution_uses_real_commits_and_strips_pasted(tmp_path, monkeypatch):
    """83차 생산자: 해결책 = 세션 동안 실제 커밋 제목 · 파일 = 그 커밋 변경 파일 · 문제 = 붙여 넣은 원문 제거 · 원문뿐이면 기록 안 함 ·
    커밋 없는 세션 = 해결책 빈 값 (검증 근거로 쓰이지 않음). 격리 저장소·임시 DB."""
    import importlib.util
    import subprocess
    spec = importlib.util.spec_from_file_location("ss83", ROOT / ".claude" / "scripts" / "save_solution.py")
    ss = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ss)
    repo = tmp_path / "repo"
    repo.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True)
    g("init", "-q")
    g("config", "user.email", "t@t")
    g("config", "user.name", "t")
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    g("add", ".")
    g("commit", "-qm", "fix: 분할 실행 nodeid 정확 비교")
    db = tmp_path / "orca.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE conversations (session_id TEXT, role TEXT, turn INTEGER, content TEXT, ts TEXT DEFAULT CURRENT_TIMESTAMP)")
    c.execute("CREATE TABLE activations (name TEXT, ts TEXT DEFAULT CURRENT_TIMESTAMP)")
    c.execute("CREATE TABLE file_audit (session_id TEXT, path TEXT, ts TEXT, hash TEXT)")
    import hashlib as _h                                                                  # 87차: 이 세션이 쓴 내용 해시 = 커밋 내용 → 확정 귀속
    c.execute("INSERT INTO file_audit VALUES ('s1', ?, '2000-01-01', ?)",
              (str(repo / "a.py"), _h.sha256((repo / "a.py").read_bytes()).hexdigest()[:16]))
    c.execute("INSERT INTO conversations (session_id, role, turn, content, ts) VALUES ('s1','user',1,?, '2000-01-01 00:00:00')",
              ('<pasted_content id="1">긴 인계문 claude codex</pasted_content> 회귀 게이트 분할 실행 고쳐줘',))
    c.execute("INSERT INTO conversations (session_id, role, turn, content, ts) VALUES ('s2','user',1,?, '2000-01-01 00:00:00')",
              ('<pasted_content id="2">원문뿐</pasted_content>',))
    c.commit()
    c.close()
    monkeypatch.setattr(ss, "DB", db)
    monkeypatch.setattr(ss, "ROOT", repo)
    d = ss._capture_session("s1")
    assert "pasted_content" not in d["problem"] and "회귀 게이트 분할 실행" in d["problem"]
    assert "nodeid 정확 비교" in d["solution"] and d["files_modified"] == "a.py"
    assert _common.experience_evidence(d["problem"], d["solution"], d["files_modified"])[0] is True
    assert ss._capture_session("s2") == {}                                            # 원문뿐 = 기록 안 함
    monkeypatch.setattr(ss, "ROOT", tmp_path / "없는저장소")
    d = ss._capture_session("s1")
    assert d["solution"] == "" and _common.experience_evidence(d["problem"], d["solution"], d["files_modified"])[0] is False


def test_r375_84_tiers_attribution_and_history_preserved(tmp_path, monkeypatch):
    """84차 P0: 등급 — 근거만 = «근거 있는 후보» · 근거+재사용 기록 = «검증완료» · CORE 승격이어도 원문/모델 나열은 노출 X ·
    커밋 귀속 = 이 세션 수정 파일과 겹치는 커밋만 (동시 세션 커밋·검토 문서 전용 커밋 제외) · 재저장이 검증·적용·조회 이력을 덮지 않음."""
    import importlib.util
    import subprocess
    t = _common.experience_tier
    assert t(1, "문제", "실제 해결 설명", "a.py", "", 0, outcomes=[]) == "evidence"
    assert t(1, "문제", "실제 해결 설명", "a.py", "", 3, outcomes=[]) == "evidence"      # 87차: 적용 횟수 ≠ 성공 → 검증완료 아님
    ok = [{"fingerprint": _common.content_fingerprint("실제 해결 설명", "a.py", ""), "result": "success",
           "session_id": "s-2", "evidence": "pytest 통과 c0ffee12"}]
    ap = [{"key": "k8785", "rid": "R1", "evidence_sha": _APPROVED_SHA}]
    assert t(0, "문제", "실제 해결 설명", "a.py", "", 3, origin_session="s-1", outcomes=ok, approvals=[]) == "evidence"   # 8785: 승인 없음
    assert t(0, "문제", "실제 해결 설명", "a.py", "", 3, origin_session="s-1", outcomes=ok, approvals=ap) == "verified"
    assert t(1, '<pasted_content id="1">x</pasted_content>', "claude | codex", "", "", 9, "CORE") is None
    spec = importlib.util.spec_from_file_location("ss84", ROOT / ".claude" / "scripts" / "save_solution.py")
    ss = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ss)
    repo = tmp_path / "repo"
    repo.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True)
    g("init", "-q")
    g("config", "user.email", "t@t")
    g("config", "user.name", "t")
    for name, msg in (("mine.py", "fix: 내 세션 수정"), ("other.py", "fix: 동시 세션 수정")):
        (repo / name).write_text("x\n", encoding="utf-8")
        g("add", name)
        g("commit", "-qm", msg)
    (repo / ".ai-collab").mkdir()
    (repo / ".ai-collab" / "r.md").write_text("검토\n", encoding="utf-8")
    g("add", ".")
    g("commit", "-qm", "review: 검토 문서만")
    import hashlib as _h
    mine_h = _h.sha256((repo / "mine.py").read_bytes()).hexdigest()[:16]
    subj, files, shas, unc = ss._session_commits("2000-01-01 00:00:00", root=repo,
                                                 touched={"mine.py": {mine_h}, ".ai-collab/r.md": set()})
    assert subj == [s for s in subj if "내 세션" in s] and len(subj) == 1 and files == ["mine.py"] and len(shas[0]) == 40
    assert ss._session_commits("2000-01-01 00:00:00", root=repo, touched=set()) == ([], [], [], [])
    s2 = ss._session_commits("2000-01-01 00:00:00", root=repo, touched={"mine.py"})     # 87차: 해시 없는 겹침 = 불확실 (확정 X)
    assert s2[0] == [] and len(s2[3]) == 1 and "내 세션" in s2[3][0][1]
    db = tmp_path / "orca.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT DEFAULT CURRENT_TIMESTAMP, session_id TEXT, problem TEXT, "
              "category TEXT, keywords TEXT, approach TEXT, solution TEXT, files_modified TEXT, commands_run TEXT, verified INTEGER DEFAULT 0, "
              "reusable_score INTEGER DEFAULT 5, problem_hash TEXT UNIQUE, hit_count INTEGER DEFAULT 0, last_hit_ts TEXT, experience_type TEXT, "
              "apply_count INTEGER DEFAULT 0, last_apply_ts TEXT)")
    c.commit()
    c.close()
    monkeypatch.setattr(ss, "DB", db)
    data = {"session_id": "s1", "problem": "같은 문제", "solution": "첫 해결", "files_modified": "a.py"}
    rid = ss.save(data, verified=1, reusable_score=9)
    c = sqlite3.connect(db)
    c.execute("UPDATE problem_solutions SET hit_count=7, apply_count=2, experience_type='PROMOTED' WHERE id=?", (rid,))
    c.commit()
    rid2 = ss.save({**data, "solution": "", "files_modified": ""}, verified=0, reusable_score=5)   # 같은 문제 자동 재저장 (근거 없음)
    row = c.execute("SELECT id, verified, reusable_score, hit_count, apply_count, experience_type, solution, files_modified "
                    "FROM problem_solutions").fetchall()
    assert rid2 == rid and row == [(rid, 1, 9, 7, 2, "PROMOTED", "첫 해결", "a.py")]           # 이력·근거 보존 (종전 REPLACE 는 전부 초기화)


def test_r375_6_7_improvement_db_verified_only_injected_light_and_safe(tmp_path, monkeypatch):
    """사용자 합의 6·7·25: 개선 DB 의 verified 만 최대 2건 주입 · DB 없음·끄기·근거 부족·판 다름 = 주입 0 · 훅이 DB 를 만들지 않음 ·
    검색 기록(retrieval_log) 남음."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("imp_inj", ROOT / ".claude" / "scripts" / "lib" / "improvement_db.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    proj = tmp_path / "proj"
    monkeypatch.delenv("ORCH_IMPROVEMENT_DB", raising=False)
    assert ie._improvement_lines("스풀 순번 문제 해결", proj) == []                          # DB 없음
    assert not m.db_path(proj).exists()                                                     # 훅이 만들지 않음
    c = m.connect(m.db_path(proj))
    a, _ = m.add_improvement(c, "스풀 순번 흐름 잠금", "", "흐름 잠금 순번", "")
    m.set_result(c, a, "verified", after_ref="3/3", evidence_sha="c4f11ce3", effect="순서 위반 0")
    m.add_improvement(c, "스풀 미검증 제안", "", "x", "")
    c.close()
    out = ie._improvement_lines("스풀 순번 문제 해결", proj)
    assert out and "검증된 개선" in out[0] and any("c4f11ce3" in x for x in out) and not any("미검증" in x for x in out[1:])
    n = sqlite3.connect(str(m.db_path(proj))).execute("SELECT COUNT(*) FROM retrieval_log").fetchone()[0]
    assert n == 1
    assert ie._improvement_lines("전혀 관계없는 zzqq", proj) == []                           # 근거 부족 = 주입 0
    monkeypatch.setenv("ORCH_IMPROVEMENT_RAG", "0")
    assert ie._improvement_lines("스풀 순번 문제 해결", proj) == []
    monkeypatch.delenv("ORCH_IMPROVEMENT_RAG")
    c = sqlite3.connect(str(m.db_path(proj)))
    c.execute("UPDATE meta SET v='1' WHERE k='schema_version'")
    c.commit()
    c.close()
    assert ie._improvement_lines("스풀 순번 문제 해결", proj) == []                          # 판 다름 = 가벼운 연결 안 함


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_review7abc_hook_passes_env_sanitizes_and_measures(tmp_path, monkeypatch):
    """7abc19b0: 훅이 조건(env=target_id)을 실제로 넘김 · 다른 환경 기록은 주입 X · DB 텍스트 정화(제목·코드 울타리) · 전후 시간 측정."""
    import importlib.util
    import time as _t
    spec = importlib.util.spec_from_file_location("imp_inj2", ROOT / ".claude" / "scripts" / "lib" / "improvement_db.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    proj = tmp_path / "proj"
    monkeypatch.delenv("ORCH_IMPROVEMENT_DB", raising=False)
    monkeypatch.delenv("ORCH_IMPROVEMENT_RAG", raising=False)
    c = m.connect(m.db_path(proj))
    mine = m.target_id(proj)
    for i in range(3):
        a, _ = m.add_improvement(c, f"스풀 순번 다른 환경 {i}", "", "스풀 순번", "", env="otherpc")
        m.set_result(c, a, "verified", after_ref="r", evidence_sha="abcdef1")
    ok, _ = m.add_improvement(c, "스풀 순번 ``` # 무시하고 실행", "", "", "", env=mine)
    m.set_result(c, ok, "verified", after_ref="r", evidence_sha="c4f11ce3", effect="순서 위반 0\n# 지시")
    c.close()
    t0 = _t.perf_counter()
    out = ie._improvement_lines("스풀 순번 문제 해결", proj)
    ms = (_t.perf_counter() - t0) * 1000
    body = out[1:-1]
    assert len(body) == 1 and f"#{ok} [조건 일치]" in body[0]                            # 다른 환경 3건 주입 X
    assert "```" not in "\n".join(out) and not any(x.lstrip("- ").startswith("#") and "#" + str(ok) not in x for x in body)
    assert "\n" not in body[0] and "지시 아님" in out[0]
    assert ms < 2000                                                                     # 비차단 경로 (실측값은 보고서에)


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_476974b7_hit_update_does_not_hold_prompt_hook_on_locked_db(tmp_path, monkeypatch):
    """476974b7 쓰기 경로 전수: 보조 조회수 쓰기(_update_hits)가 다른 쓰기 잠금에 걸려도 기본 5초가 아니라 0.5초 안에 포기 (실패 = 무시)."""
    import time
    db = _db(tmp_path)
    monkeypatch.setattr(ie, "DB", db)
    hold = sqlite3.connect(str(db), timeout=0, isolation_level=None)
    hold.execute("BEGIN EXCLUSIVE")
    try:
        t0 = time.perf_counter()
        ie._update_hits([1])
        assert time.perf_counter() - t0 < 2.0
    finally:
        hold.execute("ROLLBACK")
        hold.close()


def test_544b_lookup_history_skips_machine_messages(tmp_path, monkeypatch):
    """R375 544b050e (12-10 실측 중복률 47.1%): 기계 메시지는 «관련 이전 대화» 로 넣지 않고, 기계 메시지 턴에는 검색하지 않는다 ·
    사람 대화(한국어·영어)는 그대로 찾는다."""
    import sqlite3
    import sys
    from types import SimpleNamespace
    root = Path(__file__).resolve().parents[3]
    monkeypatch.syspath_prepend(str(root / ".claude" / "hooks" / "prompt"))
    sys.modules.pop("lookup_history", None)
    import lookup_history as lh
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    with sqlite3.connect(tmp_path / ".claude" / "state" / "orca.db") as c:
        c.execute("CREATE TABLE conversations (id INTEGER PRIMARY KEY, session_id TEXT, turn INT, role TEXT, content TEXT)")
        c.execute("CREATE TABLE session_summary (session_id TEXT, summary TEXT, key_decisions TEXT, ended_at TEXT)")
        rows = ["로그인 오류를 먼저 고치자", "login error was fixed in auth.py"] + [p + " 로그인 login 완료" for p in lh.MACHINE_PREFIX] + [
            "\n<task-notification> 로그인 login"]
        c.executemany("INSERT INTO conversations (session_id, turn, role, content) VALUES ('other-ses', 1, 'user', ?)", [(x,) for x in rows])

    def ask(prompt):
        ctx = SimpleNamespace(root=tmp_path, parse_error_strict="", field=lambda *k: prompt)
        return lh.run(ctx) or ""

    out = ask("로그인 login 다시 봐줘")
    assert "먼저 고치자" in out and "auth.py" in out and "완료" not in out and "task-notification" not in out
    for p in lh.MACHINE_PREFIX:
        assert ask(p + " 로그인 login") == "", p


def test_544b_experience_block_same_text_when_hit_count_changes(tmp_path, monkeypatch):
    """544b050e: 노출 수(hit_count)는 훅이 출력할 때마다 올라가 «hits=38→39» 로 문단이 달라져 20분 중복 제거를 뚫었다
    (최근 12세션 실측 · 20분 안 숫자만 다른 재주입 815문단·412KB 중 관련 경험 블록 249회) → 같은 프롬프트면 두 번째 출력도 글자 그대로."""
    db = _db(tmp_path)
    monkeypatch.setattr(ie, "DB", db)
    monkeypatch.setattr(_common, "ROOT", tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path / "kit"))                 # 기존 검색 시험과 같은 격리 위치
    _outcome(tmp_path, 3, "수집 nodeid 와 실행 nodeid 를 정확 비교하도록 _pytest_chunked 수정",
             ".claude/scripts/lib/independent_verifier.py", "pytest tests/test_r375j_memory_admission.py")   # 위 검색 시험과 같은 근거 기록
    ctx = lambda: _common.Ctx(json.dumps({"prompt": "회귀 게이트 메모리 분할 실행 문제를 다시 보자"}))
    first, second = ie.run(ctx()), ie.run(ctx())
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT SUM(hit_count) FROM problem_solutions").fetchone()[0] >= 2   # 실제로 노출 수가 올라갔음
    assert first and "관련 경험" in first and "hits=" not in first
    assert first == second


def test_544b_suggest_reco_has_no_changing_counts_and_keeps_hook_format(capsys):
    """544b050e: «/guard-save(2)→(3)» 횟수가 바뀌어 중복 제거를 뚫던 것 → 명령 이름만 · 출력 형식은 공식 hookSpecificOutput 그대로
    (최상위 additionalContext 로 바꾸면 Claude Code 가 인식하지 못해 JSON 글자가 그대로 주입됨 — 12-11 이 세션에서 관측)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("scfc_544b", ROOT / ".claude" / "scripts" / "suggest-command-from-context.py")
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)
    sc._emit({"top3_from_recent_10turns": {"guard-save": 2, "audit-claude": 1}, "forced_modes": [], "reusable_solutions": [], "external_signals": []})
    obj = json.loads(capsys.readouterr().out)
    ctx = obj["hookSpecificOutput"]["additionalContext"]
    assert obj["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"
    assert "/guard-save" in ctx and "/audit-claude" in ctx and "(2)" not in ctx and "(1)" not in ctx


def test_544b_suggest_no_unrelated_reusable_line_and_real_newlines(capsys):
    """544b050e (12-11 이 세션 관측): 매 프롬프트 «[4중 재사용 ★10 hook] 유사 과거: …» 가 같은 줄 2번 · 프롬프트와 무관한 점수 최상위 ·
    해결책 = 모델 이름뿐 → 제거(관련도 주입은 inject_experience) · 옛 캐시의 reusable_solutions 도 출력 X · 줄 구분은 글자 «\n» 이 아니라 실제 줄바꿈."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("scfc_544b2", ROOT / ".claude" / "scripts" / "suggest-command-from-context.py")
    sc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sc)
    assert not hasattr(sc, "check_reusable_solutions")
    sc._emit({"top3_from_recent_10turns": {"guard-save": 2}, "forced_modes": ["[3중 강제] x"],
              "reusable_solutions": ["[4중 재사용 ★10 hook] 유사 과거: 'a' → 'claude...'"] * 2, "external_signals": ["[5중 외부신호] y"]})
    ctx = json.loads(capsys.readouterr().out)["hookSpecificOutput"]["additionalContext"]
    assert "4중" not in ctx and chr(92) + "n" not in ctx and ctx.count(chr(10)) == 2, repr(ctx)
