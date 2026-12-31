#!/usr/bin/env python3
"""
Playwright F12 Console Error Capture Utility.

Captures browser console errors, warnings, network failures, and HTTP error codes.
Cross-platform (Windows/Mac/Linux) with dynamic browser executable detection.

Usage:
    python capture-browser-errors.py <url> [--headed] [--timeout 30] [--layout] [--viewport 1280x720,420x900]

--layout: 화면 배치를 숫자로 잰다 (겹친 조작 요소 · 잘린 글자 · 낮은 글자 대비 · 어긋난 카드 · 섞인 숫자 정렬 · 가로 넘침).
    12-31 R800: 결함 6개를 넣은 화면을 이미지로만 평가했더니 3개(겹침·어긋남·숫자 정렬)를 놓쳐 추가.
    글자 내용은 남기지 않고 요소 이름과 위치만 적는다. 찾은 것이 0건이어도 디자인 합격이 아니다 (잰 항목만 해당).
"""

import asyncio
import json
import sys
try:  # 한글 콘솔(cp949) 에서 비 cp949 문자 출력 시 UnicodeEncodeError 로 죽던 것 — 출력을 UTF-8 로 고정 (2026-11-18 R277)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from playwright.async_api import async_playwright, Page, BrowserContext
except ImportError:
    print("[ERROR] Playwright not installed. Run: pip install playwright")
    sys.exit(1)


LAYOUT_JS = r"""
() => {
  const CAP = 1500, out = [], skipped = {contrast: 0};
  const all = [...document.body.querySelectorAll('*')];
  const shown = e => e.checkVisibility({opacityProperty: true, visibilityProperty: true});
  const name = e => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + (typeof e.className === 'string' && e.className.trim() ? '.' + e.className.trim().split(/\s+/).slice(0, 2).join('.') : '');
  const box = r => [r.left, r.top + scrollY, r.width, r.height].map(Math.round);
  const add = (type, e, detail) => out.push({type, element: name(e), box: box(e.getBoundingClientRect()), detail});
  const own = e => [...e.childNodes].some(n => n.nodeType === 3 && n.data.trim());
  const floating = e => { for (; e && e !== document.body; e = e.parentElement) if (['fixed', 'sticky'].includes(getComputedStyle(e).position)) return true; return false; };
  const els = all.slice(0, CAP).filter(shown);

  const over = document.documentElement.scrollWidth - document.documentElement.clientWidth;
  if (over > 1) out.push({type: 'page_overflow', element: 'html', box: [0, 0, document.documentElement.scrollWidth, 0], detail: over + 'px'});

  for (const e of els) {
    if (!own(e)) continue;
    const c = getComputedStyle(e);
    if (e.clientWidth > 1 && e.clientHeight > 1 && c.overflowX !== 'visible' && !['auto', 'scroll'].includes(c.overflowX) && e.scrollWidth > e.clientWidth + 1)
      add(c.textOverflow === 'ellipsis' ? 'text_ellipsis' : 'text_clipped', e, (e.scrollWidth - e.clientWidth) + 'px');
  }

  const act = els.filter(e => e.matches('button,a[href],input:not([type=hidden]),select,textarea,[role=button]') && !floating(e));
  for (let i = 0; i < act.length; i++) for (let j = i + 1; j < act.length; j++) {
    const a = act[i], b = act[j];
    if (a.contains(b) || b.contains(a)) continue;
    const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
    const w = Math.min(p.right, q.right) - Math.max(p.left, q.left), h = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
    if (w > 2 && h > 2) add('overlap', a, name(b) + ' ' + Math.round(w) + 'x' + Math.round(h) + 'px');
  }

  const rgb = v => { const m = v.match(/^rgba?\(([^)]+)\)$/); if (!m) return null; const a = m[1].split(/[ ,/]+/).map(Number); return [a[0], a[1], a[2], a.length > 3 ? a[3] : 1]; };
  const lum = c => { const f = c.slice(0, 3).map(v => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2]; };
  const seen = new Set();
  for (const e of els) {
    if (!own(e) || e.matches(':disabled,svg *,option') || e.closest('[aria-disabled=true]')) continue;
    const c = getComputedStyle(e), fg = rgb(c.color);
    let bg = null, dim = false, n = e;
    for (; n; n = n.parentElement) {
      const k = getComputedStyle(n), b = rgb(k.backgroundColor);
      if (k.opacity !== '1' || k.filter !== 'none' || k.mixBlendMode !== 'normal') dim = true;
      if (!bg && (k.backgroundImage !== 'none' || !b || (b[3] > 0 && b[3] < 1))) { dim = true; break; }
      if (!bg && b[3] === 1) bg = b;
    }
    if (dim || !fg || fg[3] !== 1) { skipped.contrast++; continue; }
    bg = bg || [255, 255, 255, 1];
    const [x, y] = [lum(fg), lum(bg)].sort((a, b) => b - a), ratio = (x + 0.05) / (y + 0.05);
    const px = parseFloat(c.fontSize), big = px >= 24 || (px >= 18.66 && parseInt(c.fontWeight) >= 700);
    const key = name(e) + c.color + bg;
    if (ratio < (big ? 3 : 4.5) && !seen.has(key)) { seen.add(key); add('low_contrast', e, ratio.toFixed(2) + ':1'); }
  }

  for (const p of els) {
    const groups = {};
    for (const k of p.children) if (shown(k) && !['absolute', 'fixed'].includes(getComputedStyle(k).position)) (groups[k.tagName + '.' + k.className] ||= []).push(k);
    for (const g of Object.values(groups)) {
      if (g.length < 3 || g.length > 200) continue;
      const r = g.map(k => k.getBoundingClientRect());
      g.forEach((k, i) => {
        const row = r.filter((q, j) => j !== i && Math.abs(q.height - r[i].height) <= 1 && Math.min(q.bottom, r[i].bottom) - Math.max(q.top, r[i].top) > 2 && (q.right <= r[i].left + 1 || q.left >= r[i].right - 1));
        if (row.length < 2 || r[i].height < 2) return;
        const t = row.map(q => q.top);
        if (Math.max(...t) - Math.min(...t) <= 1 && Math.abs(r[i].top - t[0]) > 2) add('misaligned', k, Math.round(r[i].top - t[0]) + 'px');
      });
    }
  }

  for (const t of els.filter(e => e.tagName === 'TABLE')) {
    const cols = {};
    for (const row of t.rows) if (![...row.cells].some(c => c.colSpan > 1 || c.rowSpan > 1)) [...row.cells].forEach((c, i) => { if (c.tagName === 'TD' && /^[-+]?[\d,]+(\.\d+)?%?$/.test(c.innerText.trim())) (cols[i] ||= []).push(c); });
    for (const [i, cs] of Object.entries(cols)) {
      const kinds = new Set(cs.map(c => ({start: 'left', end: 'right'})[getComputedStyle(c).textAlign] || getComputedStyle(c).textAlign));
      if (cs.length > 2 && kinds.size > 1) add('mixed_number_align', cs[0], (Number(i) + 1) + '번째 열: ' + [...kinds].join('·'));
    }
  }
  return {findings: out.slice(0, 200), total: out.length, elements: els.length, cut: all.length > CAP, contrast_unmeasured: skipped.contrast};
}
"""


