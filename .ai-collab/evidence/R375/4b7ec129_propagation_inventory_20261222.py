"""R375 4b7ec129 기준 1 — 전파 자산 인벤토리 (읽기 전용).

usage: python -X utf8 4b7ec129_propagation_inventory_20261222.py <kit_root>  > out.json
하는 일: (1) merge-to-target.py 의 전파 규칙(TREES·SKIP_PARTS·SKIP_SUFFIX·특수 경로)을 AST 로 읽는다 (실행·import 안 함)
        (2) HEAD 커밋 트리의 모든 파일을 배포/보호 제외/특수 병합/계약 밖 으로 분류
        (3) 배포되는 파일이 가리키는데 배포되지 않는 kit 경로(참조 누락 후보)를 찾는다
        (4) settings.json 의 훅·상태줄 명령이 가리키는 파일이 배포 집합에 있는지 대조
        (5) plugins/ 원본 ↔ .claude/ 생성물 대응 (sync-plugins 의 SUBDIRS·RENAME_MAP 을 AST 로 읽음)
        (6) 등록 대상(.claude/state/merge-targets.txt)에서 기대 파일이 실제로 있는지·같은지 (대상 파일은 읽기만)
쓰기 없음: 결과는 stdout JSON. git 은 ls-tree·cat-file·rev-parse·ls-files (조회) 만 부른다. 전파·sync·health-check 를 실행하지 않는다.
"""
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter, defaultdict

TEXT_EXT = {".py", ".sh", ".bat", ".cmd", ".ps1", ".md", ".json", ".yaml", ".yml", ".txt", ".js", ".toml", ".ini", ".cfg", ".iss", ".html", ".css", ".env", ""}


def git(root, *args, raw=False, inp=None):
    r = subprocess.run(["git", "-c", "core.quotepath=off", "-C", root, *args], capture_output=True, input=inp)
    return r.stdout if raw else r.stdout.decode("utf-8", errors="replace")


def literals(path, names):
    """파일 최상위 대입문에서 names 의 리터럴 값과 줄 번호."""
    src = open(path, encoding="utf-8").read()
    out = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in names:
            try:
                out[node.targets[0].id] = {"value": ast.literal_eval(node.value), "line": node.lineno}
            except Exception as e:  # noqa: BLE001
                out[node.targets[0].id] = {"value": None, "line": node.lineno, "error": str(e)}
    return out


def norm(b):
    b = b.replace(b"\r\n", b"\n")
    return re.sub(rb"(?m)^> \*\*" + "현재 상태".encode("utf-8") + rb"\*\*.*$", b"", b)


def md5n(b):
    return hashlib.md5(norm(b)).hexdigest()


def asset_kind(p):
    ext = os.path.splitext(p)[1].lower()
    if p.startswith(".claude/hooks/"):
        return "hook"
    if p.startswith(".claude/scripts/tests/") or "/tests/" in p:
        return "test"
    if p.startswith(".claude/scripts/lib/"):
        return "script_lib"
    if p.startswith(".claude/scripts/"):
        return "script"
    if p.startswith(".claude/commands/"):
        return "command(generated)"
    if p.startswith(".claude/skills/"):
        return "skill(generated)"
    if p.startswith(".claude/agents/"):
        return "agent(generated)"
    if p.startswith(".claude/rules"):
        return "rule"
    if p.startswith(".claude/config/"):
        return "config"
    if p.startswith(".claude-plugin/"):
        return "plugin_manifest"
    if p.startswith("plugins/"):
        parts = p.split("/")
        if len(parts) > 2 and parts[2] in ("commands", "skills", "agents", "hooks", "scripts", "codex"):
            return "plugin_" + parts[2]
        return "plugin_manifest" if p.endswith("plugin.json") else "plugin_other"
    if p.startswith("setup/templates/"):
        return "template"
    if p.startswith("setup/modules/"):
        return "installer_module"
    if p.startswith("setup/") or p in ("install.bat", "install.sh"):
        return "installer"
    if p.startswith("docs/"):
        return "docs"
    if p.startswith(".ai-collab/"):
        return "review_ledger_evidence"
    if p.startswith(".claude/workflows/"):
        return "workflow_def"
    if p.startswith(".claude/tasks/") or p.startswith(".claude/state/") or p.startswith(".claude/learning/"):
        return "runtime_state(tracked)"
    if ext in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".pptx", ".docx", ".pdf", ".xlsx"):
        return "binary_doc"
    return "other"


