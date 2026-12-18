"""읽기 전용 재생: 실제 저장소의 USER-DECISION 커밋 × (key, 기준) 에 대해 수정 전(HEAD 판)·후(작업본) _user_decision_commit 판정 비교."""
import importlib.util, json, os, subprocess, sys, types
root, head_py, out = sys.argv[1], sys.argv[2], sys.argv[3]
os.environ["CLAUDE_PROJECT_DIR"] = root

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

old = load("acr_old", head_py)
new = load("acr_new", os.path.join(root, ".claude", "scripts", "ai-collab-report.py"))
assert str(old.ROOT) == str(new.ROOT)
memo = {}
class Sub:
    def __getattr__(self, a): return getattr(subprocess, a)
    def run(self, args, **kw):
        k = tuple(map(str, args))
        if "merge-base" in k:
            if k not in memo: memo[k] = subprocess.run(args, **kw)
            return memo[k]
        return subprocess.run(args, **kw)
for m in (old, new):
    m.subprocess = Sub()
    g, gm = m._git, {}
    m._git = (lambda g, gm: lambda *a: gm[a] if a in gm else gm.setdefault(a, g(*a)))(g, gm)
    f, fm = m._added_outside_fence, {}
    m._added_outside_fence = (lambda f, fm: lambda c, p: fm[(c, p)] if (c, p) in fm else fm.setdefault((c, p), f(c, p)))(f, fm)
    lc = m._local_commits()
    m._local_commits = (lambda lc: lambda: lc)(lc)
    st0 = m._state()
    m._state = (lambda s: lambda: s)(st0)

st = new._state()
ref = new._remote_ref()
seen = st.get("review_items_seen") or {}
crit = st.get("review_items_criteria") or {}
reqd = st.get("review_items_required") or {}
def git(*a):
    return subprocess.run(["git", "-C", root, *a], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
rows, diffs = [], []
# (1) 실제로 기록된 user_accepted
rec = []
for k, c in crit.items():
    for name, v in c.items():
        if v.get("state") == "user_accepted":
            rid = (seen.get(k) or {}).get("rid", "")
            ev = v.get("decision") or v.get("evidence") or ""
            a, b = old._user_decision_commit(ev, rid, k, name), new._user_decision_commit(ev, rid, k, name)
            rec.append({"rid": rid, "key": k, "name": name, "decision_recorded": v.get("decision"), "old": a[:8], "new": b[:8], "same": a == b})
# (2) 전수 행렬: USER-DECISION 을 추가한 원격 커밋 × 그 요청의 모든 key × (등록 기준 + 미등록 탐침 기준)
rids = sorted({v.get("rid") for v in seen.values() if isinstance(v, dict) and v.get("rid")})
total = acc_old = acc_new = 0
commits_by_rid = {}
for rid in rids:
    path = f".ai-collab/reviews/{rid}.md"
    shas = [x for x in git("log", "--format=%H", "-GUSER-DECISION", ref, "--", path).split() if x]
    if not shas: continue
    commits_by_rid[rid] = len(shas)
    keys = [k for k, v in seen.items() if isinstance(v, dict) and v.get("rid") == rid]
    for sha in shas:
        for k in keys:
            names = sorted(set((reqd.get(k) or {}).get("names") or []) | set(crit.get(k) or {}) | {"탐침기준X"})
            for name in names:
                a = old._user_decision_commit(sha, rid, k, name); b = new._user_decision_commit(sha, rid, k, name)
                total += 1; acc_old += bool(a); acc_new += bool(b)
                if bool(a) != bool(b):
                    diffs.append({"rid": rid, "commit": sha[:8], "key": k, "name": name, "old": bool(a), "new": bool(b)})
json.dump({"remote_ref": ref, "recorded": rec, "matrix": {"commits_by_rid": commits_by_rid, "pairs": total, "accepted_old": acc_old, "accepted_new": acc_new, "diffs": diffs}},
          open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("recorded", len(rec), "same", sum(r["same"] for r in rec), "| matrix pairs", total, "old", acc_old, "new", acc_new, "diffs", len(diffs), commits_by_rid)
