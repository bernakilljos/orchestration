"""Q03 W2 — 선언 로더(agent_sdk) 역할 확장 + Q04(R794 잔여 ②) platform/toolchain 능력 필드 고정.

설계: .ai-collab/evidence/post-R375/Q03_specialist_agents_design_20261223.md § 3.2 · § 3.6 · § 7 W2
      .ai-collab/evidence/post-R375/Q01_Q13_reclass_20261223.md Q04 행 ② (platform/stack/version/toolchain · 단계별 지원/권한/환경 증거 분리)
대상 lib = 환경 변수 Q03_LIB_ROOT (역검증: HEAD 판 agent_sdk 로 실행하면 실패해야 함).
select_agent 의 새 인자는 W3 몫이라 여기서는 가짜 select_agent 주입으로 SDK 쪽만 검증한다. 유료 호출 없음.
"""
import json
import os
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
LIB = Path(os.environ.get("Q03_LIB_ROOT") or KIT / ".claude" / "scripts" / "lib")
if os.environ.get("Q03_LIB_ROOT"):
    for _m in ("agent_registry", "agent_sdk", "role_contract"):
        sys.modules.pop(_m, None)
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))
import agent_registry as ar  # noqa: E402
import agent_sdk as sdk  # noqa: E402

LEGACY_KEYS = {"name", "file", "description", "model", "tools", "capabilities", "_timeout_sec", "_estimated_memory_gb", "source"}
TOP = {"eval_types": ["computed", "fact", "measured", "visual", "test", "artifact", "interpretation"],
       "perf_compare": {"min_runs": 5, "min_gain_pct": 5, "min_gain_abs": 0},
       "platform_stages": ["design", "static_analysis", "build", "test", "device", "deploy"],
       "support_levels": {"supported": {"evidence": True}, "partial": {"evidence": True},
                          "env_blocked": {"evidence": True}, "unknown": {"evidence": False}},
       "stage_permissions": ["none", "read", "execute", "write", "approval"]}


def _role(**over):
    d = {"kind": "role", "group": "common", "source": "R375.md:1560", "activation": "active", "surface": "registry",
         "description": "성능", "capabilities": ["read", "execute"], "tools": ["Read", "Bash"],
         "specialties": ["perf.profile"], "instructions": "측정 먼저",
         "eval": {"enforce": True, "required_types": ["measured"], "forbid_claims": [], "judged_by": "reviewer"}}
    d.update(over)
    return d


def _write(tmp_path, agents, top=None, name="m.json"):
    p = tmp_path / name
    doc = dict(top if top is not None else TOP, agents=agents)
    if name.endswith(".yaml"):
        import yaml
        p.write_text(yaml.safe_dump(doc, allow_unicode=True), encoding="utf-8")
    else:
        p.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return str(p)


@pytest.mark.parametrize("fname", ["m.json", "m.yaml"])
def test_legacy_entries_same_record_keys(tmp_path, fname):
    recs, errs = sdk.load_agent_manifest(_write(tmp_path, {"w": {"capabilities": ["web"], "description": "웹"}},
                                                top={}, name=fname))
    assert errs == [] and len(recs) == 1 and set(recs[0]) == LEGACY_KEYS


def test_role_entry_has_contract(tmp_path):
    recs, errs = sdk.load_agent_manifest(_write(tmp_path, {"performance": _role(), "reviewer": _role(
        eval={"required_types": [], "judged_by": "performance"})}))
    assert errs == []
    perf = [r for r in recs if r["name"] == "performance"][0]
    assert perf["contract"]["role"] == "performance" and perf["contract"]["eval"]["required_types"] == ["measured"]
    assert perf["contract"]["perf_compare"] == TOP["perf_compare"] and perf["contract"]["instructions"] == "측정 먼저"


def test_bad_role_only_that_entry_excluded(tmp_path):
    recs, errs = sdk.load_agent_manifest(_write(tmp_path, {
        "good": _role(), "reviewer": _role(eval={"required_types": [], "judged_by": "good"}),
        "selfjudge": _role(eval={"required_types": [], "judged_by": "selfjudge"})}))
    assert sorted(r["name"] for r in recs) == ["good", "reviewer"]
    assert any("selfjudge" in e and "자기 자신" in e for e in errs)


def test_local_manifest_merge(tmp_path):
    base = _write(tmp_path, {"lotto": _role(activation="requires_binding"), "reviewer": _role(
        eval={"required_types": [], "judged_by": "lotto"})})
    loc = tmp_path / "local.json"
    loc.write_text(json.dumps({"agents": {"lotto": {"activation": "active", "tools": ["Read", "Bash", "Write"]}}}), encoding="utf-8")
    recs, errs = sdk.load_agent_manifest(base, local_path=str(loc))
    lotto = [r for r in recs if r["name"] == "lotto"][0]
    assert lotto["contract"]["activation"] == "active" and lotto["tools"] == ["Bash", "Read"]
    assert any("넓히기 거부" in e for e in errs)


# ---- TaskInput ----

def test_task_input_role_fields():
    t = sdk.TaskInput(id="t", needs=["read"], role="performance", specialties=["perf.profile"])
    d = t.to_dict()
    assert t.validate() == [] and d["role"] == "performance" and d["specialties"] == ["perf.profile"]
    assert sdk.TaskInput(id="t", needs=["read"], role="").validate()
    assert sdk.TaskInput(id="t", needs=["read"], specialties=[""]).validate()


