"""R793 Q03 인벤토리 정합 (12-23 실측): 같은 배포 이름(.claude/{commands,skills,agents}/<이름>)으로 가는 plugins/ 원본 사본은 내용이 같아야 한다.
실측: 12-18 f1bf0f35 가 plugins/exec_orch/agents/agent-04-architect.md 만 고쳐 나머지 4 사본(design_ppt·mcp_data·mcp_dev·review_qa)이
04-16 판으로 남음 → sync-plugins.py 는 플러그인 순서대로 같은 이름을 덮어써 `--dry` 에서 예전 사본 4개가 배포본(12-18 판)을 덮을 예정이었다.
대상 원본 위치 = 환경 변수 R793_PLUGINS_ROOT (역검증: HEAD 판을 풀어 넣으면 실패해야 함)."""
import hashlib
import importlib.util
import os
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]


def _sync():
    spec = importlib.util.spec_from_file_location("sync_plugins_r793", KIT / ".claude" / "scripts" / "sync-plugins.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _groups(root: Path):
    m = _sync()
    out = {}
    for sub in ("commands", "skills", "agents"):
        for base in sorted(root.glob(f"*/{sub}")):
            for p in m._files(base, sub):              # 폴더형 스킬(이름/SKILL.md)까지 동기화가 옮기는 파일 그대로
                name, plug = p.relative_to(base).as_posix(), base.parent.name
                if name.lower() == "readme.md":
                    continue
                target = m.RENAME_MAP.get(f"{plug}/{sub}/{name}", name)
                out.setdefault((sub, target), {}).setdefault(hashlib.sha1(p.read_bytes()).hexdigest(), []).append(plug)
    return out


def test_same_deploy_name_copies_are_identical():
    root = Path(os.environ.get("R793_PLUGINS_ROOT") or KIT / "plugins")
    groups = _groups(root)
    assert len(groups) > 50, "원본 수집이 비었음 (경로 확인)"
    bad = {f"{s}/{t}": sorted(v.values()) for (s, t), v in groups.items() if len(v) > 1}
    assert not bad, f"같은 배포 이름인데 내용이 다른 원본 사본 (sync 가 순서대로 덮어씀): {bad}"


def test_folder_skill_conflict_is_seen(tmp_path):
    """평면 *.md 만 봐서 두 플러그인이 같은 이름의 폴더형 스킬을 다르게 가져도 지나쳤다."""
    for plug, text in (("a", "하나"), ("b", "둘")):
        (tmp_path / plug / "skills" / "same").mkdir(parents=True)
        (tmp_path / plug / "skills" / "same" / "SKILL.md").write_text(text, encoding="utf-8")
    assert [k for k, v in _groups(tmp_path).items() if len(v) > 1] == [("skills", "same/SKILL.md")]
