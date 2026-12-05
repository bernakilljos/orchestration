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


H1, H2, H3 = "a" * 40, "b" * 40, "c" * 40


def test_r375_release_version_same_key_retry_day_change_and_corruption(tmp_path):
    """12-05 사용자 합의 10: YYYY.MM.DD.NNN(KST) - 같은 키 재시도 = 같은 버전(날짜 바뀌어도) - 새 키 = 그날 순번 +1 -
    날짜 변경 = 001 부터 - 손상 매핑 = 덮어쓰지 않고 미할당 - SHA 아님 = 미할당 - 시험 대상은 kit 매핑에 기록 안 함."""
    import datetime as dt
    m = _load(tmp_path / "kit")
    sd = tmp_path / "state"
    d1 = dt.datetime(2026, 12, 5, 23, 50, tzinfo=m._KST)
    assert m._release_version(H1, "m1", now=d1, state_dir=sd) == ("2026.12.05.001", "")
    assert m._release_version(H1, "m1", now=d1, state_dir=sd) == ("2026.12.05.001", "")      # 재시도
    assert m._release_version(H2, "m2", now=d1, state_dir=sd) == ("2026.12.05.002", "")
    assert m._release_version(H1, "m9", now=d1, state_dir=sd)[0] == "2026.12.05.003"         # 같은 SHA 다른 manifest = 다른 버전
    utc_next = dt.datetime(2026, 12, 5, 15, 30, tzinfo=dt.timezone.utc)                         # = KST 12-06 00:30
    assert m._release_version(H3, "m3", now=utc_next, state_dir=sd) == ("2026.12.06.001", "")
    assert m._release_version(H2, "m2", now=utc_next, state_dir=sd) == ("2026.12.05.002", "")  # 날짜 바뀐 재시도·롤백 = 원래 버전
    import json
    data = json.loads((sd / "release-versions.json").read_text(encoding="utf-8"))
    assert data["versions"]["2026.12.05.002"]["head"] == H2 and data["versions"]["2026.12.05.002"]["manifest_sha256"] == "m2"
    assert m._release_version("abc", "m", state_dir=sd)[0] == ""
    (sd / "release-versions.json").write_text("{깨짐", encoding="utf-8")
    v, err = m._release_version(H3, "x", now=d1, state_dir=sd)
    assert v == "" and "덮어쓰지 않음" in err and (sd / "release-versions.json").read_text(encoding="utf-8") == "{깨짐"
    assert m._is_temp_target(Path(tempfile.gettempdir()) / "x")


_ALLOC = r"""
import importlib.util, sys, datetime as dt
spec = importlib.util.spec_from_file_location("m2t_alloc", sys.argv[1])
ch, sd = sys.argv[2], sys.argv[3]
m = importlib.util.module_from_spec(spec); sys.argv = [sys.argv[1]]; spec.loader.exec_module(m)
from pathlib import Path
v, e = m._release_version(ch * 40, "m", now=dt.datetime(2026, 12, 5, 12, tzinfo=m._KST), state_dir=Path(sd))
print(v or ("ERR " + e))
"""


def test_r375_release_version_concurrent_processes_unique_contiguous(tmp_path):
    import subprocess
    sd = tmp_path / "state"
    nowin = 0x08000000 if sys.platform == "win32" else 0
    ps = [subprocess.Popen([sys.executable, "-c", _ALLOC, str(SCRIPT), ch, str(sd)], stdout=subprocess.PIPE, text=True,
                           creationflags=nowin) for ch in "0123456789"]
    out = [p.communicate(timeout=120)[0].strip() for p in ps]
    assert sorted(out) == [f"2026.12.05.{i:03d}" for i in range(1, 11)], out
