"""post-R375 — 요청 번호 충돌 방지 (로컬 원장 번호 ∪ 협업 번호) 시험. 모두 임시 폴더 · 운영 원장 미접촉.

막는 사고: 로컬 _next_id 가 .ai-collab 번호를 몰라 같은 번호(R369·R371·R375 등)를 다른 일에 부여.
"""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LEDGER_PY = ROOT / ".claude" / "scripts" / "request-ledger.py"
REPORT_PY = ROOT / ".claude" / "scripts" / "ai-collab-report.py"


def _env(tmp_path):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp_path), "PYTHONUTF8": "1"}
    env.pop("ORCA_TEST_MODE", None)
    return env


def _run(script, tmp_path, *args):
    return subprocess.run([sys.executable, "-X", "utf8", str(script), *args], env=_env(tmp_path),
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)


def _ledger_path(tmp_path):
    return tmp_path / ".claude" / "state" / "request-ledger.json"


def _write_ledger(tmp_path, reqs):
    p = _ledger_path(tmp_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"session_id": "s", "created_at": "t", "requests": reqs}, ensure_ascii=False), encoding="utf-8")


def _rows(tmp_path):
    return json.loads(_ledger_path(tmp_path).read_text(encoding="utf-8"))["requests"]


def _row(i, **extra):
    return {"id": f"R{i}", "desc": f"요청 {i}", "status": "completed", "ts": "2026-12-01T00:00:00",
            "evidence": "e", "verification": "PASS", **extra}


def _collab(tmp_path):
    d = tmp_path / ".ai-collab"
    (d / "requests").mkdir(parents=True, exist_ok=True)
    return d


def test_union_max_with_collab_files(tmp_path):
    _write_ledger(tmp_path, [_row(1), _row(2)])
    d = _collab(tmp_path)
    (d / "requests" / "R50.md").write_text('---\nrequest_id: "R50"\n---\n', encoding="utf-8")
    (d / "requests" / "memo.md").write_text('---\nrequest_id: "R60"\n---\n', encoding="utf-8")   # 파일명이 달라도 머리 request_id
    (d / "state.json").write_text(json.dumps({"requests": {"R70": {}, "L001": {}}}), encoding="utf-8")
    r = _run(LEDGER_PY, tmp_path, "add", "새 지시")
    assert r.returncode == 0, r.stderr
    last = _rows(tmp_path)[-1]
    assert last["id"] == "R71"
    assert last["reservation"]["collab_max"] == 70 and last["reservation"]["unknown"] == []
    assert "state.json" in last["reservation"]["sources_checked"] and last["reservation"]["at"]


def test_local_max_wins_when_larger(tmp_path):
    _write_ledger(tmp_path, [_row(1), _row(90)])
    (_collab(tmp_path) / "state.json").write_text(json.dumps({"requests": {"R5": {}}}), encoding="utf-8")
    assert _run(LEDGER_PY, tmp_path, "add", "x").returncode == 0
    assert _rows(tmp_path)[-1]["id"] == "R91"


def test_unknown_when_state_json_unreadable(tmp_path):
    _write_ledger(tmp_path, [_row(1)])
    (_collab(tmp_path) / "state.json").write_text("{깨진 json", encoding="utf-8")
    r = _run(LEDGER_PY, tmp_path, "add", "조회 실패 시험")
    assert r.returncode == 0, r.stderr
    last = _rows(tmp_path)[-1]
    assert last["id"] == "R2"                       # 모르는 값을 추측으로 채우지 않음 (로컬 기준)
    assert any(u.startswith("state.json") for u in last["reservation"]["unknown"])
    assert "UNKNOWN" in r.stdout                    # 조용히 넘어가지 않고 알림


def test_no_collab_dir_is_not_unknown(tmp_path):
    _write_ledger(tmp_path, [_row(3)])
    assert _run(LEDGER_PY, tmp_path, "add", "협업 미사용").returncode == 0
    last = _rows(tmp_path)[-1]
    assert last["id"] == "R4" and last["reservation"]["unknown"] == []


