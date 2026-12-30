"""12-30 «키트 결함 50건» 26~33번 — 실행하라고 안내한 키트 스크립트가 실제로 있는가 (명령·스킬·규칙·배포 스크립트 전수)."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
RUN = re.compile(r"(?:python3?(?:\s+-X\s+utf8)?|bash|sh|nohup python)\s+\"?(\.claude/(?:scripts|hooks)/[\w./-]+\.(?:py|sh))")
REF = re.compile(r"`(\.claude/(?:scripts|hooks)/[\w./-]+\.(?:py|sh|bat))`")
GONE = ("token_count.py", "meta-rewrite.py", "watchdog-start.sh", "batch-nightly-run.py", "worker-health.py", "hooks/SessionEnd.sh",
        "auto-vscode-settings.py", "changelog-check.sh")


def _docs():
    out = [p for d in ("plugins",) for ext in ("*.md", "*.sh") for p in (ROOT / d).rglob(ext) if "node_modules" not in p.parts]
    return out + sorted((ROOT / ".claude" / "rules").glob("*.md"))


def test_scan_really_covers_documents():
    docs = _docs()
    assert len(docs) > 200 and sum(len(RUN.findall(p.read_text(encoding="utf-8", errors="replace"))) for p in docs) > 50


def test_commands_told_to_run_exist():
    bad = sorted({f"{p.relative_to(ROOT).as_posix()} → {m}" for p in _docs()
                  for m in RUN.findall(p.read_text(encoding="utf-8", errors="replace")) if not (ROOT / m).is_file()})
    assert bad == []


@pytest.mark.parametrize("name", GONE)
def test_reported_missing_files_are_not_mentioned(name):
    rx = re.compile(r"(?<![\w-])" + re.escape(name))
    hit = [p.relative_to(ROOT).as_posix() for p in _docs() if rx.search(p.read_text(encoding="utf-8", errors="replace"))]
    assert hit == [] or (hit == ["plugins/exec_remote/scripts/deploy-kit.sh"] and name == "watchdog-start.sh")   # 고친 이유를 적은 주석
