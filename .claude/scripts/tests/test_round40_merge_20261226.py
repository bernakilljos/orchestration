"""40차 설계 검증 #4·#5 — 전파 삭제 기록(kit-merge-removed.json). 옛 판 지정: MTT_SRC."""
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
MTT = Path(os.environ.get("MTT_SRC") or ROOT / ".claude" / "scripts" / "merge-to-target.py")


def _load():
    lib = str(ROOT / ".claude" / "scripts" / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    spec = importlib.util.spec_from_file_location("mtt_round40", MTT)
    m = importlib.util.module_from_spec(spec)
    sys.modules["mtt_round40"] = m
    spec.loader.exec_module(m)
    return m


def _rec(t: Path) -> Path:
    return t / ".claude" / "state" / "kit-merge-removed.json"


def test_round40_record_before_unlink():
    """#4: 사본 삭제(os.unlink) 바로 앞에서 그 경로를 기록한다 — 두 삭제 경로 모두."""
    src = MTT.read_text(encoding="utf-8")
    hits = re.findall(r"_write_removed\(target, \{rel\}\)[^\n]*\n(?:\s*raise _TargetChanged[^\n]*\n)?(?:\s*try:\n)?\s*os\.unlink\(dst\)", src)   # 45차: 기록 실패면 중단 줄 허용 · 47차 M4: 삭제 실패 때 기록 되돌림 try 허용
    assert len(hits) == 2


def test_round40_dict_record_kept(tmp_path):
    """#5: 목록이 아닌 JSON 을 빈 목록으로 덮지 않고 .broken 으로 보존한다."""
    m = _load()
    p = _rec(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"a.md": 1}), encoding="utf-8")
    m._write_removed(tmp_path, {"b.md"})
    kept = json.loads(p.with_name(p.name + ".broken").read_text(encoding="utf-8")) if p.with_name(p.name + ".broken").exists() else None
    assert (kept, json.loads(p.read_text(encoding="utf-8"))) == ({"a.md": 1}, ["b.md"])


def test_round40_second_broken_not_overwritten(tmp_path):
    """#5: 두 번째로 깨져도 첫 보존본(.broken)을 덮지 않는다."""
    m = _load()
    p = _rec(tmp_path)
    p.parent.mkdir(parents=True)
    first = p.with_name(p.name + ".broken")
    first.write_text('["first.md"]', encoding="utf-8")
    p.write_text("{broken", encoding="utf-8")
    m._write_removed(tmp_path, {"c.md"})
    others = [x for x in p.parent.iterdir() if x.name.startswith(p.name + ".broken.")]
    assert (first.read_text(encoding="utf-8"), len(others)) == ('["first.md"]', 1)


def test_round40_unreadable_record_not_overwritten(tmp_path, monkeypatch):
    """#5: 읽기 오류(권한·잠금)를 빈 목록으로 보고 덮어쓰지 않는다."""
    m = _load()
    p = _rec(tmp_path)
    p.parent.mkdir(parents=True)
    p.write_text('["keep.md"]', encoding="utf-8")
    real = Path.read_text

    def _deny(self, *a, **k):
        if self == p:
            raise PermissionError("locked")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", _deny)
    m._write_removed(tmp_path, {"d.md"})
    monkeypatch.setattr(Path, "read_text", real)
    assert p.read_text(encoding="utf-8") == '["keep.md"]'
