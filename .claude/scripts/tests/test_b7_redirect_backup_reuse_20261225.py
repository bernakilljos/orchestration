"""B7 (12-25): 스크립트를 백업 파일로 쓴 뒤 같은 명령 뒤에서 그 이름을 «실행하지 않는 자리» (diff·cp·grep) 에만 쓰면 실행 아님.
뒤에서 그 파일을 실행하면(bash x · ./x · 첫 단어) 그대로 원본 본문 검사 (cat x.sh > run.sh; bash run.sh 우회 차단 유지).
근거: 실기록 Bash 2,057 명령 재판정 — ⑧ 뒤 새로 «실행» 판정 33건 중 24건이 이 꼴(백업 뒤 diff) 오탐."""
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "tool"))
_spec = importlib.util.spec_from_file_location("agd_b7_reuse", __import__("os").environ.get("AGD_SRC") or   # 79차: 옛 판 역검증
                                               ROOT / ".claude" / "hooks" / "tool" / "approval_gate_detect.py")
agd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agd)

EXT = ".s" + "h"
BODY = "#!/bin/bash\n" + "r" + "m -" + "rf /tmp/victim\n"


def _scanned(tmp_path, tpl: str) -> bool:
    name = "probe" + EXT
    (tmp_path / name).write_text(BODY, encoding="utf-8")
    cmd = tpl.format(f=(tmp_path / name).as_posix(), o=(tmp_path / ("old" + EXT)).as_posix(), x="run" + EXT)
    found, _missing = agd._script_contents(cmd, str(tmp_path))
    return any(p.lower().endswith(name) for p, _c in found)


@pytest.mark.parametrize("tpl", [
    "cat {f} > {o}; diff {o} /tmp/other.txt",
    "cat {f} > {o} && cmp {o} /tmp/other.txt",
    "cat {f} > {o}; grep -n rf {o}",
])
def test_backup_then_read_only_reuse_is_not_exec(tmp_path, tpl):
    assert _scanned(tmp_path, tpl) is False


@pytest.mark.parametrize("tpl", [
    "cat {f} > {x}; bash {x}",
    "cat {f} > {x} && ./{x}",
    "cat {f} > {o}\n{o}",
    "cat {f} > {o}; diff {o} {f}; sh {o}",
    "cat {f} > {o}; cp {o} {x}; bash {x}",      # 12-25 설계 검증 반례: 복사본을 거친 실행
    "cat {f} > {o} && cp {o} {o}.keep",          # 복사는 읽기가 아님 (뒤에서 실행될 수 있음)
])
def test_write_then_exec_is_scanned(tmp_path, tpl):
    assert _scanned(tmp_path, tpl) is True


# 79차 결함 점검 영역2 ①: 미커밋 셸 파일을 문법 검사·줄 출력으로 읽기만 해도 실행으로 보고 승인 요청 18회
@pytest.mark.parametrize("tpl", ["bash -n {f}", "bash --norc -n {f}", "sh -n {f}", "sed -n '1,20p' {f}", "sed -n 5p {f}", "sed -n '3,$p' {f}"])
def test_79_syntax_check_and_line_print_are_not_exec(tmp_path, tpl):
    assert _scanned(tmp_path, tpl) is False


@pytest.mark.parametrize("tpl", ["bash {f}", "bash -n -c x {f}", "sed -n '1e' {f}", "sed -i 's/a/b/' {f}", "sed -n '1,5p' {f} | bash",
                                 "sed -n 1w {f}", "sed -n 1,5p {f} > {x}; bash {x}",
                                 "sed -n 1,9p --file={f}", "bash -n --rcfile={f}"])   # 80차 회귀: 옵션 값 경로
def test_79_sed_exec_write_and_real_run_still_scanned(tmp_path, tpl):
    assert _scanned(tmp_path, tpl) is True
