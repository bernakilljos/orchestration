"""12-14: audit-hardcoded 결과 파일에 시크릿 원문(GitHub PAT 등)이 그대로 기록되던 것 → 앞 4자 + [MASKED] · 일반 항목은 그대로."""
import importlib.util
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]


def _load(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("ah_mask", KIT / ".claude" / "scripts" / "audit-hardcoded.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    return m


def test_secret_matches_are_masked_but_paths_kept(tmp_path, monkeypatch):
    fake_pat = "ghp_" + "A1b2C3d4" * 4 + "Zz9Y"                      # 36자 형식만 맞춘 가짜 값
    (tmp_path / "conf.py").write_text(f'TOKEN = "{fake_pat}"\nP = r"C:\\Users\\someone\\x"\n', encoding="utf-8")
    m = _load(tmp_path, monkeypatch)
    hits, _ = m.scan()
    pats = [h["match"] for h in hits["github_pat"]]
    assert pats and all(fake_pat not in x and x.endswith("[MASKED]") for x in pats)
    assert all(h["match"] for h in hits["users_path_win"])            # 일반 하드코딩 항목은 위치 확인용으로 그대로
