"""12-25 결함 점검 #4: next-actions.md 의 «## 수동 작업 지시» 머리줄이 25번 반복 (parse 가 첫 번째만 지움).
정본 = auto-save-next-actions.parse · render. ASNA_PATH 로 옛 판 역검증."""
import importlib.util
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(os.environ.get("ASNA_PATH") or ROOT / ".claude" / "scripts" / "auto-save-next-actions.py")


def _m():
    spec = importlib.util.spec_from_file_location("_asna_hdr", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_repeated_headers_collapse_to_one_and_items_kept():
    m = _m()
    t = "## 수동 작업 지시 (x)\n\n- 하나\n\n## 수동 작업 지시 (x)\n\n- 둘\n<!-- AUTO:goals BEGIN -->\n본문\n<!-- AUTO:goals END -->\n"
    out = m.render(*m.parse(t))
    assert out.count("## 수동 작업 지시") == 1, out
    assert "- 하나" in out and "- 둘" in out and "본문" in out


def test_render_parse_is_stable():
    m = _m()
    t = m.render("- a\n- b", {"goals": "g"})
    assert m.render(*m.parse(t)) == t
