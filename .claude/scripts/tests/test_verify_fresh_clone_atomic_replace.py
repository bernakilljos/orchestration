"""verify-fresh-clone._writes_itself — 임시 파일 + os.replace 원자 교체도 '쓰기' 로 본다 (2026-12-04 band-lines.json 오탐)."""
import importlib.util
from pathlib import Path

_P = Path(__file__).resolve().parents[1] / "verify-fresh-clone.py"
_spec = importlib.util.spec_from_file_location("verify_fresh_clone", _P)
vfc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vfc)

ATOMIC = '''
_bl = os.path.join(cwd, ".claude", "state", "band-lines.json")
_tmp = "%s.tmp" % _bl
with open(_tmp, "w") as f:
    f.write("x")
os.replace(_tmp, _bl)
'''

READ_ONLY = '''
_bl = os.path.join(cwd, ".claude", "state", "band-lines.json")
data = open(_bl, encoding="utf-8").read()
'''

REPLACE_OTHER = '''
_bl = os.path.join(cwd, ".claude", "state", "band-lines.json")
os.replace(_bl, other_path)
'''


def test_atomic_replace_counts_as_write():
    assert vfc._writes_itself(ATOMIC, "band-lines.json") is True


def test_read_only_still_not_write():
    assert vfc._writes_itself(READ_ONLY, "band-lines.json") is False


def test_replace_away_from_target_is_not_write():
    # 대상을 다른 곳으로 옮기는 것(원본 쪽 인자)은 대상 생성이 아님
    assert vfc._writes_itself(REPLACE_OTHER, "band-lines.json") is False


def test_commented_replace_ignored():
    src = '_bl = os.path.join(cwd, ".claude", "state", "band-lines.json")\n# os.replace(_tmp, _bl)\n'
    assert vfc._writes_itself(src, "band-lines.json") is False
