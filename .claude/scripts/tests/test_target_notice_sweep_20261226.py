"""32차 W4: target-scope-notice-* 표식은 세션마다 쌓였다 — 새 표식을 만들 때 7일 지난 것만 정리 (최근 것은 둠).
환경 변수 BKFE_PATH 로 옛 판 지정 (역검증)."""
import importlib.util
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MOD = Path(os.environ.get("BKFE_PATH") or ROOT / ".claude" / "hooks" / "tool" / "block_kit_file_edit.py")


class _Ctx:
    def __init__(self, sid):
        self.payload = {"session_id": sid}


def test_old_notices_swept_recent_kept(tmp_path, monkeypatch):
    sys.path[:0] = [str(ROOT / ".claude" / "hooks" / "prompt"), str(ROOT / ".claude" / "hooks" / "tool")]
    spec = importlib.util.spec_from_file_location("bkfe_w4", MOD)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "REPO", str(tmp_path))
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    old, recent = st / "target-scope-notice-unknown-oldsid", st / "target-scope-notice-unknown-recentsid"
    old.write_text("1", encoding="utf-8")
    recent.write_text("1", encoding="utf-8")
    t = time.time() - 8 * 86400
    os.utime(old, (t, t))
    assert m._once(_Ctx("newsid"), "unknown") is True
    names = sorted(p.name for p in st.glob("target-scope-notice-*"))
    assert names == ["target-scope-notice-unknown-newsid", "target-scope-notice-unknown-recentsid"]
