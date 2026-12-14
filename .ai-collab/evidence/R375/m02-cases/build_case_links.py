"""M02 사례별 근거 연결 — 역사적 버전 (판정 아님 · 구현자는 F/A/R 을 정하지 않는다).
각 사례 review_key 에 대해:
  review_lines   : .ai-collab/reviews/R375.md 의 그 key(앞 8자 이상) 가 든 줄 — 줄 번호·원문 (검토 회차 순)
  review_commits : 그 key 가 든 줄을 추가·변경한 검토 커밋 (git log -G) — 첫 지시·재지적 시점
  impl_commits   : 메시지에 key 앞 8자가 든 구현 커밋 (git log --grep) — 첫 제출 이후 재작업 이력
  first_submission: cases.json actual_output.commit (기존 제출 그대로)
  test_nodeids   : 시험 파일에서 key 앞 8자가 든 시험 함수 nodeid (주석·docstring 포함 위치)
  source         : "historical@<sha>" (그 sha의 역사적 본문 사용) 또는 "missing@<sha>" (파일/테스트 미존재)
자동 키워드 판정 X — 연결만. 사용법: python build_case_links.py <kit> → case-links-historical.json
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


def get_file_at_commit(sha, path):
    """sha 에서 path의 내용을 읽고, 없으면 None."""
    result = subprocess.run(["git", "-C", str(KIT), "show", f"{sha}:{path}"],
                            capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode == 0:
        return result.stdout.splitlines()
    return None


cases = json.loads((BASE / "cases.json").read_text(encoding="utf-8"))["cases"]
review = (KIT / ".ai-collab" / "reviews" / "R375.md").read_text(encoding="utf-8", errors="replace").splitlines()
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
        # 역사적 버전 읽기
        hist_lines = get_file_at_commit(sub, f)
        source_tag = f"historical@{sub}" if hist_lines is not None else f"missing@{sub}"
        lines_to_read = hist_lines if hist_lines is not None else []
        cur = None
        for ln in lines_to_read:
            m = re.match(r"\s*def (test_\w+)", ln)
            if m:
                cur = m.group(1)
            if cur and any(x in ln for x in idents):
                nid = f"{f}::{cur}"
                if nid not in nodes:
                    nodes.append({"nodeid": nid, "source": source_tag})
    out.append({"case_id": c["case_id"], "review_key": key, "first_submission": sub,
                "first_submission_reported": (done.get(key) or {}).get("evidence"),
                "instruction_origin": {"review_line": o_line, "review_commit": o_commit},
                "identifiers": idents,
                "later_review_lines_candidates": later[:30], "later_candidate_count": len(later),
                "first_submission_test_nodeids": nodes[:40], "judgement": None})
# 역사적 버전 output 저장
(BASE / "case-links-historical.json").write_text(json.dumps({"note": "근거 연결 (역사적) · 판정(F/A/R) 없음 · source = historical@sha or missing@sha",
                                                            "generated_from": git("rev-parse", "HEAD").strip(), "cases": out},
                                                           ensure_ascii=False, indent=1), encoding="utf-8")
# 비교용 요약 보고
comparison_lines = ["# 역사적 테스트 nodeids 비교\n"]
comparison_lines.append(f"생성: {git('rev-parse', 'HEAD').strip()}\n")
comparison_lines.append(f"대상 커밋: {cases[0]['actual_output'].get('commit', 'N/A') if cases else 'N/A'}\n\n")
comparison_lines.append("## 변경 사항\n\n")
comparison_lines.append("| 사례 | nodeids | source | 비고 |\n")
comparison_lines.append("|---|---|---|---|\n")
missing_count = 0
for o in out:
    nodes = o["first_submission_test_nodeids"]
    if not nodes:
        source_status = "EMPTY"
    elif all(isinstance(n, dict) and n.get("source", "").startswith("missing@") for n in nodes):
        source_status = "ALL_MISSING"
        missing_count += 1
    elif any(isinstance(n, dict) and n.get("source", "").startswith("missing@") for n in nodes):
        source_status = "PARTIAL_MISSING"
    else:
        source_status = "HISTORICAL"

    num_nodes = len(nodes)
    comparison_lines.append(f"| {o['case_id']} | {num_nodes} | {source_status} | |\n")

comparison_lines.append(f"\n**요약**: 전체 {len(out)} 사례, missing 포함 {missing_count} 사례\n")
(BASE / "case-links-historical.md").write_text("".join(comparison_lines), encoding="utf-8")

# 콘솔 출력
for o in out:
    nodes = o["first_submission_test_nodeids"]
    missing_or_hist = "MISSING" if (nodes and any(isinstance(n, dict) and n.get("source", "").startswith("missing@") for n in nodes)) else "HIST"
    print(o["case_id"], "지시줄", o["instruction_origin"]["review_line"], "식별자", len(o["identifiers"]), "이후후보", o["later_candidate_count"],
          "시험", len(nodes), f"({missing_or_hist})")
