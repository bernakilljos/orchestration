"""12-30 R803: Claude Code 는 폴더형 스킬(이름/SKILL.md)만 인식한다 — 동기화가 폴더형을 옮기는가 · 만든 스킬이 형식에 맞는가."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_r351_sync_protect_local_edit import ROOT, _git, _repo, _sync  # noqa: E402

HEADS = sorted(ROOT.glob("plugins/*/skills/*/SKILL.md"))


def _skill(r, text="---\nname: s1\ndescription: d\n---\n본문\n"):
    d = r / "plugins/p1/skills/s1"
    (d / "references").mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(text, encoding="utf-8")
    (d / "references/a.txt").write_text("참고\n", encoding="utf-8")
    return r / ".claude/skills/s1"


def test_folder_skill_is_copied_with_its_files(tmp_path):
    r = _repo(tmp_path)
    dst = _skill(r)
    rc, out = _sync(r)
    assert rc == 0 and (dst / "SKILL.md").is_file() and (dst / "references/a.txt").read_text(encoding="utf-8") == "참고\n", out
    assert "copied/changed: 0" in _sync(r)[1]                       # 두 번째는 할 일이 없다


def test_folder_without_head_is_not_a_skill(tmp_path):
    r = _repo(tmp_path)
    (r / "plugins/p1/skills/notes").mkdir(parents=True)
    (r / "plugins/p1/skills/notes/x.md").write_text("글\n", encoding="utf-8")
    assert _sync(r)[0] == 0 and not (r / ".claude/skills/notes").exists()


def test_uncommitted_edit_of_a_folder_skill_is_kept(tmp_path):
    r = _repo(tmp_path)
    dst = _skill(r)
    _sync(r)
    (dst / "SKILL.md").write_text("직접 고침\n", encoding="utf-8")
    _skill(r, "---\nname: s1\ndescription: 새 판\n---\n")
    rc, out = _sync(r)
    assert rc == 2 and (dst / "SKILL.md").read_text(encoding="utf-8") == "직접 고침\n", out
    _git(r, "add", "-A")
    _git(r, "commit", "-qm", "x")
    assert _sync(r)[0] == 0 and "새 판" in (dst / "SKILL.md").read_text(encoding="utf-8")


def test_removed_source_is_an_orphan_but_foreign_skill_is_not(tmp_path):
    r = _repo(tmp_path)
    _skill(r)
    other = r / ".claude/skills/other"
    other.mkdir(parents=True)
    (other / "SKILL.md").write_text("따로 설치\n", encoding="utf-8")
    assert _sync(r)[0] == 0
    shutil.move(r / "plugins/p1/skills/s1", tmp_path / "gone")
    rc, out = _sync(r)
    assert rc == 2 and "s1" in out and "other" not in out


@pytest.mark.parametrize("head", HEADS, ids=lambda p: p.parent.name)
def test_skill_is_well_formed_and_points_to_a_real_body(head):
    t = head.read_text(encoding="utf-8")
    m = re.match(r"---\nname: ([a-z0-9-]{1,64})\ndescription: (.{20,1024})\n---\n", t)
    assert m and m[1] == head.parent.name
    assert (ROOT / re.search(r"정본: `([^`]+)`", t)[1]).is_file() and len(t) < 1500      # 본문을 옮겨 적지 않는다
    assert not (ROOT / ".claude/commands" / f"{m[1]}.md").exists()
    assert (ROOT / ".claude/skills" / m[1] / "SKILL.md").read_bytes() == head.read_bytes()


@pytest.mark.parametrize("head", HEADS, ids=lambda p: p.parent.name)
def test_body_has_a_plugin_source(head):
    """12-31: 본문이 .claude 에만 있으면 플러그인 원본만으로 동기화한 곳에서 스킬이 없는 파일을 가리킨다."""
    body = re.search(r"정본: `([^`]+)`", head.read_text(encoding="utf-8"))[1]
    src = list(ROOT.glob(f"plugins/*/skills/{Path(body).name}")) if body.startswith(".claude/") else [ROOT / body]
    assert src and src[0].read_bytes() == (ROOT / body).read_bytes()


def test_there_are_folder_skills():
    assert len(HEADS) >= 5


# 12-30 R803 2단계: 폴더형으로 내놓기로 한 기존 스킬 (이름 → 원본 플러그인) — 빠지거나 다른 플러그인으로 옮겨지면 실패
EXPECTED = {"pdf-design-system": "design_pdf", "llm-as-judge": "eval_quality", "haiku-validator": "review_qa",
            "auto-detail": "design_ppt", "ag-grid-recommend": "exec_orch", "vscode-java-lsp-fix": "exec_orch"}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_chosen_skill_has_a_folder_head(name):
    assert (ROOT / "plugins" / EXPECTED[name] / "skills" / name / "SKILL.md").is_file()
    assert (ROOT / ".claude/skills" / name / "SKILL.md").is_file()


def test_creator_makes_the_recognised_form():
    t = (ROOT / ".claude/skills/skill-19-skill-creator.md").read_text(encoding="utf-8")
    assert "skills/{이름}/SKILL.md" in t and "Loading Order에 새" not in t and ".claude/skills/skill-{" not in t


def test_token_audit_sees_folder_skills():
    """크기 감사(R4 «CLAUDE.md/SKILL.md»)가 평면 파일만 세어 실제로 읽히는 폴더형 SKILL.md 를 빠뜨렸다 (task-observer 524줄이 목록에 없었음)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("audit_tokens_r803", ROOT / ".claude/scripts/audit-tokens.py")
    at = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = at          # dataclass 가 모듈을 이름으로 찾는다
    spec.loader.exec_module(at)
    found = {p.relative_to(ROOT).as_posix() for p in at.discover_skills()}
    want = {h.relative_to(ROOT).as_posix() for h in HEADS} | {f".claude/skills/{h.parent.name}/SKILL.md" for h in HEADS}
    assert want <= found and ".claude/skills/route_dispatch.md" in found      # 폴더형을 더하고 평면은 그대로
