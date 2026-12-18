"""R375 d65df684 — 웹 관제 실제 화면 캡처 (읽기 전용 · loopback · 창 없음 · 끝나면 서버 종료).

web-control.py serve 를 창 없이 띄우고(동적 포트·토큰), 헤드리스 Chromium 으로 실제 페이지를 열어 PNG 로 저장한 뒤
서버를 닫는다. 원장·상태 파일은 읽기만 한다 (web-control.py 계약 «닫기 = 화면만 닫음»).

사용: python -X utf8 d65df684_screen_capture_20261218.py <kit 루트> <출력 png>
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

KIT = Path(sys.argv[1]).resolve()
OUT = Path(sys.argv[2]).resolve()
INFO = KIT / ".claude" / "state" / "web-control.json"


def main() -> int:
    before = INFO.read_text(encoding="utf-8") if INFO.exists() else None
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(KIT), ORCH_WEB_CONTROL_IDLE_S="60")
    p = subprocess.Popen([sys.executable, "-X", "utf8", str(KIT / ".claude" / "scripts" / "web-control.py"), "serve"],
                         cwd=str(KIT), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        info = None
        for _ in range(100):
            time.sleep(0.1)
            try:
                d = json.loads(INFO.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if d.get("pid") == p.pid and d.get("port"):
                info = d
                break
        if not info:
            print("서버 정보 없음 (기동 실패)")
            return 2
        url = f"http://127.0.0.1:{info['port']}/?t={info['token']}"
        with sync_playwright() as pw:
            b = pw.chromium.launch(headless=True)
            pg = b.new_page(viewport={"width": 1280, "height": 900})
            pg.goto(url, wait_until="load", timeout=20000)
            # 페이지가 주기적으로 스스로 조회하므로 networkidle 은 오지 않는다 — 첫 데이터가 채워질 때까지 기다림
            pg.wait_for_function("() => !document.body.innerText.includes('불러오는 중')", timeout=40000)
            pg.wait_for_timeout(500)
            pg.screenshot(path=str(OUT), full_page=True)
            text = pg.inner_text("body")
            b.close()
        print(f"캡처 {OUT.name} · 본문 {len(text)}자")
        for ln in text.splitlines():
            if any(w in ln for w in ("게이트", "회귀", "중단", "재시작", "정상", "자원부족", "timeout")):
                print("  " + ln.strip()[:140])
        return 0
    finally:
        p.terminate()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
        if before is not None and INFO.exists() and INFO.read_text(encoding="utf-8") != before:
            INFO.write_text(before, encoding="utf-8")     # 이전 서버 정보 복원 (화면만 닫기 계약)


if __name__ == "__main__":
    sys.exit(main())
