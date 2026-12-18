# -*- coding: utf-8 -*-
"""1521b7a7 «설치버전별검증» 읽기 전용 대조 (대상 파일 쓰기 0 · 운영 원장 읽기도 하지 않음).

대상 = .claude/state/merge-targets.txt 등록 목록 (전파 도구 merge-to-target --all 과 같은 정본 · 고정 경로 없음).
각 대상에 설치된 Stop·원장 관련 스크립트의 내용 해시를 kit 이력(git log 의 각 커밋 blob)과 대조해
«어느 kit 커밋 판이 설치돼 있는가» 를 판정한다. kit 이력에 없는 내용 = 대상 고유 수정 또는 미커밋 판 (UNKNOWN).

사용: python -X utf8 1521b7a7_install_version_check.py <kit_root> <out_json>
"""
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

FILES = [
    ".claude/scripts/request-ledger.py",
    ".claude/hooks/tool-dispatch.py",
    ".claude/scripts/lib/contract_tests.py",
    ".claude/scripts/ai-collab-report.py",
    ".claude/scripts/lib/repair_sandbox.py",
]
MAX_COMMITS = 400


def git(kit: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(kit), *a], capture_output=True, text=True, encoding="utf-8").stdout


def blob_sha(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def history(kit: Path, rel: str) -> list:
    out = git(kit, "log", f"-{MAX_COMMITS}", "--format=%H %cs", "--", rel)
    rows = []
    for line in out.splitlines():
        sha, day = line.split()
        b = git(kit, "rev-parse", f"{sha}:{rel}").strip()
        rows.append({"commit": sha[:12], "date": day, "blob": b})
    return rows


def main() -> int:
    kit, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    reg = kit / ".claude/state/merge-targets.txt"
    targets = [ln.strip() for ln in reg.read_text(encoding="utf-8").splitlines()
               if ln.strip() and not ln.strip().startswith("#")] if reg.exists() else []
    source = "registry"
    if not targets:   # 등록 목록 없는 PC: kit 상위·드라이브 최상위 한 단계에서 kit 설치 흔적(request-ledger.py)만 읽기 전용 발견 · kit 과 같은 저장소(본체·worktree)는 제외
        source = "scan(kit.parent, drive root · depth 1)"
        seen = set()
        kit_common = git(kit, "rev-parse", "--path-format=absolute", "--git-common-dir").strip().lower()
        for base in {kit.parent, Path(kit.anchor)}:
            try:
                kids = [d for d in base.iterdir() if d.is_dir()]
            except OSError:
                continue
            for d in kids:
                try:
                    if d.resolve() == kit or not (d / ".claude/scripts/request-ledger.py").exists() or (
                            git(d, "rev-parse", "--path-format=absolute", "--git-common-dir").strip().lower() == kit_common):
                        continue
                except OSError:
                    continue
                if str(d.resolve()).lower() not in seen:
                    seen.add(str(d.resolve()).lower())
                    targets.append(str(d))
    head = git(kit, "rev-parse", "HEAD").strip()
    hist = {rel: history(kit, rel) for rel in FILES}
    res = {"kit_head": head[:12], "registry": str(reg.relative_to(kit)), "discovery": source, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "targets": []}
    for t in targets:
        tp = Path(t)
        row = {"target": tp.name, "exists": tp.is_dir(), "files": []}
        for rel in FILES:
            f = tp / rel
            if not f.exists():
                row["files"].append({"file": rel, "state": "absent"})
                continue
            data = f.read_bytes()
            # git 은 저장할 때 CRLF→LF 로 바꿀 수 있다 → 원본과 LF 정규화 둘 다 대조
            cands = {blob_sha(data), blob_sha(data.replace(b"\r\n", b"\n"))}
            hit = next((h for h in hist[rel] if h["blob"] in cands), None)
            kit_head_blob = hist[rel][0]["blob"] if hist[rel] else None
            row["files"].append({
                "file": rel,
                "state": ("same_as_kit_head" if hit and hit["blob"] == kit_head_blob
                          else "older_kit_commit" if hit else "UNKNOWN_not_in_kit_history"),
                "matched_commit": hit["commit"] if hit else None,
                "matched_date": hit["date"] if hit else None,
                "commits_behind": hist[rel].index(hit) if hit else None,
            })
        res["targets"].append(row)
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in res["targets"]:
        print(r["target"], [(x["file"].rsplit("/", 1)[-1], x["state"], x.get("matched_commit"), x.get("commits_behind")) for x in r["files"]])
    return 0


if __name__ == "__main__":
    sys.exit(main())
