"""R375 fc9d6559 순간 창 탐지기 v2 (WinEvent hook) — 이전 탐지기(주기 열거)는 양성 대조 0/3 실패로 무효.
EVENT_OBJECT_SHOW 를 OS 가 콜백으로 알려 주므로 수십 ms 짜리 창도 놓치지 않는다. 읽기 전용(관찰만 · 창·프로세스 변경 X).

사용: python -X utf8 <this> selftest <out.json>       # 양성 대조(화면 밖 창 3회) + 음성 대조(CREATE_NO_WINDOW 자식 3회)
      python -X utf8 <this> watch <초> <out.json> [명령 ...]  # 관찰 중 명령 실행(선택) · 나타난 최상위 창 목록
양성 대조 창은 화면 밖(-32000,-32000)에만 0.3초 — 사용자 화면에 보이지 않게 (no-visible-windows 룰)."""
import ctypes
import ctypes.wintypes as wt
import json
import subprocess
import sys
import threading
import time

user32 = ctypes.windll.user32
EVENT_OBJECT_SHOW = 0x8002
WINEVENT_OUTOFCONTEXT = 0x0000
OBJID_WINDOW = 0
WinEventProc = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)


def _cls(h):
    b = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(h, b, 256)
    return b.value


def _title(h):
    b = ctypes.create_unicode_buffer(256)
    user32.GetWindowTextW(h, b, 256)
    return b.value


def _pid(h):
    p = wt.DWORD()
    user32.GetWindowThreadProcessId(h, ctypes.byref(p))
    return p.value


class Watcher:
    def __init__(self):
        self.events = []
        self._tid = None
        self._ready = threading.Event()
        self._t = threading.Thread(target=self._loop, daemon=True)

    def _loop(self):
        self._tid = ctypes.windll.kernel32.GetCurrentThreadId()

        def cb(hook, ev, hwnd, idobj, idchild, tid, ms):
            if idobj != OBJID_WINDOW or not hwnd:
                return
            if user32.GetAncestor(hwnd, 2) != hwnd:        # GA_ROOT — 최상위 창만
                return
            r = wt.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(r))
            self.events.append({"t": round(time.time(), 3), "pid": _pid(hwnd), "class": _cls(hwnd), "title": _title(hwnd)[:80],
                                "rect": [r.left, r.top, r.right, r.bottom],
                                "on_screen": not (r.right < -1000 or r.bottom < -1000)})
        self._cb = WinEventProc(cb)
        h = user32.SetWinEventHook(EVENT_OBJECT_SHOW, EVENT_OBJECT_SHOW, 0, self._cb, 0, 0, WINEVENT_OUTOFCONTEXT)
        self._ready.set()
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), 0, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        user32.UnhookWinEvent(h)

    def start(self):
        self._t.start()
        self._ready.wait(5)
        time.sleep(0.2)

    def stop(self):
        user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)   # WM_QUIT
        self._t.join(5)


_OFFSCREEN = r'''
import ctypes, time
u = ctypes.windll.user32
h = u.CreateWindowExW(0x80, "STATIC", "fc9d-positive-control", 0x80000000, -32000, -32000, 50, 50, 0, 0, 0, 0)
u.ShowWindow(h, 4)      # SW_SHOWNOACTIVATE · 화면 밖
time.sleep(0.3)
u.DestroyWindow(h)
'''


def selftest(out):
    w = Watcher()
    w.start()
    pos_pids, neg_pids = [], []
    for _ in range(3):
        p = subprocess.Popen([sys.executable, "-c", _OFFSCREEN], creationflags=0x08000000)
        pos_pids.append(p.pid)
        p.wait(10)
        time.sleep(0.3)
    for _ in range(3):
        p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(0.3)"], creationflags=0x08000000)
        neg_pids.append(p.pid)
        p.wait(10)
        time.sleep(0.3)
    time.sleep(0.5)
    w.stop()
    pos = [e for e in w.events if e["pid"] in pos_pids and "fc9d-positive-control" in e["title"]]
    neg = [e for e in w.events if e["pid"] in neg_pids]
    res = {"positive_expected": 3, "positive_caught": len({e["pid"] for e in pos}), "negative_expected": 0,
           "negative_caught": len(neg), "valid": len({e["pid"] for e in pos}) == 3 and not neg,
           "positive_on_screen": any(e["on_screen"] for e in pos), "events_total": len(w.events)}
    json.dump({"selftest": res, "events": w.events}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False))


def watch(sec, out, cmd):
    w = Watcher()
    w.start()
    rc = None
    if cmd:
        rc = subprocess.run(cmd, capture_output=True, creationflags=0x08000000).returncode
    end = time.time() + sec
    while time.time() < end:
        time.sleep(0.2)
    w.stop()
    on = [e for e in w.events if e["on_screen"]]
    res = {"seconds": sec, "cmd": cmd, "cmd_rc": rc, "shown_total": len(w.events), "shown_on_screen": len(on),
           "classes": sorted({e["class"] for e in w.events})}
    json.dump({"watch": res, "events": w.events}, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    if sys.argv[1] == "selftest":
        selftest(sys.argv[2])
    else:
        watch(float(sys.argv[2]), sys.argv[3], sys.argv[4:])
