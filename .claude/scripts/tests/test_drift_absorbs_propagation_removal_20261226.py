"""설계 검증 33차 #6: 전파가 키트 전용 규칙 사본을 지우면 대상 상태줄 DRIFT 가 «rule 삭제» 를 계속 경고했다 →
merge-to-target 이 kit-merge-removed.json 에 남긴 삭제는 drift-detect 가 승인된 변경으로 흡수 · 그 밖의 삭제는 그대로 드러남.
환경 변수 DRIFT_PATH 로 옛 판 지정 (역검증)."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DRIFT = os.environ.get("DRIFT_PATH") or str(ROOT / ".claude" / "scripts" / "drift-detect.py")


def _load(monkeypatch, proj):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(proj))
    spec = importlib.util.spec_from_file_location("drift_t", DRIFT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_removed_by_propagation_absorbed_other_removal_shown(tmp_path, monkeypatch):
    rules = tmp_path / ".claude" / "rules"
    rules.mkdir(parents=True)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    for n in ("keep.md", "kitonly.md", "mine.md"):
        (rules / n).write_text(n, encoding="utf-8")
    m = _load(monkeypatch, tmp_path)
    base = m._scan()
    man = {".claude/rules/keep.md": hashlib.md5(b"keep.md").hexdigest()}
    (st / "kit-merge-manifest.json").write_text(json.dumps(man), encoding="utf-8")
    (rules / "kitonly.md").unlink()                                      # 전파가 지움 (목록에 남김)
    (st / "kit-merge-removed.json").write_text(json.dumps([".claude/rules/kitonly.md"]), encoding="utf-8")
    cur = m._scan()
    assert m.diff(cur, m._with_kit_propagation(cur, base))["rule"]["total"] == 0
    (rules / "mine.md").unlink()                                         # 전파와 무관한 삭제 = 드러나야 함
    cur = m._scan()
    assert m.diff(cur, m._with_kit_propagation(cur, base))["rule"]["total"] == 1
