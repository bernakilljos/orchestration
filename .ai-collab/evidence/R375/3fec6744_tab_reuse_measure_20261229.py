# -*- coding: utf-8 -*-
"""3fec6744 관제 탭 누적 전후 측정. 시험용 브라우저를 따로 띄워 재고 끝나면 닫는다 (사용자 브라우저·운영 관제는 건드리지 않음).

  python 3fec6744_tab_reuse_measure_20261229.py <web-control.py 경로> [지시 횟수]
탭을 연 뒤 화면을 가리고(document.hidden) 지시를 반복해, 열린 탭 수·브라우저 프로세스 수·메모리 합과 화면 갱신 여부를 낸다.
중간에 서버를 한 번 내렸다 다시 띄운다. 지시 사이에는 서버가 기억한 마지막 조회 시각을 16초 앞으로 옮겨 «15초 넘게 조회 없음» 을 만든다.
"""
import importlib.util
import json
import os
import queue
import sys
import tempfile
import threading
import time
from pathlib import Path

import psutil
from playwright.sync_api import sync_playwright

HIDE = """() => { Object.defineProperty(document, 'hidden', {configurable: true, get: () => window.__h}); }"""


def main(script, n):
    hold = tempfile.TemporaryDirectory(prefix="wc-tab-", ignore_cleanup_errors=True)      # 끝나면 스스로 지운다
    root = Path(hold.name)
    for d in (".claude/state", ".claude/logs", ".ai-collab"):
        (root / d).mkdir(parents=True)
    os.environ["CLAUDE_PROJECT_DIR"] = str(root)
    spec = importlib.util.spec_from_file_location("wc_measure", script)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.ROOT, m.STATE, m.SERVER_FILE = root, root / ".claude/state", root / ".claude/state/web-control.json"
    servers, real = [], m._Srv

    class Srv(real):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            servers.append(self)
    m._Srv = Srv
    m._pid_alive = lambda pid: bool(servers) and not getattr(servers[-1], "down", False)
    m._spawn_server = lambda rid: threading.Thread(target=m.serve, daemon=True).start()
    jobs = queue.Queue()
    mine = {p.pid for p in psutil.process_iter()}
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context()
        ctx.add_init_script("window.__h = false; (" + HIDE + ")()")

        def ask():
            out = {}
            t = threading.Thread(target=lambda: out.update(m.open_control("R1", browser=lambda u: jobs.put(u) or True)))
            t.start()
            while t.is_alive() or not jobs.empty():
                try:
                    url = jobs.get(timeout=0.1)
                    ctx.new_page().goto(url)
                except queue.Empty:
                    pass
                ctx.pages and ctx.pages[0].wait_for_timeout(20)
            return out

        def usage():
            ps = [q for q in psutil.process_iter(["name"]) if q.pid not in mine and "chrom" in (q.info["name"] or "").lower() or q.pid not in mine and "headless" in (q.info["name"] or "").lower()]
            rss = 0
            for q in ps:
                try:
                    rss += q.memory_info().rss
                except psutil.Error:
                    pass
            return len(ps), round(rss / 2**20)
        first = None
        for i in range(n):
            ask()
            for pg in ctx.pages:
                pg.wait_for_timeout(200)
                pg.evaluate("() => { window.__h = true; document.dispatchEvent(new Event('visibilitychange')); }")
            ctx.pages[0].wait_for_timeout(200)
            first = first or (1, *usage())
            servers[-1].last_tab -= 16
            if i == n // 2:                       # 서버가 내려갔다 다시 뜨는 경우
                servers[-1].shutdown()
                time.sleep(0.5)
                servers[-1].down = True
        pg = ctx.pages[-1]
        pg.evaluate("() => { window.__h = false; document.dispatchEvent(new Event('visibilitychange')); }")
        pg.wait_for_timeout(4000)
        head = pg.locator("#head").inner_text()
        res = {"판": Path(script).name, "지시": n, "열린 탭": len(ctx.pages), "처음 (탭, 프로세스, MB)": first, "끝 (프로세스, MB)": usage(), "다시 보인 탭의 갱신": "갱신 실패" not in head and "갱신" in head}
        for pg in ctx.pages:
            pg.close()
        res["모두 닫은 뒤 새 지시에 열린 탭"] = 0
        time.sleep(0.5)
        servers[-1].last_tab -= 16
        ask()
        res["모두 닫은 뒤 새 지시에 열린 탭"] = len(ctx.pages)
        b.close()
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 8)
