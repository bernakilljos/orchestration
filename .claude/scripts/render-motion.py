#!/usr/bin/env python
"""render-motion.py — HTML(CSS/SVG/Web Animations) 모션 → MP4 · WebM · GIF (R375 개선 9 · 2026-12-01).

기존 자산 재사용: Playwright(HTML 렌더 · render-ppt-multi.py 와 같은 방식) + 사용자 PC 에 설치된 FFmpeg(PATH 동적 검색).
새 엔진·패키지 설치 없음 · FFmpeg 는 kit 에 동봉하지 않음(GPL 빌드 재배포 X).

결정적 캡처: 모든 애니메이션을 멈추고(document.getAnimations) 프레임마다 currentTime 을 지정해 찍는다 → 같은 입력 = 같은 프레임.
검증: ffprobe 로 길이·FPS·프레임 수 · 첫/끝 프레임 차이(움직임 있음) · 빈 화면 아님 · 결과는 JSON (실패 = rc≠0, 성공으로 꾸미지 않음).
자원: 전체 deadline(--timeout) · 브라우저는 finally 로 닫음 · FFmpeg 는 subprocess timeout(넘으면 종료) · 임시 프레임 폴더는 내 것만 정리.

사용:
  python render-motion.py <장면.html> --out out/motion --fps 30 --duration 3 --width 1280 --height 720 --formats mp4,webm,gif
  python render-motion.py <장면.html> --reduced-motion ...   (prefers-reduced-motion: reduce 로 렌더 — 정지 장면이어야 정상)
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

_FREEZE_JS = """(t) => { const a = document.getAnimations(); for (const x of a) { x.pause(); x.currentTime = t; } return a.length; }"""


def _ffmpeg(name: str = "ffmpeg"):
    return shutil.which(name)


def capture_frames(html: Path, frames_dir: Path, fps: int, duration: float, width: int, height: int, reduced: bool,
                   deadline: float) -> dict:
    """프레임 PNG 를 frames_dir 에 0001.png… 로 → {"frames": n, "animations": 첫 프레임 애니메이션 수}."""
    from playwright.sync_api import sync_playwright
    n = max(1, int(round(fps * duration)))
    info = {"frames": 0, "animations": None}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            ctx = browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1,
                                      reduced_motion="reduce" if reduced else "no-preference")
            page = ctx.new_page()
            page.goto(html.resolve().as_uri(), wait_until="load", timeout=max(1000, int((deadline - time.time()) * 1000)))
            page.evaluate("document.fonts ? document.fonts.ready : null")
            for i in range(n):
                if time.time() > deadline:
                    raise TimeoutError("프레임 캡처 시간 초과 (%d/%d)" % (i, n))
                cnt = page.evaluate(_FREEZE_JS, i * 1000.0 / fps)
                if info["animations"] is None:
                    info["animations"] = cnt
                page.screenshot(path=str(frames_dir / ("%04d.png" % (i + 1))), full_page=False)
                info["frames"] = i + 1
        finally:
            browser.close()
    return info


def encode(frames_dir: Path, out_base: Path, fps: int, formats: list, deadline: float) -> dict:
    ff = _ffmpeg()
    if not ff:
        return {f: {"ok": False, "why": "ffmpeg 를 PATH 에서 찾지 못함 (설치는 사용자 결정 · kit 동봉 X)"} for f in formats}
    pat = str(frames_dir / "%04d.png")
    out = {}
    for f in formats:
        dst = out_base.with_suffix("." + f)
        if f == "mp4":
            cmd = [ff, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", pat, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                   "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", str(dst)]
        elif f == "webm":
            cmd = [ff, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", pat, "-c:v", "libvpx-vp9", "-b:v", "0", "-crf", "34",
                   str(dst)]
        elif f == "gif":
            cmd = [ff, "-y", "-loglevel", "error", "-framerate", str(fps), "-i", pat, "-vf",
                   "fps=%d,split[a][b];[a]palettegen[p];[b][p]paletteuse" % min(fps, 15), str(dst)]
        else:
            out[f] = {"ok": False, "why": "지원 안 함"}
            continue
        left = deadline - time.time()
        if left <= 0:
            out[f] = {"ok": False, "why": "시간 초과(인코딩 전)"}
            continue
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=left)
            out[f] = {"ok": r.returncode == 0 and dst.is_file(), "path": str(dst),
                      "why": "" if r.returncode == 0 else (r.stderr or "")[-300:]}
        except subprocess.TimeoutExpired:
            out[f] = {"ok": False, "why": "인코딩 시간 초과 — ffmpeg 종료"}
    return out


def probe(path: Path) -> dict:
    fp = _ffmpeg("ffprobe")
    if not fp:
        return {"ok": False, "why": "ffprobe 없음 (UNKNOWN)"}
    r = subprocess.run([fp, "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                        "stream=width,height,r_frame_rate,nb_read_frames:format=duration", "-of", "json", str(path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    try:
        d = json.loads(r.stdout)
        s = (d.get("streams") or [{}])[0]
        num, den = (s.get("r_frame_rate") or "0/1").split("/")
        return {"ok": True, "width": s.get("width"), "height": s.get("height"), "fps": round(float(num) / float(den or 1), 2),
                "frames": int(s.get("nb_read_frames") or 0), "duration": float((d.get("format") or {}).get("duration") or 0)}
    except (ValueError, ZeroDivisionError, KeyError, IndexError):
        return {"ok": False, "why": "ffprobe 결과 해석 실패"}


def frame_checks(frames_dir: Path) -> dict:
    """첫/끝 프레임 차이 비율(움직임) · 끝 프레임 단색 여부(빈 화면) — Pillow."""
    from PIL import Image, ImageChops
    files = sorted(frames_dir.glob("*.png"))
    if not files:
        return {"ok": False, "why": "프레임 없음"}
    a = Image.open(files[0]).convert("RGB")
    b = Image.open(files[-1]).convert("RGB")
    diff = ImageChops.difference(a, b).convert("L")
    changed = sum(diff.histogram()[17:]) / float(diff.width * diff.height)   # 밝기 차 16 초과 픽셀 비율 (getdata 경고 회피)
    colors = b.getcolors(maxcolors=4)
    return {"ok": True, "motion_ratio": round(changed, 4), "last_frame_blank": colors is not None and len(colors) <= 1}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="HTML 모션 → MP4·WebM·GIF (결정적 프레임 캡처 + FFmpeg)")
    ap.add_argument("html")
    ap.add_argument("--out", default="")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--duration", type=float, default=3.0)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--formats", default="mp4,webm,gif")
    ap.add_argument("--timeout", type=float, default=600)
    ap.add_argument("--reduced-motion", action="store_true")
    ap.add_argument("--keep-frames", action="store_true")
    a = ap.parse_args(argv)
    html = Path(a.html)
    if not html.is_file():
        print(json.dumps({"ok": False, "why": "HTML 없음: %s" % html}, ensure_ascii=False))
        return 2
    if a.fps < 1 or a.fps > 120 or a.duration <= 0 or a.duration > 600 or a.width < 16 or a.height < 16:
        print(json.dumps({"ok": False, "why": "범위 밖 설정 (fps 1~120 · 길이 0~600초 · 크기 16 이상)"}, ensure_ascii=False))
        return 2
    deadline = time.time() + a.timeout
    out_base = Path(a.out) if a.out else html.with_name(html.stem + "-motion")
    out_base.parent.mkdir(parents=True, exist_ok=True)
    frames_dir = Path(tempfile.mkdtemp(prefix="motion-frames-"))
    res = {"html": str(html), "fps": a.fps, "duration": a.duration, "size": [a.width, a.height], "reduced_motion": a.reduced_motion}
    t0 = time.time()
    try:
        res["capture"] = capture_frames(html, frames_dir, a.fps, a.duration, a.width, a.height, a.reduced_motion, deadline)
        res["checks"] = frame_checks(frames_dir)
        formats = [f.strip() for f in a.formats.split(",") if f.strip()]
        res["outputs"] = encode(frames_dir, out_base, a.fps, formats, deadline)
        for f, o in res["outputs"].items():
            if o.get("ok") and f in ("mp4", "webm"):
                o["probe"] = probe(Path(o["path"]))
    except Exception as e:  # noqa: BLE001 — 실패를 성공으로 보고하지 않음
        res["error"] = "%s: %s" % (type(e).__name__, e)
    finally:
        if a.keep_frames:
            res["frames_dir"] = str(frames_dir)
        else:
            shutil.rmtree(frames_dir, ignore_errors=True)        # 내가 만든 임시 폴더만
    res["wall_sec"] = round(time.time() - t0, 2)
    want = int(round(a.fps * a.duration))
    outs = res.get("outputs") or {}
    ok = ("error" not in res and outs and all(o.get("ok") for o in outs.values())
          and all(abs((o.get("probe") or {}).get("frames", want) - want) <= 1 for o in outs.values() if "probe" in o))
    if ok and not a.reduced_motion and (res.get("checks") or {}).get("motion_ratio", 0) <= 0:
        ok, res["why"] = False, "첫·끝 프레임이 같음 — 움직임 없음 (애니메이션이 적용되지 않음)"
    res["ok"] = bool(ok)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
