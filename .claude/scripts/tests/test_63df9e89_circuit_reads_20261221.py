"""R375 63df9e89 일부: 실패 회로 상태 파일 — 범위 지문이 없으면 성공 경로 읽기 4회 → 2회 (잠금·재읽기 생략).
결과(차단·탐침·회복·다른 범위 보존)는 종전과 같아야 한다."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import failure_circuit as fc  # noqa: E402


def _state(root, data):
    sp = fc.state_path_for(root)
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps(data), encoding="utf-8")
    return sp


def _count_reads(monkeypatch, sp):
    n = {"v": 0}
    orig = Path.read_text

    def rt(self, *a, **k):
        if Path(self) == sp:
            n["v"] += 1
        return orig(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", rt)
    return n


OK = SimpleNamespace(returncode=0, stdout="", stderr="")


def test_success_with_other_scope_only_reads_twice(tmp_path, monkeypatch):
    other = {"other:x|dll|e": {"action": "circuit_open", "opened_at": 9e12, "count": 3, "opens": 1}}
    sp = _state(tmp_path, other)
    n = _count_reads(monkeypatch, sp)
    r, info = fc.guarded_run("statusline:git-status", lambda: OK, root=tmp_path, log_path=tmp_path / "l.log")
    assert r is OK and info["ok"]
    assert n["v"] == 2                                            # 종전 4회
    assert json.loads(sp.read_text(encoding="utf-8")) == other   # 다른 범위 기록 그대로


def test_own_scope_open_still_blocks(tmp_path):
    import time
    sp = _state(tmp_path, {"statusline:git-status|dll|e": {"action": "circuit_open", "opened_at": time.time(),
                                                            "count": 3, "opens": 1}})
    called = []
    r, info = fc.guarded_run("statusline:git-status", lambda: called.append(1) or OK, root=tmp_path,
                             log_path=tmp_path / "l.log")
    assert r is None and info.get("skipped") and called == []
    assert sp.exists()


def test_own_scope_failure_record_cleared_on_success(tmp_path):
    sp = _state(tmp_path, {"statusline:git-status|dll|e": {"action": "retry", "count": 1, "last_at": 1},
                           "other:x|dll|e": {"action": "retry", "count": 1, "last_at": 1}})
    r, info = fc.guarded_run("statusline:git-status", lambda: OK, root=tmp_path, log_path=tmp_path / "l.log")
    assert info["ok"]
    left = json.loads(sp.read_text(encoding="utf-8"))
    assert list(left) == ["other:x|dll|e"]                        # 자기 범위만 정리 (종전과 같음)


def test_corrupt_state_takes_old_path(tmp_path):
    sp = fc.state_path_for(tmp_path)
    sp.parent.mkdir(parents=True)
    sp.write_text("{깨짐", encoding="utf-8")
    assert fc._scope_clean(sp, "s") is False
    r, info = fc.guarded_run("s", lambda: OK, root=tmp_path, log_path=tmp_path / "l.log")
    assert info["ok"]


def test_scope_prefix_exact(tmp_path):
    sp = _state(tmp_path, {"statusline:git-status-x|dll|e": {}})
    assert fc._scope_clean(sp, "statusline:git-status") is True     # 접두사만 같은 다른 범위 = 깨끗
    sp = _state(tmp_path, {"statusline:git-status|dll|e": {}})
    assert fc._scope_clean(sp, "statusline:git-status") is False
