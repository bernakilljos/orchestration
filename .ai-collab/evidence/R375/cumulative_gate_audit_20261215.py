#!/usr/bin/env python3
"""R375 누적 병렬 회귀 게이트 감사 집계 (읽기 전용 · 시험 실행 X · 쓰기 X).

입력: 저장소 안 이미 만들어진 기록만
  .claude/logs/regression-gate-history.jsonl (+ polluted 사본) · .claude/state/regression-gate.*.json ·
  .claude/logs/gate-reuse.log · .claude/state/dispatch-log.jsonl · .claude/state/gate-snapshots/*.json ·
  소스 정적 grep (gate-isolated.py · independent_verifier.py · request-ledger.py)
출력: 표준 출력 (md 문서 수치는 이 출력에서만 옮김). 경로는 이 파일 위치 기준 상대.
실행: python -X utf8 .ai-collab/evidence/R375/cumulative_gate_audit_20261215.py
"""
from __future__ import annotations

import collections
import glob
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
KST = timezone(timedelta(hours=9))


def ts(e):
    return datetime.fromtimestamp(float(e), KST).strftime("%m-%d %H:%M") if e else "-"


def jl(p):
    out, bad = [], 0
    try:
        for ln in Path(p).read_text(encoding="utf-8", errors="replace").splitlines():
            if not ln.strip():
                continue
            try:
                out.append(json.loads(ln))
            except ValueError:
                bad += 1
    except OSError:
        return [], -1
    return out, bad


def max_overlap(iv):
    ev = sorted([(a, 1) for a, b in iv] + [(b, -1) for a, b in iv], key=lambda x: (x[0], x[1]))
    cur = mx = 0
    for _, d in ev:
        cur += d
        mx = max(mx, cur)
    return mx


def union_len(iv):
    tot, end = 0, None
    for a, b in sorted(iv):
        if end is None or a > end:
            tot += b - a
            end = b
        elif b > end:
            tot += b - end
            end = b
    return tot


def grep(rel, rx, limit=6):
    p = ROOT / rel
    out = []
    try:
        for i, ln in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if re.search(rx, ln):
                out.append(f"{rel}:{i}: {ln.strip()[:150]}")
                if len(out) >= limit:
                    break
    except OSError:
        out.append(f"{rel}: 읽기 실패")
    return out


# ───────── 1. 이력 (history) ─────────
H, hbad = jl(ROOT / ".claude/logs/regression-gate-history.jsonl")
P, pbad = jl(ROOT / ".claude/logs/regression-gate-history.polluted-20261214.jsonl")
print("## S1 history")
print(f"rows={len(H)} bad_lines={hbad} polluted_rows={len(P)} polluted_bad={pbad}")
print("status:", dict(collections.Counter(r.get("status") for r in H)))
print("polluted status:", dict(collections.Counter(r.get("status") for r in P)))
print("full:", dict(collections.Counter(bool(r.get("full")) for r in H)))
print("tests_selected:", dict(collections.Counter(r.get("tests_selected") for r in H)))
print("reused_from non-null:", sum(1 for r in H if r.get("reused_from")))
print("rows with run field:", sum(1 for r in H if r.get("run")), "in_pytest:", sum(1 for r in H if (r.get("run") or {}).get("in_pytest")),
      "isolated:", sum(1 for r in H if (r.get("run") or {}).get("isolated")))
print("first/last:", ts(H[0]["at"]), ts(H[-1]["at"]))
passsec = [r["sec"] for r in H if r.get("status") == "pass" and r.get("sec")]
allsec = [r["sec"] for r in H if r.get("sec")]
print("sec(all with sec): n=%d min=%.0f max=%.0f mean=%.0f total_h=%.2f" % (len(allsec), min(allsec), max(allsec), sum(allsec) / len(allsec), sum(allsec) / 3600))
print("sec(pass): n=%d mean=%.0f" % (len(passsec), sum(passsec) / len(passsec)))
mw = [r for r in H if r.get("memory_wait")]
print("memory_wait rows=%d waited_sec==301: %d" % (len(mw), sum(1 for r in mw if r["memory_wait"].get("waited_sec") == 301)))
blocked = [r for r in H if r.get("status") == "blocked"]
print("blocked=%d with_memory_wait=%d without=%d" % (len(blocked), sum(1 for r in blocked if r.get("memory_wait")), sum(1 for r in blocked if not r.get("memory_wait"))))
# 같은 트리 반복 실행 (재사용 기회)
bytree = collections.defaultdict(list)
for r in H:
    bytree[r["tree"]].append(r)
