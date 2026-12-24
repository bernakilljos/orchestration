"""두 차선 검토 #2 (12-24 · P2): 미검증 wip 커밋은 대상으로 전파하지 않는다 — 고정 커밋이 main 에 포함될 때만.
반례: wip 브랜치 끝 커밋 → 거부 · main 끝 → 허용 · main 참조 없음 → 거부(판정 불가 = 전파 안 함)."""
import importlib.util
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("mtt_p2", ROOT / ".claude" / "scripts" / "merge-to-target.py")
mtt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mtt)


def _g(r, *a):
    return subprocess.run(["git", "-C", str(r), "-c", "user.email=t@example.invalid", "-c", "user.name=t", *a],
                          capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path):
    r = tmp_path / "kit"
    r.mkdir()
    _g(r, "init", "-q", "-b", "main")
    (r / "a.txt").write_text("1", encoding="utf-8")
    _g(r, "add", "a.txt")
    _g(r, "commit", "-qm", "base")
    return r


def test_wip_commit_not_on_main_is_refused(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    main_sha = _g(r, "rev-parse", "HEAD")
    _g(r, "checkout", "-qb", "wip/2026-12-24")
    (r / "a.txt").write_text("2", encoding="utf-8")
    _g(r, "commit", "-qam", "wip")
    wip_sha = _g(r, "rev-parse", "HEAD")
    monkeypatch.setattr(mtt, "KIT", r)
    ok, why = mtt._pin_on_main(wip_sha)
    assert ok is False and "wip" in why
    assert mtt._pin_on_main(main_sha)[0] is True


def test_no_main_ref_is_refused(tmp_path, monkeypatch):
    r = tmp_path / "kit"
    r.mkdir()
    _g(r, "init", "-q", "-b", "dev")
    (r / "a.txt").write_text("1", encoding="utf-8")
    _g(r, "add", "a.txt")
    _g(r, "commit", "-qm", "x")
    monkeypatch.setattr(mtt, "KIT", r)
    ok, why = mtt._pin_on_main(_g(r, "rev-parse", "HEAD"))
    assert ok is False and "판정 불가" in why


def test_run_all_apply_on_wip_leaves_target_unchanged(tmp_path, monkeypatch, capsys):
    """끝까지: wip 에서 `--all --apply` → 종료 3 «보류» · 등록 대상 폴더의 파일 목록·내용 그대로."""
    r = _repo(tmp_path)
    _g(r, "checkout", "-qb", "wip/2026-12-24")
    (r / "a.txt").write_text("wip", encoding="utf-8")
    _g(r, "commit", "-qam", "wip")
    tgt = tmp_path / "target"
    tgt.mkdir()
    (tgt / "keep.txt").write_text("원래", encoding="utf-8")
    st = r / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "merge-targets.txt").write_text(str(tgt) + "\n", encoding="utf-8")
    monkeypatch.setattr(mtt, "KIT", r)
    monkeypatch.delenv(mtt._PIN_ENV, raising=False)
    before = sorted((p.relative_to(tgt).as_posix(), p.read_bytes()) for p in tgt.rglob("*") if p.is_file())
    assert mtt._run_all(["--apply"]) == 3
    assert "보류" in capsys.readouterr().err
    after = sorted((p.relative_to(tgt).as_posix(), p.read_bytes()) for p in tgt.rglob("*") if p.is_file())
    assert after == before
