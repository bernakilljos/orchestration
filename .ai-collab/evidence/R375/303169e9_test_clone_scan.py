#!/usr/bin/env python
"""R375 303169e9 - 시험 함수 clone 후보 스캔 (읽기 전용 분석 도구).

시험·생산 코드를 수정/삭제하지 않는다. 결과 md/json 두 파일만 쓴다.
 - Type-1/2: 정규화 AST 지문 완전 일치 (변수명·상수 값·주석·docstring 제거)
 - Type-3  : 토큰 집합 Jaccard >= THRESH
 - 같은 호출 묶음: 같은 (호출대상, 인수 지문) 집합을 부르는 시험
사용: python 303169e9_test_clone_scan.py [--thresh 0.9] [--min-nodes 25]
"""
import argparse
import ast
import hashlib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
TESTS = ROOT / ".claude" / "scripts" / "tests"
EVID = ROOT / ".ai-collab" / "evidence"
STATE = ROOT / ".claude" / "state"
OUT_DIR = Path(__file__).resolve().parent

NOISE_CALLS = {
    "len", "str", "int", "set", "list", "dict", "tuple", "isinstance", "open", "range", "sorted",
    "print", "bool", "float", "any", "all", "sum", "min", "max", "enumerate", "zip", "getattr",
    "hasattr", "Path", "join", "format", "append", "get", "items", "keys", "values", "read_text",
    "write_text", "exists", "mkdir", "strip", "split", "lower", "upper", "startswith", "endswith",
    "raises", "dumps", "loads", "str", "repr", "setattr", "monkeypatch", "setenv", "delenv",
}
REVERSE_RE = re.compile(r"reverse|pre_fix|prefix_fail|역검증|before_fix|old_version", re.I)
REGRESS_RE = re.compile(r"regress|hardening|fixed|lock|pin", re.I)


class Norm(ast.NodeTransformer):
    def visit_Name(self, n):
        return ast.copy_location(ast.Name(id="_", ctx=n.ctx), n)

    def visit_arg(self, n):
        return ast.copy_location(ast.arg(arg="_", annotation=None), n)

    def visit_Constant(self, n):
        v = n.value
        if isinstance(v, bool) or v is None:
            return n
        return ast.copy_location(ast.Constant(value=type(v).__name__), n)

    def visit_Attribute(self, n):
        self.generic_visit(n)
        return n


def strip_doc(body):
    if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
            and isinstance(body[0].value.value, str):
        return body[1:]
    return body


def tokens_of(fn):
    toks = set()
    prev = None
    for n in ast.walk(fn):
        t = type(n).__name__
        toks.add(t)
        if isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "?")
            toks.add("call:" + name)
        if isinstance(n, ast.Attribute):
            toks.add("attr:" + n.attr)
        for c in ast.iter_child_nodes(n):
            toks.add(t + ">" + type(c).__name__)
    return toks


def call_signature(fn):
    sig = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", None)
            if not name or name in NOISE_CALLS or name.startswith("assert") or name.startswith("test_"):
                continue
            try:
                args = ast.dump(ast.Tuple(elts=list(n.args), ctx=ast.Load())) + \
                    "|".join(sorted(k.arg or "**" for k in n.keywords))
            except Exception:
                args = ""
            sig.add((name, hashlib.md5(args.encode()).hexdigest()[:8]))
    return frozenset(sig)


def collect():
    items = []
    errs = []
    for p in sorted(TESTS.glob("test_*.py")):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except Exception as e:  # noqa
            errs.append((p.name, str(e)[:100]))
            continue
        todo = []
        for n in tree.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test"):
                todo.append((n, ""))
            elif isinstance(n, ast.ClassDef):
                for m in n.body:
                    if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and m.name.startswith("test"):
                        todo.append((m, n.name + "::"))
        for fn, cls in todo:
            param = any("parametrize" in ast.dump(d) for d in fn.decorator_list)
            fn.body = strip_doc(fn.body)
            raw_sig = call_signature(fn)
            nodes = sum(1 for _ in ast.walk(fn))
            fn2 = ast.fix_missing_locations(Norm().visit(ast.parse(ast.unparse(fn)).body[0]))
            fn2.name = "_"
            fn2.decorator_list = []
            dump = ast.dump(fn2)
            items.append({
                "id": f"{p.name}::{cls}{fn.name}", "file": p.name, "nodes": nodes,
                "fp": hashlib.sha1(dump.encode()).hexdigest()[:16], "toks": tokens_of(fn2),
                "csig": raw_sig, "param": param,
            })
    return items, errs


