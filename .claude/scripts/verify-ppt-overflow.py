"""
verify-ppt-overflow.py — PPT 렌더 후 잘림(overflow) 의심 영역 자동 탐지

기능:
- outputs/ppt*/html-source/png-output/slide-*.png 모두 분석
- 가장자리 (하단 + 우측) 픽셀 분포로 콘텐츠 잘림 의심 slides 식별
- 결과를 markdown 리포트로 저장 + stdout 요약

원리:
- slides 가장자리 (하단 30px-우측 30px) 의 다크 픽셀 (텍스트-코드-박스 보더) 비율 측정
- 배경이 어두운 슬라이드(전체와, 위나 왼쪽 띠가 어두움)는 반대로 밝은 픽셀 비율을 잰다
- 임계치 초과 = 콘텐츠가 영역 끝까지 차있음 = 잘림 가능성
- 단순 픽셀 분석이라 100% 정확하지 않음 — Claude 의 Read tool OCR 보완용

사용:
  python .claude/scripts/verify-ppt-overflow.py
  python .claude/scripts/verify-ppt-overflow.py --dir outputs/ppt-automation
  python .claude/scripts/verify-ppt-overflow.py --threshold 0.15
"""

import argparse
import sys
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    print("[ERR] Pillow not installed. Run: pip install Pillow")
    sys.exit(1)

EDGE_BAND_PX = 30
DARK_THRESHOLD_RGB = 80
DEFAULT_THRESHOLD = 0.10
DARK_BACKGROUND_RATIO = 0.5


def edge_dark_ratio(img: Image.Image, band_px: int = EDGE_BAND_PX) -> tuple[float, float]:
    """slides 하단-우측 가장자리 영역에서 배경이 아닌 픽셀의 비율.

    밝은 배경이면 어두운 픽셀, 어두운 배경이면 밝은 픽셀을 센다.
    (2027-01-01: 어두운 표지는 배경 전체가 어두운 픽셀이라 잘린 것이 없어도 항상 의심으로 나왔다)
    """
    rgb = img.convert("RGB")
    w, h = rgb.size

    bottom = rgb.crop((0, h - band_px, w, h))
    right = rgb.crop((w - band_px, 0, w, h))

    def dark_ratio(region: Image.Image) -> float:
        pixels = list(region.getdata())
        dark = sum(
            1 for r, g, b in pixels
            if r < DARK_THRESHOLD_RGB and g < DARK_THRESHOLD_RGB and b < DARK_THRESHOLD_RGB
        )
        return dark / max(1, len(pixels))

    top = rgb.crop((0, 0, w, band_px))
    left = rgb.crop((0, 0, band_px, h))
    b, r = dark_ratio(bottom), dark_ratio(right)
    # 아래-오른쪽만 어두우면 잘린 어두운 상자일 수 있으므로 배경은 전체와 위-왼쪽 띠로 판단한다
    # (전체를 함께 보는 이유: 밝은 슬라이드의 어두운 머리띠와 왼쪽 띠를 배경으로 읽지 않기 위함)
    whole = rgb.resize((max(1, w // 8), max(1, h // 8)), Image.Resampling.NEAREST)
    if dark_ratio(whole) > DARK_BACKGROUND_RATIO and max(dark_ratio(top), dark_ratio(left)) > DARK_BACKGROUND_RATIO:
        return 1 - b, 1 - r
    return b, r


def scan_dir(png_dir: Path, threshold: float) -> list[dict]:
    results = []
    pngs = sorted(png_dir.glob("slide-*.png"))
    for p in pngs:
        try:
            img = Image.open(p)
            bottom, right = edge_dark_ratio(img)
        except Exception as e:
            results.append({"file": p.name, "error": str(e)})
            continue

        suspect = bottom > threshold or right > threshold
        results.append({
            "file": p.name,
            "bottom": round(bottom, 4),
            "right": round(right, 4),
            "suspect": suspect,
        })
    return results


def write_report(results: list[dict], out_path: Path, threshold: float, src_dir: Path):
    suspects = [r for r in results if r.get("suspect")]
    lines = [
        "# PPT 넘침 검증 결과",
        "",
        f"- 대상 폴더: `{src_dir}`",
        f"- 전체 슬라이드: {len(results)}",
        f"- 잘림 의심 (가장자리에서 배경이 아닌 비율 >{threshold:.0%}): **{len(suspects)}**",
        f"- 기준: 아래·오른쪽 띠 {EDGE_BAND_PX}px · 어두움 = RGB < {DARK_THRESHOLD_RGB} · 어두운 배경은 밝은 픽셀로 잼",
        "",
        "## 전체 슬라이드",
        "",
        "| 슬라이드 | 아래 | 오른쪽 | 의심 |",
        "|-------|-------:|------:|:-------:|",
    ]
    for r in results:
        if "error" in r:
            lines.append(f"| {r['file']} | ERR | ERR | — |")
        else:
            mark = "[!] 의심" if r["suspect"] else "[OK]"
            lines.append(f"| {r['file']} | {r['bottom']:.3f} | {r['right']:.3f} | {mark} |")

    if suspects:
        lines += [
            "",
            "## 잘림 의심 슬라이드 — Claude OCR 직접 확인 권장",
            "",
        ]
        for r in suspects:
            lines.append(f"- **{r['file']}** — 아래 {r['bottom']:.3f}, 오른쪽 {r['right']:.3f}")
        lines += [
            "",
            "**다음 조치:**",
            "```python",
            "# Claude 가 의심 슬라이드를 Read 도구로 직접 OCR",
        ]
        for r in suspects[:5]:
            lines.append(f"Read('{src_dir}/{r['file']}')")
        lines += ["```"]
    else:
        lines += ["", "## [OK] 모든 슬라이드 통과 — 잘림 의심 없음", ""]

    out_path.write_text("\n".join(lines), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=None,
                    help="PPT 작업 폴더 (예: outputs/ppt-automation). 미지정시 outputs/ppt* 전부")
    ap.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD,
                    help="가장자리에서 배경이 아닌 픽셀의 비율 임계치 (기본 0.10)")
    args = ap.parse_args()

    project_root = Path(__file__).resolve().parent.parent.parent

    if args.dir:
        targets = [project_root / args.dir]
    else:
        targets = sorted((project_root / "outputs").glob("ppt*"))

    any_suspect = False
    for t in targets:
        png_dir = t / "html-source" / "png-output"
        if not png_dir.exists():
            continue

        print(f"\n=== Scanning: {t.name} ===")
        results = scan_dir(png_dir, args.threshold)
        if not results:
            print("  (no PNGs)")
            continue

        report_path = t / "overflow-report.md"
        write_report(results, report_path, args.threshold, png_dir)

        suspects = [r for r in results if r.get("suspect")]
        total = len(results)

        if suspects:
            any_suspect = True
            print(f"  [!]  {len(suspects)}/{total} slides - possible overflow:")
            for r in suspects:
                print(f"     - {r['file']}  bottom={r['bottom']:.3f}  right={r['right']:.3f}")
            print(f"  [report] {report_path.relative_to(project_root)}")
        else:
            print(f"  [OK] {total}/{total} slides clean")

    print()
    if any_suspect:
        print("[ACTION] Claude needs to OCR suspect slides via Read tool")
        sys.exit(2)
    else:
        print("[OK] All clean - no overflow suspects")


if __name__ == "__main__":
    main()
