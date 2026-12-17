"""R375 L4 B안(2a30b0d8 · 결정 30798f94) — 관측 → 후보 → ADR → 독립 반증 → 사람 승인 → goal 연결."""
import json
import sqlite3
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))
import improvement_db as idb  # noqa: E402
import platform_api  # noqa: E402
import supervisor  # noqa: E402
import tech_discovery as td  # noqa: E402

SIG = {"kind": "hook_total_ms:pre", "task_type": "Bash", "env": "e:1", "version_sha": "c:2", "previous_version": "c:1", "ratio": 2.0}
GOOD = """# ADR
## Context
관측
## Alternatives
| 대안 | 장점 | 위험 |
|---|---|---|
| 현행 유지 | 변경 0 | 지연 계속 |
| 캐시 | 빠름 | 무효화 |
| 분리 | 격리 | 복잡 |
## Decision
캐시
## Rationale
비용
## Consequences
되돌리기 가능
## 독립 반증
- 작성자: A
- 검토자: B
- 반례와 결과: 무효화 누락 시 실패 — 시험으로 확인
"""


@pytest.fixture
def root(tmp_path, monkeypatch):
    db = tmp_path / "orca.db"
    for m in (td, supervisor, platform_api):
        monkeypatch.setattr(m, "DB", db)
    monkeypatch.setattr(td, "ROOT", tmp_path)
    td._ensure_candidate_schema()
    supervisor.ensure_schema()
    return tmp_path


def _q(root, sql, *a):
    c = sqlite3.connect(str(root / "orca.db"))
    try:
        return c.execute(sql, a).fetchall()
    finally:
        c.close()


def _goals(root):
    return _q(root, "SELECT COUNT(*) FROM goals")[0][0]


def test_same_signal_registers_once_even_when_concurrent(root):
    go, errs = threading.Barrier(6), []

    def one():
        go.wait()
        try:
            td.register_signals([SIG], "improvement_db")
        except Exception as e:  # noqa: BLE001
            errs.append(repr(e))
    ths = [threading.Thread(target=one) for _ in range(6)]
    [t.start() for t in ths]
    [t.join(60) for t in ths]
    assert not errs
    rows = _q(root, "SELECT status, evidence_urls, rationale FROM tech_candidates")
    assert len(rows) == 1 and rows[0][:2] == ("proposed", "[]")           # 내부 근거를 가짜 URL 로 넣지 않음
    assert json.loads(rows[0][2])["signal"]["version_sha"] == "c:2"
    assert _goals(root) == 0                                              # 등록만으로 실행되지 않음


def test_rejected_signal_stays_rejected_but_new_version_is_reconsidered(root):
    cid = td.register_signals([SIG], "improvement_db")["added"][0]["candidate_id"]
    assert platform_api.decide("candidate", cid, "reject", "사람")["ok"]
    again = td.register_signals([SIG], "improvement_db")
    assert again["added"] == [] and again["known"] == [{"candidate_id": cid, "status": "rejected"}]
    assert len(td.register_signals([{**SIG, "version_sha": "c:3"}], "improvement_db")["added"]) == 1


@pytest.mark.parametrize("missing", ["env", "version_sha"])
def test_signal_without_provenance_is_not_a_candidate(root, missing):
    r = td.register_signals([{**SIG, missing: None}], "improvement_db")
    assert r["added"] == [] and len(r["rejected"]) == 1 and _q(root, "SELECT COUNT(*) FROM tech_candidates")[0][0] == 0


def test_approval_needs_finished_adr_then_makes_one_goal(root):
    cid = td.register_signals([SIG], "improvement_db")["added"][0]["candidate_id"]
    r = platform_api.decide("candidate", cid, "approve", "사람")
    assert not r["ok"] and "ADR" in r["reason"]                           # 문서 없음
    d = td.adr_draft(cid)
    p = Path(d["path"])
    assert d["created"] and p.parent == root / "docs" / "adr"
    assert "미작성" in td.approve_candidate(cid, "사람")["reason"]        # 틀만 있음
    assert _goals(root) == 0 and _q(root, "SELECT status FROM tech_candidates") == [("proposed",)]
    p.write_text(GOOD, encoding="utf-8")
    assert td.adr_draft(cid)["created"] is False and p.read_text(encoding="utf-8") == GOOD   # 쓴 문서를 덮지 않음
    assert platform_api.decide("candidate", cid, "approve", "auto")["ok"] is False           # 자동화 식별자 승인 불가
    assert platform_api.decide("candidate", cid, "approve", "사람")["ok"]
    g = _q(root, "SELECT source_ref, description FROM goals")
    assert len(g) == 1 and g[0][0] == f"discovery:{cid}" and "docs/adr/signal-" in g[0][1] and "sha256:" in g[0][1]


