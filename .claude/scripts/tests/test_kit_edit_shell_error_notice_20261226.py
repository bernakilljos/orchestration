"""12-26 결함 점검 영역3 #7: 키트 파일 보호 훅의 셸 경로가 판정 모듈 예외 때 기록 없이 허용하던 것. 옛 판 지정: BKFE_PATH."""
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HOOK = os.environ.get("BKFE_PATH") or str(ROOT / ".claude" / "hooks" / "tool" / "block_kit_file_edit.py")


def _load(tmp_path, monkeypatch):
    sys.path[:0] = [str(ROOT / ".claude" / "hooks" / "prompt"), str(ROOT / ".claude" / "scripts" / "lib")]
    spec = importlib.util.spec_from_file_location("bkfe_n7", HOOK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    t = tmp_path / "proj"
    (t / ".claude" / "state").mkdir(parents=True)
    (t / ".claude" / "state" / "kit-merge-manifest.json").write_text(json.dumps({".claude/hooks/g.py": "h"}), encoding="utf-8")
    monkeypatch.setattr(m, "REPO", str(t))
    monkeypatch.chdir(t)

    def boom():
        raise ImportError("broken target_scope")
    monkeypatch.setattr(m, "_scope", boom)
    return m


class C:
    def __init__(self, cmd, sid="n7"):
        self.payload = {"tool_name": "Bash", "tool_input": {"command": cmd}, "session_id": sid}


def test_shell_scope_error_notifies_once_and_allows(tmp_path, monkeypatch):
    m = _load(tmp_path, monkeypatch)
    r = m.run(C("echo x > .claude/hooks/g.py"))
    assert r is not None and r.rc == 0, r
    assert "확인 못 함" in json.loads(r.out)["systemMessage"]
    assert m.run(C("echo y > .claude/hooks/g.py")) is None   # 같은 세션 두 번째는 알림 없음


TS = os.environ.get("TS_PATH") or str(ROOT / ".claude" / "scripts" / "lib" / "target_scope.py")


def _load_real(tmp_path, monkeypatch, manifest: bytes):
    """52차 #11·#12: 판정 모듈은 실제 target_scope (옛 판 TS_PATH) · 경로 판정 안쪽에서 생기는 일을 본다."""
    sys.path[:0] = [str(ROOT / ".claude" / "hooks" / "prompt"), str(ROOT / ".claude" / "scripts" / "lib")]
    spec = importlib.util.spec_from_file_location("bkfe_r52", HOOK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    ts_spec = importlib.util.spec_from_file_location("target_scope_r52", TS)
    ts = importlib.util.module_from_spec(ts_spec)
    ts_spec.loader.exec_module(ts)
    t = tmp_path / "proj"
    (t / ".claude" / "state").mkdir(parents=True)
    (t / ".claude" / "hooks").mkdir(parents=True)
    (t / ".claude" / "hooks" / "g.py").write_text("x", encoding="utf-8")
    (t / ".claude" / "state" / "kit-merge-manifest.json").write_bytes(manifest)
    monkeypatch.setattr(m, "REPO", str(t))
    monkeypatch.setattr(m, "_LIB", ts)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(t))
    monkeypatch.chdir(t)
    return m, ts


def test_r52_11_path_decide_exception_is_notified(tmp_path, monkeypatch):
    """52차 #11: shell_verdict 안 경로별 판정 예외를 continue 로 삼켜 allow → 훅도 말없이 허용하던 것."""
    m, ts = _load_real(tmp_path, monkeypatch, json.dumps({".claude/hooks/g.py": "h"}).encode())

    def boom(*_a, **_k):
        raise RuntimeError("x")
    monkeypatch.setattr(ts, "decide", boom)
    r = m.run(C("echo x > .claude/hooks/g.py", sid="r52a"))
    assert r is not None and "확인 못 함 (RuntimeError)" in json.loads(r.out)["systemMessage"]


def test_r52_12_broken_manifest_shell_is_notified(tmp_path, monkeypatch):
    """52차 #12: 전파 기록이 깨졌을 때 Edit 은 «확인 못 함» 을 알리지만 Bash 는 말없이 허용하던 것."""
    m, _ts = _load_real(tmp_path, monkeypatch, b"{broken")
    r = m.run(C("echo x > .claude/hooks/g.py", sid="r52b"))
    assert r is not None and "전파 기록" in json.loads(r.out)["systemMessage"]