def _viewports(raw: str) -> List[Dict[str, int]]:
    """1280x720,420x900 → 크기 목록 (꼴이 다르면 ValueError)."""
    out = []
    for one in raw.split(","):
        w, h = one.strip().lower().split("x")
        if int(w) < 1 or int(h) < 1:
            raise ValueError(one)
        out.append({"width": int(w), "height": int(h)})
    return out


class BrowserErrorCapture:
    """Capture console errors, warnings, and network failures from browser."""

    def __init__(self, url: str, headed: bool = False, timeout_sec: int = 30, layout: Optional[List[Dict[str, int]]] = None):
        self.url = url
        self.layout_sizes = layout or []
        self.layout: List[Dict[str, Any]] = []
        self.headed = headed
        self.timeout = timeout_sec * 1000  # ms
        self.errors: List[Dict[str, Any]] = []
        self.warnings: List[Dict[str, Any]] = []
        self.network_fails: List[Dict[str, Any]] = []
        self.http_errors: List[Dict[str, Any]] = []

    async def capture(self) -> Dict[str, Any]:
        """Run browser, capture errors, and return results."""
        async with async_playwright() as p:
            # Auto-detect browser (Chrome/Edge)
            browser = await p.chromium.launch(headless=not self.headed)
            try:
                context: BrowserContext = await browser.new_context()
                page: Page = await context.new_page()

                # Listen for console messages
                page.on("console", self._on_console)
                # Listen for page errors (uncaught exceptions)
                page.on("pageerror", self._on_page_error)
                # Listen for failed network requests
                page.on("requestfailed", self._on_request_failed)
                # Listen for response errors
                page.on("response", self._on_response)

                # Navigate to URL
                try:
                    if self.layout_sizes:      # 계속 조회하는 화면은 통신이 멈추지 않는다 → 열린 뒤 잠깐만 기다리고 잰다
                        await page.goto(self.url, wait_until="load", timeout=self.timeout)
                        try:
                            await page.wait_for_load_state("networkidle", timeout=min(self.timeout, 8000))
                        except Exception:  # noqa: BLE001
                            pass
                    else:
                        await page.goto(self.url, wait_until="networkidle", timeout=self.timeout)
                except Exception as e:
                    self.errors.append({
                        "type": "navigation_error",
                        "message": str(e),
                        "timestamp": datetime.now().isoformat()
                    })

                # Wait a bit for late errors
                await asyncio.sleep(2)

                for size in self.layout_sizes:
                    entry: Dict[str, Any] = {"viewport": f"{size['width']}x{size['height']}"}
                    try:
                        await page.set_viewport_size(size)
                        await asyncio.sleep(0.3)
                        entry.update(status="MEASURED", **await page.evaluate(LAYOUT_JS))
                        if any(e.get("type") == "navigation_error" for e in self.errors) or not entry["elements"]:
                            entry["status"] = "UNKNOWN"      # 화면이 안 열렸거나 비었으면 0건을 «이상 없음» 으로 세지 않는다
                    except Exception as e:  # noqa: BLE001
                        entry.update(status="UNKNOWN", error=str(e)[:300])
                    self.layout.append(entry)

                await context.close()
            finally:
                await browser.close()

        return self._compile_results()

    def _on_console(self, msg) -> None:
        """Handle console message (log, error, warn, etc.)."""
        entry = {
            "type": msg.type,  # "log", "error", "warning", "info", etc.
            "text": msg.text,
            "location": msg.location if hasattr(msg, "location") else {},
            "timestamp": datetime.now().isoformat()
        }

        if msg.type == "error":
            self.errors.append(entry)
        elif msg.type in ("warning", "warn"):
            self.warnings.append(entry)
        else:
            self.warnings.append(entry)  # log/info as warnings

    def _on_page_error(self, error) -> None:
        """Handle uncaught page error."""
        self.errors.append({
            "type": "uncaught_error",
            "message": str(error),
            "timestamp": datetime.now().isoformat()
        })

    def _on_request_failed(self, request) -> None:
        """Handle failed network request."""
        failure = getattr(request, "failure", None)
        if isinstance(failure, dict):
            reason = failure.get("errorText", "unknown")
        else:
            reason = str(failure) if failure else "unknown"

        self.network_fails.append({
            "url": request.url,
            "method": request.method,
            "reason": reason,
            "timestamp": datetime.now().isoformat()
        })

    def _on_response(self, response) -> None:
        """Handle HTTP response (capture 4xx, 5xx)."""
        if response.status >= 400:
            self.http_errors.append({
                "url": response.url,
                "status": response.status,
                "status_text": response.status_text,
                "timestamp": datetime.now().isoformat()
            })

    def _compile_results(self) -> Dict[str, Any]:
        """Compile all captured errors/warnings/failures."""
        extra = {"layout": self.layout} if self.layout_sizes else {}
        return {
            **extra,
            "url": self.url,
            "timestamp": datetime.now().isoformat(),
            "summary": {
                "errors": len(self.errors),
                "warnings": len(self.warnings),
                "network_failures": len(self.network_fails),
                "http_errors": len(self.http_errors)
            },
            "errors": self.errors,
            "warnings": self.warnings,
            "network_failures": self.network_fails,
            "http_errors": self.http_errors
        }


