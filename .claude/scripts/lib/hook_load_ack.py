"""R375 e6c322c8: 활성 Hook load ACK — «설정 파일이 있다» 와 «실제 세션이 그 설정으로 훅을 실행했다» 를 구분한다.

- ack: SessionStart 훅(ensure-state.sh) 안에서 실행 = 그 세션이 이 프로젝트 settings 의 훅을 실제로 불렀다는 증거.
  그 시점 settings(.claude/settings.json + settings.local.json)의 hooks 정규화 sha256 · 훅 수 · 세션 id · kit HEAD 를 남긴다.
- check: 지금 settings 의 hooks sha 와 마지막 ACK 비교 →
  loaded(같음) · reload_needed(ACK 뒤 settings 가 바뀜 = 열린 세션은 옛 훅 · 새 세션에서 적용) · unknown(ACK 없음·손상)
  + 훅 명령이 가리키는 프로젝트 안 스크립트가 없으면 missing 목록.
- 격리 시험(ORCH_HOOK_ACK_KIND=isolated)과 실제 세션 ACK(live)를 kind 로 구분 · 비밀값 없음(명령 원문은 저장 안 함 · 해시·개수만).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

ACK_NAME = "hook-load-ack.json"
_PATH_RX = re.compile(r'\$\{?CLAUDE_PROJECT_DIR\}?/([^"\s]+?\.(?:sh|py|ps1|bat))')


def _settings(root: Path) -> List[Dict[str, Any]]:
    out = []
    for name in ("settings.json", "settings.local.json"):
        p = root / ".claude" / name
        if not p.is_file():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            out.append({"__error__": name})
            continue
        out.append({"file": name, "hooks": d.get("hooks") or {}})
    return out


def expected(root: Path) -> Dict[str, Any]:
    entries, errors = [], []
    for s in _settings(root):
        if "__error__" in s:
            errors.append(s["__error__"])
            continue
        for ev, groups in sorted(s["hooks"].items()):
            for g in groups or []:
                for h in (g or {}).get("hooks") or []:
                    entries.append({"file": s["file"], "event": ev, "matcher": g.get("matcher", ""),
                                    "command": h.get("command", "")})
    blob = json.dumps(entries, ensure_ascii=False, sort_keys=True).encode("utf-8")
    missing = sorted({m for e in entries for m in _PATH_RX.findall(e["command"])
                      if not (root / m).is_file()})
    return {"hooks_sha": hashlib.sha256(blob).hexdigest()[:16], "count": len(entries),
            "events": sorted({e["event"] for e in entries}), "missing": missing, "errors": errors}


def _head(root: Path) -> str:
    try:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "--short=12", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def write_ack(root: Path, session_id: str = "", source: str = "SessionStart") -> Dict[str, Any]:
    exp = expected(root)
    ack = {"ts": int(time.time()), "session_id": session_id or "unknown", "source": source,
           "kind": os.environ.get("ORCH_HOOK_ACK_KIND", "live"), "hooks_sha": exp["hooks_sha"],
           "count": exp["count"], "kit_head": _head(root)}
    st = root / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    tmp = st / (ACK_NAME + ".tmp")
    tmp.write_text(json.dumps(ack, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, st / ACK_NAME)
    return ack


def check(root: Path) -> Dict[str, Any]:
    exp = expected(root)
    p = root / ".claude" / "state" / ACK_NAME
    try:
        ack = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(ack, dict) or "hooks_sha" not in ack:
            raise ValueError("bad ack")
    except (OSError, ValueError):
        ack = None
    if ack is None:
        status = "unknown"
    elif ack["hooks_sha"] == exp["hooks_sha"]:
        status = "loaded"
    else:
        status = "reload_needed"
    return {"status": status, "expected": exp, "ack": ack}


def main(argv: List[str]) -> int:
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(__file__).resolve().parents[3])
    cmd = argv[1] if len(argv) > 1 else "check"
    if cmd == "ack":
        print(json.dumps(write_ack(root, os.environ.get("CLAUDE_CODE_SESSION_ID", "")), ensure_ascii=False))
        return 0
    r = check(root)
    print(json.dumps(r, ensure_ascii=False, indent=2))
    return 0 if r["status"] == "loaded" and not r["expected"]["missing"] else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
