"""Q03 W1 — 역할 평가 계약 모듈(lib/role_contract.py) 고정.

설계: .ai-collab/evidence/post-R375/Q03_specialist_agents_design_20261223.md § 3.2 · § 3.5 · § 5.3 · § 7 W1
대상 lib = 환경 변수 Q03_LIB_ROOT (역검증: 검사 줄을 무력화한 변형본을 넣으면 해당 시험이 실패해야 함).
유료 호출·외부 전송 없음.
"""
import hashlib
import json
import os
import subprocess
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
import role_contract as rc  # noqa: E402

TYPES = ["computed", "fact", "measured", "visual", "test", "artifact", "interpretation"]
CAPS = {"read": {"Read", "Grep", "Glob"}, "edit": {"Edit", "Write"}, "execute": {"Bash"}, "web": {"WebFetch"}}
ALL = set().union(*CAPS.values())
POLICY = {"min_runs": 3, "min_gain_pct": 5, "min_gain_abs": 0}


def _role(**over):
    d = {"kind": "role", "group": "common", "source": "R375.md:1560", "activation": "active", "surface": "registry",
         "capabilities": ["read"], "tools": ["Read"], "specialties": ["perf.profile"],
         "eval": {"enforce": True, "required_types": ["computed"], "forbid_claims": [], "judged_by": "reviewer"}}
    d.update(over)
    return d


def _contract(required=("computed",), forbid=(), role="r1"):
    c, e = rc.validate_role(role, _role(eval={"enforce": True, "required_types": list(required),
                                              "forbid_claims": list(forbid), "judged_by": "reviewer"}),
                            CAPS, ALL, TYPES, {"reviewer", role})
    assert e == [] and c
    c["perf_compare"] = POLICY
    return c


def _out(claims, role="r1"):
    return "결과 본문\n```role-output\n" + json.dumps({"role": role, "claims": claims}, ensure_ascii=False) + "\n```\n"


# ---- validate_role ----

def test_validate_legacy_entry_not_checked():
    assert rc.validate_role("x", {"capabilities": ["read"]}, CAPS, ALL, TYPES, set()) == ({}, [])


def test_validate_ok_contract_shape():
    c, e = rc.validate_role("r1", _role(), CAPS, ALL, TYPES, {"reviewer", "r1"})
    assert e == [] and c["eval"]["judged_by"] == "reviewer" and c["selection"] == "opt_in"


@pytest.mark.parametrize("over,needle", [
    ({"activation": "on"}, "activation"),
    ({"surface": "web"}, "surface"),
    ({"source": ""}, "source"),
    ({"specialties": ["perf"]}, "specialties"),
    ({"eval": {"required_types": ["vibes"], "judged_by": "reviewer"}}, "eval type"),
    ({"eval": {"required_types": [], "judged_by": "r1"}}, "자기 자신"),
    ({"eval": {"required_types": [], "judged_by": "nobody"}}, "카탈로그에 없음"),
    ({"eval": {"required_types": [], "forbid_claims": ["(unclosed"], "judged_by": "reviewer"}}, "정규식"),
    ({"implemented_by": ["pm"], "instructions": "자체 본문"}, "동시에"),
    ({"tools": ["Read", "Teleport"]}, "알 수 없는 도구"),
])
def test_validate_rejects(over, needle):
    c, e = rc.validate_role("r1", _role(**over), CAPS, ALL, TYPES, {"reviewer", "r1"})
    assert c is None and any(needle in x for x in e), e


# ---- check_output: 근거 종류 7개 통과·위반 ----

def test_no_block_violated():
    r = rc.check_output(_contract(), "블록 없는 결과")
    assert r["status"] == "violated" and any("블록 없음" in e for e in r["errors"])


def test_no_contract_not_applicable():
    assert rc.check_output(None, "아무 결과")["status"] == "not_applicable"
    assert rc.check_output({}, "아무 결과")["status"] == "not_applicable"


def test_computed_pass_and_fail():
    ok = {"id": "c1", "type": "computed", "statement": "합 3",
          "evidence": {"cmd": "python -c print(1+2)", "exit_code": 0, "inputs": {"a": 1}, "output": "3"}}
    assert rc.check_output(_contract(), _out([ok]))["status"] == "ok"
    bad = dict(ok, evidence=dict(ok["evidence"], exit_code=1))
    assert rc.check_output(_contract(), _out([bad]))["status"] == "violated"


