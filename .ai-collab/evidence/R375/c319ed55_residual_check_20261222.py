"""R375 c319ed55 GPU 잔여 — 읽기 전용 장치·빌드 확인 (설치/드라이버 변경 0)."""
import subprocess, shutil, psutil
print("load_start", psutil.cpu_percent(0.5), psutil.virtual_memory().percent)
print("nvidia-smi:", shutil.which("nvidia-smi"))
r = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-CimInstance Win32_VideoController | Select Name,AdapterRAM,DriverVersion | Format-List"], capture_output=True, text=True, timeout=60)
print(r.stdout.strip())
try:
    import torch
    print("torch", torch.__version__, "build cuda:", torch.version.cuda, "cuda.is_available:", torch.cuda.is_available(), "device_count:", torch.cuda.device_count())
except Exception as e:
    print("torch 확인 실패", type(e).__name__, e)
print("load_end", psutil.cpu_percent(0.5), psutil.virtual_memory().percent)
