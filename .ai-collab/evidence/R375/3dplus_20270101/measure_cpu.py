"""보기별 CPU 와 메모리: python measure_cpu.py <초> (headless Chromium · 코어 1개 = 100%)"""
import sys,time
import psutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent)); import capture_samples as cap
from playwright.sync_api import sync_playwright
SEC=float(sys.argv[1])
with sync_playwright() as p:
    for mode,level,hid in (("2d","normal",0),("3d","normal",0),("3d+","normal",0),("3d+","blocked",0),("3d+","normal",1)):
        b=p.chromium.launch(headless=True); pg=b.new_page(viewport={"width":1680,"height":1180})
        st=cap.state("run",level); pg.route("**/api/state*",lambda r:r.fulfill(json=st)); pg.route("http://control.test/",lambda r:r.fulfill(body=cap.wc.PAGE,content_type="text/html"))
        pg.add_init_script(f"localStorage.setItem('twMode','{mode}')"); pg.goto("http://control.test/"); pg.wait_for_selector("#twin svg")
        if hid: pg.evaluate("Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'))")
        pg.wait_for_timeout(1500); bs=b.new_browser_cdp_session(); ps=pg.context.new_cdp_session(pg); ps.send("Performance.enable")
        cpu=lambda:{x["type"]+str(x["id"]):x["cpuTime"] for x in bs.send("SystemInfo.getProcessInfo")["processInfo"]}
        a=cpu(); t=time.time(); pg.wait_for_timeout(SEC*1000); w=time.time()-t; z=cpu(); m={x["name"]:x["value"] for x in ps.send("Performance.getMetrics")["metrics"]}
        rss=sum(psutil.Process(int(x["id"])).memory_info().rss for x in bs.send("SystemInfo.getProcessInfo")["processInfo"])   # 브라우저 전체(공유 메모리 중복 포함)
        tot=sum(z[k]-a.get(k,0) for k in z); ren=sum(z[k]-a.get(k,0) for k in z if k.startswith("renderer"))
        print(f"{mode:4}{'메모리부족' if level!='normal' else '가려짐' if hid else '보통':6} CPU 전체 {100*tot/w:5.1f}% · 화면 프로세스 {100*ren/w:5.1f}% (코어 1개=100%) · 브라우저 RAM {rss/1e6:.0f}MB · JS 힙 {m['JSHeapUsedSize']/1e6:.1f}MB · 요소 {int(m['Nodes'])}"); b.close()