dups = {t: v for t, v in bytree.items() if len(v) > 1}
print("distinct_trees=%d trees_with_multiple_rows=%d" % (len(bytree), len(dups)))
dup_full_runs = sum(1 for v in dups.values() for r in v if r.get("sec"))
print("rows_with_sec_in_multi_row_trees:", dup_full_runs, "extra_runs_after_first(with sec):",
      sum(max(0, sum(1 for r in v if r.get("sec")) - 1) for v in dups.values()))
for t, v in dups.items():
    print("  dup", t[:8], [(r["status"], r.get("sec")) for r in v])
# 직렬 간격: 전체 회귀 행(sec 있음)의 [종료-sec, 종료] 구간 겹침
iv = [(r["at"] - r["sec"], r["at"]) for r in H if r.get("sec")]
print("history intervals n=%d max_overlap=%d sum_h=%.2f union_h=%.2f" % (len(iv), max_overlap(iv), sum(b - a for a, b in iv) / 3600, union_len(iv) / 3600))
print("history table (KST · tree8 · status · full · passed · sec · tests_sel · mem_wait%/peak%):")
for i, r in enumerate(H, 1):
    md = r.get("memory_wait") or {}
    d = r.get("during") or {}
    print("  %2d | %s | %s | %-17s | %s | %s | %s | %s | %s/%s" % (
        i, ts(r["at"]), r["tree"][:8], r["status"], "F" if r.get("full") else "-", r.get("passed"), r.get("sec"),
        r.get("tests_selected"), md.get("percent"), d.get("peak_pct")))

