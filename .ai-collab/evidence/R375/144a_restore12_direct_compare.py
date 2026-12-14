"""R375 144a24cc «복원12건_원문SHA트리대조» 직접 대조 (읽기 전용 · 재실행 가능).
각 보고서 R363~R374: ① 원문 = 808ed6c7 판 YAML 머리 뒤 첫 «## » 앞 비어 있지 않은 줄들(바이트) → 현재 HEAD 판 안 같은 줄 블록 존재(바이트 일치)
② 원 head(808ed6c7 판 head_commit)·현재 판 head_commit 40자리 rev-parse·main 조상 ③ 각 head 의 tree(git rev-parse <sha>^{tree})
④ 현재 보고서의 «passed» 시험 줄과 regression-gate.<tree12>.json 의 tree·summary 직접 대조 (같은 트리 = 그 head 의 시험 · 다른 트리 = 그 head 시험 아님).
출력 = JSON(표준 출력). 쓰기 없음."""
import hashlib, json, re, subprocess as sp, sys
from pathlib import Path

ROOT = Path(sp.check_output(["git", "rev-parse", "--show-toplevel"], text=True).strip())
BASE = "808ed6c7"


def git(*a, check=True):
    r = sp.run(["git", "-C", str(ROOT), *a], capture_output=True)
    if check and r.returncode:
        return None
    return r.stdout


def head_of(txt: str):
    m = re.search(r'^head_commit:\s*"?([0-9a-f]{7,40})"?', txt, re.M)
    return m.group(1) if m else None


def original_lines(txt: str) -> list:
    body = txt.split("\n---\n", 1)[1] if txt.startswith("---") and "\n---\n" in txt else txt
    out = []
    for ln in body.splitlines():
        if ln.startswith("## "):
            break
        if ln.strip():
            out.append(ln)
    return out


rows = []
gates = {p.name.split(".")[1]: json.loads(p.read_text(encoding="utf-8"))
         for p in (ROOT / ".claude" / "state").glob("regression-gate.*.json") if re.fullmatch(r"regression-gate\.[0-9a-f]{12}\.json", p.name)}
for n in range(363, 375):
    rel = f".ai-collab/reports/R{n}.md"
    old = (git("show", f"{BASE}:{rel}") or b"").decode("utf-8")
    cur = (ROOT / rel).read_text(encoding="utf-8")
    orig = original_lines(old)
    present = "\n".join(orig) in cur if orig else False
    heads = {}
    for tag, sha in (("원", head_of(old)), ("현재", head_of(cur))):
        full = (git("rev-parse", "--verify", "-q", f"{sha}^{{commit}}") or b"").decode().strip() if sha else ""
        anc = bool(full) and sp.run(["git", "-C", str(ROOT), "merge-base", "--is-ancestor", full, "HEAD"]).returncode == 0
        tree = (git("rev-parse", f"{full}^{{tree}}") or b"").decode().strip() if full else ""
        heads[tag] = {"sha": full, "main_ancestor": anc, "tree": tree}
    tl = [ln.strip() for ln in cur.splitlines() if re.search(r"\b\d+ passed\b", ln)]
    gate_match = []
    for ln in tl[:3]:
        m = re.search(r"\b(\d+) passed\b", ln)
        hit = [g for g, d in gates.items() if re.search(rf"\b{m.group(1)} passed\b", str(d.get("summary") or ""))]
        gate_match.append({"line": ln[:200], "gate_trees": [gates[g].get("tree") for g in hit],
                           "same_as_current_head_tree": any(gates[g].get("tree") == heads["현재"]["tree"] for g in hit)})
    rows.append({"request": f"R{n}", "orig_lines": len(orig), "orig_sha1": hashlib.sha1("\n".join(orig).encode()).hexdigest()[:10],
                 "orig_present_bytes_equal": present, "heads": heads, "test_lines": gate_match})
json.dump({"base": BASE, "head": (git("rev-parse", "HEAD") or b"").decode().strip(), "rows": rows,
           "summary": {"orig_present": sum(r["orig_present_bytes_equal"] for r in rows), "total": len(rows),
                       "heads_ok": sum(all(h["sha"] and h["main_ancestor"] for h in r["heads"].values()) for r in rows)}},
          sys.stdout, ensure_ascii=False, indent=1)
