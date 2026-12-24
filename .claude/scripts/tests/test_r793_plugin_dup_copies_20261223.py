"""R793 Q03 인벤토리 정합 (12-23 실측): 같은 배포 이름(.claude/{commands,skills,agents}/<이름>)으로 가는 plugins/ 원본 사본은 내용이 같아야 한다.
실측: 12-18 f1bf0f35 가 plugins/exec_orch/agents/agent-04-architect.md 만 고쳐 나머지 4 사본(design_ppt·mcp_data·mcp_dev·review_qa)이
04-16 판으로 남음 → sync-plugins.py 는 플러그인 순서대로 같은 이름을 덮어써 `--dry` 에서 예전 사본 4개가 배포본(12-18 판)을 덮을 예정이었다.
대상 원본 위치 = 환경 변수 R793_PLUGINS_ROOT (역검증: HEAD 판을 풀어 넣으면 실패해야 함)."""
import hashlib
import importlib.util
import os
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]


def _rename_map():
    spec = importlib.util.spec_from_file_location("sync_plugins_r793", KIT / ".claude" / "scripts" / "sync-plugins.py")
    m = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(m)
    except SystemExit:
        return {}
    return getattr(m, "RENAME_MAP", {}) or {}


def _groups(root: Path):
    rm = _rename_map()
    out = {}
    for sub in ("commands", "skills", "agents"):
        for p in sorted(root.glob(f"*/{sub}/*.md")):
            if p.name.lower() == "readme.md":
                continue
            target = rm.get(f"{p.parent.parent.name}/{sub}/{p.name}", p.name)
            out.setdefault((sub, target), {}).setdefault(hashlib.sha1(p.read_bytes()).hexdigest(), []).append(p.parent.parent.name)
    return out


def test_same_deploy_name_copies_are_identical():
    root = Path(os.environ.get("R793_PLUGINS_ROOT") or KIT / "plugins")
    groups = _groups(root)
    assert len(groups) > 50, "원본 수집이 비었음 (경로 확인)"
    bad = {f"{s}/{t}": sorted(v.values()) for (s, t), v in groups.items() if len(v) > 1}
    assert not bad, f"같은 배포 이름인데 내용이 다른 원본 사본 (sync 가 순서대로 덮어씀): {bad}"
