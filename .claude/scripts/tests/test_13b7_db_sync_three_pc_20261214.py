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
