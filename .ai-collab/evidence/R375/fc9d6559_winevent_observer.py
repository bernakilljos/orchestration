#!/usr/bin/env python3
"""R375 fc9d «창생성이벤트계측·동일부하전후창수» — 실제 창이 화면에 뜬 순간을 Windows 이벤트로 직접 기록 (관측만 · 설정 변경 없음).

종전 한계 (fc9d6559_consoleless_spawn_ops_20261214.md): 콘솔 없는 부모의 자식 생성 «지점» 만 기록 · EnumWindows 스냅샷은
순간적으로 떴다 사라지는 창(수십 ms)을 놓친다. 여기서는 SetWinEventHook(EVENT_OBJECT_SHOW · out-of-context) 로
최상위 창이 보이게 되는 순간마다 pid·실행 파일·창 클래스·제목·부모 프로세스 사슬을 남긴다.

사용:
  python fc9d6559_winevent_observer.py --seconds 60 --out obs.jsonl          # 패시브 관측 (운영 중 실제 발생)
  python fc9d6559_winevent_observer.py --run "<명령>" --repeat 5 --out w.jsonl # 같은 부하 N회 실행 동안 그 작업 자손이 띄운 창 수
  python fc9d6559_winevent_observer.py --selftest                             # 창 1개를 띄웠다 닫아 계측이 잡는지 확인 (역검증)

출력 끝 줄 = 요약 JSON {"shown": 전체, "workload_shown": 부하 자손 창 수, "by_exe": {...}} · 측정 실패는 error 로 (0 으로 만들지 않음)."""
import argparse
import ctypes
import ctypes.wintypes as wt
import json
import os
import subprocess
import sys
import time
from datetime import datetime

EVENT_OBJECT_SHOW = 0x8002
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002
OBJID_WINDOW = 0
GA_ROOT = 2
PM_REMOVE = 0x0001

user32 = ctypes.WinDLL("user32", use_last_error=True)
WinEventProc = ctypes.WINFUNCTYPE(None, wt.HANDLE, wt.DWORD, wt.HWND, wt.LONG, wt.LONG, wt.DWORD, wt.DWORD)
user32.SetWinEventHook.restype = wt.HANDLE
user32.SetWinEventHook.argtypes = [wt.DWORD, wt.DWORD, wt.HMODULE, WinEventProc, wt.DWORD, wt.DWORD, wt.DWORD]
user32.GetAncestor.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]


def _text(fn, hwnd, n=256):
    buf = ctypes.create_unicode_buffer(n)
    fn(hwnd, buf, n)
    return buf.value


def _proc_info(pid):
    try:
        import psutil
        p = psutil.Process(pid)
        chain = []
        q = p
        for _ in range(6):
            q = q.parent()
            if q is None:
                break
            chain.append(f"{q.name()}:{q.pid}")
        return p.name(), chain
    except Exception as e:  # noqa: BLE001 — 이미 종료된 순간 창 = 이름 미확인 (기록은 남김)
        return f"? ({type(e).__name__})", []


class Observer:
    def __init__(self):
        self.rows = []
        self._cb = WinEventProc(self._on_event)       # 참조 유지 (GC 되면 콜백 중 크래시)
        self._hook = None

    def _on_event(self, _h, event, hwnd, id_obj, id_child, _tid, _t):
        if event != EVENT_OBJECT_SHOW or id_obj != OBJID_WINDOW or id_child != 0 or not hwnd:
            return
        if user32.GetAncestor(hwnd, GA_ROOT) != hwnd or not user32.IsWindowVisible(hwnd):
            return
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe, chain = _proc_info(pid.value)
        self.rows.append({"at": datetime.now().isoformat(timespec="milliseconds"), "pid": pid.value, "exe": exe,
                          "class": _text(user32.GetClassNameW, hwnd), "title": _text(user32.GetWindowTextW, hwnd)[:80],
                          "parents": chain})

    def start(self):
        self._hook = user32.SetWinEventHook(EVENT_OBJECT_SHOW, EVENT_OBJECT_SHOW, None, self._cb, 0, 0,
                                            WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)
        if not self._hook:
            raise OSError(ctypes.get_last_error(), "SetWinEventHook 실패")

    def pump(self, seconds):
        msg = wt.MSG()
        end = time.time() + seconds
        while time.time() < end:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
            time.sleep(0.01)

    def stop(self):
        if self._hook:
            user32.UnhookWinEvent(self._hook)
            self._hook = None