@pytest.mark.parametrize("old,new,why", [
    ("| 현행 유지 |", "| 다른 안 |", "현행 유지"),
    ("| 분리 | 격리 | 복잡 |\n", "", "3개"),
    ("- 검토자: B", "- 검토자: a", "독립 반증 아님"),
    ("- 검토자: B", "- 검토자:", "기록 필요"),
    ("## Consequences\n되돌리기 가능\n", "", "Consequences"),
    ("| 캐시 | 빠름 |", "| 캐시 | |", "빈 칸"),
    ("| 캐시 | 빠름 | 무효화 |", "| [A] | 빠름 | 무효화 |", "안내 글자"),
    ("- 작성자: A", "- 작성자: [설계한 주체]", "안내 글자"),
    ("## Decision\n캐시", "## Decision\n[What was chosen]", "안내 글자"),
])
def test_incomplete_adr_is_reported(old, new, why):
    assert td.adr_problems(GOOD) == [] and old in GOOD
    assert any(why in x for x in td.adr_problems(GOOD.replace(old, new)))


def test_architect_template_fits_the_check_only_after_it_is_filled():
    """설계 담당이 쓰는 틀(원본·배포본)은 검사와 같은 칸을 갖되, 안내 글자만으로는 통과하지 못한다."""
    kit = Path(__file__).resolve().parents[3]
    for f in ("plugins/exec_orch/agents/agent-04-architect.md", ".claude/agents/agent-04-architect.md"):
        text = (kit / f).read_text(encoding="utf-8")
        adr = text[text.index("# ADR-NNN"):].split("```")[0]
        bad = td.adr_problems(adr)
        assert bad and not any("절 없음" in b or "3개" in b for b in bad), (f, bad)
    assert td.adr_problems(GOOD.replace("비용\n", "근거는 [측정](https://example.org/x) 과 [1] 참고\n")) == []


def test_external_research_candidate_keeps_old_contract(root):
    c = sqlite3.connect(str(root / "orca.db"))
    cid = c.execute("INSERT INTO tech_candidates (title, rationale, evidence_urls, status, created_at) "
                    "VALUES ('pkg: 1 → 2','r','[\"https://example.org\"]','proposed',1)").lastrowid
    c.commit()
    c.close()
    assert td.adr_draft(cid)["ok"] is False
    assert td.approve_candidate(cid, "사람")["ok"]
    assert "https://example.org" in _q(root, "SELECT description FROM goals")[0][0]


def _log(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def _rows(code, ms, start, n=6, **kw):
    return [{"at": start + i, "cid": f"{code}{i}", "event": "pre", "tool": "Bash", "total_ms": ms + i, "code": code, **kw} for i in range(n)]


def test_cli_slow_version_becomes_one_candidate_and_normal_does_not(root, monkeypatch, capsys):
    """끝에서 끝까지: 로그 → 수집 → 탐지 → 후보. 정상 대조(같은 속도)와 출처 없는 옛 줄은 후보 0."""
    monkeypatch.setenv("ORCH_IMPROVEMENT_DB", str(root / "imp.db"))
    log, t = root / "hook.jsonl", time.time() - 5000
    env, a, b = "e:" + "a" * 12, "c:" + "1" * 12, "c:" + "2" * 12

    def run(*args):
        capsys.readouterr()
        assert idb.main(list(args)) == 0
        return json.loads(capsys.readouterr().out)
    _log(log, _rows(a, 100, t, env=env) + _rows(b, 101, t + 100, env=env))
    assert run("ingest-hooks", "--path", str(log))["added"] == 12
    r = run("regressions", "--register")
    assert r["candidates"] == [] and r["registered"]["added"] == []
    with open(log, "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(x) + "\n" for x in _rows("c:" + "3" * 12, 400, t + 200, env=env) + [
            {"at": t + 300 + i, "cid": f"o{i}", "event": "pre", "tool": "Read", "total_ms": 9000} for i in range(12)]))
    run("ingest-hooks", "--path", str(log))
    assert len(run("regressions")["candidates"]) == 1 and _q(root, "SELECT COUNT(*) FROM tech_candidates")[0][0] == 0   # 조회만 = 등록 안 함
    assert len(run("regressions", "--register")["registered"]["added"]) == 1
    assert len(run("regressions", "--register")["registered"]["known"]) == 1
    assert _q(root, "SELECT COUNT(*) FROM tech_candidates")[0][0] == 1 and _goals(root) == 0


def test_cli_missing_log_is_not_success(root, monkeypatch, capsys):
    monkeypatch.setenv("ORCH_IMPROVEMENT_DB", str(root / "imp.db"))
    assert idb.main(["ingest-hooks", "--path", str(root / "none.jsonl")]) == 1
    assert "기록 없음" in capsys.readouterr().out
