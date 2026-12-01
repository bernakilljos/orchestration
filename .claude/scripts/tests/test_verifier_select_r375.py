"""R375 개선 7 (2026-12-01): 변경 파일 유형 → 기존 검증기(verify-*.py) 자동 선택 · 코드는 회귀 게이트 담당이라 제외."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import verifier_registry as vr  # noqa: E402


def test_selects_by_type_and_skips_code():
    res = vr.select_verifiers(["docs/a.docx", "plugins/x/plugin.json", "docs/guide.md", "src/a.py", "pic.png", "w.bin"])
    by = {p["file"]: p for p in res["plan"]}
    assert by["docs/a.docx"]["type"] == "문서(docx)" and any("verify-docx-structure.py" in c for c in by["docs/a.docx"]["cmds"])
    assert by["plugins/x/plugin.json"]["type"] == "플러그인 설정"                    # 구체 규칙 우선
    assert any("verify-teaching-doc-sections.py" in c for c in by["docs/guide.md"]["cmds"])
    assert "src/a.py" not in by and res["unknown"] == ["w.bin"]


def test_missing_script_is_reported_not_silently_dropped(tmp_path):
    (tmp_path / "verify-image-fit.py").write_text("", encoding="utf-8")
    res = vr.select_verifiers(["a.png"], scripts_dir=tmp_path)
    assert res["plan"][0]["cmds"] == ["verify-image-fit.py a.png"] and res["missing"] == ["verify-image-whitespace.py"]
