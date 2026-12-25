"""R375 ORCH 명칭 단일화 — 인벤토리 생성기 (읽기 전용 · git grep 만 사용 · 운영 상태·원장에 쓰지 않음).

usage: python orch_naming_inventory_20261218.py <repo_root> <base_rev> <out_json>
  base_rev = 이번 묶음 시작 커밋. 작업 트리(추적 파일 + 새 파일)와 base 를 같은 규칙으로 세어 «변경» 을 계산한다.
분류 규칙은 이 파일이 전부다 (사람이 고른 예외 목록 없음 · 줄 단위가 아니라 토큰 단위로 센다).
"""
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict

RX_ANY = re.compile(r"orca|orcl|orcr", re.I)
# 자사 명칭으로 볼 토큰: 앞뒤가 영문자가 아닌 orca · orcauto · orcl/orcr 단독 · ORCA_/Orca_ 접두 · CamelCase Orca
RX_TOKEN = re.compile(r"[A-Za-z0-9_.~%$/\\-]*(?:orca|orcl|orcr)[A-Za-z0-9_.-]*", re.I)
RX_PRODUCT = re.compile(r"(?<![A-Za-z])(?:orca|ORCA|Orca)(?![a-z])|[Oo]rcauto|(?<![A-Za-z])(?:orc[lr]|ORC[LR]|Orc[lr])(?![A-Za-z])|(?<=[a-z])Orca(?![a-z])")

FORBIDDEN = {".claude/scripts/request-ledger.py", ".claude/scripts/lib/contract_tests.py", ".claude/scripts/ai-collab-report.py",
             ".claude/scripts/lib/independent_verifier.py", ".claude/scripts/lib/task_state.py", ".claude/scripts/codex-auto.bat",
             ".claude/scripts/gemini-auto.bat", ".claude/scripts/haiku-auto.bat", "guide.txt"}
RX_HISTORY_DOC = re.compile(r"^docs/(20\d\d-\d\d-\d\d/|.*20\d\d-?\d\d-?\d\d|upgrade-|.*AUDIT|.*PLAN)", re.I)


def run(root, *args):
    r = subprocess.run(["git", "-c", "core.quotepath=off", "-C", root, *args], capture_output=True)
    return r.stdout.decode("utf-8", errors="replace")


def location(path):
    if path.startswith(".ai-collab/"):
        return "audit_history"
    if path.startswith((".claude/tasks/", ".claude/state/", ".claude/logs/")) or RX_HISTORY_DOC.match(path):
        return "past_record"
    if path == "orch_names.py" or path.endswith("/lib/orch_names.py") or path.endswith("test_orch_names_20261218.py"):
        return "alias_definition"
    if "/tests/" in path:
        return "tests"
    if path.startswith(".claude-plugin/") or path.endswith("plugin.json") or path.endswith("settings.json") or path.endswith("marketplace.json"):
        return "manifest_settings"
    if path.startswith("plugins/"):
        return "plugin_source"
    if path.startswith((".claude/commands/", ".claude/skills/", ".claude/agents/")):
        return "sync_result"
    if path.startswith("setup/") or path in ("install.bat", "docker-compose.yml", ".gitignore"):
        return "setup_install"
    if path.startswith(".claude/hooks/"):
        return "hooks"
    if path.startswith(".claude/scripts/"):
        return "scripts"
    if path.startswith((".claude/rules", "docs/")) or path.endswith((".md", ".txt")) or path.startswith((".cursor", ".windsurf", ".github/")):
        return "docs_guides"
    return "other_config"


def kind(tok):
    t = tok
    if re.search(r"(?<![A-Za-z0-9])ORCA_[A-Z0-9_]*", t):
        return "env_or_const"
    if re.search(r"orca\.db", t, re.I):
        return "state_db"
    if re.search(r"\.claude[/\\]orca(?![a-z-])", t, re.I):
        return "global_queue"
    if re.search(r"Orca_[A-Za-z0-9]|ClaudeOrca|OrcaWin", t):
        return "scheduler_or_os_name"
    if re.search(r"orca-(enabled|stopped|workers-config|heartbeat|workers)", t, re.I):
        return "flag_or_config_file"
    if re.search(r"orcauto|exec_orca", t, re.I):
        return "command_skill"
    if re.search(r"orca-(dispatch|10min-loop|status)|switch-orca|19-orca", t, re.I):
        return "script_name"
    if re.search(r"orca_|_orca", t):
        return "python_identifier"
    if re.search(r"(?<![A-Za-z])orc[lr](?![a-z])", t, re.I):
        return "orcl_orcr"
    return "product_mention"


RX_DYNAMIC = re.compile(r"(\{[^}]*\}|%[A-Za-z_~0-9]+%?|\$\{?[A-Za-z_]+|\*|\+\s*[\"'A-Za-z_]|[\"']\s*\+)")


