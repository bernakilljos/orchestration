"""M02 사례별 근거 연결 (판정 아님 · 구현자는 F/A/R 을 정하지 않는다) — 독립 판정자가 원문을 바로 대조하도록.
각 사례 review_key 에 대해:
  review_lines   : .ai-collab/reviews/R375.md 의 그 key(앞 8자 이상) 가 든 줄 — 줄 번호·원문 (검토 회차 순)
  review_commits : 그 key 가 든 줄을 추가·변경한 검토 커밋 (git log -G) — 첫 지시·재지적 시점
  impl_commits   : 메시지에 key 앞 8자가 든 구현 커밋 (git log --grep) — 첫 제출 이후 재작업 이력
  first_submission: cases.json actual_output.commit (기존 제출 그대로)
  test_nodeids   : 시험 파일에서 key 앞 8자가 든 시험 함수 nodeid (주석·docstring 포함 위치)
자동 키워드 판정 X — 연결만. 사용법: python build_case_links.py <kit> → case-links.json
"""
import json
import re
import subprocess
import sys
from pathlib import Path

KIT = Path(sys.argv[1]).resolve()
BASE = KIT / ".ai-collab" / "evidence" / "R375" / "m02-cases"


def git(*a):
    return subprocess.run(["git", "-C", str(KIT), *a], capture_output=True, text=True, encoding="utf-8",
                          errors="replace").stdout


cases = json.loads((BASE / "cases.json").read_text(encoding="utf-8"))["cases"]
review = (KIT / ".ai-collab" / "reviews" / "R375.md").read_text(encoding="utf-8", errors="replace").splitlines()
tests = sorted((KIT / ".claude" / "scripts" / "tests").glob("test_*.py"))
tsrc = {t: t.read_text(encoding="utf-8", errors="replace").splitlines() for t in tests}
st = json.loads((KIT / ".ai-collab" / "state.json").read_text(encoding="utf-8"))
seen = st.get("review_items_seen") or {}
done = st.get("review_items_done") or {}
IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+|_[a-z][a-z0-9_]{3,}|[a-z]+_[a-z0-9_]{3,}")
out = []
for c in cases:
    key = c["review_key"]
    text = (seen.get(key) or {}).get("text") or c.get("input_instruction") or ""
    head = text[:40]
    origin = [i + 1 for i, ln in enumerate(review) if head and head in ln]
    o_line = origin[0] if origin else None
    o_commit = git("log", "--reverse", "--format=%h %cI", "-S", head, "--", ".ai-collab/reviews/R375.md").split("\n")[0] if head else ""
    idents = sorted({m for m in IDENT.findall(text) if len(m) >= 6})[:8]
    later = []
    if o_line:
        for i, ln in enumerate(review[o_line:], start=o_line + 1):
            hit = [t for t in idents if t in ln]
            if len(hit) >= 2 or (len(idents) == 1 and hit):
                later.append({"line": i, "matched": hit, "text": ln.strip()[:300]})
    sub = c["actual_output"].get("commit") or ""
    changed = [f for f in git("show", "--name-only", "--format=", sub).splitlines() if f] if sub else []
    nodes = []
    for f in changed:
        if not re.search(r"tests/test_.*\.py$", f):
            continue
        t = KIT / f
        cur = None
        for ln in (tsrc.get(t) or []):
            m = re.match(r"\s*def (test_\w+)", ln)
            if m:
                cur = m.group(1)
            if cur and any(x in ln for x in idents):
                nid = f"{f}::{cur}"
                if nid not in nodes:
                    nodes.append(nid)
    out.append({"case_id": c["case_id"], "review_key": key, "first_submission": sub,
                "first_submission_reported": (done.get(key) or {}).get("evidence"),
                "instruction_origin": {"review_line": o_line, "review_commit": o_commit},
                "identifiers": idents,
                "later_review_lines_candidates": later[:30], "later_candidate_count": len(later),
                "first_submission_test_nodeids": nodes[:40], "judgement": None})
(BASE / "case-links.json").write_text(json.dumps({"note": "근거 연결만 · 판정(F/A/R) 없음 · later_review_lines_candidates = 같은 식별자 2개 이상 든 이후 검토 줄(후보 · 재지적 여부는 판정자가 원문으로)",
                                                  "generated_from": git("rev-parse", "HEAD").strip(), "cases": out},
                                                 ensure_ascii=False, indent=1), encoding="utf-8")
for o in out:
    print(o["case_id"], "지시줄", o["instruction_origin"]["review_line"], "식별자", len(o["identifiers"]), "이후후보", o["later_candidate_count"],
          "시험", len(o["first_submission_test_nodeids"]))
