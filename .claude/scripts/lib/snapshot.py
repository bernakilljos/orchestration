#!/usr/bin/env python
"""
snapshot.py · verify-after-edit-mandatory.md 증명 체인 (pre·수정·post) stub

근거:
- workflow 06-verify.yaml step `pre_post_snapshot` 요구
- verify-after-edit-mandatory.md 룰

CLI:
  python snapshot.py pre --files <path1,path2>
  python snapshot.py post --files <path1,path2>
  python snapshot.py diff --files <path1,path2>   # pre vs post md5 비교
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STATE_DIR = ROOT / ".claude" / "state" / "snapshots"
STATE_DIR.mkdir(parents=True, exist_ok=True)


def _md5_file(p: Path) -> str:
    try:
        return hashlib.md5(p.read_bytes()).hexdigest() if p.exists() else "MISSING"
    except Exception as e:
        return f"ERR:{e}"


def _snapshot(label: str, files: list[str]) -> dict:
    result = {"label": label, "files": {}}
    for f in files:
        p = (ROOT / f) if not Path(f).is_absolute() else Path(f)
        result["files"][str(f)] = {
            "md5": _md5_file(p),
            "size": p.stat().st_size if p.exists() else 0,
        }
    out = STATE_DIR / f"{label}.json"
    if label == "pre":
        (STATE_DIR / "post.json").unlink(missing_ok=True)      # 새 회차 — 지난 회차의 «뒤» 기록과 비교하면 바뀐 파일을 «변화 없음» 이라 한다
    tmp = out.with_name(f"{out.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(result, indent=2), encoding="utf-8")
        os.replace(tmp, out)
    finally:
        tmp.unlink(missing_ok=True)
    return result


def _diff(files: list[str]) -> dict:
    pre_p = STATE_DIR / "pre.json"
    post_p = STATE_DIR / "post.json"
    if not pre_p.exists() or not post_p.exists():
        return {"error": "pre.json or post.json missing · run pre/post first"}
    try:
        pre, post = (json.loads(p.read_text(encoding="utf-8")) for p in (pre_p, post_p))
    except ValueError as e:
        return {"error": f"pre.json 또는 post.json 이 깨져 있음 (쓰다 끊김) — 다시 기록: {e}"}
    if not files:
        return {"error": "비교할 파일이 없음 (--files)"}
    if not all(isinstance(x, dict) and isinstance(x.get("files"), dict) for x in (pre, post)):
        return {"error": "pre.json 또는 post.json 의 모양이 다름 — 다시 기록"}
    changes, unmeasured = [], []
    for f in files:
        a = pre.get("files", {}).get(f, {})
        b = post.get("files", {}).get(f, {})
        if not (isinstance(a, dict) and isinstance(b, dict) and a.get("md5") and b.get("md5")) or a["md5"] == b["md5"] == "MISSING" or "ERR:" in (a["md5"][:4], b["md5"][:4]):
            unmeasured.append(f)      # 앞뒤 어느 쪽에서도 보지 못한 파일 — «변화 없음» 이 아니다
            continue
        if a.get("md5") != b.get("md5"):
            changes.append({"file": f, "pre": a.get("md5"), "post": b.get("md5"), "size_delta": b.get("size", 0) - a.get("size", 0)})
    return {"changed": len(changes), "files": changes, **({"unmeasured": unmeasured} if unmeasured else {})}


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for mode in ("pre", "post", "diff"):
        p = sub.add_parser(mode)
        p.add_argument("--files", default="", help="comma-separated paths")
    args = ap.parse_args()
    files = [x for x in (args.files or "").split(",") if x.strip()]
    if args.cmd == "diff":
        got = _diff(files)
        print(json.dumps(got, ensure_ascii=False, indent=2))
        return 1 if got.get("error") or got.get("unmeasured") else 0
    else:
        print(json.dumps(_snapshot(args.cmd, files), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
