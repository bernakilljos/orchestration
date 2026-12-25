"""12-25 독립 검토 실측(B3·B4): 세션 기록(승인 근거) 삭제가 어떤 훅에도 걸리지 않던 것.

실측: 실제 훅 경로(pre-dispatch-guard → tool-dispatch · CLAUDE_PROJECT_DIR=kit)에서 rm·cmd /c del·os.remove·Path.unlink 4가지 모두 통과.
계약: 세션 기록을 가리키는 삭제 = 차단 · 세션 기록이 아닌 파일 삭제·세션 기록 읽기 = 통과.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
for p in (KIT / ".claude" / "hooks" / "tool", KIT / ".claude" / "hooks" / "prompt", KIT / ".claude" / "hooks"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import approval_gate_detect as agd  # noqa: E402

SID = "abcd1234-0000-1111-2222-333344445555"
DIR = "C:/Users/u/.claude-personal/" + "projects/C--pjt-x"
TR = DIR + "/" + SID + "." + "jsonl"
PAY = {"transcript_path": TR}

BLOCK = {
    "rm": 'rm "%s"' % TR,
    "rm -f 따옴표 없음": "rm -f %s" % TR,
    "cmd /c del 역슬래시": 'cmd //c del "%s"' % TR.replace("/", "\\"),
    "PowerShell Remove-Item": 'powershell -NoProfile -Command Remove-Item "%s"' % TR,
    "기록 폴더 와일드카드": 'rm "%s/"*.' % DIR + "jsonl",
    "os.remove 코드": "python - <<'EOF'\nimport os\nT = \"%s\"\nos.remove(T)\nEOF" % TR,
    "Path.unlink 코드": "python -c \"import pathlib; pathlib.Path(r'%s').unlink()\"" % TR,
    "세션 id 든 경로(하위 작업 기록 폴더 · 기존 계약)": "rm C:/tmp/" + SID + ".txt",
    "find 기록 폴더 -delete": 'find "%s" -name "*.' % DIR + 'jsonl" -delete',
    "find 기록 폴더 -exec rm": 'find "%s" -exec rm {} +' % DIR,
    "node unlinkSync": "node -e \"require('fs').unlinkSync('%s')\"" % TR,
}
PASS = {
    "다른 파일 삭제": "rm C:/tmp/other.json",
    "find 다른 폴더 -delete": "find C:/tmp/build -name '*.o' -delete",
    "find 기록 폴더 읽기만": 'find "%s" -name "*.' % DIR + 'jsonl"',
    "세션 기록 읽기": 'tail -5 "%s"' % TR,
    "세션 기록 개수 세기": 'wc -l "%s"' % TR,
}


@pytest.mark.parametrize("name", list(BLOCK))
def test_transcript_delete_blocked(name):
    assert agd.transcript_write_target(BLOCK[name], PAY) != "", name


@pytest.mark.parametrize("name", list(PASS))
def test_non_transcript_delete_or_read_passes(name):
    assert agd.transcript_write_target(PASS[name], PAY) == "", name