# ───────── 2. 게이트 결과 파일 ─────────
files = sorted(glob.glob(str(ROOT / ".claude/state/regression-gate.*.json")), key=os.path.getmtime)
S = []
for f in files:
    try:
        d = json.loads(Path(f).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {"_bad": True}
    d["_f"] = os.path.basename(f)
    d["_mt"] = os.path.getmtime(f)
    S.append(d)
print("\n## S2 state files")
print("files=%d (정본 regression-gate.json 포함)" % len(S))
print("status:", dict(collections.Counter(d.get("status") for d in S)))
print("with isolated:", sum(1 for d in S if d.get("isolated")), "with snapshot key:", sum(1 for d in S if d.get("snapshot")),
      "reused_from non-null:", sum(1 for d in S if d.get("reused_from")),
      "reusable False:", sum(1 for d in S if d.get("reusable") is False))
print("with parallel.workers:", collections.Counter((d.get("parallel") or {}).get("workers") for d in S if d.get("parallel")))
iso = [d for d in S if d.get("isolated") and d["isolated"].get("started") and d["isolated"].get("ended")]
ivs = [(d["isolated"]["started"], d["isolated"]["ended"]) for d in iso]
print("isolated intervals n=%d max_overlap=%d sum_h=%.2f union_h=%.2f wall_span_h=%.2f" % (
    len(ivs), max_overlap(ivs), sum(b - a for a, b in ivs) / 3600, union_len(ivs) / 3600,
    (max(b for a, b in ivs) - min(a for a, b in ivs)) / 3600))
# 같은 tree 12자 파일 중복(정본 사본 제외)
uniq = collections.Counter(d.get("tree", "")[:12] for d in S if d["_f"] != "regression-gate.json")
print("distinct trees in per-tree files=%d" % len(uniq))
print("changed_code frequency (all state files):")
cc = collections.Counter(p for d in S for p in (d.get("changed_code") or []))
for p, n in cc.most_common(8):
    print("  %3d %s" % (n, p))
fullrs = collections.Counter(re.sub(r"\d+", "N", d["full"])[:60] for d in S if isinstance(d.get("full"), str) and d.get("full"))
print("full-reason classes:", dict(fullrs.most_common(6)))
print("full(str)=%d  full(empty/other)=%d" % (sum(1 for d in S if isinstance(d.get("full"), str) and d.get("full")), sum(1 for d in S if not (isinstance(d.get("full"), str) and d.get("full")))))
print("failures nonempty:", sum(1 for d in S if d.get("failures")), "new_failures nonempty:", sum(1 for d in S if d.get("new_failures")),
      "baseline_failures nonempty:", sum(1 for d in S if d.get("baseline_failures")))
print("\nlast 10 gate state files (by mtime):")
print("| 파일 | 시작(KST) | 종료(KST) | 소요분 | 트리 | 상태 | 실패/신규실패 | 병렬수 | 피크메모리% | commit_mem% | 요약 |")
for d in S[-10:]:
    i = d.get("isolated") or {}
    st, en = i.get("started"), i.get("ended")
    md = d.get("memory_during") or {}
    print("| %s | %s | %s | %s | %s | %s | %d/%d | %s | %s | %s | %s |" % (
        d["_f"], ts(st), ts(en), ("%.1f" % ((en - st) / 60)) if st and en else "-", str(d.get("tree"))[:8], d.get("status"),
        len(d.get("failures") or []), len(d.get("new_failures") or []), (d.get("parallel") or {}).get("workers"),
        md.get("peak_pct"), d.get("commit_memory_pct"), (d.get("summary") or "")[:60].replace("|", "/")))

# 최근 10개 중 일꾼 계획 근거
print("\nparallel.budget of last 10:")
for d in S[-10:]:
    pl = d.get("parallel") or {}
    print("  %s workers=%s budget=%s mem_est=%s peak_mb=%s" % (d["_f"][16:28], pl.get("workers"), (pl.get("budget") or "")[:90], (pl.get("mem_est") or "")[:60], pl.get("peak_mb")))
print("timing_isolated of last 10 (시간 민감 직렬 격리):")
for d in S[-10:]:
    ti = (d.get("parallel") or {}).get("timing_isolated") or {}
    print("  %s candidates=%s rc=%s valid=%s %s" % (d["_f"][16:28], ti.get("candidates"), ti.get("rc"), (ti.get("isolation") or {}).get("valid"), (ti.get("summary") or "")[:50]))

# ───────── 3. 이벤트 로그 ─────────
print("\n## S3 gate-reuse.log / dispatch-log")
G, gbad = jl(ROOT / ".claude/logs/gate-reuse.log")
print("gate-reuse rows=%d bad=%d events=%s" % (len(G), gbad, dict(collections.Counter(g.get("event") for g in G))))
if G:
    print("gate-reuse first/last:", ts(G[0]["at"]), ts(G[-1]["at"]))
D, dbad = jl(ROOT / ".claude/state/dispatch-log.jsonl")
print("dispatch-log rows=%d bad=%d" % (len(D), dbad))
print("events:", dict(collections.Counter((r.get("event"), r.get("result")) for r in D)))
starts = {}
for r in D:
    if r.get("event") == "start":
        starts[(r.get("cid"), r.get("gen"))] = r
    elif r.get("event") == "end":
        starts.pop((r.get("cid"), r.get("gen")), None)
print("start without end (열린 배정):", len(starts))
misuse = [r for r in D if r.get("event") == "end" and "dispatch-start 오용" in str(r.get("evidence"))]
print("end rows cancelled citing dispatch-start 오용:", len(misuse))
if misuse:
    print("  first/last misuse-cancel:", misuse[0]["at"], misuse[-1]["at"])
# start→end 시간 (오용으로 숨겨진 시간)
byk = {}
for r in D:
    if r.get("event") == "start":
        byk[(r["cid"], r.get("gen"))] = r["at"]
hid = []
for r in misuse:
    s = byk.get((r["cid"], r.get("gen")))
    if s:
        a = datetime.fromisoformat(s)
        b = datetime.fromisoformat(r["at"])
        hid.append((b - a).total_seconds() / 60)
print("misused start→cancel minutes: n=%d min=%.0f max=%.0f mean=%.0f" % (len(hid), min(hid or [0]), max(hid or [0]), sum(hid) / max(1, len(hid))))
snaps = sorted(glob.glob(str(ROOT / ".claude/state/gate-snapshots/*.json")))
print("snapshots recorded:", len(snaps), [os.path.basename(s) for s in snaps])
print("snapshot refs in state files:", sorted({(d.get("snapshot") or {}).get("sha", "")[:12] for d in S if d.get("snapshot")}))
st_json = ROOT / ".ai-collab/state.json"
try:
    stj = json.loads(st_json.read_text(encoding="utf-8"))
    print("ai-collab state.json keys:", sorted(stj)[:20], "runnable n=%d" % len(stj.get("runnable") or []))
except (OSError, ValueError) as e:
    print("state.json 읽기 실패", e)

# ───────── 4. 분류 A~I ─────────
print("\n## S4 classification (history rows non-pass + state non-pass)")
cls = collections.Counter()
detail = collections.defaultdict(list)
for i, r in enumerate(H, 1):
    s = r.get("status")
    if s == "pass":
        continue
    if s == "regression":
        c = "A" if not r.get("full_only") else "D/E(전체에서만 실패)"
    elif s == "preexisting":
        c = "B"
    elif s == "blocked":
        mwp = (r.get("memory_wait") or {}).get("percent") or 0
        if mwp >= 70:
            c = "C"                       # 메모리 대기 사용률 70%+ 기록 = 리소스 보류
        elif r.get("sec"):
            c = "D(전체에서만 실패·순서/부하)"   # 시험은 끝났고(sec 있음) blocked = 같은 조건 표적 재시험 통과
        else:
            c = "I"                       # 이력에 사유 필드 없음 = 미확인
    elif s == "inputs_changed":
        c = "F"
    elif s == "incomplete_staging":
        c = "G"
    elif s == "syntax_error":
        c = "A(구문)"
    else:
        c = "I"
    cls[c] += 1
    detail[c].append(i)
for k in sorted(cls):
    print("class %s = %d rows: %s" % (k, cls[k], detail[k]))
print("E(공유/잠금): gate-reuse busy events =", sum(1 for g in G if g.get("event") == "busy"))
print("H(재사용 실패): 같은 트리 중복 실행 추가분 =", sum(max(0, sum(1 for r in v if r.get("sec")) - 1) for v in dups.values()),
      "· reuse/share 이벤트 =", sum(1 for g in G if g.get("event") in ("reuse", "share-pass", "share-fail")))
print("not-pass state files by status:", dict(collections.Counter(d.get("status") for d in S if d.get("status") != "pass")))
print("polluted history (in_pytest 등 오염) rows:", len(P))
print("non-pass state files by reason class (reason 앞 40자):")
rc = collections.Counter()
for d in S:
    if d.get("status") != "pass":
        rc[(d.get("status"), re.sub(r"\d+", "N", str(d.get("reason") or ""))[:40])] += 1
for k, n in rc.most_common(14):
    print("  %3d %s" % (n, k))
# Q1 근거: 게이트 실행 구간 안에서 실제로 일어난 개발 (커밋 시각 · 증거 파일 수정 시각)
try:
    out = subprocess.run(["git", "log", "--format=%ct", "--since=2026-12-01"], cwd=str(ROOT), capture_output=True, text=True,
                         timeout=60, stdin=subprocess.DEVNULL).stdout.split()
    cts = [int(x) for x in out]
except Exception:  # noqa: BLE001
    cts = []
inside = [c for c in cts if any(a <= c <= b for a, b in ivs)]
print("Q1 commits since 12-01=%d inside isolated-gate windows=%d" % (len(cts), len(inside)))
ev = [os.path.getmtime(f) for f in glob.glob(str(ROOT / ".ai-collab/evidence/R375/*")) if os.path.isfile(f)]
print("Q1 evidence files=%d with mtime inside gate windows=%d" % (len(ev), sum(1 for m in ev if any(a <= m <= b for a, b in ivs))))
pk = collections.Counter(os.path.basename(f).split("_")[0] for f in glob.glob(str(ROOT / ".ai-collab/evidence/R375/*")))
print("Q1 evidence file groups:", len(pk))

# ───────── 5. 정적 근거 (파일:줄) ─────────
print("\n## S5 static greps")
GREPS = [
    ("Q1", ".claude/scripts/request-ledger.py", r"def independent_next|gate_bg = any|_GATE_CMD_RX = "),
    ("Q1", ".claude/scripts/request-ledger.py", r"review_only|candidate_kind\(st, str\(c\[\"id\"\]\)\) == \"measure\""),
    ("Q2", ".claude/scripts/gate-isolated.py", r"def _isolation_env|ORCHESTRATION_ROOT|isolate=bool\(snap\)|def _default_runner|def worktree_path"),
    ("Q2", ".claude/scripts/gate-isolated.py", r"read-tree -u --reset|reset\", \"-q\", \"--soft\""),
    ("Q3", ".claude/scripts/gate-isolated.py", r"def publish_snapshot|def _passing_result|_is_ancestor\(repo, cur, rec|update-ref\", \"-m"),
    ("Q3", ".claude/scripts/gate-isolated.py", r"def reusable|def _pending_tip|PUBLISH_OK ="),
    ("Q4", ".claude/scripts/lib/independent_verifier.py", r"reused\[\"reused_from\"\]|REGRESSION_GATE_NO_REUSE|<= 6 \* 3600"),
    ("Q4", ".claude/scripts/gate-isolated.py", r"_reuse_log\(repo, \"(reuse|share-pass|share-fail|busy|run)\""),
    ("Q5", ".claude/scripts/lib/independent_verifier.py", r"def impact_selection|공통 모듈|영향 시험 %d개 — 파일 단위|\"tests_selected\": len"),
    ("Q6", ".claude/scripts/gate-isolated.py", r"PUBLISH_OK|뒤 스냅샷이 앞|자기 통과|_passing_result"),
    ("Q6", ".claude/scripts/lib/independent_verifier.py", r"res\[\"status\"\] = \"(regression|preexisting)\""),
    ("Q7", ".claude/scripts/gate-isolated.py", r"가운데 건너뜀|앞 스냅샷 단독 게시"),
    ("Q8", ".claude/scripts/gate-isolated.py", r"동시 개수는 고정하지 않음|gate-publish.lock|ORCH_GATE_PUBLISH_WAIT_SEC"),
    ("Q8", ".claude/scripts/lib/independent_verifier.py", r"def _gate_admit_and_reserve|_LAST_GATE_WORKERS ="),
    ("Q9", ".claude/scripts/request-ledger.py", r"dispatch-start 거부 — 시작 기록에는|if result or evidence.strip\(\)|_p.add_argument\(\"--result\""),
    ("Q9", ".claude/scripts/request-ledger.py", r"def _undelivered_work|undelivered = \["),
    ("Q10", ".claude/scripts/gate-isolated.py", r"5\. 같은 트리·같은 코드 지문으로 이미 통과한 결과가 있으면 다시 돌리지 않음"),
    ("Q10", ".claude/scripts/gate-isolated.py", r"저장소별 worktree 1개 재사용"),
]
for q, rel, rx in GREPS:
    print(f"[{q}] rx={rx[:60]}")
    for ln in grep(rel, rx, 6):
        print("   ", ln)

# git 상 request-ledger 미커밋 여부 (읽기 전용 명령)
try:
    r = subprocess.run(["git", "diff", "--stat", "--", ".claude/scripts/request-ledger.py"], cwd=str(ROOT), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=30, stdin=subprocess.DEVNULL)
    print("\n## S6 git diff --stat request-ledger.py (미커밋 여부):", r.stdout.strip().splitlines()[-1:] or "변경 없음")
    r2 = subprocess.run(["git", "log", "-1", "--format=%h %cd %s", "--date=format:%m-%d %H:%M", "--", ".claude/scripts/request-ledger.py"], cwd=str(ROOT),
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30, stdin=subprocess.DEVNULL)
    print("last commit touching request-ledger.py:", r2.stdout.strip()[:140])
    r3 = subprocess.run(["git", "status", "--short", "--", ".claude/scripts/request-ledger.py"], cwd=str(ROOT), capture_output=True,
                        text=True, timeout=30, stdin=subprocess.DEVNULL)
    print("git status request-ledger.py:", repr(r3.stdout.strip()))
except Exception as e:  # noqa: BLE001
    print("git 조회 실패:", e)
sys.exit(0)
