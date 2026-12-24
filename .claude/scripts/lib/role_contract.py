"""role_contract.py — 역할 선언 검사 · 역할 출력(role-output) 계약 검사 · 전후 측정 비교 · 로컬 덮어쓰기 병합 (Q03 W1 · 2026-12-23).

설계: .ai-collab/evidence/post-R375/Q03_specialist_agents_design_20261223.md § 3.2 · § 3.5 · § 5.3 · § 7 W1
- 표준 라이브러리만 (PyYAML 은 CLI 의 --policy 가 .yaml 일 때만 · 다른 kit 모듈 import 없음 = 순환 방지)
- 문장 채점이 아니다: Agent 결과 끝의 ```role-output``` JSON 블록만 기계로 검사한다.
- 근거 종류(eval_types)·비교 정책(perf_compare)은 선언 파일에서 받는다 (코드에 목록·숫자를 두지 않음).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

GROUPS = ("common", "domain", "extra", "roadmap")
ACTIVATIONS = ("active", "requires_binding", "main")
SURFACES = ("subagent", "registry")
SELECTIONS = ("opt_in", "default")
# 로컬 선언(agent-manifest.local.*)이 기존 역할에서 바꿀 수 있는 키 (§ 3.2) — 그 밖은 거부 + 오류
LOCAL_OVERRIDABLE = ("activation", "binding", "permissions")
_SPECIALTY_RX = re.compile(r"^[a-z][a-z0-9_-]*(\.[a-z0-9_-]+)+$")
_BLOCK_RX = re.compile(r"```role-output[ \t]*\r?\n(.*?)\r?\n```", re.S)

# 근거 종류별 필수 근거 키 (§ 3.5 표 · 종류 이름 자체는 선언 파일 eval_types 가 정본 — 여기는 검사 방법만)
_REQUIRED_EVIDENCE = {
    "computed": ("cmd", "exit_code", "inputs", "output"),
    "fact": ("source", "checked_at"),
    "measured": ("before", "after", "runs", "metric"),
    "visual": ("png_sha256", "screen_id", "viewport", "state", "commit_sha"),
    "test": ("cmd", "exit_code", "passed", "failed"),
    "artifact": ("path", "sha256"),
}


def _is_str_list(v: Any) -> bool:
    return isinstance(v, list) and all(isinstance(x, str) and x.strip() for x in v)


def validate_role(name: str, d: Dict[str, Any], tool_caps: Dict[str, Iterable[str]], all_tools: Iterable[str],
                  eval_types: Iterable[str], known_names: Iterable[str]) -> Tuple[Optional[Dict[str, Any]], List[str]]:
    """역할 선언 1개 검사 (§ 3.2). kind 없는 항목 = 종전 방식 → ({}, []) (검사 안 함).
    통과 = (계약 dict, []) · 거부 = (None, [오류...])."""
    if not isinstance(d, dict) or "kind" not in d:
        return {}, []
    errs: List[str] = []
    p = f"role '{name}'"
    eval_types = list(eval_types or [])
    known = set(known_names or [])
    if d.get("kind") != "role":
        errs.append(f"{p}: kind 는 'role' 만 허용 (got {d.get('kind')!r})")
    src = d.get("source")
    if not isinstance(src, str) or not src.strip():
        errs.append(f"{p}: source 없음 (이 역할이 어느 기록에서 왔는지)")
    if d.get("group") not in GROUPS:
        errs.append(f"{p}: 알 수 없는 group {d.get('group')!r} (허용 {list(GROUPS)})")
    if d.get("activation") not in ACTIVATIONS:
        errs.append(f"{p}: 알 수 없는 activation {d.get('activation')!r} (허용 {list(ACTIVATIONS)})")
    if d.get("surface", "registry") not in SURFACES:
        errs.append(f"{p}: 알 수 없는 surface {d.get('surface')!r} (허용 {list(SURFACES)})")
    impl = d.get("implemented_by") or []
    if not (impl == [] or _is_str_list(impl)):
        errs.append(f"{p}: implemented_by 는 문자열 목록")
        impl = []
    if impl and (d.get("tools") or d.get("instructions")):
        errs.append(f"{p}: implemented_by 와 자체 tools/instructions 를 동시에 선언할 수 없음 (연결 역할은 .md 그대로)")
    selection = d.get("selection", "default" if impl else "opt_in")
    if selection not in SELECTIONS:
        errs.append(f"{p}: 알 수 없는 selection {selection!r} (허용 {list(SELECTIONS)})")
    if not impl and selection != "opt_in":
        errs.append(f"{p}: 자체 선언 역할은 selection=opt_in 만 (역할 지정 없는 종전 선택 후보군을 바꾸지 않음)")
    caps = d.get("capabilities") or []
    bad_caps = [c for c in caps if c not in tool_caps] if isinstance(caps, list) else ["(목록 아님)"]
    if bad_caps:
        errs.append(f"{p}: 알 수 없는 capabilities {bad_caps}")
    tools = d.get("tools") or []
    if not isinstance(tools, list) or [t for t in tools if t not in set(all_tools)]:
        errs.append(f"{p}: 알 수 없는 도구 {sorted(set(tools) - set(all_tools)) if isinstance(tools, list) else tools}")
    spec = d.get("specialties") or []
    if not (spec == [] or _is_str_list(spec)) or [s for s in spec if not _SPECIALTY_RX.match(s)]:
        errs.append(f"{p}: specialties 는 '영역.동작' 모양 문자열 목록 (got {spec!r})")
        spec = []
    ev = d.get("eval")
    if not isinstance(ev, dict):
        errs.append(f"{p}: eval 절 없음")
        ev = {}
    req = ev.get("required_types") or []
    if not (req == [] or _is_str_list(req)):
        errs.append(f"{p}: eval.required_types 는 문자열 목록")
        req = []
    unknown_types = [t for t in req if t not in eval_types]
    if unknown_types:
        errs.append(f"{p}: 알 수 없는 eval type {unknown_types} (선언 eval_types {eval_types})")
    if "interpretation" in req:
        errs.append(f"{p}: interpretation 은 required_types 를 채울 수 없음")
    forbid_claims = ev.get("forbid_claims") or []
    if not (forbid_claims == [] or _is_str_list(forbid_claims)):
        errs.append(f"{p}: eval.forbid_claims 는 정규식 문자열 목록")
        forbid_claims = []
    for rx in forbid_claims:
        try:
            re.compile(rx)
        except re.error as e:
            errs.append(f"{p}: forbid_claims 정규식 컴파일 실패 {rx!r}: {e}")
    judged_by = ev.get("judged_by")
    if not isinstance(judged_by, str) or not judged_by:
        errs.append(f"{p}: eval.judged_by 없음")
    elif judged_by == name:
        errs.append(f"{p}: judged_by 가 자기 자신 — 자기 결과를 자기가 판정할 수 없음")
    elif judged_by not in known:
        errs.append(f"{p}: judged_by '{judged_by}' 가 카탈로그에 없음")
    if not isinstance(ev.get("enforce", True), bool):
        errs.append(f"{p}: eval.enforce 는 참/거짓")
    for io in ("inputs", "outputs"):
        items = d.get(io) or []
        if not isinstance(items, list) or any(not isinstance(x, dict) or not x.get("name") for x in items):
            errs.append(f"{p}: {io} 는 name 을 가진 항목 목록")
        elif io == "outputs":
            bad = [x.get("type") for x in items if x.get("type") and x.get("type") not in eval_types]
            if bad:
                errs.append(f"{p}: outputs 의 알 수 없는 type {bad}")
    perm = d.get("permissions") or {}
    if not isinstance(perm, dict) or not (perm.get("write_scope", []) == [] or _is_str_list(perm.get("write_scope"))) \
            or not (perm.get("forbid", []) == [] or _is_str_list(perm.get("forbid"))):
        errs.append(f"{p}: permissions 는 {{write_scope: [..], forbid: [..]}}")
        perm = {}
    if errs:
        return None, errs
    return {
        "role": name, "group": d["group"], "source": src, "activation": d["activation"],
        "surface": d.get("surface", "registry"), "implemented_by": list(impl), "selection": selection,
        "specialties": list(spec), "stacks": list(d.get("stacks") or []),
        "inputs": list(d.get("inputs") or []), "outputs": list(d.get("outputs") or []),
        "eval": {"enforce": ev.get("enforce", True), "required_types": list(req),
                 "forbid_claims": list(forbid_claims), "judged_by": judged_by},
        "permissions": {"write_scope": list(perm.get("write_scope") or []), "forbid": list(perm.get("forbid") or [])},
        "budget": dict(d.get("budget") or {}), "version": str(d.get("version") or ""),
        "instructions": d.get("instructions") or "", "binding": d.get("binding"),
    }, []


def extract_output(text: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """마지막 ```role-output``` 블록의 JSON → (dict, '') · 없음·JSON 오류 = (None, 사유)."""
    blocks = _BLOCK_RX.findall(text or "")
    if not blocks:
        return None, "role-output 블록 없음"
    try:
        obj = json.loads(blocks[-1])
    except ValueError as e:
        return None, f"role-output JSON 오류: {e}"
    if not isinstance(obj, dict):
        return None, "role-output 이 객체가 아님"
    return obj, ""


def contract_prompt(contract: Optional[Dict[str, Any]]) -> str:
    """역할 계약을 작업 지시 끝에 붙일 문구 (연결 역할은 .md 본문이 그대로라 출력 형식을 여기서 알림) · 계약 없음 = ''."""
    if not contract or not isinstance(contract.get("eval"), dict):
        return ""
    ev = contract["eval"]
    req = ", ".join(ev.get("required_types") or []) or "(없음 — 금지 문구만 검사)"
    return ("\n\n[역할 출력 계약 · " + str(contract.get("role")) + "]\n"
            "결과 끝에 ```role-output 블록 1개를 JSON 으로 낸다: "
            '{"role": "' + str(contract.get("role")) + '", "claims": [{"id": "c1", "type": "<근거 종류>", '
            '"statement": "...", "evidence": {...}}], "not_verified": [...]}\n'
            "필수 근거 종류: " + req + " · interpretation 은 uncertainty 필수이고 다른 주장의 근거가 될 수 없다 · "
            "판정은 " + str(ev.get("judged_by")) + " 가 한다 (자기 판정 금지).")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def load_capture_index(root: Optional[str]) -> set:
    """디자인 검증 기록(<root>/<제품>/captures.jsonl · design-gate.py capture-record)의 png_sha256 집합 · 없음 = 빈 집합."""
    out: set = set()
    if not root or not os.path.isdir(root):
        return out
    for p in Path(root).glob("*/captures.jsonl"):
        try:
            for ln in p.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    rec = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(rec, dict) and rec.get("png_sha256"):
                    out.add(str(rec["png_sha256"]).lower())
        except OSError:
            continue
    return out


def _check_claim(c: Dict[str, Any], ctype: str, ev: Dict[str, Any], policy: Optional[Dict[str, Any]],
                 capture_index: Optional[set], base_dir: Optional[str]) -> List[str]:
    cid = c.get("id")
    if ctype == "interpretation":
        u = c.get("uncertainty")
        return [] if isinstance(u, str) and u.strip() else [f"{cid}: interpretation 에 uncertainty 없음"]
    need = _REQUIRED_EVIDENCE.get(ctype)
    if need is None:
        return [f"{cid}: 검사 방법이 없는 type {ctype!r}"]
    missing = [k for k in need if k not in ev or ev.get(k) in (None, "")]
    if missing:
        return [f"{cid}: {ctype} 근거 누락 {missing}"]
    if ctype == "computed":
        return [] if ev.get("exit_code") == 0 else [f"{cid}: computed exit_code {ev.get('exit_code')!r} ≠ 0"]
    if ctype == "fact":
        return []
    if ctype == "test":
        ec, failed, passed = ev.get("exit_code"), ev.get("failed"), ev.get("passed")
        if not all(isinstance(x, int) and not isinstance(x, bool) for x in (ec, failed, passed)):
            return [f"{cid}: test 의 exit_code·passed·failed 는 정수"]
        if (ec == 0) != (failed == 0):
            return [f"{cid}: test exit_code {ec} 와 failed {failed} 가 서로 맞지 않음"]
        return []
    if ctype == "artifact":
        path = Path(str(ev["path"]))
        if not path.is_absolute() and base_dir:
            path = Path(base_dir) / path
        if not path.is_file():
            return [f"{cid}: artifact 파일 없음 {ev['path']}"]
        return [] if _sha256(path) == str(ev["sha256"]).lower() else [f"{cid}: artifact 지문 불일치 {ev['path']}"]
    if ctype == "visual":
        if capture_index is None:
            return [f"{cid}: 캡처 기록을 대조할 수 없음 (미측정)"]
        return [] if str(ev["png_sha256"]).lower() in capture_index else [f"{cid}: 캡처 기록에 같은 지문 없음"]
    if ctype == "measured":
        b, a = ev.get("before"), ev.get("after")
        if not (isinstance(b, dict) and isinstance(a, dict) and b.get("conditions") and a.get("conditions")):
            return [f"{cid}: measured 는 before·after 양쪽 conditions 필요"]
        if policy is None:
            return [f"{cid}: 비교 정책(perf_compare) 없음 — 미측정"]
        r = compare_measurements(b, a, policy)
        if r["verdict"] in ("incomparable", "insufficient", "invalid"):
            return [f"{cid}: measured 비교 불가 {r['verdict']} {r['reasons']}"]
        if c.get("verdict") and c.get("verdict") != r["verdict"]:
            return [f"{cid}: 주장 판정 {c.get('verdict')!r} ≠ 계산 판정 {r['verdict']!r}"]
        return []
    return []


def check_output(contract: Optional[Dict[str, Any]], text: str, capture_index: Optional[set] = None,
                 base_dir: Optional[str] = None, eval_types: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """역할 계약 대비 결과 검사 (§ 3.5) → {"status": ok|violated|not_applicable, "errors": [...]}.
    계약 없음 = not_applicable (종전 .md Agent 호출은 검사하지 않음)."""
    if not contract or not isinstance(contract.get("eval"), dict):
        return {"status": "not_applicable", "errors": []}
    ev_c = contract["eval"]
    errs: List[str] = []
    for rx in ev_c.get("forbid_claims") or []:
        m = re.search(rx, text or "", re.I)
        if m:
            errs.append(f"금지 주장 {rx!r}: {m.group(0)[:80]!r}")
    obj, why = extract_output(text)
    if obj is None:
        return {"status": "violated", "errors": errs + [why]}
    if obj.get("role") != contract.get("role"):
        errs.append(f"role-output role {obj.get('role')!r} ≠ 계약 {contract.get('role')!r}")
    claims = obj.get("claims")
    if not isinstance(claims, list):
        return {"status": "violated", "errors": errs + ["claims 목록 없음"]}
    types_ok = set(eval_types) if eval_types else set(_REQUIRED_EVIDENCE) | {"interpretation"}
    by_id = {c.get("id"): c for c in claims if isinstance(c, dict)}
    interp_ids = {i for i, c in by_id.items() if c.get("type") == "interpretation"}
    satisfied: set = set()
    policy = contract.get("perf_compare")
    for c in claims:
        if not isinstance(c, dict) or not c.get("id") or not str(c.get("statement") or "").strip():
            errs.append(f"주장 모양 오류 (id·statement 필요): {str(c)[:80]}")
            continue
        ctype = c.get("type")
        if ctype not in types_ok:
            errs.append(f"{c['id']}: 알 수 없는 type {ctype!r}")
            continue
        refs = list(c.get("based_on") or [])
        ev = c.get("evidence") if isinstance(c.get("evidence"), dict) else {}
        refs += [r for r in (ev.get("based_on") or [])] if isinstance(ev.get("based_on"), list) else []
        bad_refs = [r for r in refs if r in interp_ids]
        if bad_refs:
            errs.append(f"{c['id']}: 해석 주장 {bad_refs} 을 근거로 사용 — 해석은 다른 주장의 근거가 될 수 없음")
        ce = _check_claim(c, ctype, ev, policy, capture_index, base_dir)
        errs.extend(ce)
        if not ce and not bad_refs and ctype != "interpretation":
            satisfied.add(ctype)
    need = [t for t in ev_c.get("required_types") or [] if t not in satisfied]
    if need:
        errs.append(f"필수 근거 종류 미충족 {need} (해석만으로는 채울 수 없음)")
    return {"status": "violated" if errs else "ok", "errors": errs}


def _median(vals: List[float]) -> float:
    s = sorted(vals)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0


def compare_measurements(before: Dict[str, Any], after: Dict[str, Any], policy: Dict[str, Any]) -> Dict[str, Any]:
    """전후 측정 비교 (§ 5.3) → {"verdict": improved|no_gain|regressed|insufficient|incomparable|invalid, "reasons": [...], ...}.
    policy = 선언 파일 perf_compare: {min_runs, min_gain_pct, min_gain_abs} (지표 이름은 자유 문자열)."""
    out: Dict[str, Any] = {"verdict": "invalid", "reasons": []}
    if not isinstance(policy, dict) or any(k not in policy for k in ("min_runs", "min_gain_pct", "min_gain_abs")):
        out["reasons"].append("policy 에 min_runs·min_gain_pct·min_gain_abs 필요")
        return out
    for side, x in (("before", before), ("after", after)):
        if not isinstance(x, dict) or not isinstance(x.get("values"), list) \
                or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in x["values"]):
            out["reasons"].append(f"{side}: values 숫자 목록 필요")
            return out
    if before.get("metric") != after.get("metric") or bool(before.get("lower_is_better", True)) != bool(after.get("lower_is_better", True)):
        out.update(verdict="incomparable", reasons=["metric·lower_is_better 가 서로 다름"])
        return out
    cb = {k: v for k, v in (before.get("conditions") or {}).items() if k != "sha"}
    ca = {k: v for k, v in (after.get("conditions") or {}).items() if k != "sha"}
    if cb != ca:
        diff = sorted(k for k in set(cb) | set(ca) if cb.get(k) != ca.get(k))
        out.update(verdict="incomparable", reasons=[f"조건 다름 {diff}"])
        return out
    n_b, n_a = len(before["values"]), len(after["values"])
    if min(n_b, n_a) < int(policy["min_runs"]) or min(n_b, n_a) == 0:
        out.update(verdict="insufficient", reasons=[f"측정 횟수 before {n_b} · after {n_a} < min_runs {policy['min_runs']}"])
        return out
    cb_, ca_ = before.get("correctness") or {}, after.get("correctness") or {}
    if int(ca_.get("failed", 0)) > int(cb_.get("failed", 0)) or int(ca_.get("passed", 0)) < int(cb_.get("passed", 0)):
        out.update(verdict="regressed", reasons=[f"정확성 악화 passed {cb_.get('passed')}→{ca_.get('passed')} · "
                                                 f"failed {cb_.get('failed')}→{ca_.get('failed')}"])
        return out
    mb, ma = _median(before["values"]), _median(after["values"])
    gain = (mb - ma) if bool(before.get("lower_is_better", True)) else (ma - mb)
    pct = (gain / abs(mb) * 100.0) if mb else (float("inf") if gain > 0 else 0.0)
    out.update(before_median=mb, after_median=ma, gain=gain, gain_pct=round(pct, 3) if pct != float("inf") else None)
    if gain > 0 and pct >= float(policy["min_gain_pct"]) and gain >= float(policy["min_gain_abs"]):
        out.update(verdict="improved", reasons=[f"중앙값 {mb}→{ma} · 개선 {gain:g} ({out['gain_pct']}%)"])
    else:
        out.update(verdict="no_gain", reasons=[f"개선 폭 미달 {gain:g} ({out['gain_pct']}%) < "
                                               f"{policy['min_gain_pct']}% / {policy['min_gain_abs']} — 보류·롤백 권고"])
    return out


def merge_local(base_agents: Dict[str, Any], local_agents: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
    """로컬 선언(agent-manifest.local.*) 병합 (§ 3.2). 기존 역할에서는 activation·binding·permissions.write_scope(좁히기만)만 바꿈 ·
    tools·capabilities 는 같거나 좁히기만 (넓히면 거부) · 그 밖 키 = 거부 + 오류 · 새 역할은 추가 (검사는 validate_role 이)."""
    errs: List[str] = []
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in (base_agents or {}).items()}
    if not local_agents:
        return out, errs
    if not isinstance(local_agents, dict):
        return out, ["local: agents 는 dict"]
    for aid, ld in local_agents.items():
        if not isinstance(ld, dict):
            errs.append(f"local '{aid}': 정의는 dict")
            continue
        if aid not in out:
            out[aid] = dict(ld)
            continue
        base = out[aid]
        for k, v in ld.items():
            if k in ("activation", "binding"):
                base[k] = v
            elif k == "permissions":
                bp = dict(base.get("permissions") or {})
                for pk, pv in (v or {}).items():
                    if pk == "write_scope":
                        if not set(pv or []) <= set(bp.get("write_scope") or []):
                            errs.append(f"local '{aid}': write_scope 넓히기 거부 {sorted(set(pv or []) - set(bp.get('write_scope') or []))}")
                            continue
                        bp["write_scope"] = list(pv or [])
                    elif pk == "forbid":
                        bp["forbid"] = sorted(set(bp.get("forbid") or []) | set(pv or []))   # 금지는 더하기만
                    else:
                        errs.append(f"local '{aid}': permissions.{pk} 덮어쓰기 거부")
                base["permissions"] = bp
            elif k in ("tools", "capabilities"):
                if not isinstance(v, list) or not set(v) <= set(base.get(k) or []):
                    errs.append(f"local '{aid}': {k} 넓히기 거부 {sorted(set(v or []) - set(base.get(k) or []))}")
                    continue
                base[k] = list(v)
            else:
                errs.append(f"local '{aid}': '{k}' 덮어쓰기 거부 (허용 {list(LOCAL_OVERRIDABLE)}·tools/capabilities 좁히기)")
    return out, errs


def _load_doc(path: str) -> Dict[str, Any]:
    text = Path(path).read_text(encoding="utf-8")
    if path.endswith((".yaml", ".yml")):
        import yaml   # 선택 의존 (CLI --policy 가 YAML 일 때만)
        return yaml.safe_load(text) or {}
    return json.loads(text)


def _cli(argv: List[str]) -> int:
    if len(argv) >= 3 and argv[0] == "compare":
        pol = None
        if "--policy" in argv:
            i = argv.index("--policy")
            if i + 1 >= len(argv):
                print("--policy 값 없음", file=sys.stderr)
                return 2
            pol = (_load_doc(argv[i + 1]) or {}).get("perf_compare")
        else:   # 기본 = 이 kit 의 선언 파일 (lib 기준 상대 위치 · 없으면 사용법 오류)
            cfg = Path(__file__).resolve().parents[2] / "config"
            for cand in (cfg / "agent-manifest.yaml", cfg / "agent-manifest.json"):
                if cand.is_file():
                    try:
                        pol = (_load_doc(str(cand)) or {}).get("perf_compare")
                    except Exception:  # noqa: BLE001 — 기본 정책을 못 읽으면 사용법 오류로
                        pol = None
                    break
        if pol is None:
            print("비교 정책 없음 — --policy <선언 파일> (perf_compare 절) 필요", file=sys.stderr)
            return 2
        r = compare_measurements(_load_doc(argv[1]), _load_doc(argv[2]), pol)
        print(json.dumps(r, ensure_ascii=False, indent=2))
        return 0 if r["verdict"] == "improved" else 1
    print("usage: role_contract.py compare <before.json> <after.json> --policy <agent-manifest.yaml|json>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_cli(sys.argv[1:]))
