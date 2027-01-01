"""3D+ 시험 자료 캡처: python capture_samples.py run:3d+ idle:3d+ fail:3d+ unk:3d+ (저장 폴더 = 환경변수 OUT)"""
import importlib.util,os,sys,tempfile,time
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT=Path(__file__).resolve().parents[4]
S=os.environ.get("OUT",tempfile.gettempdir())+"/"
sp=importlib.util.spec_from_file_location("wc",str(ROOT/".claude/scripts/web-control.py")); wc=importlib.util.module_from_spec(sp); sp.loader.exec_module(wc)
def N(i,l,s,d="기록",o=True,**k): return dict(id=i,label=l,state=s if o else "UNKNOWN",detail=d,observed=o,**k)
def topo(kind):
    ag=[{"name":x,"on":True} for x in ("general-purpose","code-reviewer","qa","codex-auto")]
    tg=[{"name":"IFRS_PJT","on":True},{"name":"ICMAI_PJT","on":False}]
    a=dict(pc=N("pc","이 PC","노트북"),collab=N("collab","ChatGPT 협업","최신 보고"),orch=N("orch","Orchestration 세션","pending"),gate=N("gate","회귀 게이트","실행 중"),
      agents=N("agents","Agent pool","실행 4개",count=4,seats=ag,roles=[x["name"] for x in ag]),ledger=N("ledger","원장","열린 요청 3건"),github=N("github","GitHub","kit 83081423"),prop=N("prop","전파 대상","1/2 현재 HEAD",count=2,done=1,seats=tg))
    act="active"
    if kind=="idle": a["orch"]["state"]="대기";a["collab"]["state"]="대기";a["gate"]["state"]="정상";a["agents"].update(state="실행 0개",count=0,seats=[],roles=[]);act="idle"
    if kind=="fail": a["orch"]["state"]="blocked";a["collab"]["state"]="새 지시";a["gate"]["state"]="실패(신규 회귀)"
    if kind=="unk":
        for n in a.values(): n.update(state="UNKNOWN",observed=False,count=0,done=0,seats=[],roles=[])
        act="unknown"
    if kind=="many":
        nm=["general-purpose","code-reviewer","superpowers:code-reviewer","technology-research","qa","brainstorming-partner","codex-auto","Explore"]; a["agents"].update(state="실행 8개",count=8,seats=[{"name":x,"on":True} for x in nm[:6]],roles=nm)
    ns=list(a.values())+[N(f"peer{i}",f"다른 PC {i+1}","",o=False) for i in range(2)]
    E=lambda f,t,l,s:{"from":f,"to":t,"label":l,"state":s}
    ed=[E("collab","orch","지시·보고",act),E("pc","orch","실행",act),E("peer0","orch","미수신","unknown"),E("peer1","orch","미수신","unknown"),E("orch","agents","하위 Agent",act),E("orch","gate","회귀",act),E("orch","ledger","기록",act),E("orch","github","커밋","unknown" if kind=="unk" else "idle"),E("github","prop","kit 복사","unknown" if kind=="unk" else "idle")]
    return {"nodes":ns,"edges":ed}
def state(kind,level="normal"):
    return {"kit_head":"83081423","at":time.time(),"request":None,"note":"시험 자료","stages":[],"topology":topo(kind),"closure":None,"progress":None,"ledger_open":0,"agents":{"known":True,"running":[],"recent":[]},"gate":{"running":[],"last_kind":"-","last_tree":"-","last_at":None,"runs":None},
     "resources":{"age_s":None,"hw":"미측정","commit":"1/2GB (50%)","admission":{"level":level,"max_parallel":1,"task_est_gb":1,"reason":"-"},"procs":1},"fleet":{"policy":{"head":"미측정","at":None},"pcs":[]},"collab":[],"propagation":{"targets":[]},"events":[],"next":{"runnable":[]},"close_allowed":False}
if __name__=="__main__":
    with sync_playwright() as p:
        b=p.chromium.launch(headless=True)
        for kind,mode in [tuple(x.split(":")) for x in sys.argv[1:]]:
            pg=b.new_page(viewport={"width":1680,"height":1180},device_scale_factor=2); errs=[]
            pg.on("pageerror",lambda e:errs.append(str(e))); pg.on("console",lambda m:errs.append(m.text) if m.type=="error" else None)
            pg.route("**/api/state*",(lambda k:lambda r:r.fulfill(json=state(k)))(kind)); pg.route("http://control.test/",lambda r:r.fulfill(body=wc.PAGE,content_type="text/html"))
            pg.add_init_script("localStorage.setItem('twMode','%s')"%mode); pg.goto("http://control.test/"); pg.wait_for_selector("#twin svg"); pg.wait_for_timeout(700)
            pg.locator("#twin-panel").screenshot(path=S+f"{kind}_{mode.replace('+','p')}.png"); print(kind,mode,"오류",[e for e in errs if "favicon" not in e],"요소",pg.evaluate("document.querySelectorAll('#twin *').length")); pg.close()
        b.close()
