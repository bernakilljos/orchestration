#!/usr/bin/env python
"""
workflow-run.py · 9-chain workflow 최소 실행 엔진 (minimal)

근거:
- 외부 감사 "P1 workflow YAML CONNECTED X · 실행 엔진 없음" 지적
- 2026-10-27 사용자 "나머지는? 내가 요청했는데"

역할:
- YAML (`.claude/workflows/*.yaml`) 로드 → steps 순회
- 각 step 의 script 명령 **실제 호출** (dry-run 지원)
- next_chain / on_failure 체인 전환
- step 결과 로그 (`.claude/logs/workflow-run.log`)

제한 (minimal):
- for_each·when (R795 Q05 · 12-14): script step 만 · 값 = 단일 변수 "{name}"·점 경로 "{a.b}" (ctx 의 리스트·JSON 리스트 문자열 / 참거짓) ·
  식(+ 등)은 해석하지 않고 SKIP_*_UNRESOLVED 로 정직 표시 · when 선언형 {var, any_endswith} · switch 는 switch_on 변수로 분기
- tool: Edit/WebSearch 같은 Claude tool call 은 Claude agent 가 직접 — 이 엔진은 실행하지 않고 SKIP_TOOL(미실행)로 집계
- outputs: 단계 표준출력 JSON 의 같은 이름 키 → 다음 단계·다음 체인 입력 (없으면 outputs_missing)
- 상태 (12-22): 체인 OK = 모든 단계 실행 또는 정상 조건 skip(SKIP_WHEN·SKIP_FOREACH_EMPTY) 일 때만.
  SKIP_TOOL·SKIP_NO_SCRIPT·SKIP_*_UNRESOLVED·SUBCHAIN_INCOMPLETE = INCOMPLETE(완료 아님 · 그 자리에서 멈춤 · 종료 코드 4) ·
  FAIL·TIMEOUT·ERROR = FAIL. 스크립트는 확장자별 실행기(.py python · .sh bash · .bat cmd).
- 운영 연결: 훅·스케줄·설치 모듈 어디에도 등록돼 있지 않은 수동 실행 도구다 (자동 실행 경로 아님).

CLI:
  python workflow-run.py --chain 01-goal --input '{"user_prompt":"X"}'
  python workflow-run.py --full --from 01-goal --input '{"user_prompt":"X"}'
  python workflow-run.py --list    # YAML 목록
  python workflow-run.py --dry --chain 02-discovery
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
WORKFLOWS = ROOT / ".claude" / "workflows"
LOG = ROOT / ".claude" / "logs" / "workflow-run.log"
LOG.parent.mkdir(parents=True, exist_ok=True)

try:
    import yaml
except ImportError:
    print(json.dumps({"error": "PyYAML 미설치: pip install pyyaml"}, ensure_ascii=False))
    sys.exit(3)


def _log(msg: str) -> None:
    with LOG.open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")


def load_chain(name: str) -> dict | None:
    # 01-goal / 01 / goal 모두 수용
    for p in WORKFLOWS.glob("*.yaml"):
        stem = p.stem
        if stem == name or stem.endswith(f"-{name}") or stem.split("-", 1)[-1] == name:
            return yaml.safe_load(p.read_text(encoding="utf-8"))
    return None


def list_chains() -> list[str]:
    return sorted([p.stem for p in WORKFLOWS.glob("*.yaml")])


_PH = __import__("re").compile(r"\{(\*?)([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)\}")
_VAR = __import__("re").compile(r"^\{([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)\}$")

# 12-22 실행 추적 감사: 상태를 세 갈래로 나눈다 — 실제 실행·정상 조건 skip / 실패 / 필수 단계 미실행.
# 종전엔 FAIL·TIMEOUT 만 실패였고 SKIP_TOOL·SKIP_NO_SCRIPT·SKIP_*_UNRESOLVED·SUBCHAIN·ERROR 가 체인 «OK» 로 집계됐다.
LEGIT_SKIP = ("SKIP_WHEN", "SKIP_FOREACH_EMPTY")     # 조건이 거짓·대상 0건 = 설계상 정상 skip


def _env_int(name: str, default: int) -> int:
    try:
        return max(1, int(os.environ.get(name, "")))
    except ValueError:
        return default


MAX_CHAIN_VISITS = _env_int("WORKFLOW_MAX_CHAIN_VISITS", 3)     # 같은 체인 재진입 상한 (verify→repair→verify 정상 복귀 허용)
MAX_SUBCHAIN_DEPTH = _env_int("WORKFLOW_MAX_SUBCHAIN_DEPTH", 3)


def status_kind(status: str) -> str:
    """"ok"(실행 성공·DRY) · "skip"(정상 조건 skip) · "fail" · "not_executed"(필수 단계를 실제로 돌리지 못함)."""
    if status in ("OK", "DRY"):
        return "ok"
    if status in LEGIT_SKIP:
        return "skip"
    if status.startswith("FAIL") or status.startswith("ERROR") or status == "TIMEOUT":
        return "fail"
    return "not_executed"


def _lookup(path: str, ctx: dict):
    """"a.b.c" → (True, 값) · 없으면 (False, None). 중간 값이 JSON 문자열(dict)이면 풀어서 내려간다."""
    cur = ctx
    for i, key in enumerate(path.split(".")):
        if i and isinstance(cur, str):
            try:
                cur = json.loads(cur)
            except ValueError:
                return False, None
        if not isinstance(cur, dict) or key not in cur:
            return False, None
        cur = cur[key]
    return True, cur


def _render(v) -> str:
    if isinstance(v, (list, tuple)):
        return ",".join(str(x) for x in v)          # 목록 = 쉼표 연결 (snapshot --files · run-language-tests --changed 계약)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _substitute(s: str, ctx: dict) -> str:
    """{var}·{a.b} → 값 치환. 해석 못 한 자리는 그대로 둔다 (호출부가 _expand_args 로 미해석을 확인)."""
    if not isinstance(s, str):
        return s

    def _rep(m):
        ok, v = _lookup(m.group(2), ctx)
        return _render(v) if ok else m.group(0)
    return _PH.sub(_rep, s)


def _as_list(v):
    if isinstance(v, (list, tuple)):
        return list(v)
    if isinstance(v, str):
        try:
            j = json.loads(v)
            if isinstance(j, list):
                return j
        except ValueError:
            pass
        return [x.strip() for x in v.split(",") if x.strip()]
    return None


def _expand_args(args, ctx: dict):
    """인자 치환 → (인자 목록, 미해석 변수 이름들). "{*var}" 단독 인자는 목록을 인자 여러 개로 펼친다.
    미해석 판정은 치환 전 원문 기준 (사용자 문장 안의 중괄호를 미해석으로 오인하지 않게)."""
    out, missing = [], []
    for a in args or []:
        if not isinstance(a, str):
            out.append(str(a))
            continue
        for m in _PH.finditer(a):
            if not _lookup(m.group(2), ctx)[0] and m.group(2) not in missing:
                missing.append(m.group(2))
        m = _PH.fullmatch(a.strip())
        if m and m.group(1):
            ok, v = _lookup(m.group(2), ctx)
            items = _as_list(v) if ok else None
            if items is not None:
                out.extend(str(x) for x in items)
                continue
        out.append(_substitute(a, ctx))
    return out, missing


def _resolve_var(expr, ctx: dict):
    """"{name}"·"{a.b}" → (True, 값) · 그 밖의 식·없는 변수 = (False, 사유) — 추측 해석 X."""
    m = _VAR.match(str(expr).strip()) if isinstance(expr, str) else None
    if not m:
        return False, f"식 해석 불가({expr!r} · 단일 변수만)"
    ok, v = _lookup(m.group(1), ctx)
    if not ok:
        return False, f"변수 없음({m.group(1)})"
    return True, v


def _eval_when(expr, ctx: dict):
    """when: "{var}" (참거짓) 또는 선언형 {var: "{files}", any_endswith: [".vue", ...]} — 식 문자열 eval 은 하지 않는다."""
    if isinstance(expr, dict) and "any_endswith" in expr:
        ok, v = _resolve_var(expr.get("var"), ctx)
        if not ok:
            return False, v
        items = _as_list(v)
        if items is None:
            return False, f"리스트 아님({type(v).__name__})"
        suf = tuple(str(x).lower() for x in (expr.get("any_endswith") or []))
        return True, any(str(f).lower().endswith(suf) for f in items) if suf else False
    return _resolve_var(expr, ctx)


def _interpreter(script_abs: Path):
    """확장자별 실제 인터프리터 — 종전엔 .sh·.bat 도 python 으로 실행해 SyntaxError 였다. 없으면 None."""
    ext = script_abs.suffix.lower()
    if ext == ".sh":
        try:
            sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
            from _common import bash_exe          # 정본 (Windows 의 System32 WSL bash 회피)
            exe = bash_exe()
        except Exception:
            exe = "bash"
        import shutil
        return [exe] if (os.path.isfile(exe) or shutil.which(exe)) else None
    if ext in (".bat", ".cmd"):
        if os.name != "nt":
            return None
        return [os.environ.get("COMSPEC") or "cmd.exe", "/c"]
    return [sys.executable, "-X", "utf8"]


def _parse_json(text: str):
    t = (text or "").strip()
    if not t:
        return None
    try:
        return json.loads(t)
    except ValueError:
        pass
    for line in reversed(t.splitlines()):
        try:
            return json.loads(line.strip())
        except ValueError:
            continue
    return None


def _bind_outputs(step: dict, res: dict, ctx: dict, parsed) -> None:
    """step.outputs 에 선언된 이름을 표준출력 JSON 의 같은 키에서 찾아 ctx 에 싣는다 (다음 단계·다음 체인 입력).
    못 찾은 이름은 outputs_missing 으로 드러낸다 — 그 값을 쓰는 뒤 단계는 «미해석 인자» 로 멈춘다."""
    names = [n for n in (step.get("outputs") or []) if isinstance(n, str)]
    if not names:
        return
    got, miss = {}, []
    for n in names:
        if isinstance(parsed, dict) and n in parsed:
            got[n] = parsed[n]
        else:
            miss.append(n)
    ctx.update(got)
    if got:
        res["outputs"] = sorted(got)
    if miss:
        res["outputs_missing"] = miss


def run_step(step: dict, ctx: dict, dry: bool = False, _depth: int = 0) -> dict:
    """R795 Q05: when(거짓 = SKIP_WHEN) → switch(분기 선택) → for_each(항목마다 {item} 치환 실행 · 하나라도 실패 = FAIL) → 단일 실행."""
    sid = step.get("id", "?")
    if "when" in step and not step.get("tool"):
        ok, v = _eval_when(step["when"], ctx)
        if not ok:
            return {"id": sid, "status": "SKIP_WHEN_UNRESOLVED", "reason": v}
        if isinstance(v, str):
            v = v.strip().lower() not in ("", "0", "false", "no", "none", "null")
        if not v:
            return {"id": sid, "status": "SKIP_WHEN", "reason": f"조건 거짓({step['when']})"}
    if isinstance(step.get("switch"), dict):
        sel = step.get("switch_on")
        ok, v = _resolve_var(sel, ctx) if sel else (False, "switch_on 선언 없음")
        if not ok:
            return {"id": sid, "status": "SKIP_SWITCH_UNRESOLVED", "reason": v}
        branch = step["switch"].get(str(v))
        if not isinstance(branch, dict):
            return {"id": sid, "status": "SKIP_SWITCH_UNRESOLVED", "reason": f"분기 없음({v!r})"}
        r = run_step({**branch, "id": sid}, ctx, dry=dry, _depth=_depth)
        r["branch"] = str(v)
        return r
    if "for_each" in step and not step.get("tool"):
        ok, items = _resolve_var(step["for_each"], ctx)
        if not ok:
            return {"id": sid, "status": "SKIP_FOREACH_UNRESOLVED", "reason": items}
        if isinstance(items, str):
            try:
                items = json.loads(items)
            except ValueError:
                return {"id": sid, "status": "SKIP_FOREACH_UNRESOLVED", "reason": "리스트 아님(JSON 해석 실패)"}
        if not isinstance(items, list):
            return {"id": sid, "status": "SKIP_FOREACH_UNRESOLVED", "reason": f"리스트 아님({type(items).__name__})"}
        if not items:
            return {"id": sid, "status": "SKIP_FOREACH_EMPTY", "for_each": 0, "items": [], "reason": "대상 0건"}
        one = {k: v for k, v in step.items() if k not in ("for_each", "when", "outputs")}
        one["_capture"] = bool(step.get("outputs"))
        subs, parsed_all = [], []
        for it in items:
            r = run_step(one, {**ctx, "item": it}, dry=dry, _depth=_depth)
            parsed_all.append(r.pop("_parsed", None))
            subs.append(r)
        bad = [r for r in subs if status_kind(r["status"]) == "fail"] or \
              [r for r in subs if status_kind(r["status"]) == "not_executed"]
        res = {"id": sid, "status": (bad[0]["status"] if bad else ("DRY" if dry else "OK")), "for_each": len(items),
               "items": subs}
        names = [n for n in (step.get("outputs") or []) if isinstance(n, str)]
        if names and res["status"] == "OK":
            for n in names:                       # 항목별 결과 목록 (키가 있으면 그 값 · 없으면 결과 전체)
                ctx[n] = [(p[n] if isinstance(p, dict) and n in p else p) for p in parsed_all]
            res["outputs"] = sorted(names)
        return res
    res = _run_one(step, ctx, dry, _depth)
    if step.get("_capture"):                      # for_each 항목 — 묶는 쪽이 _parsed 를 모은다
        return res
    parsed = res.pop("_parsed", None)
    if step.get("outputs") and res["status"] == "OK":
        _bind_outputs(step, res, ctx, parsed)
    return res


def _run_one(step: dict, ctx: dict, dry: bool = False, _depth: int = 0) -> dict:
    sid = step.get("id", "?")
    desc = step.get("desc", "")
    _log(f"  step[{sid}] {desc}")

    # tool call (Edit·WebSearch·Agent) 은 Claude agent 영역 → 이 엔진은 실행하지 않는다 (미실행으로 집계)
    if step.get("tool"):
        return {"id": sid, "status": "SKIP_TOOL", "reason": f"tool={step['tool']} · Claude agent 영역"}

    # 하위 체인: 실제로 실행한다 (종전 = «SUBCHAIN» 표시만 하고 OK 집계 · 12-22)
    if step.get("workflow"):
        chain = step["workflow"]
        if _depth >= MAX_SUBCHAIN_DEPTH:
            return {"id": sid, "status": "SKIP_SUBCHAIN_DEPTH", "chain": chain,
                    "reason": f"하위 체인 깊이 상한({MAX_SUBCHAIN_DEPTH})"}
        sub = run_chain(chain, ctx, dry=dry, _depth=_depth + 1)
        ctx.update(sub.pop("ctx_out", {}))
        st = {"OK": "OK", "DRY": "DRY", "FAIL": "FAIL_SUBCHAIN", "NOT_FOUND": "FAIL_NOT_FOUND"}.get(
            sub["status"], "SUBCHAIN_INCOMPLETE")
        return {"id": sid, "status": st, "chain": chain, "subchain": sub}

    # script 호출
    script = step.get("script")
    if not script:
        return {"id": sid, "status": "SKIP_NO_SCRIPT"}

    script_abs = ROOT / script if not Path(script).is_absolute() else Path(script)
    if not script_abs.exists():
        return {"id": sid, "status": "FAIL_NOT_FOUND", "script": str(script_abs)}

    args, missing = _expand_args(step.get("args", []), ctx)
    interp = _interpreter(script_abs)

    if dry:
        cmd = ([sys.executable] if script_abs.suffix.lower() not in (".sh", ".bat", ".cmd") else (interp or ["?"]))
        res = {"id": sid, "status": "DRY", "cmd": [*cmd, str(script_abs), *args]}
        if missing:
            res["unresolved"] = missing
        return res

    if missing:                                   # "{goal_id}" 같은 글자를 그대로 넘겨 실행하지 않는다
        return {"id": sid, "status": "SKIP_ARGS_UNRESOLVED", "reason": "미해석 변수: " + ", ".join(missing)}
    if interp is None:
        return {"id": sid, "status": "SKIP_NO_INTERPRETER", "reason": f"{script_abs.suffix} 실행기 없음"}

    try:
        r = subprocess.run(
            [*interp, str(script_abs), *args],
            capture_output=True, text=True, timeout=120, cwd=str(ROOT),
            encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
        )
        res = {
            "id": sid,
            "status": "OK" if r.returncode == 0 else f"FAIL({r.returncode})",
            "stdout": (r.stdout or "")[:300],
            "stderr": (r.stderr or "")[:300],
        }
        if r.returncode == 0 and (step.get("outputs") or step.get("_capture")):
            res["_parsed"] = _parse_json(r.stdout)
        return res
    except subprocess.TimeoutExpired:
        return {"id": sid, "status": "TIMEOUT"}
    except Exception as e:
        return {"id": sid, "status": f"ERROR: {e}"}


def run_chain(name: str, inputs: dict, dry: bool = False, _depth: int = 0) -> dict:
    """체인 상태: OK(모든 단계 실행·정상 skip) · DRY · FAIL · INCOMPLETE(필수 단계 미실행 — 완료 아님 · 그 자리에서 멈춤).
    ctx_out = 이 체인이 새로 만든 값 (다음 체인 입력)."""
    chain = load_chain(name)
    if not chain:
        return {"chain": name, "status": "NOT_FOUND"}
    _log(f"[chain] {name} start · inputs={list(inputs.keys())}")
    ctx = {**inputs}
    ctx.setdefault("project_root", str(ROOT))     # 프로젝트 경로를 받는 CLI 용 (YAML 에 경로를 박지 않는다)
    for spec in chain.get("inputs") or []:        # 선언된 기본값만 채운다 (필수 입력은 채우지 않음)
        if isinstance(spec, dict) and "default" in spec and spec.get("name") not in ctx:
            ctx[spec["name"]] = spec["default"]
    results, pending = [], []

    def _out() -> dict:
        return {k: v for k, v in ctx.items() if k not in inputs or inputs[k] is not v}

    for step in chain.get("steps", []) or []:
        res = run_step(step, ctx, dry=dry, _depth=_depth)
        res.pop("_parsed", None)
        results.append(res)
        kind = status_kind(res["status"])
        if kind == "fail":
            on_fail = chain["on_failure"] if "on_failure" in chain else chain.get("on_halt")
            _log(f"[chain] {name} FAIL at {res['id']} · on_failure={on_fail}")
            return {"chain": name, "status": "FAIL", "steps": results, "next_chain": on_fail, "failed_step": res["id"],
                    "ctx_out": _out()}
        if kind == "not_executed":
            pending.append(res["id"])
            if not dry:                           # 앞 단계가 안 돌았는데 뒤 단계를 실행하지 않는다
                _log(f"[chain] {name} INCOMPLETE at {res['id']} ({res['status']})")
                return {"chain": name, "status": "INCOMPLETE", "steps": results, "not_executed": pending,
                        "halted_at": res["id"], "next_chain": None, "resume_chain": name,
                        "declared_next": chain.get("next_chain"), "ctx_out": _out()}
    next_chain = chain.get("next_chain")
    _log(f"[chain] {name} {'DRY' if dry else 'OK'} · next_chain={next_chain}")
    out = {"chain": name, "status": "DRY" if dry else "OK", "steps": results, "next_chain": next_chain, "ctx_out": _out()}
    if pending:
        out["not_executed"] = pending             # dry 미리보기에서도 엔진이 못 돌리는 단계를 드러낸다
    return out


def run_full(start: str, inputs: dict, dry: bool = False, max_hops: int = 10) -> list[dict]:
    """next_chain·on_failure 를 따라간다. 앞 체인의 출력은 다음 체인 입력으로 넘긴다.
    같은 체인 재진입은 MAX_CHAIN_VISITS 회까지 (verify→repair→verify 정상 복귀) · 넘으면 LOOP_DETECTED.
    INCOMPLETE 는 완료가 아니므로 거기서 멈춘다 (resume_chain 부터 --from 으로 재진입)."""
    results = []
    cur = start
    visits: dict = {}
    hops = 0
    ctx = {**inputs}
    while cur and hops < max_hops:
        visits[cur] = visits.get(cur, 0) + 1
        if visits[cur] > MAX_CHAIN_VISITS:
            results.append({"chain": cur, "status": "LOOP_DETECTED", "visits": visits[cur] - 1})
            break
        r = run_chain(cur, ctx, dry=dry)
        ctx.update(r.pop("ctx_out", {}))
        results.append(r)
        if r["status"] in ("NOT_FOUND", "LOOP_DETECTED", "INCOMPLETE"):
            break
        if "outcome" not in inputs:               # 08-learn 입력 (사용자가 준 값은 건드리지 않는다)
            ctx["outcome"] = "fail" if r["status"] == "FAIL" else "success"
        if r["status"] == "FAIL" and "failure_report" not in inputs:
            bad = next((s for s in r["steps"] if s["id"] == r.get("failed_step")), {})
            ctx["failure_report"] = json.dumps({"chain": cur, "step": bad.get("id"), "status": bad.get("status"),
                                                "stderr": bad.get("stderr", ""), "stdout": bad.get("stdout", "")},
                                               ensure_ascii=False)
        cur = r.get("next_chain")
        if r["status"] == "FAIL" and not cur:
            break
        hops += 1
    return results


def summarize(results: list[dict]) -> dict:
    """단계 집계 — 실행 성공 / 정상 조건 skip / 미실행 / 실패 를 따로 센다 (미실행을 완료에 넣지 않는다)."""
    n = {"ok": 0, "dry": 0, "skip": 0, "not_executed": 0, "fail": 0}
    for r in results:
        for s in r.get("steps") or []:
            n["dry" if s["status"] == "DRY" else status_kind(s["status"])] += 1
    return {"steps_executed_ok": n["ok"], "steps_dry_preview": n["dry"], "steps_skipped_by_condition": n["skip"],
            "steps_not_executed": n["not_executed"], "steps_failed": n["fail"],
            "chains": {r["chain"]: r["status"] for r in results}}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--chain", help="단일 chain 실행")
    ap.add_argument("--full", action="store_true", help="start chain 부터 next_chain 따라 전부 실행")
    ap.add_argument("--from", dest="start", default="01-goal", help="--full 시작 chain")
    ap.add_argument("--input", default="{}", help="JSON inputs")
    ap.add_argument("--dry", action="store_true", help="실제 호출 X · 명령만 표시")
    args = ap.parse_args()

    if args.list:
        print(json.dumps({"chains": list_chains()}, ensure_ascii=False, indent=2))
        return 0

    try:
        inputs = json.loads(args.input or "{}")
    except Exception as e:
        print(json.dumps({"error": f"input JSON 파싱 실패: {e}"}, ensure_ascii=False))
        return 2

    if args.full:
        results = run_full(args.start, inputs, dry=args.dry)
    elif args.chain:
        results = [run_chain(args.chain, inputs, dry=args.dry)]
        results[0].pop("ctx_out", None)
    else:
        ap.print_help()
        return 1

    print(json.dumps({"results": results, "summary": summarize(results)}, ensure_ascii=False, indent=2, default=str))
    if all(r["status"] in ("OK", "DRY") for r in results):
        return 0
    # 4 = 실패는 없지만 필수 단계 미실행 (완료 아님) · 1 = 실패·없는 체인·반복 감지
    return 4 if all(r["status"] in ("OK", "DRY", "INCOMPLETE") for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
