"""R375 4b7ec129 — kit 추적 파일 전체의 소유자·버전·복구 방법 목록 (읽기 전용).

정본을 새로 만들지 않는다: 파일 목록·버전 = git(커밋 SHA·blob) · 전파 여부 = merge-to-target.py TREES 와 제외 함수 ·
그 밖의 소유자·복구 = .claude/config/asset-inventory.json. 규칙에 걸리지 않는 파일 = unclassified (회귀 시험이 실패시킴).
사용: python .claude/scripts/lib/asset_inventory.py [--ref <커밋>] [--json]
      python .claude/scripts/lib/asset_inventory.py --targets     등록 대상마다 깔린 수·훅 실행 수 (대상은 읽기만)"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CONFIG = Path(".claude") / "config" / "asset-inventory.json"
FIELDS = ("owner", "scope", "restore")


def _merge_mod(root: Path):
    spec = importlib.util.spec_from_file_location("mtt_inventory", root / ".claude" / "scripts" / "merge-to-target.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def load_policy(root: Path = ROOT) -> dict:
    """정책을 읽고 빈칸·모르는 종류·겹친 경로를 오류로 낸다 (조용히 기본값을 쓰지 않음)."""
    d = json.loads((root / CONFIG).read_text(encoding="utf-8"))
    bad = [f"{c}.{f} 비어 있음" for c, v in d["classes"].items() for f in FIELDS if not str(v.get(f) or "").strip()]
    seen = set()
    for r in d["rules"]:
        if r.get("class") not in d["classes"]:
            bad.append(f"모르는 종류 {r.get('class')}")
        if not str(r.get("reason") or "").strip():
            bad.append(f"{r.get('class')} 이유 없음")
        if not isinstance(r.get("paths"), list) or not r["paths"] or not all(isinstance(p, str) and p.strip() for p in r["paths"]):
            bad.append(f"{r.get('class')} 경로 없음")       # 빈 경로는 모든 파일에 걸리거나 분류 도중 오류가 된다
            continue
        for p in r["paths"]:
            if p in seen:
                bad.append(f"겹친 경로 {p}")
            seen.add(p)
    if bad:
        raise ValueError("asset-inventory.json: " + " · ".join(bad))
    return d


def tracked(root: Path = ROOT, ref: str = "") -> dict:
    """{경로: blob} — ref 없으면 인덱스(스테이징 포함)."""
    cmd = ["git", "-C", str(root), "ls-tree", "-r", "-z", ref] if ref else ["git", "-C", str(root), "ls-files", "-s", "-z"]
    r = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:300])
    out = {}
    for ln in r.stdout.split(b"\0"):
        if ln:
            meta, path = ln.split(b"\t", 1)
            m = meta.split()
            out[path.decode("utf-8", "replace")] = (m[2] if ref else m[1]).decode()
    return out


def blobs(root: Path, shas) -> dict:
    """{blob: 내용} — git cat-file 한 번 · 없는 blob 은 빠짐."""
    want = sorted(set(shas))
    if not want:
        return {}
    r = subprocess.run(["git", "-C", str(root), "cat-file", "--batch"], input="\n".join(want).encode() + b"\n", capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[:300])
    out, i, buf = {}, 0, r.stdout
    while i < len(buf):
        end = buf.index(b"\n", i)
        head, i = buf[i:end].split(), end + 1
        if len(head) == 3:                      # «<sha> missing» 은 2칸
            n = int(head[2])
            out[head[0].decode()] = buf[i:i + n]
            i += n + 1
    return out


def classify(path: str, policy: dict, trees: list, propagated) -> "tuple[str, str] | None":
    """(종류, 이유) · 걸리는 규칙 없음 = None. 전파 폴더가 먼저, 그 안에서 전파 제외된 파일은 kit 전용."""
    # 정확한 파일 지정이 폴더 규칙보다 먼저 (예: setup/templates 안 전파 템플릿)
    if any(path == t or path.startswith(t + "/") for t in trees):
        return ("kit-shared", "전파 폴더") if propagated(path) else ("kit-only", "전파 폴더 안이지만 제외(시험·기록·캐시·키트 전용 규칙)")
    best = None
    for r in policy["rules"]:
        for p in r["paths"]:
            if (path == p or (p.endswith("/") and path.startswith(p))) and (best is None or len(p) > best[0]):
                best = (len(p), r["class"], r["reason"])
    return best[1:] if best else None


def inventory(root: Path = ROOT, ref: str = "", files: "dict | None" = None) -> dict:
    policy, mtt = load_policy(root), _merge_mod(root)
    files = tracked(root, ref) if files is None else files

    # 키트 전용 규칙(frontmatter scope: kit)은 내용을 봐야 안다 — 이름만 보면 대상에 없는 규칙 37개를 전파 자산으로 셌다 (12-29 대상 2곳 실측)
    rules = {p: b for p, b in files.items() if p.startswith(".claude/rules/") and p.endswith(".md")}
    text = blobs(root, rules.values())
    kit_rule = {p for p, b in rules.items() if mtt._is_kit_scope(p, text.get(b))}

    def propagated(rel: str) -> bool:
        return rel not in kit_rule and not (set(rel.split("/")[:-1]) & mtt.SKIP_PARTS or mtt._skip_name(rel) or mtt._is_kit_test_rel(rel))
    assets, lost = [], []
    for path, blob in sorted(files.items()):
        hit = classify(path, policy, mtt.TREES, propagated)
        if hit is None:
            lost.append(path)
            continue
        c = policy["classes"][hit[0]]
        assets.append({"path": path, "class": hit[0], "owner": c["owner"], "scope": c["scope"], "version": blob, "restore": c["restore"],
                       "reason": hit[1]})
    head = subprocess.run(["git", "-C", str(root), "rev-parse", ref or "HEAD"], capture_output=True, text=True).stdout.strip()
    return {"release": head or None, "source": ref or "index", "total": len(files), "by_class": dict(Counter(a["class"] for a in assets)),
            "unclassified": lost, "assets": assets}


def target_counts(root: Path = ROOT, targets: "list | None" = None) -> list:
    """등록 대상마다 마지막 정상 전파 판 기준 설치 수(내용 비교 · 줄바꿈 차이 무시)와 그 뒤의 훅 실행 수. 대상에는 쓰지 않는다.
    전파 기록이 없거나 그 커밋을 읽지 못하면 state=UNKNOWN (0 으로 세지 않음)."""
    if targets is None:
        import paths
        targets = paths.registered_targets(root)
    last = {}
    try:
        lines = (root / ".claude" / "logs" / "merge-to-target-runs.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lines = []
    for ln in lines:
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("status") == "ok" and d.get("target") and d.get("head"):
            last[str(Path(d["target"])).lower()] = d
    kept, out = {}, []
    for t in map(Path, targets):
        run, row = last.get(str(t).lower()), {"target": t.name, "state": "UNKNOWN"}
        out.append(row)
        if not run or not t.is_dir():
            row["reason"] = "정상 전파 기록 없음" if t.is_dir() else "대상 폴더 없음"
            continue
        ref = run["head"]
        if ref not in kept:
            try:
                want = {a["path"]: a["version"] for a in inventory(root, ref)["assets"] if a["class"] == "kit-shared"}
                body = blobs(root, want.values())
                kept[ref] = {p: body[b].replace(b"\r\n", b"\n") for p, b in want.items()}
            except (RuntimeError, OSError, KeyError) as e:
                kept[ref] = f"{type(e).__name__}: {e}"
        if isinstance(kept[ref], str):
            row["reason"] = kept[ref]
            continue
        n = Counter()
        for rel, data in kept[ref].items():
            try:
                n["same" if (t / rel).read_bytes().replace(b"\r\n", b"\n") == data else "differs"] += 1
            except OSError:
                n["missing"] += 1
        hooks = None
        try:
            with open(t / ".claude" / "logs" / "tool-dispatch.log", encoding="utf-8", errors="replace") as f:
                hooks = sum(1 for ln in f if " total=" in ln and ln[1:20] > str(run["at"])[:19])
        except OSError:
            pass
        row.update(state="installed" if not (n["differs"] or n["missing"]) else "partial", release=ref, at=run["at"], expected=len(kept[ref]),
                   same=n["same"], differs=n["differs"], missing=n["missing"], hook_runs_after=hooks)      # None = 실행 로그 없음(확인 불가)
    return out


def main(argv: list) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass
    if "--targets" in argv:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            load_policy(ROOT)                    # 정책이 깨지면 «설치 덜 됨»(1) 이 아니라 «확인 불가»(2)
            rows = target_counts()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as e:
            print(f"[asset-inventory] 확인 불가 — {type(e).__name__}: {e}", file=sys.stderr)
            return 2
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0 if rows and all(r["state"] == "installed" for r in rows) else 1
    ref = argv[argv.index("--ref") + 1] if "--ref" in argv[:-1] else ""
    try:
        d = inventory(ROOT, ref)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as e:
        print(f"[asset-inventory] 확인 불가 — {type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if "--json" not in argv:
        d["assets"] = f"{len(d['assets'])}건 (--json 으로 전체)"
    print(json.dumps(d, ensure_ascii=False, indent=1))
    return 1 if d["unclassified"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
