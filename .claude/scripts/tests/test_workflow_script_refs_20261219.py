"""9bb9e8c3: 워크플로 YAML 의 모든 script 참조(steps·branches·on_detect 중첩 포함)가 실제 파일을 가리킨다."""
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
WF = sorted((ROOT / ".claude" / "workflows").glob("*.yaml"))


def _scripts(node, out):
    if isinstance(node, dict):
        if isinstance(node.get("script"), str):
            out.append(node["script"])
        for v in node.values():
            _scripts(v, out)
    elif isinstance(node, list):
        for v in node:
            _scripts(v, out)
    return out


def test_workflows_present():
    assert len(WF) >= 8


@pytest.mark.parametrize("wf", WF, ids=lambda p: p.name)
def test_every_script_ref_exists(wf):
    refs = _scripts(yaml.safe_load(wf.read_text(encoding="utf-8")), [])
    missing = [r for r in refs if not (ROOT / r).exists()]
    assert not missing, f"{wf.name}: 없는 스크립트 {missing}"


def test_codex_branch_arg_order_matches_dispatcher():
    d = yaml.safe_load((ROOT / ".claude/workflows/05-execute.yaml").read_text(encoding="utf-8"))
    br = next(s for s in d["steps"] if isinstance(s.get("switch"), dict))["switch"]["codex"]
    assert br["script"].endswith("orca-dispatch.bat") and br["args"][0].startswith("{task") and br["args"][1] == "codex"