def test_select_v2_passes_role(monkeypatch):
    seen = {}

    def fake(needs, skills, agents, role=None, specialties=None):
        seen.update(role=role, specialties=specialties)
        return None
    monkeypatch.setattr(ar, "load_agents", lambda: [{"name": "x", "capabilities": ["read"]}])
    monkeypatch.setattr(ar, "select_agent", fake)
    monkeypatch.setattr(ar, "LAST_SELECT_REASON", "부족한 역량: ['perf.x']", raising=False)
    a, errs = sdk.select_agent_v2(sdk.TaskInput(id="t", needs=["read"], role="performance", specialties=["perf.x"]))
    assert a is None and seen == {"role": "performance", "specialties": ["perf.x"]} and errs == ["부족한 역량: ['perf.x']"]


def test_select_v2_without_role_uses_legacy_call(monkeypatch):
    calls = []
    monkeypatch.setattr(ar, "load_agents", lambda: [{"name": "x", "capabilities": ["read"]}])
    monkeypatch.setattr(ar, "select_agent", lambda needs, skills, agents: calls.append(needs) or {"name": "x"})
    a, errs = sdk.select_agent_v2(sdk.TaskInput(id="t", needs=["read"]))
    assert a == {"name": "x"} and errs == [] and calls == [["read"]]


# ---- 역할 사슬 ----

CAT = [{"name": n, "selectable": True} for n in ("implementer", "qa", "reviewer", "orchestration")] + \
      [{"name": "saju", "selectable": False, "activation": "requires_binding", "reason": "연결 필요"}]


def test_chain_four_stages(monkeypatch):
    monkeypatch.setattr(ar, "load_role_catalog", lambda: CAT, raising=False)
    tasks, errs = sdk.build_role_chain("g1", "고쳐", domain_role="orchestration", write_paths=["a.py"])
    assert errs == [] and [t.id for t in tasks] == ["g1.rules", "g1.impl", "g1.test", "g1.judge"]
    assert [t.role for t in tasks] == ["orchestration", "implementer", "qa", "reviewer"]
    assert [t.depends_on for t in tasks] == [[], ["g1.rules"], ["g1.impl"], ["g1.test"]]
    assert tasks[0].needs == ["read"] and tasks[0].allow_paths == []
    assert tasks[1].allow_paths == ["a.py"] and "edit" in tasks[1].needs
    assert all("edit" not in t.needs for t in tasks if t.id != "g1.impl")      # Writer=1
    assert all(t.validate() == [] for t in tasks)


def test_chain_without_domain_skips_rules(monkeypatch):
    monkeypatch.setattr(ar, "load_role_catalog", lambda: CAT, raising=False)
    tasks, errs = sdk.build_role_chain("g", "x")
    assert errs == [] and [t.id for t in tasks] == ["g.impl", "g.test", "g.judge"] and tasks[0].depends_on == []


def test_chain_simple_single(monkeypatch):
    monkeypatch.setattr(ar, "load_role_catalog", lambda: CAT, raising=False)
    tasks, errs = sdk.build_role_chain("g", "x", write_paths=["a.py"], simple=True)
    assert errs == [] and len(tasks) == 1 and tasks[0].role == "implementer"


def test_chain_inactive_domain_empty(monkeypatch):
    monkeypatch.setattr(ar, "load_role_catalog", lambda: CAT, raising=False)
    tasks, errs = sdk.build_role_chain("g", "x", domain_role="saju")
    assert tasks == [] and any("연결 필요" in e for e in errs)


# ---- Q04 platform / toolchain ----

PLAT = {"windows": {"version": "dynamic", "stages": {
    "build": {"support": "supported", "permission": "execute", "evidence": "pytest 1886 passed (gate57)"},
    "device": {"support": "unknown", "permission": "none"},
    "deploy": {"support": "env_blocked", "permission": "approval", "evidence": "배포는 승인 계약"}}}}


def test_platform_toolchain_ok(tmp_path):
    recs, errs = sdk.load_agent_manifest(_write(tmp_path, {"devops": {
        "capabilities": ["read"], "platform": PLAT, "toolchain": [{"name": "python", "detect": "dynamic"}]}}))
    assert errs == [] and recs[0]["platform"] == PLAT and recs[0]["toolchain"][0]["name"] == "python"


@pytest.mark.parametrize("entry,needle", [
    ({"platform": {"windows": {"stages": {"build": {"support": "supported", "permission": "execute"}}}}}, "evidence"),
    ({"platform": {"windows": {"stages": {"flying": {"support": "unknown", "permission": "none"}}}}}, "알 수 없는 단계"),
    ({"platform": {"windows": {"stages": {"build": {"support": "maybe", "permission": "none"}}}}}, "support"),
    ({"platform": {"windows": {"stages": {"build": {"support": "unknown", "permission": "root"}}}}}, "permission"),
    ({"toolchain": [{"name": "dotnet", "detect": "declared"}]}, "version"),
    ({"toolchain": [{"detect": "dynamic"}]}, "name"),
])
def test_platform_toolchain_rejected(tmp_path, entry, needle):
    recs, errs = sdk.load_agent_manifest(_write(tmp_path, {"x": dict({"capabilities": ["read"]}, **entry)}))
    assert recs == [] and any(needle in e for e in errs), errs


def test_platform_requires_top_level_lists(tmp_path):
    recs, errs = sdk.load_agent_manifest(_write(tmp_path, {"x": {"capabilities": ["read"], "platform": PLAT}}, top={}))
    assert recs == [] and any("platform_stages" in e for e in errs)
