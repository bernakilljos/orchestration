"""R375 빠른 종결 후보 제출표 생성 — 원장의 «남은 기준»과 통과 게이트의 실제 시험 결과를 연결 (읽기 전용 · 판정 아님).
사용: python -X utf8 .ai-collab/evidence/R375/fast_closure_submission_20261217.py <게이트 트리 앞 12자리> <보고 커밋>"""
import base64
import collections
import hashlib
import json
import re
import subprocess
import sys
import zlib
from pathlib import Path

R = Path(__file__).resolve().parents[3]
tree, head = sys.argv[1], sys.argv[2]
raw = (R / f".claude/state/regression-gate.{tree}.json").read_bytes()
g = json.loads(raw)
res = {}
for ph in ("symbol_first", "targeted_first", "rest_phase"):
    for e in ((g.get(ph) or {}).get("phase_evidence") or {}).get("run_events") or []:
        o = e.get("outcomes") or dict(x.rsplit("\t", 1) for x in zlib.decompress(base64.b64decode(e["outcomes_packed"]["z"])).decode().split("\n") if "\t" in x)
        res.update({k: (v if isinstance(v, str) else json.dumps(v)) for k, v in o.items()})


def blob(p):
    return subprocess.run(["git", "-C", str(R), "rev-parse", f"{head}:{p}"], capture_output=True, text=True).stdout.strip()[:12]


def line(sel):
    """시험 이름(또는 파일) → 실제 결과 집계."""
    f, _, t = sel.partition("::")
    hit = {k: v for k, v in res.items() if k.split("::")[0].endswith("/" + f) and (not t or k.split("::")[-1].split("[")[0] == t)}
    c = collections.Counter(hit.values())
    return " · ".join(f"{n} {a}" for a, n in sorted(c.items())) or "이 게이트에 없음"


st = json.loads((R / ".ai-collab/state.json").read_text(encoding="utf-8"))
ev = ".ai-collab/evidence/R375/"
idx = (R / ev / "closure_index_20261217.md").read_text(encoding="utf-8")
m1521 = collections.defaultdict(list)
for n, t in re.findall(r"^\| (\S+) \| `(test_\S+::\S+)` \|", idx[idx.index("## 3."):], re.M):
    m1521[n].append(t)
D = "test_r375_df85_"
CAND = {   # 항목: (쉬운 설명, 문서, {기준: 시험})
    "1521b7a7": ("작업이 남았는데 멈추거나, 다른 세션 일 때문에 못 멈추는 문제를 막는 검사", ["closure_index_20261217.md"], m1521),
    "5b3bc151": ("오래 켜 둬도 기록이 무한히 쌓이지 않는지", ["5b3b_idle_queue_result.md", "5b3b_idle_queue_result.jsonl"], {"idle장시간_큐회수상한": []}),
    "a56dc4a2": ("Git·SVN·둘 다·없음 환경에서 모두 동작하는지", ["a56dc4a2_vcs_consumer_matrix_20261217.md", "a56dc4a2_vcs_consumer_matrix_20261217.json"],
                 {n: ["test_r375_88_vcs_capability.py"] for n in ("전체E2E", "중첩분리읽기전용동시세션행렬", "전체E2E_중첩분리읽기전용동시세션행렬")}),
    "7131114a": ("전파할 대상을 찾고, 커밋 안 된 파일을 잘못 덮지 않는지", ["df8554c9_discovery_policy_20261217.md"],
                 {"대상발견호환성dirty검사": [D + "propagate_discovery_20261214.py", "test_r375_parallel_propagation_20261214.py"]}),
    "df8554c9": ("여러 프로젝트에 킷을 안전하게 전파하는지", ["df8554c9_discovery_policy_20261217.md"],
                 {"공통정책override분리": ["test_r375_parallel_propagation_20261214.py::test_target_policy_is_really_consumed_on_apply", "test_merge_pin_20261130.py"],
                  "dryrun_diff호환성": [D + "propagate_discovery_20261214.py"],
                  "격리fixture실패롤백": [D + "txn_journal_20261214.py", D + "real_kill_20261215.py"]}),
    "8f39808f": ("과거 기억을 정확히 찾아오는지", ["8f39808f_recency_supersession_20261216.md", "8f39808f_holdout_after_rebuild_20261215.json", "8f39808f_supersession_20261216.json"],
                 {"최신성": [], "RSS토큰비용계측": []}),
}
out = [f"# R375 빠른 종결 후보 제출 (2026-12-17)", "",
       f"- 기준 커밋 `{head}` · 게이트 `{tree}` 상태 **{g['status']}** · 시험 {len(res)}건 · 원본 JSON sha256 `{hashlib.sha256(raw).hexdigest()[:16]}` (로컬 보관)",
       "- 이 표는 제출 자료이며 승인이 아니다. 시험 결과 열은 위 게이트의 실행 기록에서 자동으로 읽었다. 문서 해시는 기준 커밋의 blob 이다.",
       "- **요청: 기준별로 인정 또는 부족분 한 줄.** 원장 기준 이름을 그대로 썼다.", ""]
for k8, (desc, docs, crit) in CAND.items():
    key = next(k for k in st["review_items_seen"] if k.startswith(k8) and st["review_items_seen"][k]["rid"] == "R375")
    allc = list(dict.fromkeys(list((st["review_items_required"].get(key) or {}).get("names") or []) + list(st["review_items_criteria"].get(key) or {})))
    cs = st["review_items_criteria"].get(key) or {}
    left = [n for n in allc if cs.get(n, {}).get("state") not in ("verified", "user_accepted")]
    out += [f"## {key} ({desc})", "", "증거 문서: " + " · ".join(f"`{d}` ({blob(ev + d) or '이번 커밋에 추가'})" for d in docs), "", "| 남은 기준 | 원장 상태 | 시험 → 실제 결과 |", "|---|---|---|"]
    for n in left:
        t = crit.get(n)
        out.append(f"| `{n}` | {cs.get(n, {}).get('state', '기록 없음')} | " + ("이번 제출에 없음" if t is None else "문서의 실측값으로 판정 요청" if not t else "<br>".join(f"`{x}` → {line(x)}" for x in t)) + " |")
    out.append("")
(R / ev / "fast_closure_submission_20261217.md").write_text("\n".join(out), encoding="utf-8", newline="\n")
print("\n".join(out))