def scan(root, rev=None):
    args = ["grep", "-I", "-n", "-i", "-E", "orca|orcl|orcr"]
    if rev:
        args.append(rev)
    out = run(root, *args)
    if not rev:                                    # 아직 추적 전인 새 파일 (--untracked 는 무시 폴더 안 추적 파일을 빠뜨린다)
        import os
        for p in run(root, "ls-files", "--others", "--exclude-standard").split("\n"):
            if not p:
                continue
            # 12-24 3490ba71 재집계: 추적 전 «소음» (백업 패치·JVM 오류 로그) 이 활성 수치를 부풀림 → 뺀다 (12-18 판엔 없던 파일이라 그 수치 불변)
            if p.startswith(".claude/backups/") or p.endswith(".log"):
                continue
            try:
                with open(os.path.join(root, p), "rb") as f:
                    raw = f.read()
            except OSError:
                continue
            if b"\0" in raw[:8000]:
                continue
            for i, ln in enumerate(raw.decode("utf-8", errors="replace").splitlines(), 1):
                if RX_ANY.search(ln):
                    out += f"{p}:{i}:{ln}\n"
    hits = []
    for line in out.split("\n"):
        if not line:
            continue
        if rev:
            line = line[len(rev) + 1:]
        m = re.match(r"^(.*?):(\d+):(.*)$", line)
        if not m:
            continue
        path, no, text = m.group(1), int(m.group(2)), m.group(3)
        if "orch_naming_inventory_20261218" in path or path.endswith("orch_legacy_literal_baseline.json"):   # 이 인벤토리 산출물 자신은 세지 않는다
            continue
        if len(text) > 4000:                       # base64·압축 한 줄 = 오탐
            hits.append({"path": path, "line": no, "token": "(긴 한 줄)", "product": False})
            continue
        for tm in RX_TOKEN.finditer(text):
            tok = tm.group(0)
            prod = bool(RX_PRODUCT.search(tok))
            h = {"path": path, "line": no, "token": tok[-80:], "product": prod}
            if prod:
                h["kind"] = kind(tok)
                h["dynamic"] = bool(RX_DYNAMIC.search(text[max(0, tm.start() - 12):tm.end() + 12]))
            hits.append(h)
    return hits


def paths(root, rev=None):
    out = run(root, "ls-tree", "-r", "--name-only", rev) if rev else run(root, "ls-files", "--cached", "--others", "--exclude-standard")
    return sorted(p for p in out.split("\n") if p and RX_ANY.search(p))


def tally(hits):
    c = defaultdict(Counter)
    for h in hits:
        loc = location(h["path"])
        c[loc]["total"] += 1
        if not h["product"]:
            c[loc]["false_positive"] += 1
        else:
            c[loc]["product"] += 1
            c[loc]["kind:" + h["kind"]] += 1
            if h["path"] in FORBIDDEN:
                c[loc]["in_locked_file"] += 1
    return c


def main():
    root, base, out_json = sys.argv[1], sys.argv[2], sys.argv[3]
    now, old = scan(root), scan(root, base)
    t_now, t_old = tally(now), tally(old)
    locs = sorted(set(t_now) | set(t_old))
    rows = []
    for loc in locs:
        n, o = t_now.get(loc, Counter()), t_old.get(loc, Counter())
        excluded = loc in ("audit_history", "past_record")
        rows.append({"location": loc, "found_base": o["total"], "false_positive": n["false_positive"],
                     "product_base": o["product"], "product_now": n["product"],
                     "changed": max(0, o["product"] - n["product"]) if not excluded and loc != "alias_definition" else 0,
                     "unchanged": 0 if excluded or loc == "alias_definition" else n["product"],
                     "migration_alias": n["product"] if loc == "alias_definition" else 0,
                     "audit_backup_excluded": n["product"] if excluded else 0,
                     "in_locked_file": n["in_locked_file"],
                     "kinds_now": {k[5:]: v for k, v in sorted(n.items()) if k.startswith("kind:")}})
    active = [h for h in now if h["product"] and location(h["path"]) not in ("audit_history", "past_record")]
    kinds = Counter(h["kind"] for h in active)
    physical = sum(v for k, v in kinds.items() if k in ("state_db", "global_queue", "scheduler_or_os_name", "flag_or_config_file"))
    env_names = defaultdict(list)
    for h in active:
        if h["kind"] == "env_or_const":
            for m in re.finditer(r"(?<![A-Za-z0-9])ORCA_[A-Z0-9_]*", h["token"]):
                env_names[m.group(0)].append(f'{h["path"]}:{h["line"]}')
    by_kind_files = defaultdict(lambda: defaultdict(list))
    for h in active:
        by_kind_files[h["kind"]][h["path"]].append(h["line"])
    dynamic = [f'{h["path"]}:{h["line"]}:{h["token"]}' for h in active if h.get("dynamic") and location(h["path"]) != "tests"]
    data = {
        "base_rev": base, "generated_from": "git grep -I -n -i -E 'orca|orcl|orcr' (작업 트리 + 새 파일 / base)",
        "totals": {"hits_base": len(old), "hits_now": len(now), "files_base": len({h["path"] for h in old}),
                   "files_now": len({h["path"] for h in now}),
                   "active_product_now": len(active), "active_product_base": sum(1 for h in old if h["product"] and location(h["path"]) not in ("audit_history", "past_record", "alias_definition")),
                   "physical_names_waiting_stage_e": physical,
                   "final_removal_targets": len(active)},
        "by_location": rows,
        "active_by_kind": dict(kinds.most_common()),
        "path_names": {"base": paths(root, base), "now": paths(root)},
        "env_names_active": {k: {"count": len(v), "sites": v[:60]} for k, v in sorted(env_names.items())},
        "files_by_kind": {k: {p: ls for p, ls in sorted(v.items())} for k, v in sorted(by_kind_files.items())},
        "dynamic_or_indirect_sites": dynamic,
        "locked_files_hits": {p: sum(1 for h in active if h["path"] == p) for p in sorted(FORBIDDEN)},
    }
    with open(out_json, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print(json.dumps({"totals": data["totals"], "active_by_kind": data["active_by_kind"]}, ensure_ascii=False, indent=1))
    for r in rows:
        print(r["location"], r["found_base"], r["product_base"], "->", r["product_now"], "changed", r["changed"], "fp", r["false_positive"], "locked", r["in_locked_file"])


if __name__ == "__main__":
    main()