async def main():
    """CLI entry point."""
    if len(sys.argv) < 2:
        print("Usage: python capture-browser-errors.py <url> [--headed] [--timeout 30] [--layout] [--viewport 1280x720,420x900]")
        sys.exit(1)

    url = sys.argv[1]
    headed = "--headed" in sys.argv
    timeout = 30
    if "--timeout" in sys.argv:
        idx = sys.argv.index("--timeout")
        if idx + 1 < len(sys.argv):
            try:
                timeout = int(sys.argv[idx + 1])
            except ValueError:
                print("[WARN] Invalid timeout, using 30s")

    sizes = None
    if "--layout" in sys.argv:
        raw = sys.argv[sys.argv.index("--viewport") + 1] if "--viewport" in sys.argv[:-1] else "1280x720,420x900"
        try:
            sizes = _viewports(raw)
        except ValueError:
            print(f"[ERROR] --viewport 형식은 1280x720,420x900 (받은 값: {raw})")
            sys.exit(2)

    # Ensure URL has protocol
    if "://" not in url:
        url = f"http://{url}"

    print(f"[*] Capturing F12 errors from {url}")
    print(f"[*] Headed: {headed}, Timeout: {timeout}s")

    capturer = BrowserErrorCapture(url, headed=headed, timeout_sec=timeout, layout=sizes)
    results = await capturer.capture()

    # Save to .claude/logs/
    logs_dir = Path(__file__).parent.parent / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_file = logs_dir / f"browser-errors-{timestamp}.json"

    with open(output_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    print(f"\n[✓] Results saved to {output_file}")
    print(f"\nSummary:")
    for key, val in results["summary"].items():
        print(f"  {key}: {val}")

    for one in results.get("layout", []):
        print(f"\n[배치 {one['viewport']}] {one['status']} · 찾은 것 {one.get('total', '?')}건 · 요소 {one.get('elements', '?')}개"
              f" · 대비 못 잰 글자 {one.get('contrast_unmeasured', '?')}개" + (" · 요소가 많아 앞부분만 잼" if one.get("cut") else "") + (f" · {one['error']}" if one.get("error") else ""))
        for f in one.get("findings", []):
            print(f"  {f['type']}: {f['element']} 위치 {f['box']} — {f['detail']}")

    # Exit with error code if errors found
    if results["summary"]["errors"] > 0 or results["summary"]["http_errors"] > 0:
        sys.exit(1)
    if any(one["status"] != "MEASURED" for one in results.get("layout", [])):
        sys.exit(3)      # 못 잼
    if any(one["total"] for one in results.get("layout", [])):
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())