def main():
    root = os.path.abspath(sys.argv[1])
    mtt = os.path.join(root, ".claude", "scripts", "merge-to-target.py")
    spy = os.path.join(root, ".claude", "scripts", "sync-plugins.py")
    rules = literals(mtt, {"TREES", "SKIP_PARTS", "SKIP_SUFFIX", "ENV_PROPAGATE"})
    srules = literals(spy, {"SUBDIRS", "RENAME_MAP", "LEGACY_SKILL_PATTERNS"})
    trees, skip_parts, skip_suffix = rules["TREES"]["value"], set(rules["SKIP_PARTS"]["value"]), set(rules["SKIP_SUFFIX"]["value"])
    head = git(root, "rev-parse", "HEAD").strip()
    out = {"kit_root": root, "release_sha(HEAD)": head,
           "rule_source": {"file": ".claude/scripts/merge-to-target.py",
                           "TREES": rules["TREES"], "SKIP_PARTS": {"value": sorted(skip_parts), "line": rules["SKIP_PARTS"]["line"]},
                           "SKIP_SUFFIX": {"value": sorted(skip_suffix), "line": rules["SKIP_SUFFIX"]["line"]},
                           "ENV_PROPAGATE": rules.get("ENV_PROPAGATE"),
                           "special_paths": {"CLAUDE.md": "파일 교체(대상 수정본이면 보존) · merge-to-target.py _merge_one_body",
                                             "guide.txt": "파일 교체(같은 규칙)",
                                             ".claude/settings.json": "병합(merge_settings · hook 합집합·permissions 합집합·없는 키만)",
                                             ".mcp.json": "병합(없는 서버만 추가)",
                                             "setup/templates/user_style_profile.md": "대상 메모리·.claude/state 로 복사(없을 때)"}}}

    # HEAD 트리 (경로 → 모드·blob)
    tree = {}
    for rec in git(root, "ls-tree", "-r", "-z", "HEAD").split("\0"):
        if not rec:
            continue
        meta, path = rec.split("\t", 1)
        mode, typ, sha = meta.split()
        tree[path] = (mode, typ, sha)
    sizes = {}
    for rec in git(root, "ls-tree", "-r", "-l", "-z", "HEAD").split("\0"):
        if rec:
            meta, path = rec.split("\t", 1)
            s = meta.split()[3]
            sizes[path] = int(s) if s.isdigit() else 0
    special_paths = set(out["rule_source"]["special_paths"])

    def classify(p):
        for t in trees:
            if p == t or p.startswith(t.rstrip("/") + "/"):
                if set(p.split("/")) & skip_parts:
                    return "tree_skipped(SKIP_PARTS)", t
                if os.path.splitext(p)[1] in skip_suffix:
                    return "tree_skipped(SKIP_SUFFIX)", t
                if tree[p][0] in ("120000", "160000"):
                    return "tree_held(link/submodule)", t
                return "deploy_tree", t
        if p in special_paths:
            return "special_merge_or_copy", p
        return "outside_contract", None

    cls = {p: classify(p) for p in tree}
    by_class = Counter(c for c, _ in cls.values())
    bytes_by_class = Counter()
    for p, (c, _) in cls.items():
        bytes_by_class[c] += sizes.get(p, 0)
    out["head_tree_files"] = len(tree)
    out["classification"] = {c: {"n": by_class[c], "bytes": bytes_by_class[c]} for c in sorted(by_class)}
    out["classification_sum_check"] = {"sum": sum(by_class.values()), "total": len(tree), "unclassified": 0}
    out["deploy_by_tree"] = dict(Counter(t for c, t in cls.values() if c == "deploy_tree").most_common())
    out["deploy_by_kind"] = dict(Counter(asset_kind(p) for p, (c, _) in cls.items() if c == "deploy_tree").most_common())
    out["deploy_by_ext"] = dict(Counter(os.path.splitext(p)[1].lower() or "(none)" for p, (c, _) in cls.items() if c == "deploy_tree").most_common(20))
    out["tree_skipped_files"] = sorted(p for p, (c, _) in cls.items() if c.startswith("tree_skipped") or c.startswith("tree_held"))
    outside = [p for p, (c, _) in cls.items() if c == "outside_contract"]

    def top2(p):
        parts = p.split("/")
        return "/".join(parts[:2]) if len(parts) > 2 and parts[0] in (".claude", "setup", "docs", ".ai-collab") else (parts[0] if len(parts) > 1 else "(root)")
    g = defaultdict(lambda: [0, 0])
    for p in outside:
        g[top2(p)][0] += 1
        g[top2(p)][1] += sizes.get(p, 0)
    out["outside_contract_by_area"] = {k: {"n": v[0], "bytes": v[1]} for k, v in sorted(g.items(), key=lambda kv: -kv[1][0])}
    out["outside_contract_by_kind"] = dict(Counter(asset_kind(p) for p in outside).most_common())
    out["outside_contract_root_files"] = sorted(p for p in outside if "/" not in p)
    out["outside_contract_dot_claude"] = sorted(p for p in outside if p.startswith(".claude/") and not p.startswith((".claude/tasks/", ".claude/state/", ".claude/learning/")))

    # 작업 트리에만 있는 것 (전파 = 커밋 판만 · kit-uncommitted 보류 대상)
    idx = set(p for p in git(root, "ls-files", "-z").split("\0") if p)
    staged_new = sorted(p for p in idx if p not in tree)
    untracked = [p for p in git(root, "ls-files", "-z", "--others", "--exclude-standard").split("\0") if p]

    def in_trees(p):
        return any(p == t or p.startswith(t.rstrip("/") + "/") for t in trees)
    out["not_in_head"] = {"staged_new_total": len(staged_new), "staged_new_in_trees": [p for p in staged_new if in_trees(p)],
                          "untracked_total": len(untracked), "untracked_in_trees": [p for p in untracked if in_trees(p)][:60]}

    # (3) 참조 누락 후보: 배포 텍스트 파일이 가리키는 «배포 안 되는 kit 경로»
    deploy = sorted(p for p, (c, _) in cls.items() if c == "deploy_tree")
    deploy_set = set(deploy) | special_paths
    non_deploy = {p for p in tree if p not in deploy_set}
    rx_tok = re.compile(r"[A-Za-z0-9_.\-]+(?:[/\\][A-Za-z0-9_.\-]+)+")
    # git cat-file --batch 로 HEAD blob 을 한 번에 읽는다 (작업 트리 미커밋 수정과 무관)
    req = "".join(tree[p][2] + "\n" for p in deploy).encode()
    blob = git(root, "cat-file", "--batch", raw=True, inp=req)
    pos, contents = 0, {}
    for p in deploy:
        nl = blob.index(b"\n", pos)
        hdr = blob[pos:nl].split()
        size = int(hdr[2])
        contents[p] = blob[nl + 1:nl + 1 + size]
        pos = nl + 1 + size + 1
    refs = defaultdict(set)          # 배포 안 되는 경로 → 가리키는 배포 파일
    for p in deploy:
        if os.path.splitext(p)[1].lower() not in TEXT_EXT or b"\0" in contents[p][:4000]:
            continue
        text = contents[p].decode("utf-8", errors="replace")
        for m in rx_tok.finditer(text):
            tok = m.group(0).replace("\\", "/").lstrip("./") if not m.group(0).startswith(".claude") else m.group(0).replace("\\", "/")
            tok = tok.rstrip(".")
            for cand in (tok, "." + tok if tok.startswith("claude/") else None):
                if cand and cand in non_deploy:
                    refs[cand].add(p)
    code_kinds = {"hook", "script", "script_lib", "plugin_hooks", "plugin_scripts"}

    def is_code(p):
        return asset_kind(p) in code_kinds and os.path.splitext(p)[1].lower() in (".py", ".sh", ".bat", ".cmd", ".ps1", ".js")
    ref_rows = []
    for target, srcs in refs.items():
        code_srcs = sorted(s for s in srcs if is_code(s))
        ref_rows.append({"not_deployed_path": target, "class": cls[target][0], "kind": asset_kind(target),
                         "referenced_by_n": len(srcs), "referenced_by_code_n": len(code_srcs),
                         "code_refs": code_srcs[:6], "other_refs": sorted(s for s in srcs if not is_code(s))[:3]})
    ref_rows.sort(key=lambda r: (-r["referenced_by_code_n"], -r["referenced_by_n"]))
    out["reference_closure"] = {
        "method": "배포 텍스트 파일(HEAD blob)에서 경로 모양 토큰을 뽑아 HEAD 트리의 «배포 안 되는 경로» 와 정확히 일치하는 것만 셈 "
                  "(전체 상대경로가 글자로 적힌 참조만 · 조립된 경로·basename 만 적힌 참조·import 는 못 잡음 = 하한)",
        "deploy_files_scanned": len(deploy), "not_deployed_paths_total": len(non_deploy),
        "not_deployed_paths_referenced": len(ref_rows),
        "referenced_by_code": sum(1 for r in ref_rows if r["referenced_by_code_n"]),
        "by_kind": dict(Counter(r["kind"] for r in ref_rows if r["referenced_by_code_n"]).most_common()),
        "rows_code_referenced": [r for r in ref_rows if r["referenced_by_code_n"]][:120]}

    # (4) settings.json 훅·상태줄 명령이 가리키는 파일
    sj = json.loads(git(root, "show", "HEAD:.claude/settings.json") or "{}")
    cmds = []
    for ev, groups in (sj.get("hooks") or {}).items():
        for gi in groups or []:
            for h in gi.get("hooks") or []:
                if h.get("command"):
                    cmds.append((ev, gi.get("matcher", ""), h["command"]))
    if (sj.get("statusLine") or {}).get("command"):
        cmds.append(("statusLine", "", sj["statusLine"]["command"]))
    rx_file = re.compile(r"(\.claude/[A-Za-z0-9_.\-/]+\.[A-Za-z0-9]+|plugins/[A-Za-z0-9_.\-/]+\.[A-Za-z0-9]+)")
    hook_rows, missing, not_deployed = [], [], []
    files_ref = Counter()
    for ev, matcher, c in cmds:
        fs = rx_file.findall(c.replace("\\", "/"))
        for f in fs:
            files_ref[f] += 1
            if f not in tree:
                missing.append([ev, f])
            elif f not in deploy_set:
                not_deployed.append([ev, f])
        hook_rows.append({"event": ev, "matcher": matcher, "files": fs})
    out["settings_hooks"] = {"source": "HEAD:.claude/settings.json", "commands_total": len(cmds),
                             "events": dict(Counter(e for e, _, _ in cmds)), "distinct_files_referenced": len(files_ref),
                             "commands_without_file_ref": sum(1 for r in hook_rows if not r["files"]),
                             "referenced_missing_in_head": missing, "referenced_but_not_deployed": not_deployed,
                             "top_level_keys": sorted(sj.keys()), "env_keys": sorted((sj.get("env") or {}).keys()),
                             "permissions_allow_n": len(((sj.get("permissions") or {}).get("allow")) or []),
                             "enabledPlugins": sj.get("enabledPlugins"), "enableAllProjectMcpServers": sj.get("enableAllProjectMcpServers")}
    hooks_dir = [p for p in deploy if p.startswith(".claude/hooks/") and p.count("/") == 2 and p.endswith((".sh", ".py"))]
    out["settings_hooks"]["hook_files_top_level"] = len(hooks_dir)
    out["settings_hooks"]["hook_files_top_level_registered_directly"] = sum(1 for p in hooks_dir if p in files_ref)
    try:
        mcp = json.loads(git(root, "show", "HEAD:.mcp.json") or "{}")
        out["mcp_json"] = {"servers": sorted((mcp.get("mcpServers") or {}).keys())}
    except Exception as e:  # noqa: BLE001
        out["mcp_json"] = {"error": str(e)}

    # (5) plugins 원본 ↔ .claude 생성물
    subdirs = srules["SUBDIRS"]["value"]
    rename = srules.get("RENAME_MAP", {}).get("value") or {}
    plug = defaultdict(list)
    for p in tree:
        parts = p.split("/")
        if parts[0] == "plugins" and len(parts) == 4 and parts[2] in subdirs and p.endswith(".md"):
            plug[parts[2]].append(p)
    pj = [p for p in tree if p.startswith("plugins/") and p.endswith("/plugin.json")]
    gen = {s: sorted(p for p in tree if p.startswith(f".claude/{s}/") and p.count("/") == 2 and p.endswith(".md")) for s in subdirs}
    pairs = {"same": 0, "differ": [], "no_generated": []}
    src_targets = set()
    for s in subdirs:
        for src in plug[s]:
            name = src.split("/")[-1]
            if name.lower() == "readme.md":                  # sync-plugins.py:171 과 같은 제외
                continue
            key = f"{src.split('/')[1]}/{s}/{name}"          # sync-plugins.py:173 의 key 형식
            tname = rename.get(key, name) if isinstance(rename, dict) else name
            dst = f".claude/{s}/{tname.split('/')[-1]}"
            src_targets.add(dst)
            if dst not in tree:
                pairs["no_generated"].append([src, dst])
            elif tree[dst][2] == tree[src][2]:
                pairs["same"] += 1
            else:
                pairs["differ"].append([src, dst])
    orphans = [p for s in subdirs for p in gen[s] if p not in src_targets]
    out["plugins_vs_generated"] = {"rule_source": {"file": ".claude/scripts/sync-plugins.py", "SUBDIRS": srules["SUBDIRS"],
                                                   "RENAME_MAP_line": srules.get("RENAME_MAP", {}).get("line"),
                                                   "RENAME_MAP_n": len(rename) if isinstance(rename, dict) else None},
                                   "plugin_json_n": len(pj), "plugin_dirs_n": len({p.split("/")[1] for p in tree if p.startswith("plugins/")}),
                                   "source_md": {s: len(plug[s]) for s in subdirs}, "generated_md": {s: len(gen[s]) for s in subdirs},
                                   "pairs_same_blob": pairs["same"], "pairs_differ_n": len(pairs["differ"]), "pairs_differ": pairs["differ"][:40],
                                   "source_without_generated_n": len(pairs["no_generated"]), "source_without_generated": pairs["no_generated"][:40],
                                   "generated_without_source_n": len(orphans), "generated_without_source": orphans[:60],
                                   "note": "이름 대응은 RENAME_MAP 을 단순 적용한 근사 — 정본 판정은 sync-plugins.py --check 출력과 대조"}

    # (6) 등록 대상의 실제 설치 상태 (읽기만)
    targets = []
    reg = os.path.join(root, ".claude", "state", "merge-targets.txt")
    names = [ln.strip() for ln in open(reg, encoding="utf-8-sig").read().splitlines() if ln.strip() and not ln.strip().startswith("#")] \
        if os.path.exists(reg) else []
    for t in names:
        row = {"target": t, "exists": os.path.isdir(t)}
        if not row["exists"]:
            targets.append(row)
            continue
        st = Counter()
        differ, miss = [], []
        try:
            man = json.load(open(os.path.join(t, ".claude", "state", "kit-merge-manifest.json"), encoding="utf-8"))
        except Exception:  # noqa: BLE001
            man = {}
        for p in deploy:
            dst = os.path.join(t, p)
            try:
                tb = open(dst, "rb").read()
            except OSError:
                st["missing"] += 1
                miss.append(p)
                continue
            if md5n(tb) == md5n(contents[p]):
                st["identical"] += 1
            else:
                st["differ"] += 1
                differ.append([p, "manifest=kit소유판(옛 kit 사본)" if man.get(p) == md5n(tb) else "manifest와 다름(대상 수정본 또는 고정·보류)"])
        row.update({"expected(deploy_tree)": len(deploy), "installed_identical": st["identical"], "installed_differ": st["differ"],
                    "missing": st["missing"], "differ_files": differ[:60], "missing_files": miss[:60],
                    "missing_by_kind": dict(Counter(asset_kind(p) for p in miss)), "manifest_entries": len(man)})
        for name in ("kit-merge-provenance.json",):
            try:
                d = json.load(open(os.path.join(t, ".claude", "state", name), encoding="utf-8"))
                row["provenance"] = {k: d.get(k) for k in ("at", "version", "kit_manifest_sha256", "scope", "head", "rc", "status", "complete", "kit_uncommitted")}
                row["provenance"]["verification"] = d.get("verification")
                row["provenance"]["held"] = {k: (len(v) if isinstance(v, list) else v) for k, v in (d.get("held") or {}).items()}
                row["provenance"]["files_keys"] = {k: (len(v) if isinstance(v, (list, dict)) else v) for k, v in (d.get("files") or {}).items()}
                row["provenance"]["head_equals_kit_head"] = d.get("head") == head
            except Exception as e:  # noqa: BLE001
                row["provenance"] = {"error": str(e)}
        pin = os.path.join(t, ".claude", "state", "kit-merge-pin.txt")
        row["pin_file"] = os.path.exists(pin)
        if row["pin_file"]:
            row["pin_lines"] = sum(1 for ln in open(pin, encoding="utf-8", errors="replace") if ln.strip() and not ln.startswith("#"))
        for sp in ("CLAUDE.md", "guide.txt", ".claude/settings.json", ".mcp.json", ".claude/state/user_style_profile.md", ".claude/state/orca.db"):
            row.setdefault("special_exists", {})[sp] = os.path.exists(os.path.join(t, sp))
        targets.append(row)
    out["targets"] = {"registry": ".claude/state/merge-targets.txt", "n": len(names), "rows": targets}
    json.dump(out, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
