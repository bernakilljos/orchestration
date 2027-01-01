"""잘림 검사기가 어두운 배경 슬라이드를 잘린 것이 없어도 의심으로 세던 결함의 반례."""
import importlib.util
from pathlib import Path

import pytest

Image = pytest.importorskip("PIL.Image")
SRC = Path(__file__).resolve().parents[1] / "verify-ppt-overflow.py"
DARK, LIGHT = (30, 34, 42), (250, 246, 236)


def _suspect(tmp_path, background, box=None, color=None):
    spec = importlib.util.spec_from_file_location("ppt_overflow_dark", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    img = Image.new("RGB", (640, 360), background)
    if box:
        img.paste(color, box)
    img.save(tmp_path / "slide-01.png")
    return m.scan_dir(tmp_path, m.DEFAULT_THRESHOLD)[0]["suspect"]


@pytest.mark.parametrize("background,box,color,expected", [
    (DARK, None, None, False),                        # 어두운 표지
    (DARK, (100, 100, 400, 200), LIGHT, False),       # 어두운 표지 안쪽 글자
    (DARK, (100, 300, 400, 360), LIGHT, True),        # 어두운 배경에서 아래로 잘린 밝은 상자
    (LIGHT, None, None, False),
    (LIGHT, (0, 300, 640, 360), DARK, True),          # 밝은 배경에서 아래를 모두 덮은 어두운 상자
    (LIGHT, (600, 0, 640, 360), DARK, True),          # 밝은 배경에서 오른쪽을 모두 덮은 어두운 상자
])
def test_only_content_at_edge_is_suspect(tmp_path, background, box, color, expected):
    assert _suspect(tmp_path, background, box, color) is expected


@pytest.mark.parametrize("box,expected", [(None, False), ((120, 300, 560, 360), True)])
def test_dark_header_and_sidebar_is_not_dark_background(tmp_path, box, expected):
    """밝은 슬라이드에 어두운 머리띠·왼쪽 띠가 있어도 배경은 밝다."""
    spec = importlib.util.spec_from_file_location("ppt_overflow_frame", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    img = Image.new("RGB", (1280, 720), LIGHT)
    img.paste(DARK, (0, 0, 1280, 40))
    img.paste(DARK, (0, 0, 80, 720))
    if box:
        img.paste(DARK, tuple(v * 2 for v in box))
    img.save(tmp_path / "slide-01.png")
    assert m.scan_dir(tmp_path, m.DEFAULT_THRESHOLD)[0]["suspect"] is expected


@pytest.mark.parametrize("strip", [(0, 0, 1280, 40), (0, 0, 80, 720)])
def test_dark_slide_with_one_light_strip_is_dark_background(tmp_path, strip):
    """어두운 슬라이드에 밝은 머리띠나 왼쪽 띠가 하나 있어도 배경은 어둡다."""
    spec = importlib.util.spec_from_file_location("ppt_overflow_strip", SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    img = Image.new("RGB", (1280, 720), DARK)
    img.paste(LIGHT, strip)
    img.save(tmp_path / "slide-01.png")
    assert m.scan_dir(tmp_path, m.DEFAULT_THRESHOLD)[0]["suspect"] is False
