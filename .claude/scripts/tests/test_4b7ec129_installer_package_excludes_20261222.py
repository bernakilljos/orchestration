"""12-22 R375 4b7ec129 — 설치 진입점 3곳(setup.iss · install.bat · setup/modules/01-core.bat)의 .claude 복사 제외 목록이
정본 전파 규칙(merge-to-target.py SKIP_PARTS·SKIP_SUFFIX)과 .gitignore 의 개인·실행 표지 파일보다 좁았다.

재현(작업 트리 실측 · 4b7ec129_inventory_contract_20261222.md §3): setup.iss 규칙대로 .claude 를 훑으면
  settings.local.json · deploy-config.env(gitignore = 개인 설정) · orca-enabled/stopped/heartbeat · scheduled_tasks.lock(실행 표지) ·
  tasks/ 36 · learning/ 2(운영 기록) · __pycache__ 1124 · .log 가 패키지에 들어간다.
정본 = merge-to-target 의 제외 규칙 + .gitignore 의 «.claude/<파일>» 항목 — 이 시험이 세 진입점을 그 정본과 대조한다(새 항목이 생기면 자동으로 따라감).
"""
import ast
import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.invariant
ROOT = Path(__file__).resolve().parents[3]
# 패키지에 넣어야 하는 이유가 있는 정본 제외 항목 (없음 — 새로 넣을 때는 이유를 적는다)
PACKAGE_EXEMPT: dict = {}


def _merge_rules():
    m = ast.parse((ROOT / ".claude/scripts/merge-to-target.py").read_text(encoding="utf-8"))
    got = {}
    for n in m.body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("SKIP_PARTS", "SKIP_SUFFIX"):
            got[n.targets[0].id] = ast.literal_eval(n.value)
    return set(got["SKIP_PARTS"]), set(got["SKIP_SUFFIX"])


def _gitignored_claude_files(text=None):
    """.gitignore 의 «.claude/<이름>» (와일드카드·하위 경로·폴더 표기 없는 최상위 파일) = 개인 설정·실행 표지."""
    text = (ROOT / ".gitignore").read_text(encoding="utf-8") if text is None else text
    out = set()
    for ln in text.splitlines():
        ln = ln.strip()
        m = re.fullmatch(r"/?\.claude/([^/*?\[\]!#\s]+)", ln)
        if m:
            out.add(m.group(1))
    return out


def _robocopy_line(rel):
    txt = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
    lines = [ln for ln in txt.splitlines() if ln.lstrip().lower().startswith("robocopy") and '.claude" "%TARGET%\\.claude"' in ln]
    assert len(lines) == 1, rel
    return lines[0]


def _robocopy_sets(line):
    xd = re.search(r"/XD\s+(.*?)(?=\s/[A-Z]|\s*>|$)", line).group(1).split()
    xf = re.search(r"/XF\s+(.*?)(?=\s/[A-Z]|\s*>|$)", line).group(1).split()
    return set(xd), set(xf)


def _iss_excludes(text=None):
    text = (ROOT / "setup/setup.iss").read_text(encoding="utf-8-sig") if text is None else text
    return re.search(r'Source: "\.\.\\\.claude\\\*".*Excludes: "([^"]+)"', text).group(1).split(",")


def missing_in_robocopy(line, parts, suffixes, files):
    xd, xf = _robocopy_sets(line)
    miss = [d for d in sorted(parts) if d not in xd and d not in PACKAGE_EXEMPT]
    miss += [s for s in sorted(suffixes) if "*" + s not in xf and s not in PACKAGE_EXEMPT]
    miss += [f for f in sorted(files) if f not in xf and f not in PACKAGE_EXEMPT]
    return miss


def missing_in_iss(pats, parts, suffixes, files):
    pats = set(pats)
    miss = [d for d in sorted(parts) if f"\\{d}\\*" not in pats and f"{d}\\*" not in pats and d not in PACKAGE_EXEMPT]
    miss += [s for s in sorted(suffixes) if "*" + s not in pats and s not in PACKAGE_EXEMPT]
    miss += [f for f in sorted(files) if f"\\{f}" not in pats and f not in PACKAGE_EXEMPT]
    return miss


def test_gitignore_personal_files_found():
    got = _gitignored_claude_files()
    assert {"settings.local.json", "deploy-config.env", "orca-enabled"} <= got, got   # 파서가 비면 아래 대조가 거짓 통과


@pytest.mark.parametrize("rel", ["install.bat", "setup/modules/01-core.bat"])
def test_robocopy_excludes_cover_canonical(rel):
    parts, suffixes = _merge_rules()
    assert not missing_in_robocopy(_robocopy_line(rel), parts, suffixes, _gitignored_claude_files())


def test_iss_excludes_cover_canonical():
    parts, suffixes = _merge_rules()
    assert not missing_in_iss(_iss_excludes(), parts, suffixes, _gitignored_claude_files())


def test_detector_catches_new_canonical_entry():
    """역검증: 정본에 새 항목이 생기면(전파 제외 폴더 · gitignore 개인 파일) 세 진입점 대조가 그것을 잡는다."""
    parts, suffixes = _merge_rules()
    files = _gitignored_claude_files() | _gitignored_claude_files(".claude/new-personal.json\n")
    assert "new-personal.json" in missing_in_iss(_iss_excludes(), parts, suffixes, files)
    assert "new-cache" in missing_in_robocopy(_robocopy_line("install.bat"), parts | {"new-cache"}, suffixes, files)
