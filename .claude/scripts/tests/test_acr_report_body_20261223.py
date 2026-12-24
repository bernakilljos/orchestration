"""ai-collab-report report-body (12-23) — 보고서 끝에 절만 덧붙였을 때 head·상태 그대로 state report_blob 만 갱신.
재발 [확인]: 자동 선택 head 가 등록 head 와 달라지면(tip 이동·곁가지) report 는 재생성으로 가고 --head <등록 head> 는
«자동 선택보다 최신 아님» 으로 거부 → 07eb16a9·08e85b61 두 번 state.json 손 수정. 임시 폴더 · 실제 state·git 미사용."""
import importlib.util
import os
from pathlib import Path

SRC = Path(os.environ.get("ORCH_TEST_ACR_SRC") or Path(__file__).resolve().parents[1] / "ai-collab-report.py")


def _mod(tmp_path, monkeypatch, auto_head="c2-newer"):
    spec = importlib.util.spec_from_file_location("acr_body", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    collab = tmp_path / ".ai-collab"
    (collab / "reports").mkdir(parents=True)
    (collab / "reports" / "R999.md").write_text("# R999\n\n본문\n\n### 새 절\n", encoding="utf-8")
    ent = {"head_commit": "h1-registered", "range_tip": "h1-registered", "base_commit": "b0", "status": "PARTIAL",
           "items_sig": "sig-old", "report_blob": "blob-old", "reviewed": True, "report_pushed_at": "x",
           "reported_at": "2026-12-23T00:00:00+00:00"}
    st = {"requests": {"R999": dict(ent)}}
    saved, signals, gen = [], [], []
    monkeypatch.setattr(m, "COLLAB", collab)
    monkeypatch.setattr(m, "_load", lambda path, default: {"requests": [{"id": "R999", "status": "in_progress", "verification": "PARTIAL"}]})
    monkeypatch.setattr(m, "_work_head", lambda: "tip-moved")
    monkeypatch.setattr(m, "_state", lambda: st)
    monkeypatch.setattr(m, "_save_state", lambda s: saved.append(dict(s["requests"]["R999"])))
    monkeypatch.setattr(m, "_commits_for", lambda rid, base, tip: [(auto_head, "R999 후속")])
    monkeypatch.setattr(m, "_closure_signal", lambda rid, blob: signals.append(blob))

    def fake_git(*a, **kw):
        if a[0] == "hash-object":
            return "blob-new"
        if a[0] == "cat-file":
            return "commit"
        return ""
    monkeypatch.setattr(m, "_git", fake_git)
    return m, st, saved, signals


def test_report_body_refreshes_blob_only(tmp_path, monkeypatch):
    m, st, saved, signals = _mod(tmp_path, monkeypatch)
    rc = m.main(["report-body", "R999"])
    assert rc == 0
    e = st["requests"]["R999"]
    assert e["report_blob"] == "blob-new" and e["reviewed"] is False and "report_pushed_at" not in e
    assert e["head_commit"] == "h1-registered" and e["status"] == "PARTIAL" and e["items_sig"] == "sig-old"   # 재생성 X
    assert e["reported_at"] == "2026-12-23T00:00:00+00:00" and e.get("report_body_updated_at")
    assert signals == ["blob-new"] and len(saved) == 1


def test_report_body_unchanged_blob_is_noop(tmp_path, monkeypatch):
    m, st, saved, signals = _mod(tmp_path, monkeypatch)
    st["requests"]["R999"]["report_blob"] = "blob-new"
    assert m.main(["report-body", "R999"]) == 0
    assert saved == [] and signals == []


def test_report_body_requires_registered_report(tmp_path, monkeypatch):
    m, st, saved, signals = _mod(tmp_path, monkeypatch)
    st["requests"]["R999"].pop("head_commit")
    assert m.main(["report-body", "R999"]) == 2 and saved == []


def test_head_override_of_registered_head_still_rejected(tmp_path, monkeypatch):
    """기존 계약 유지: --head 규칙(자동 선택보다 최신만)은 그대로 — report-body 는 별도 경로."""
    m, st, saved, signals = _mod(tmp_path, monkeypatch)
    rc = m.main(["report", "R999", "--head", "h1-registered", "--reason", "등록 head 유지 근거 문장"])
    assert rc == 2 and saved == []
