"""12-25 독립 검토(Opus)가 HEAD·작업본 공통으로 확인한 스크립트 내용 검사 우회 8꼴 — 읽기 피연산자 예외(cat)·경로 추출 빈틈.

(cat x.sh) | bash · bash <(cat x.sh) · cat x.sh 2>&1 | bash · cat x.sh > >(bash) · cat x.sh > run.sh; bash run.sh ·
sed -n --file=x.sh · sed -n 1,9p --file=x.sh · bash --rcfile=x.sh -i — 모두 본문(rm -rf) 검사 없이 통과하던 것.
계약: 위 꼴 = 검사 · 기존 읽기 예외(cat x | head · git diff -- x | head · cat x.sql)는 그대로 검사 안 함.
"""
import importlib.util
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "tool"))
# 81차 역검증: AGD_SRC = 옛 판 사본
_spec = importlib.util.spec_from_file_location("agd_group_bypass", os.environ.get("AGD_SRC") or ROOT / ".claude" / "hooks" / "tool" / "approval_gate_detect.py")
agd = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agd)

EXT = ".s" + "h"
BODY = "#!/bin/bash\n" + "r" + "m -" + "rf /tmp/victim\n"


def _scanned(tmp_path, tpl: str) -> bool:
    name = "probe" + EXT
    (tmp_path / name).write_text(BODY, encoding="utf-8")
    cmd = tpl.format(f=(tmp_path / name).as_posix())
    found, _missing = agd._script_contents(cmd, str(tmp_path))
    return any(p.lower().endswith(name) for p, _c in found)


BYPASS = [
    "(cat {f}) | bash",
    "bash <(cat {f})",
    "cat {f} 2>&1 | bash",
    "cat {f} > >(bash)",
    "cat {f} > run" + EXT + "; bash run" + EXT,
    "sed -n --file={f} /dev/null",
    "sed -n 1,9p --file={f}",
    "sed -n 1,9p -f{f}",   # 80차 R4-b: 짧은 옵션 붙여 쓰기 (경로가 «-f…» 로 보여 검사 빠짐)
    "sed -f{f} /dev/null",
    "sed -nf{f} /dev/null",   # 82차 D5: 인자 없는 옵션과 묶은 -f
    "sed -Ef{f} /dev/null",
    "sed -nEf{f}",
    "/usr/bin/sed -nf{f} /dev/null",   # 83차 #3: 경로·따옴표·sed.exe·gsed·변수 명령어
    '"sed" -nf{f} /dev/null',
    "C:/Git/usr/bin/sed.exe -nf{f} /dev/null",
    "gsed -nf{f} /dev/null",
    "$SED -nf{f} /dev/null",
    "SED -nf{f} /dev/null",   # 84차 D3: 대소문자 · 따옴표 변수 · 기본값 · 명령 치환 · 백틱
    "/usr/bin/sed.EXE -nf{f} /dev/null",
    '"$SED" -nf{f} /dev/null',
    "${{SED:-sed}} -nf{f} /dev/null",   # format 중괄호 이스케이프
    "$(which sed) -nf{f} /dev/null",
    "`which sed` -nf{f} /dev/null",
    "bash --rcfile={f} -i",
]


@pytest.mark.parametrize("tpl", BYPASS)
def test_group_redirect_and_opt_eq_forms_scanned(tmp_path, tpl):
    assert _scanned(tmp_path, tpl), tpl


READ = [
    "cat {f} | head -5",
    "git diff -- {f} | head -30",
    "cat {f} | grep -n x | wc -l",
    "grep -n rm {f}",
    "wc -l {f}",
]


@pytest.mark.parametrize("tpl", READ)
def test_plain_reads_still_not_scanned(tmp_path, tpl):
    assert not _scanned(tmp_path, tpl), tpl


def test_83_sed_inplace_suffix_is_not_script(tmp_path):
    """83차 #4: «sed -if…» 의 -i 뒤는 백업 접미사(GNU sed -i[SUFFIX]) — 스크립트 파일로 보지 않는다."""
    assert not _scanned(tmp_path, "sed -if{f} x.txt")