def _summary(rows, workload_pids=None):
    by = {}
    for r in rows:
        by[r["exe"]] = by.get(r["exe"], 0) + 1
    out = {"shown": len(rows), "by_exe": by}
    if workload_pids is not None:
        def mine(r):
            return r["pid"] in workload_pids or any(int(x.rsplit(":", 1)[1]) in workload_pids for x in r["parents"])
        out["workload_shown"] = sum(1 for r in rows if mine(r))
    return out


def run_workload(obs, cmd, repeat):
    """부하 명령을 repeat 번 실행하며 그 자손 pid 를 모아 둔다 (창이 뜬 순간 부모 사슬과 대조)."""
    import psutil
    pids = set()
    for _ in range(repeat):
        p = subprocess.Popen(cmd, shell=True)
        pids.add(p.pid)
        while p.poll() is None:
            try:
                pids.update(c.pid for c in psutil.Process(p.pid).children(recursive=True))
            except Exception:  # noqa: BLE001
                pass
            obs.pump(0.05)
    obs.pump(1.0)            # 늦게 뜨는 창
    return pids


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=0)
    ap.add_argument("--run", default="")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--out", default="")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if os.name != "nt":
        print(json.dumps({"error": "Windows 전용"}, ensure_ascii=False))
        return 3
    obs = Observer()
    try:
        obs.start()
    except OSError as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 3
    pids = None
    try:
        if a.selftest and os.environ.get("ALLOW_VISIBLE_WINDOW") != "1":   # no-visible-windows.md: 보이는 창을 띄우므로 명시 허용 때만
            print(json.dumps({"selftest": "skipped", "why": "보이는 콘솔 창 1개를 띄움 — ALLOW_VISIBLE_WINDOW=1 일 때만"}, ensure_ascii=False))
            return 3
        if a.selftest:     # 역검증: 실제로 창을 띄우는 자식(보이는 cmd) → 반드시 잡혀야 함 · 창 없는 자식 → 잡히면 안 됨
            hidden = subprocess.Popen([sys.executable, "-c", "import time;time.sleep(1)"], creationflags=0x08000000)
            seen_hidden = run_workload(obs, f'"{sys.executable}" -c "import time;time.sleep(1)"', 0) or {hidden.pid}
            hidden.wait()
            obs.pump(0.5)
            n_hidden = _summary(obs.rows, {hidden.pid})["workload_shown"]
            vis = subprocess.Popen(["cmd.exe", "/c", "ping -n 2 127.0.0.1 >nul"], creationflags=0x00000010)  # CREATE_NEW_CONSOLE
            vis.wait()
            obs.pump(1.0)
            n_vis = _summary(obs.rows, {vis.pid})["workload_shown"]
            res = {"selftest": "pass" if (n_vis >= 1 and n_hidden == 0) else "fail", "visible_child_windows": n_vis,
                   "hidden_child_windows": n_hidden, "unused": len(seen_hidden) * 0}
            print(json.dumps(res, ensure_ascii=False))
            return 0 if res["selftest"] == "pass" else 1
        if a.run:
            pids = run_workload(obs, a.run, max(1, a.repeat))
        if a.seconds:
            obs.pump(a.seconds)
    finally:
        obs.stop()
    if a.out:
        with open(a.out, "a", encoding="utf-8") as f:
            for r in obs.rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(json.dumps(_summary(obs.rows, pids), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
