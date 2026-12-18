"""render-motion.py (R375 개선 9) — HTML 모션 → MP4·WebM·GIF 결정적 렌더 시험.

순수 함수(frame_checks·인자 검증)는 항상 · 실제 렌더는 Playwright·FFmpeg 가 있을 때만 (작은 크기·5fps·1초).
"""
import importlib.util
import shutil
import sys
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parents[1]
_REPO = _SCRIPTS.parents[1]
_SAMPLE = _REPO / "plugins" / "design_video" / "references" / "motion-samples" / "count-up-check.html"


def _load():
    spec = importlib.util.spec_from_file_location("render_motion", _SCRIPTS / "render-motion.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


rm = _load()


def _png(path, color, box=None):
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (40, 30), color)
    if box:
        ImageDraw.Draw(im).rectangle(box, fill=(255, 255, 255))
    im.save(path)


def test_frame_checks_detects_motion_and_blank(tmp_path):
    pytest.importorskip("PIL")
    _png(tmp_path / "0001.png", (10, 10, 10))
    _png(tmp_path / "0002.png", (10, 10, 10), box=(0, 0, 19, 29))   # 절반이 흰색 → 움직임
    r = rm.frame_checks(tmp_path)
    assert r["ok"] and 0.4 <= r["motion_ratio"] <= 0.6 and r["last_frame_blank"] is False


def test_frame_checks_static_is_zero_and_blank(tmp_path):
    pytest.importorskip("PIL")
    _png(tmp_path / "0001.png", (10, 10, 10))
    _png(tmp_path / "0002.png", (10, 10, 10))
    r = rm.frame_checks(tmp_path)
    assert r["motion_ratio"] == 0 and r["last_frame_blank"] is True


def test_frame_checks_no_frames(tmp_path):
    pytest.importorskip("PIL")
    assert rm.frame_checks(tmp_path)["ok"] is False


@pytest.mark.parametrize("args", [["--fps", "0"], ["--fps", "121"], ["--duration", "0"], ["--width", "8"]])
def test_out_of_range_rejected(tmp_path, args, capsys):
    h = tmp_path / "a.html"
    h.write_text("<html></html>", encoding="utf-8")
    assert rm.main([str(h), *args]) == 2
    assert "범위 밖" in capsys.readouterr().out


def test_missing_html(tmp_path, capsys):
    assert rm.main([str(tmp_path / "none.html")]) == 2
    assert "HTML 없음" in capsys.readouterr().out


def test_encode_without_ffmpeg_reports_not_ok(tmp_path, monkeypatch):
    monkeypatch.setattr(rm, "_ffmpeg", lambda name="ffmpeg": None)
    r = rm.encode(tmp_path, tmp_path / "o", 5, ["mp4", "gif"], deadline=10 ** 12)
    assert all(not v["ok"] and "ffmpeg" in v["why"] for v in r.values())


def test_unsupported_format(tmp_path, monkeypatch):
    monkeypatch.setattr(rm, "_ffmpeg", lambda name="ffmpeg": "ffmpeg")
    assert rm.encode(tmp_path, tmp_path / "o", 5, ["avi"], deadline=10 ** 12)["avi"]["ok"] is False


def _can_render():
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return False
    return importlib.util.find_spec("playwright") is not None and importlib.util.find_spec("PIL") is not None


@pytest.mark.timing  # 실브라우저 렌더 = 부하 의존 (gate8 전체 실행에서만 실패·단독 통과)
@pytest.mark.skipif(not _can_render(), reason="Playwright·FFmpeg 없음 (설치는 사용자 결정)")
def test_real_render_sample_is_deterministic_and_probed(tmp_path, capsys):
    import json
    out = tmp_path / "m"
    rc = rm.main([str(_SAMPLE), "--out", str(out), "--fps", "5", "--duration", "2.6", "--width", "320",
                  "--height", "180", "--formats", "mp4,webm", "--timeout", "180"])
    res = json.loads(capsys.readouterr().out)
    if "error" in res and "Executable doesn't exist" in res["error"]:
        pytest.skip("Playwright 브라우저 미설치")
    assert rc == 0, res
    assert res["capture"]["frames"] == 13 and res["capture"]["animations"] >= 3
    assert res["checks"]["motion_ratio"] > 0 and not res["checks"]["last_frame_blank"]
    for f in ("mp4", "webm"):
        p = res["outputs"][f]["probe"]
        assert p["ok"] and p["width"] == 320 and p["height"] == 180 and abs(p["frames"] - 13) <= 1


@pytest.mark.timing
@pytest.mark.skipif(not _can_render(), reason="Playwright·FFmpeg 없음")
def test_reduced_motion_renders_final_state(tmp_path, capsys):
    import json
    rc = rm.main([str(_SAMPLE), "--out", str(tmp_path / "r"), "--fps", "2", "--duration", "1", "--width", "320",
                  "--height", "180", "--formats", "gif", "--reduced-motion", "--timeout", "120"])
    res = json.loads(capsys.readouterr().out)
    if "error" in res and "Executable doesn't exist" in res["error"]:
        pytest.skip("Playwright 브라우저 미설치")
    assert rc == 0, res
    assert res["checks"]["motion_ratio"] == 0          # reduced-motion = 정지 장면
