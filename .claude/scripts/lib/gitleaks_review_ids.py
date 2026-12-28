"""비밀값 검사(gitleaks)에서 협업 원장의 «실제 검토 번호» 만 줄 위치와 무관하게 제외하는 설정을 만든다 (R375 USER-URGENT-20261228-1350).

- 실제 검토 번호 = 원장 review_items_seen 의 번호 중 본문으로 다시 계산한 값(ai-collab-report.review_item_key)과 같은 것.
  번호 모양(16자리 16진수)만으로는 인정하지 않는다 → 같은 모양의 가짜 키는 그대로 검출된다.
- 제외 조건 = 규칙 generic-api-key AND 파일 .ai-collab/state.json AND «"key": "<번호>"» 필드. 기본 규칙·다른 파일·다른 필드는 그대로.
- 검사할 내용(스테이징된 원장)을 읽는다. 못 읽거나 번호가 없거나 저장소에 자체 설정이 있으면 만들지 않는다(rc 3 = 기본 검사 그대로).
사용: python gitleaks_review_ids.py <저장소> <만들 설정 파일>"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

LEDGER = ".ai-collab/state.json"


def _key_fn():
    spec = importlib.util.spec_from_file_location("acr_ids", Path(__file__).resolve().parents[1] / "ai-collab-report.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m.review_item_key


def real_ids(ledger: dict) -> list:
    make, out = _key_fn(), []
    seen = ledger.get("review_items_seen") if isinstance(ledger, dict) else None
    for k, v in (seen if isinstance(seen, dict) else {}).items():
        if re.fullmatch(r"[0-9a-f]{16}", str(k)) and isinstance(v, dict) and str(v.get("text") or "").strip() \
                and make(str(v.get("rid") or ""), str(v.get("prio") or ""), str(v["text"])) == k:
            out.append(k)
    return sorted(out)


def config_text(ids: list) -> str:
    return ("[extend]\nuseDefault = true\n\n[[rules]]\nid = \"generic-api-key\"\n\n    [[rules.allowlists]]\n"
            "    description = \"collaboration ledger review ids (verified by recomputation)\"\n    condition = \"AND\"\n"
            "    paths = ['''^\\.ai-collab/state\\.json$''']\n    regexTarget = \"line\"\n"
            "    regexes = ['''^\\s*\"key\": \"(?:" + "|".join(ids) + ")\",?\\s*$''']\n")


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    repo, dst = Path(argv[0]), Path(argv[1])
    if (repo / ".gitleaks.toml").exists() or os.environ.get("GITLEAKS_CONFIG") or os.environ.get("GITLEAKS_CONFIG_TOML"):
        return 3                                  # 저장소·환경의 자체 설정을 덮지 않는다
    try:
        r = subprocess.run(["git", "-C", str(repo), "show", f":{LEDGER}"], capture_output=True, stdin=subprocess.DEVNULL, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        ids = real_ids(json.loads(r.stdout.decode("utf-8"))) if r.returncode == 0 else []
        if not ids:
            return 3
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(config_text(ids), encoding="utf-8")
        return 0
    except Exception as e:  # noqa: BLE001 — 설정을 못 만들면 기본 검사 그대로 (예외를 넓히지 않음)
        print(f"[gitleaks-review-ids] 설정 생략 — {type(e).__name__}: {e}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
