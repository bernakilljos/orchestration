"""R375 54b3547d28de11f6 — 의도한 시험 창이 실제로 보이는가 (12-11 사용자 허락: 시험 창 = 최소화 + 포커스 복원).
SW_SHOWMINNOACTIVE 로 conhost 창 1개 → EnumWindows 로 visible·minimized 확인 → 포커스 빠지면 원래 창 복원 → 트리 종료 후 남은 창 0 확인.
원본: 12-11 세션 scratchpad win54b3.py (저장소 밖이라 원격 확인 불가였음 → 그대로 옮김 · 로직 변경 없음)."""
import ctypes, ctypes.wintypes as w, subprocess, time, json, sys
u = ctypes.windll.user32
MARK = "orch-54b3-visible-test"
def find():
    out = []
    @ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def cb(h, _):
        n = u.GetWindowTextLengthW(h)
        if n:
            b = ctypes.create_unicode_buffer(n + 1); u.GetWindowTextW(h, b, n + 1)
            if MARK in b.value:
                out.append({"title": b.value, "visible": bool(u.IsWindowVisible(h)), "minimized": bool(u.IsIconic(h))})
        return True
    u.EnumWindows(cb, 0); return out
fg_before = u.GetForegroundWindow()
si = subprocess.STARTUPINFO(); si.dwFlags = 1; si.wShowWindow = 7   # SW_SHOWMINNOACTIVE: 창은 만들되 최소화·포커스 안 뺏음
p = subprocess.Popen(["conhost.exe", "powershell", "-NoProfile", "-NoExit", "-Command", f"$host.ui.RawUI.WindowTitle='{MARK}'"],
                     creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=si)
found = []
for _ in range(40):
    time.sleep(0.25); found = find()
    if found: break
fg_mid = u.GetForegroundWindow()
if fg_mid != fg_before:
    u.keybd_event(0x12,0,0,0); u.SetForegroundWindow(fg_before); u.keybd_event(0x12,0,2,0)
time.sleep(0.2)
fg_after = u.GetForegroundWindow()
subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
time.sleep(0.5)
def t(h):
    b=ctypes.create_unicode_buffer(200); u.GetWindowTextW(h,b,200); return b.value
print(json.dumps({"fg_before":t(fg_before),"fg_after":t(fg_after),"windows": found, "focus_kept": fg_before == fg_after, "left_after_close": find()}, ensure_ascii=False))
