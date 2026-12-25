"""12-25 임시 검토자 보완 c — 세션 기록 쓰기 차단: cp <파일> <기록 폴더>/ (대상이 폴더) · ln -s <세션 기록> <링크> 도 차단.
옛 판은 폴더 대상·ln 첫 인자를 안 봐서 통과(fail) · 새 판 차단 · 밖으로 복사(읽기)·무관한 ln 은 통과 유지."""
from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_approval_gate_p0 import agd  # noqa: E402

H = os.path.expanduser("~").replace("\\", "/")
D = H + "/.claude/projects/C--pjt-synthetic"
PAYLOAD = {"transcript_path": D + "/abc123.jsonl"}


@pytest.mark.parametrize("cmd", [f"cp /tmp/a.txt {D}/", f"cp /tmp/a.txt {D}", f"mv /tmp/a.txt {D}/",
                                 f"ln -s {D}/abc123.jsonl /tmp/l", f"cd {D} && cp /tmp/a ."])
def test_write_into_record_dir_or_link_blocked(cmd):
    assert agd.transcript_write_target(cmd, PAYLOAD)


@pytest.mark.parametrize("cmd", ["ln -s /tmp/a /tmp/b", f"cp {D}/abc123.jsonl /tmp/backup.jsonl", "cp a.txt b/"])
def test_read_out_or_unrelated_allowed(cmd):
    assert agd.transcript_write_target(cmd, PAYLOAD) == ""
