"""R375 bde0fe4e E3: 격리 게이트 결과 게시(정본 복사)가 이벤트로 남는다 — .claude/logs/gate-reuse.log 에 gate-published ·
event_id = 트리 12자 + 결과 내용 sha256 12자 (같은 결과 = 같은 ID · 재게시 중복 판별) · 게시 거부(트리 다름)는 이벤트 없음 ·
로그 쓰기 실패는 게시를 막지 않는다."""
import hashlib
import importlib.util
import json
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]


def _mod():
    spec = importlib.util.spec_from_file_location("_gi_bde0", SCRIPTS / "gate-isolated.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _events(repo):
    p = repo / ".claude" / "logs" / "gate-reuse.log"
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if '"gate-published"' in l]


def _res(tmp_path, body):
    f = tmp_path / "res.json"
    f.write_text(json.dumps(body), encoding="utf-8")
    return f


def test_publish_records_event_with_stable_id(tmp_path, monkeypatch):
    gi = _mod()
    tree = "a" * 40
    monkeypatch.setattr(gi, "_git", lambda repo, *a: tree)
    f = _res(tmp_path, {"status": "pass", "tree": tree})
    assert gi._publish_locked(tmp_path, tree, f) is True
    assert gi._publish_locked(tmp_path, tree, f) is True
    ev = _events(tmp_path)
    want = tree[:12] + ":" + hashlib.sha256(f.read_bytes()).hexdigest()[:12]
    assert [e["event_id"] for e in ev] == [want, want]          # 같은 결과 재게시 = 같은 ID (소비자가 1회만 처리)
    assert ev[0]["status"] == "pass" and ev[0]["tree"] == tree[:12]
    f2 = _res(tmp_path, {"status": "pass", "tree": tree, "n": 2})
    gi._publish_locked(tmp_path, tree, f2)
    assert _events(tmp_path)[-1]["event_id"] != want            # 다른 결과 = 다른 ID


def test_rejected_publish_has_no_event(tmp_path, monkeypatch):
    gi = _mod()
    monkeypatch.setattr(gi, "_git", lambda repo, *a: "b" * 40)
    f = _res(tmp_path, {"status": "pass"})
    assert gi._publish_locked(tmp_path, "a" * 40, f) is False
    assert _events(tmp_path) == []


def test_log_failure_does_not_block_publish(tmp_path, monkeypatch):
    gi = _mod()
    tree = "c" * 40
    monkeypatch.setattr(gi, "_git", lambda repo, *a: tree)
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "logs").write_text("not a dir", encoding="utf-8")   # 로그 폴더 자리에 파일 → 쓰기 실패
    f = _res(tmp_path, {"status": "pass"})
    assert gi._publish_locked(tmp_path, tree, f) is True
    assert (tmp_path / gi.GATE_REL).exists()
