"""11-22 바로잡기: 시험(임시 폴더 대상) 전파가 운영 merge-to-target.log 에 쓰지 않는다.
lottoclaude 로그 134줄이 전부 pytest 대상이었고 그 mtime 이 상태줄 «배포 ✅» 를 거짓으로 켰다."""
import importlib.util
import sys
import tempfile
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "merge-to-target.py"


def _load(kit):
    spec = importlib.util.spec_from_file_location("m2t_c1122", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    old = sys.argv
    sys.argv = [str(SCRIPT)]
    try:
        spec.loader.exec_module(m)
    finally:
        sys.argv = old
    m.KIT = kit
    return m


def test_temp_target_not_logged(tmp_path):
    kit = tmp_path / "kit"
    m = _load(kit)
    m._record_apply(Path(tempfile.gettempdir()) / "x" / "대상", "--only 1개")
    assert not (kit / ".claude" / "logs" / "merge-to-target.log").exists()


@pytest.mark.skipif(not Path.home().exists(), reason="홈 폴더 없음")
def test_real_target_logged(tmp_path):
    kit = tmp_path / "kit"
    m = _load(kit)
    real = Path.home() / "some-project"   # 임시 폴더 밖 (존재할 필요 없음)
    if str(real.resolve()).startswith(str(Path(tempfile.gettempdir()).resolve())):
        pytest.skip("홈이 임시 폴더 안")
    m._record_apply(real, "전체")
    lp = kit / ".claude" / "logs" / "merge-to-target.log"
    assert lp.exists() and "APPLY" in lp.read_text(encoding="utf-8")