def test_concurrent_add_uniqueness(tmp_path):
    _write_ledger(tmp_path, [_row(1)])
    _collab(tmp_path)
    n = 8
    with ThreadPoolExecutor(max_workers=n) as ex:
        rcs = list(ex.map(lambda i: _run(LEDGER_PY, tmp_path, "add", f"동시 지시 {i}").returncode, range(n)))
    assert rcs == [0] * n
    ids = [r["id"] for r in _rows(tmp_path)]
    assert len(ids) == len(set(ids)) == n + 1


def test_existing_colliding_rows_unchanged(tmp_path):
    a = _row(375, prompt_sha256="a" * 64, desc="로컬 자동 행")
    b = _row(2)
    _write_ledger(tmp_path, [b, a])
    (_collab(tmp_path) / "requests" / "R375.md").write_text('---\nrequest_id: "R375"\n---\n', encoding="utf-8")
    assert _run(LEDGER_PY, tmp_path, "add", "새 지시").returncode == 0
    rows = _rows(tmp_path)
    assert rows[0] == b and rows[1] == a            # 기존 행 한 글자도 안 바뀜 · 자동 재번호 X
    assert rows[2]["id"] == "R376"


def test_add_batch_uses_union_and_is_unique(tmp_path):
    _write_ledger(tmp_path, [_row(1)])
    (_collab(tmp_path) / "state.json").write_text(json.dumps({"requests": {"R40": {}}}), encoding="utf-8")
    assert _run(LEDGER_PY, tmp_path, "add-batch", json.dumps(["가", "나"])).returncode == 0
    assert [r["id"] for r in _rows(tmp_path)] == ["R1", "R41", "R42"]


def test_check_requests_flags_collision(tmp_path):
    _write_ledger(tmp_path, [_row(375, prompt_sha256="b" * 64)])
    d = _collab(tmp_path)
    (d / "requests" / "R375.md").write_text('---\nrequest_id: "R375"\nbase_commit: "deadbeef1"\n---\n본문\n', encoding="utf-8")
    r = _run(REPORT_PY, tmp_path, "check-requests")
    assert r.returncode == 0, r.stderr
    rows = json.loads(r.stdout)
    assert rows[0]["collision"] == "번호 충돌(로컬 자동 행) · 명시 연결 필요"


def test_check_requests_no_flag_when_explicit_link_or_manual_row(tmp_path):
    _write_ledger(tmp_path, [_row(375, prompt_sha256="b" * 64), _row(376),
                             {**_row(9), "desc": "[R375] 명시 연결"}])
    d = _collab(tmp_path)
    (d / "requests" / "R375.md").write_text('---\nrequest_id: "R375"\n---\n', encoding="utf-8")   # 명시 연결 있음
    (d / "requests" / "R376.md").write_text('---\nrequest_id: "R376"\n---\n', encoding="utf-8")   # 자동 행 아님(prompt_sha256 없음)
    rows = {x["request_id"]: x for x in json.loads(_run(REPORT_PY, tmp_path, "check-requests").stdout)}
    assert "collision" not in rows["R375"] and "collision" not in rows["R376"]


def test_status_marks_local_rows_colliding_with_collab(tmp_path, monkeypatch, capsys):
    """② 표시 구분: 같은 번호 협업 요청이 있으면 로컬 자동 행에 «(로컬)» · 저장 키는 그대로."""
    import importlib.util, json as _j
    kit = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location("rl_disp", kit / ".claude" / "scripts" / "request-ledger.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    collab = tmp_path / ".ai-collab"
    (collab / "requests").mkdir(parents=True)
    (collab / "requests" / "R5.md").write_text("request_id: R5\n", encoding="utf-8")
    monkeypatch.setattr(m, "COLLAB_DIR", collab)
    rows = [{"id": "R5", "desc": "프롬프트", "status": "pending", "prompt_sha256": "x"},
            {"id": "R6", "desc": "다른", "status": "pending", "prompt_sha256": "y"}]
    monkeypatch.setattr(m, "_load", lambda: {"requests": rows})
    m.cmd_status()
    out = capsys.readouterr().out
    assert "R5 (로컬):" in out and "R6:" in out and "R6 (로컬)" not in out
    assert rows[0]["id"] == "R5"