def evidence_index():
    texts = []
    for p in EVID.rglob("*"):
        if p.is_file() and p.suffix.lower() in {".md", ".json", ".txt", ".log", ".py"} and p.name != Path(__file__).name \
                and not p.name.startswith("303169e9_"):
            try:
                texts.append((str(p.relative_to(ROOT)), p.read_text(encoding="utf-8", errors="replace")))
            except Exception:
                pass
    return texts


def protect(it, ev_cache, evtexts):
    reasons = []
    name = it["id"].lower()
    if REVERSE_RE.search(name):
        reasons.append("역검증 시험(이름)")
    if it["file"] not in ev_cache:
        ev_cache[it["file"]] = [r for r, t in evtexts if it["file"] in t][:3]
    if ev_cache[it["file"]]:
        reasons.append("다른 R/key 증거 인용(파일)")
    if it["param"]:
        reasons.append("parametrize(실행 수 != 함수 수)")
    if REGRESS_RE.search(it["file"]):
        reasons.append("회귀 고정 시험 파일(이름 패턴)")
    return reasons


def gate_times():
    t = {}
    for f in STATE.glob("regression-gate.*.json"):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        for ph in ("parallel",):
            for s in (d.get(ph) or {}).get("slowest", []) or []:
                k = s.get("test", "").replace("tests/", "")
                t[k] = max(t.get(k, 0), s.get("sec", 0))
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--thresh", type=float, default=0.9)
    ap.add_argument("--min-nodes", type=int, default=25)
    a = ap.parse_args()
    items, errs = collect()
    big = [i for i in items if i["nodes"] >= a.min_nodes]
    # Type-1/2
    by_fp = defaultdict(list)
    for i in big:
        by_fp[i["fp"]].append(i)
    exact = [g for g in by_fp.values() if len(g) > 1]
    exact_ids = {i["id"] for g in exact for i in g}
    # Type-3
    cand = sorted(big, key=lambda i: len(i["toks"]))
    pairs = []
    for x in range(len(cand)):
        a_ = cand[x]
        la = len(a_["toks"])
        for y in range(x + 1, len(cand)):
            b_ = cand[y]
            lb = len(b_["toks"])
            if la / lb < a.thresh:
                if lb > la / a.thresh:
                    break
                continue
            if a_["fp"] == b_["fp"]:
                continue
            inter = len(a_["toks"] & b_["toks"])
            j = inter / (la + lb - inter)
            if j >= a.thresh:
                pairs.append((a_, b_, round(j, 3)))
    # union-find into groups
    par = {}

    def f(x):
        par.setdefault(x, x)
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x
    byid = {i["id"]: i for i in big}
    pj = {}
    for a_, b_, j in pairs:
        par[f(a_["id"])] = f(b_["id"])
        pj[(a_["id"], b_["id"])] = j
    g3 = defaultdict(list)
    for a_, b_, j in pairs:
        g3[f(a_["id"])].extend([a_["id"], b_["id"]])
    near = []
    for k, v in g3.items():
        ids = sorted(set(v))
        js = [j for (x, y), j in pj.items() if x in ids and y in ids]
        near.append({"ids": ids, "max_j": max(js), "min_j": min(js)})
    # same call signature
    by_sig = defaultdict(list)
    for i in items:
        if len(i["csig"]) >= 2:
            by_sig[i["csig"]].append(i)
    samecall = [g for g in by_sig.values() if len(g) > 1 and len({x["file"] for x in g}) > 1]

    evtexts = evidence_index()
    ev_cache = {}
    times = gate_times()

    def mk_group(group_items, kind, sim, why):
        mem = []
        for i in group_items:
            r = protect(i, ev_cache, evtexts)
            mem.append({"id": i["id"], "nodes": i["nodes"], "keep_reasons": r,
                        "sec": times.get(i["id"].split("::", 1)[0] + "::" + i["id"].split("::", 1)[1].replace("::", "::"), None)})
        # 삭제 후보 아님 = 모든 멤버 보존 사유 있음 or 최소 1개만 남기면 되므로 보존 사유 없는 멤버만 후보
        reducible = [m for m in mem if not m["keep_reasons"]]
        # 최소 1개는 남긴다
        n_removable = min(len(reducible), len(mem) - 1)
        return {"kind": kind, "sim": sim, "why": why, "members": mem,
                "removable_if_approved": n_removable}

    groups = []
    for g in exact:
        groups.append(mk_group(g, "Type-1/2 완전 중복", 1.0, "정규화 AST 지문 동일"))
    for n in near:
        its = [byid[i] for i in n["ids"] if i not in exact_ids or True]
        groups.append(mk_group(its, "Type-3 유사", n["max_j"], f"토큰 Jaccard {n['min_j']}~{n['max_j']}"))
    for g in samecall:
        groups.append(mk_group(g, "같은 생산 호출 묶음", None, "같은 (호출대상, 인수) 집합 ≥2개 · 서로 다른 파일"))

    summ = {}
    for k in ("Type-1/2 완전 중복", "Type-3 유사", "같은 생산 호출 묶음"):
        gs = [g for g in groups if g["kind"] == k]
        summ[k] = {"groups": len(gs), "members": sum(len(g["members"]) for g in gs),
                   "removable_if_approved": sum(g["removable_if_approved"] for g in gs)}
    reasons = defaultdict(int)
    for g in groups:
        for m in g["members"]:
            if not m["keep_reasons"]:
                reasons["보존 사유 없음(검토 대상)"] += 1
            for r in m["keep_reasons"]:
                reasons[r] += 1
    res = {"tests_total": len(items), "tests_scanned_min_nodes": len(big), "min_nodes": a.min_nodes,
           "thresh": a.thresh, "parse_errors": errs, "summary": summ, "keep_reason_dist": dict(reasons),
           "timed_tests_known": len(times), "groups": groups}
    (OUT_DIR / "303169e9_test_clone_20261222.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")

    L = ["# R375 303169e9 시험 clone 후보 스캔 (읽기 전용 · 삭제 없음)", "",
         f"- 시험 함수 {len(items)}개 파싱 (파일 {len(set(i['file'] for i in items))}개) · 노드 {a.min_nodes}+ 대상 {len(big)}개 · parse 오류 {len(errs)}",
         f"- 임계: Type-3 Jaccard >= {a.thresh}", "", "## 요약", "",
         "| 종류 | 묶음 | 멤버 | 승인 시 줄일 수 있는 최대 수 |", "|---|---|---|---|"]
    for k, v in summ.items():
        L.append(f"| {k} | {v['groups']} | {v['members']} | {v['removable_if_approved']} |")
    L += ["", "## 보존 사유 분포 (멤버 단위, 중복 계수)", ""]
    for k, v in sorted(reasons.items(), key=lambda x: -x[1]):
        L.append(f"- {k}: {v}")
    L += ["", f"## 시간 [{'부분 측정' if times else '미측정'}]",
          f"- 게이트 json 에는 시험별 시간이 `parallel.slowest` 상위 목록만 있음 (알려진 시험 {len(times)}개). 후보 대부분 [미측정].", "",
          "## 묶음 목록 (종류별 상위 40, 완전 중복 우선)", ""]
    shown = 0
    for k in ("Type-1/2 완전 중복", "Type-3 유사", "같은 생산 호출 묶음"):
        gs = sorted([g for g in groups if g["kind"] == k], key=lambda g: -len(g["members"]))[:40]
        L.append(f"### {k}")
        for g in gs:
            L.append(f"- sim={g['sim']} · {g['why']} · 줄일 수 있는 최대 {g['removable_if_approved']}")
            for m in g["members"][:6]:
                kr = ",".join(m["keep_reasons"]) or "보존사유 없음"
                L.append(f"  - `{m['id']}` (nodes {m['nodes']}) [{kr}]")
            if len(g["members"]) > 6:
                L.append(f"  - ... 외 {len(g['members']) - 6}")
        L.append("")
    L += ["## 한계 [추정]", "- 토큰 Jaccard 는 구조 유사도이며 의미 동치가 아님 (Type-4 미탐지).",
          "- 같은 호출 묶음은 인수 지문까지 같은 경우만 (fixture 값이 다르면 제외).",
          "- parametrize 시험은 함수 수 != 실행 수. 실행 수 기준 축소 효과는 [미측정].",
          "- 이 목록은 후보일 뿐 삭제 지시 아님 (기존 계약 덮어쓰기 금지)."]
    (OUT_DIR / "303169e9_test_clone_20261222.md").write_text("\n".join(L) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps({"summary": summ, "keep": dict(reasons), "total": len(items), "scanned": len(big), "errs": len(errs)},
                     ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
