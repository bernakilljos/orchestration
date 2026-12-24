"""Stop «개발 없는 종료 차단» — 셸로 저장소 파일을 쓴 턴도 개발로 센다 (12-24 22:30·22:35 재현 2회).

착수 전 5줄: .ai-collab/evidence/R375/nodev_bash_write_5lines_20261224.md
옛 판(tool-dispatch.py:695·697 = 편집 도구·실행 명령만) = 저장소 쓰기 사례 fail 예상 · 임시·/dev/null 사례는 두 판 모두 pass.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("td_nodev_1224", KIT / ".claude" / "hooks" / "tool-dispatch.py")
TD = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(TD)


def _transcript(tmp_path, cmd):
    rows = [
        {"type": "user", "uuid": "u1", "timestamp": "2026-12-24T13:30:00Z", "message": {"content": "점검 지시"}},
        {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": cmd}}]}},
    ]
    p = tmp_path / "t.jsonl"
    p.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    return str(p)


@pytest.mark.parametrize("cmd", [
    "cd C:/pjt/orchestration_v1 && cat >> .gitignore <<'EOF'\n*.tmp\nEOF",
    "printf 'x\\n' > .claude/scripts/lib/new_mod.py",
    "echo a | tee -a docs/note.md",
    "sed -i 's/a/b/' .claude/hooks/tool-dispatch.py",
    "cp scratchpad/fixed.py .claude/hooks/prompt/user_approval.py",
])
def test_repo_write_by_shell_counts_as_dev(tmp_path, cmd):
    act = TD._turn_activity(_transcript(tmp_path, cmd))
    assert act["dev"] == 1, (cmd, act)


@pytest.mark.parametrize("cmd", [
    "grep -n x a.py > /dev/null",
    "echo x > /tmp/a.txt",
    "cp .gitignore C:/Users/u/AppData/Local/Temp/claude/s/1/scratchpad/awg_old/gitignore.old",
    "git log --oneline -5 2>&1 | tail -3",
    "grep -c '>' .gitignore",
    "cat > C:/Users/u/AppData/Local/Temp/claude/s/1/scratchpad/a.py <<'EOF'\nprint(1 > 0)\nx = 'a' > 'b'\nEOF\npython a.py",
    "python .claude/scripts/auto-save-next-actions.py manual-add \"a > b · c >> d\" && echo saved",
    "python -X utf8 x.py > C:/Users/u/AppData/Local/Temp/claude/s/1/scratchpad/out.txt 2>&1",
    "dir x 2>nul",                       # 설계 검증 22:4x 반례: Windows 출력 버리기
    "where python >NUL 2>&1",
    "echo x >> $LOG",                    # 변수 경로 = 대상 모름 → 종전 동작
])
def test_non_repo_or_read_only_shell_is_not_dev(tmp_path, cmd):
    act = TD._turn_activity(_transcript(tmp_path, cmd))
    assert act["dev"] == 0, (cmd, act)
