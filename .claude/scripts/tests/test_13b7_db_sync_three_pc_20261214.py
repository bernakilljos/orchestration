"""R375 13b7130d (12-14 사용자 «db sync 도 중요»): 3대 PC 전환 — 운영 SQLite 를 Git 에 넣지 않고 검증 지식 산물(JSON)만
knowledge/incoming/<대상 ID>/ 로 주고받는 `improvement_db.py sync` 실행 경로 (export·ack·import·status).
격리 fixture: 맨 원격 1 + clone 3 (A·B·C) · PC 마다 다른 DB 경로 · 실제 네트워크·운영 DB 미사용."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

LIB = Path(__file__).resolve().parents[1] / "lib"
SCRIPT = LIB / "improvement_db.py"
sys.path.insert(0, str(LIB))
import improvement_db as m  # noqa: E402


def _g(*a, cwd=None):
    return subprocess.run(["git", *a], cwd=str(cwd) if cwd else None, capture_output=True, text=True, check=True).stdout.strip()


def _clone(remote, path):
    _g("clone", "-q", str(remote), str(path))
    for k, v in (("user.email", "t@example.invalid"), ("user.name", "t")):
        _g("config", k, v, cwd=path)
    return path


def _sync(pc, op, allowed=True):
    env = dict(os.environ, ORCH_IMPROVEMENT_DB=str(pc["db"]), ORCH_KNOWLEDGE_REMOTE_URL=str(pc["remote"]), PYTHONUTF8="1")
    if allowed:
        env["ORCH_KNOWLEDGE_ALLOWED_TARGETS"] = pc["allowed"]                # 수신 승인 대상 (미설정 = 수신 안 함)
    else:
        env.pop("ORCH_KNOWLEDGE_ALLOWED_TARGETS", None)
    r = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), "sync", op, "--repo", str(pc["repo"])],
                       capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    try:
        out = json.loads(r.stdout)
    except ValueError:
        out = {"raw": r.stdout + r.stderr}
    return r.returncode, out


def _publish(pc, msg):
    _g("add", "knowledge", cwd=pc["repo"])
    _g("commit", "-qm", msg, cwd=pc["repo"])
    _g("push", "-q", "origin", "main", cwd=pc["repo"])


def _titles(db):
    c = sqlite3.connect(str(db))
    try:
        return sorted(r[0].casefold() for r in c.execute("SELECT title FROM improvements"))   # 수신 제목은 _norm(소문자) 정규화
    finally:
        c.close()


def _learn(pc, title):
    c = m.connect(pc["db"])
    i, _ = m.add_improvement(c, title, "", "방법", "windows")
    m.set_result(c, i, "verified", after_ref="r", evidence_sha="abcdef1")
    c.close()


@pytest.fixture()
def pcs(tmp_path):
    remote = tmp_path / "remote.git"
    _g("init", "-q", "--bare", "-b", "main", str(remote))
    seed = _clone(remote, tmp_path / "seed")
    (seed / "README").write_text("x", encoding="utf-8")
    _g("add", "README", cwd=seed)
    _g("commit", "-qm", "init", cwd=seed)
    _g("push", "-q", "origin", "main", cwd=seed)
    out = {}
    for n in "ABC":
        out[n] = {"repo": _clone(remote, tmp_path / f"pc{n}"), "db": tmp_path / f"db{n}" / "improvement.db", "remote": remote}
    allowed = ",".join(m.target_id(v["repo"]) for v in out.values())
    for v in out.values():
        v["allowed"] = allowed
    return out


def test_a_to_b_to_c_to_a_knowledge_follows_without_duplicates(pcs):
    A, B, C = pcs["A"], pcs["B"], pcs["C"]
    _learn(A, "지식A")
    rc, ex = _sync(A, "export")
    assert rc == 0 and ex["export"]["queued"] == 1 and ex["stage"]["staged"] == 1
    rc, ack = _sync(A, "ack")
    assert ack["acked"] == 0 and ack["pending"] == 1                                # 원격 확인 전 = ACK 없음
    _publish(A, "A 지식")
    rc, ack = _sync(A, "ack")
    assert rc == 0 and ack["acked"] == 1 and ack["pending"] == 0                    # push 뒤에만 ACK

    _g("pull", "-q", cwd=B["repo"])
    rc, im = _sync(B, "import")
    assert rc == 0 and im["candidate"] == 1
    assert _titles(B["db"]) == ["지식a"]
    rc, im2 = _sync(B, "import")
    assert im2["seen"] == 0 and _titles(B["db"]) == ["지식a"]                        # 같은 산물 재수신 = 중복 0
    _learn(B, "지식B")
    _sync(B, "export")
    _publish(B, "B 지식")

    _g("pull", "-q", cwd=C["repo"])
    rc, im = _sync(C, "import")
    assert rc == 0 and _titles(C["db"]) == ["지식a", "지식b"]                        # 두 대상 모두 수신

    _g("pull", "-q", cwd=A["repo"])
    rc, im = _sync(A, "import")
    assert _titles(A["db"]).count("지식a") == 1 and "지식b" in _titles(A["db"])       # 자기 지식 중복 0 · B 지식 수신
    c = sqlite3.connect(str(A["db"]))
    st = {t.casefold(): v for t, v in c.execute("SELECT title, status FROM improvements")}
    c.close()
    assert st["지식a"] == "verified" and st["지식b"] == "proposed"                   # 다른 PC 합격 자동 승계 금지 (후보)

    rc, s = _sync(C, "status")
    assert s["approved_remote_set"] and set(s["incoming_targets"]) == {m.target_id(A["repo"]), m.target_id(B["repo"])}
    assert s["last"]["import"]["ok"] is True and s["last"]["import"]["last_success"]


def test_unapproved_remote_refuses_and_no_files_and_status_not_latest(pcs, monkeypatch):
    A = pcs["A"]
    _learn(A, "지식A")
    env = dict(os.environ, ORCH_IMPROVEMENT_DB=str(A["db"]), PYTHONUTF8="1")
    env.pop("ORCH_KNOWLEDGE_REMOTE_URL", None)
    r = subprocess.run([sys.executable, "-X", "utf8", str(SCRIPT), "sync", "export", "--repo", str(A["repo"])],
                       capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    assert r.returncode == 1 and "승인 원격" in r.stdout                              # 승인 원격 없으면 저장소로 옮기지 않음
    assert not (A["repo"] / "knowledge").exists()
    rc, s = _sync(A, "status")
    assert s["last"]["export"]["ok"] is False and s["last"]["export"]["last_success"] is None


def test_import_before_any_receive_is_not_reported_latest(pcs):
    rc, im = _sync(pcs["C"], "import")
    assert rc == 0 and im["imported"] == 0 and "최신 아님" in im["note"]


def test_operational_db_never_staged(pcs):
    A = pcs["A"]
    _learn(A, "지식A")
    _sync(A, "export")
    staged = [p.name for p in (A["repo"] / "knowledge").rglob("*") if p.is_file()]
    assert staged and all(n.endswith(".json") for n in staged)                      # SQLite·WAL·SHM 없음


def test_receive_refused_without_allowed_targets(pcs):
    A, B = pcs["A"], pcs["B"]
    _learn(A, "지식A")
    _sync(A, "export")
    _publish(A, "A 지식")
    _g("pull", "-q", cwd=B["repo"])
    rc, im = _sync(B, "import", allowed=False)
    assert rc == 1 and "승인 대상" in im["refused"] and _titles(B["db"]) == []      # 승인 대상 없으면 수신 안 함


def _orca(repo, rows):
    d = repo / ".claude" / "state"
    d.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(str(d / "orca.db"))
    c.execute("CREATE TABLE problem_solutions (id INTEGER PRIMARY KEY, ts TEXT, session_id TEXT, problem TEXT, category TEXT, "
              "keywords TEXT, approach TEXT, solution TEXT, files_modified TEXT, commands_run TEXT, verified INTEGER, "
              "reusable_score REAL, problem_hash TEXT, hit_count INTEGER, last_hit_ts TEXT)")
    c.executemany("INSERT INTO problem_solutions (session_id, problem, category, approach, solution, files_modified, commands_run, "
                  "verified) VALUES (?,?,?,?,?,?,?,?)", rows)
    c.commit()
    c.close()


def test_13b7_export_ingests_orca_solutions_without_session_or_raw_paths(pcs):
    """2단계: sync export 가 orca.db problem_solutions 를 읽기 전용으로 가져온다 (종전 호출부 0곳) ·
    산물에 세션 ID·명령 원문·사용자 절대 경로가 실리지 않는다 · orca.db 자체는 Git 에 stage 되지 않는다."""
    a = pcs["A"]
    _orca(a["repo"], [("sess-SECRET-1", "빌드 실패 재현", "build", "캐시 삭제", "캐시 폴더 재생성", "src/a.py", "pytest -q", 1),
                      ("sess-SECRET-2", "경로 문제", "path", "x", "C:\\Users\\someone\\x 수정", "C:\\Users\\someone\\x", "", 1)])
    rc, out = _sync(a, "export")
    assert out.get("ingest", {}).get("seen") == 2, out
    arts = list((a["repo"] / "knowledge").rglob("*.json")) + list(Path(str(a["db"])).parent.joinpath("outbox").glob("*.json"))
    blob = "".join(p.read_text(encoding="utf-8") for p in arts)
    assert "sess-SECRET" not in blob and "someone" not in blob and "pytest -q" not in blob
    staged = _g("status", "--porcelain", cwd=a["repo"])
    assert "orca.db" not in staged


def test_13b7_export_without_orca_db_is_skipped_not_error(pcs):
    rc, out = _sync(pcs["B"], "export")
    assert out.get("ingest", {}).get("skipped") == "orca.db 없음"


def test_42bf_import_latest_only_after_remote_check(pcs):
    """42bff423 판정: 원격 확인 없이 import 성공을 latest 로 표시하지 않는다 — 원격에 받지 않은 커밋이 있으면 latest False ·
    last_success 유지 · pull 뒤에는 latest True."""
    A, B = pcs["A"], pcs["B"]
    _learn(A, "지식F")
    _sync(A, "export")
    _publish(A, "A 지식")
    _g("pull", "-q", cwd=B["repo"])
    rc, im = _sync(B, "import")
    assert rc == 0 and im["latest"] is True
    first = _sync(B, "status")[1]["last"]["import"]["last_success"]
    (A["repo"] / "README").write_text("y", encoding="utf-8")                 # 원격이 앞서 나감 (B 는 pull 안 함)
    _g("add", "README", cwd=A["repo"])
    _g("commit", "-qm", "ahead", cwd=A["repo"])
    _g("push", "-q", "origin", "main", cwd=A["repo"])
    rc, im = _sync(B, "import")
    assert im["latest"] is False and "pull 필요" in im["latest_why"]
    assert _sync(B, "status")[1]["last"]["import"]["last_success"] == first


def test_72fb_freshness_requires_approved_remote_and_real_default_branch(pcs, monkeypatch):
    """72fb626b 판정: 승인 원격 URL 불일치 = latest False · 원격 기본 브랜치는 ls-remote 로 확인(로컬 브랜치 추정 X) ·
    다른 브랜치에 있어도 원격 기본 브랜치 기준."""
    B = pcs["B"]
    monkeypatch.setenv("ORCH_KNOWLEDGE_REMOTE_URL", str(B["remote"]))
    assert m._remote_fresh(B["repo"]) == (True, "")
    monkeypatch.setenv("ORCH_KNOWLEDGE_REMOTE_URL", str(B["remote"]) + "-other")
    ok, why = m._remote_fresh(B["repo"])
    assert ok is False and "승인 원격" in why
    monkeypatch.setenv("ORCH_KNOWLEDGE_REMOTE_URL", str(B["remote"]))
    _g("checkout", "-q", "-b", "side", cwd=B["repo"])                  # 로컬 브랜치를 바꿔도 원격 기본 브랜치(main) 기준
    assert m._remote_fresh(B["repo"])[0] is True
    _g("remote", "add", "up2", str(B["remote"]), cwd=B["repo"])
    ok, why = m._remote_fresh(B["repo"], remote="nope")
    assert ok is False


def test_72fb_import_rejection_is_not_latest(pcs, tmp_path):
    """수신 거부·충돌이 있으면 import 성공이어도 latest False (일부만 받은 것은 최신 아님)."""
    A, B = pcs["A"], pcs["B"]
    _learn(A, "지식R")
    _sync(A, "export")
    bad = A["repo"] / "knowledge" / "incoming"
    tgt = next(p for p in bad.iterdir() if p.is_dir())
    (tgt / "broken.json").write_text("{not json", encoding="utf-8")
    _publish(A, "A 지식 + 손상 파일")
    _g("pull", "-q", cwd=B["repo"])
    rc, im = _sync(B, "import")
    assert im.get("rejected", 0) >= 1 and im["latest"] is False and "거부" in im["latest_why"]


def test_72fb_verified_solution_artifact_flows_and_sensitive_blocked(pcs, monkeypatch):
    """72fb626b 판정: 검증된 정상 해결책이 실제 산물로 생성(queued≥1)되고 타 PC 가 받는다 · 사용자 경로 든 해결책은 차단."""
    A, B = pcs["A"], pcs["B"]
    kit_sha = _g("rev-parse", "HEAD", cwd=Path(__file__).resolve().parents[3])
    good = ("빌드 캐시 손상", "build", "캐시 재생성", f"캐시 폴더 재생성 커밋 {kit_sha}", "src/a.py", "pytest -q tests/test_a.py")
    bad = ("경로 문제", "path", "x", f"C:\\Users\\someone\\x 수정 {kit_sha}", "src/b.py", "pytest -q tests/test_b.py")
    _orca(A["repo"], [("sess-A1", *good[:4], good[4], good[5], 1), ("sess-A2", *bad[:4], bad[4], bad[5], 1)])
    cm = m._tier_mod()
    fps = {cm.content_fingerprint(s[3], s[4], s[5]) for s in (good, bad)}
    monkeypatch.setattr(cm, "experience_outcomes", lambda eid, path=None: [
        {"fingerprint": fp, "result": "success", "session_id": "sess-OTHER", "evidence": f"재사용 성공 {kit_sha}"} for fp in fps])
    (A["repo"] / ".ai-collab").mkdir(exist_ok=True)                     # 8785: 검증 = 독립 검토자 승인 커밋에 묶인 해결책만
    (A["repo"] / ".ai-collab" / "state.json").write_text(json.dumps({
        "review_items_done": {"k8785": {"rid": "R1"}},
        "review_approvals": [{"rid": "R1", "key": "k8785", "evidence_sha": kit_sha.lower(), "gen": 0}]}), encoding="utf-8")
    monkeypatch.setenv("ORCH_IMPROVEMENT_DB", str(A["db"]))
    monkeypatch.setenv("ORCH_KNOWLEDGE_REMOTE_URL", str(A["remote"]))
    assert m._sync_cli("export", A["repo"]) == 0
    st = json.loads(m.sync_status_path().read_text(encoding="utf-8"))["export"]["result"]
    assert st["ingest"]["verified"] == 2 and st["export"]["queued"] >= 1 and st["export"]["blocked"] >= 1
    arts = "".join(p.read_text(encoding="utf-8") for p in (A["repo"] / "knowledge").rglob("*.json"))
    assert "빌드 캐시 손상" in arts and "someone" not in arts
    _publish(A, "A 해결책")
    _g("pull", "-q", cwd=B["repo"])
    rc, im = _sync(B, "import")
    assert rc == 0 and im["candidate"] >= 1 and "빌드 캐시 손상" in _titles(B["db"])


def test_72fb_ingest_error_is_top_level_failure(pcs):
    """orca.db 가져오기 실패가 중첩 오류로만 남아 전체 성공·last_success 로 오인되지 않는다."""
    A = pcs["A"]
    d = A["repo"] / ".claude" / "state"
    d.mkdir(parents=True, exist_ok=True)
    (d / "orca.db").write_bytes(b"not a sqlite database" * 10)
    rc, out = _sync(A, "export")
    assert rc == 1 and "orca.db 가져오기 실패" in out.get("error", "")
    s = _sync(A, "status")[1]["last"]["export"]
    assert s["ok"] is False and s["latest"] is False


def test_331d_fetch_then_remote_moves_is_not_latest(pcs, monkeypatch):
    """331d576a-11: fetch 직후 다른 PC 가 push (경합) — ls-remote 원격 HEAD SHA ≠ 추적 ref SHA 면 latest False.
    실제 경합 재현: fetch 는 그대로 두고, fetch 가 끝난 뒤 A 가 push 하도록 subprocess.run 의 fetch 직후에 끼워 넣는다."""
    # 12-14 02e1: fetch·ls-remote 는 runner.run_tree(시간 초과 시 프로세스 트리째 종료) 경유 — 경합 주입도 그 지점에
    import runner
    A, B = pcs["A"], pcs["B"]
    monkeypatch.setenv("ORCH_KNOWLEDGE_REMOTE_URL", str(B["remote"]))
    assert m._remote_fresh(B["repo"]) == (True, "")
    real = runner.run_tree

    def run(args, *a, **k):
        r = real(args, *a, **k)
        if "fetch" in args and str(B["repo"]) in args:                  # B 의 fetch 가 끝난 순간 A 가 새 커밋 push
            (Path(A["repo"]) / "race.txt").write_text("x", encoding="utf-8")
            _g("add", "race.txt", cwd=A["repo"])
            _g("commit", "-q", "-m", "race", cwd=A["repo"])
            _g("push", "-q", "origin", "main", cwd=A["repo"])
        return r
    monkeypatch.setattr(runner, "run_tree", run)
    ok, why = m._remote_fresh(B["repo"])
    assert ok is False and "조회 뒤 원격 변경" in why