def test_fact_pass_and_fail():
    ok = {"id": "f1", "type": "fact", "statement": "규정 3조", "evidence": {"source": "docs/a.md:3", "checked_at": "2026-12-23"}}
    assert rc.check_output(_contract(["fact"]), _out([ok]))["status"] == "ok"
    bad = dict(ok, evidence={"source": "", "checked_at": "2026-12-23"})
    assert rc.check_output(_contract(["fact"]), _out([bad]))["status"] == "violated"


def _side(vals, passed=10, failed=0, load="idle", sha="a"):
    return {"metric": "p95_ms", "lower_is_better": True, "values": vals,
            "correctness": {"passed": passed, "failed": failed},
            "conditions": {"sha": sha, "cmd": "bench", "machine": "m1", "load": load}}


def test_measured_pass_and_fail():
    ev = {"before": _side([100, 100, 100]), "after": _side([80, 80, 80], sha="b"), "runs": 3, "metric": "p95_ms"}
    ok = {"id": "m1", "type": "measured", "statement": "20% 개선", "evidence": ev}
    assert rc.check_output(_contract(["measured"]), _out([ok]))["status"] == "ok"
    bad = dict(ok, evidence=dict(ev, after=_side([80, 80, 80], load="busy")))
    assert rc.check_output(_contract(["measured"]), _out([bad]))["status"] == "violated"


def test_visual_pass_and_fail():
    ev = {"png_sha256": "ab" * 32, "screen_id": "p:route:home", "viewport": "1440x900", "state": "default", "commit_sha": "c1"}
    ok = {"id": "v1", "type": "visual", "statement": "홈 화면", "evidence": ev}
    assert rc.check_output(_contract(["visual"]), _out([ok]), capture_index={"ab" * 32})["status"] == "ok"
    assert rc.check_output(_contract(["visual"]), _out([ok]), capture_index={"cd" * 32})["status"] == "violated"
    assert rc.check_output(_contract(["visual"]), _out([ok]), capture_index=None)["status"] == "violated"


def test_test_pass_and_fail():
    ok = {"id": "t1", "type": "test", "statement": "pytest", "evidence": {"cmd": "pytest", "exit_code": 0, "passed": 5, "failed": 0}}
    assert rc.check_output(_contract(["test"]), _out([ok]))["status"] == "ok"
    bad = dict(ok, evidence={"cmd": "pytest", "exit_code": 0, "passed": 4, "failed": 1})
    assert rc.check_output(_contract(["test"]), _out([bad]))["status"] == "violated"


def test_artifact_pass_and_fail(tmp_path):
    f = tmp_path / "out.md"
    f.write_text("산출물", encoding="utf-8")
    sha = hashlib.sha256(f.read_bytes()).hexdigest()
    ok = {"id": "a1", "type": "artifact", "statement": "설계서", "evidence": {"path": "out.md", "sha256": sha}}
    assert rc.check_output(_contract(["artifact"]), _out([ok]), base_dir=str(tmp_path))["status"] == "ok"
    bad = dict(ok, evidence={"path": "out.md", "sha256": "0" * 64})
    assert rc.check_output(_contract(["artifact"]), _out([bad]), base_dir=str(tmp_path))["status"] == "violated"


def test_interpretation_pass_and_fail():
    ok = {"id": "i1", "type": "interpretation", "statement": "전통 해석", "uncertainty": "검증 불가"}
    assert rc.check_output(_contract([]), _out([ok]))["status"] == "ok"
    bad = dict(ok, uncertainty="")
    assert rc.check_output(_contract([]), _out([bad]))["status"] == "violated"


def test_interpretation_cannot_fill_required_types():
    i = {"id": "i1", "type": "interpretation", "statement": "해석", "uncertainty": "검증 불가"}
    r = rc.check_output(_contract(["computed"]), _out([i]))
    assert r["status"] == "violated" and any("필수 근거" in e for e in r["errors"])


