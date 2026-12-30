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


def test_document_checks_use_the_file_they_are_given(tmp_path):
    """받은 파일 대신 docs/ 를 보고, Word 가 만든 잠금 파일(~$…)이 있으면 죽던 것 · 없는 그림 파일을 통과로 끝내던 것."""
    import subprocess
    import sys

    import pytest
    docx = pytest.importorskip("docx")
    pytest.importorskip("PIL")
    scripts = Path(__file__).resolve().parents[1]

    def rc(tool, *args):
        return subprocess.run([sys.executable, "-X", "utf8", str(scripts / tool), *map(str, args)], capture_output=True, timeout=60).returncode
    good, bad = docx.Document(), docx.Document()
    good.add_paragraph("본문")
    for _ in range(6):
        bad.add_paragraph()
    good.save(str(tmp_path / "good.docx"))
    bad.save(str(tmp_path / "bad.docx"))
    s = "verify-docx-structure.py"
    assert (rc(s, tmp_path / "good.docx"), rc(s, tmp_path / "bad.docx"), rc(s, tmp_path / "없음.docx")) == (0, 2, 1)
    w = "verify-image-whitespace.py"
    assert rc(w, tmp_path / "없음.png") == 2
    from PIL import Image
    pytest.importorskip("numpy")
    Image.new("RGB", (100, 100), (255, 255, 255)).save(tmp_path / "blank.jpg")
    (tmp_path / "broken.png").write_bytes(b"not a png")
    (tmp_path / "그림").mkdir()
    (tmp_path / "그림" / "a.jpg").write_bytes(b"not a jpg")
    (tmp_path / "a.webp").write_bytes(b"x")
    assert (rc(w, tmp_path / "그림"), rc(w, tmp_path / "a.webp"), rc(w, tmp_path / "없는폴더")) == (2, 2, 2)
    assert rc(w, tmp_path / "blank.jpg") == 1 and rc(w, tmp_path / "broken.png") == 2      # 못 연 그림을 «모두 통과» 로 세던 것


def test_word_lock_files_are_not_opened(tmp_path):
    import shutil
    import subprocess
    import sys

    import pytest
    docx = pytest.importorskip("docx")
    d = tmp_path / ".claude" / "scripts"
    d.mkdir(parents=True)
    (tmp_path / "docs").mkdir()
    shutil.copy(Path(__file__).resolve().parents[1] / "verify-docx-structure.py", d)
    doc = docx.Document()
    doc.add_paragraph("본문")
    doc.save(str(tmp_path / "docs" / "a.docx"))
    (tmp_path / "docs" / "~$a.docx").write_bytes(b"lock")
    assert subprocess.run([sys.executable, "-X", "utf8", str(d / "verify-docx-structure.py")], capture_output=True, timeout=60).returncode == 0