def test_interpretation_as_evidence_violated():
    i = {"id": "i1", "type": "interpretation", "statement": "해석", "uncertainty": "검증 불가"}
    c = {"id": "c1", "type": "computed", "statement": "해석 기반 계산", "based_on": ["i1"],
         "evidence": {"cmd": "x", "exit_code": 0, "inputs": {}, "output": "1"}}
    r = rc.check_output(_contract(["computed"]), _out([i, c]))
    assert r["status"] == "violated" and any("근거가 될 수 없음" in e for e in r["errors"])


def test_forbid_claims_hit():
    ok = {"id": "c1", "type": "computed", "statement": "통계",
          "evidence": {"cmd": "x", "exit_code": 0, "inputs": {}, "output": "1"}}
    con = _contract(["computed"], forbid=["당첨\\s*보장"])
    assert rc.check_output(con, _out([ok]))["status"] == "ok"
    r = rc.check_output(con, "이 번호는 당첨 보장입니다\n" + _out([ok]))
    assert r["status"] == "violated" and any("금지 주장" in e for e in r["errors"])


# ---- compare_measurements ----

def test_compare_incomparable():
    assert rc.compare_measurements(_side([1, 1, 1]), _side([1, 1, 1], load="busy"), POLICY)["verdict"] == "incomparable"


def test_compare_sha_difference_is_allowed():
    assert rc.compare_measurements(_side([100] * 3), _side([50] * 3, sha="z"), POLICY)["verdict"] == "improved"


def test_compare_insufficient():
    assert rc.compare_measurements(_side([100, 100]), _side([50, 50]), POLICY)["verdict"] == "insufficient"


def test_compare_regressed():
    assert rc.compare_measurements(_side([100] * 3), _side([50] * 3, failed=1), POLICY)["verdict"] == "regressed"


def test_compare_no_gain():
    assert rc.compare_measurements(_side([100] * 3), _side([98] * 3), POLICY)["verdict"] == "no_gain"
    assert rc.compare_measurements(_side([100] * 3), _side([120] * 3), POLICY)["verdict"] == "no_gain"


# ---- merge_local ----

BASE = {"lotto": {"kind": "role", "activation": "requires_binding", "tools": ["Read"], "capabilities": ["read"],
                  "permissions": {"write_scope": ["out/"], "forbid": []}}}


def test_merge_local_activation_allowed():
    m, e = rc.merge_local(BASE, {"lotto": {"activation": "active", "binding": {"engine": "x.py"}}})
    assert e == [] and m["lotto"]["activation"] == "active" and m["lotto"]["binding"] == {"engine": "x.py"}
    assert BASE["lotto"]["activation"] == "requires_binding"          # 원본 불변


def test_merge_local_widen_tools_rejected():
    m, e = rc.merge_local(BASE, {"lotto": {"tools": ["Read", "Bash"], "capabilities": ["read", "execute"]}})
    assert m["lotto"]["tools"] == ["Read"] and m["lotto"]["capabilities"] == ["read"]
    assert len([x for x in e if "넓히기 거부" in x]) == 2


def test_merge_local_widen_write_scope_rejected_and_unknown_key():
    m, e = rc.merge_local(BASE, {"lotto": {"permissions": {"write_scope": ["out/", "src/"]}, "instructions": "덮어쓰기"}})
    assert m["lotto"]["permissions"]["write_scope"] == ["out/"] and "instructions" not in m["lotto"]
    assert any("write_scope" in x for x in e) and any("'instructions'" in x for x in e)


# ---- CLI ----

def _cli(tmp_path, before, after, *extra):
    b, a = tmp_path / "b.json", tmp_path / "a.json"
    b.write_text(json.dumps(before), encoding="utf-8")
    a.write_text(json.dumps(after), encoding="utf-8")
    pol = tmp_path / "m.json"
    pol.write_text(json.dumps({"perf_compare": POLICY}), encoding="utf-8")
    return subprocess.run([sys.executable, "-B", "-X", "utf8", str(LIB / "role_contract.py"), "compare", str(b), str(a),
                           "--policy", str(pol), *extra], capture_output=True, text=True, encoding="utf-8", errors="replace")


def test_cli_exit_codes(tmp_path):
    assert _cli(tmp_path, _side([100] * 3), _side([50] * 3)).returncode == 0
    assert _cli(tmp_path, _side([100] * 3), _side([99] * 3)).returncode == 1
    r = subprocess.run([sys.executable, "-B", "-X", "utf8", str(LIB / "role_contract.py")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    assert r.returncode == 2
